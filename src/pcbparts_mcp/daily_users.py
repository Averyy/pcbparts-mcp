"""Estimated daily users per Eastern day (America/New_York), for /mcp/stats.

A user is one address + app name + app version that made a tool call that day: an IPv6 address
counts by its /64 (the caller passes server._address_key's form), an IPv4 address by itself. Calls
from the AI platforms' address ranges can't be told apart by address, so they aren't counted as
users; each app's calls from them are counted in hosted_calls instead.

Each day keeps estimated counts only: users (all), direct (apps used directly), in_apps (apps that
call this server inside another product, EMBEDDING_APPS), and users per app (the first MAX_APPS
names a day; later ones count as other). Distinct users are counted with HyperLogLog sketches
(PRECISION bits: about 0.8% standard error, near exact below a few thousand) over salted hashes.
The day's random salt and sketches are saved with the counts (DAILY_USERS file beside
USAGE_STATS_PATH, 0600) so a restart doesn't count anyone twice; both are replaced when the Eastern
day ends, so no hash can be matched with an address after its day. No address, hash or version is
ever served or logged; /mcp/stats gets the counts only.
"""

import base64
import datetime
import hashlib
import json
import logging
import math
import re
import secrets
import time
import zlib
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Apps that call this server inside another product, whose users may not know they use it
# (clean_app_name form, compared case-insensitively)
EMBEDDING_APPS = frozenset({"backplane-check", "backplane-omp", "superbloom-check"})
GROUPS = ("users", "direct", "in_apps")
KEEP_DAYS = 365
MAX_APPS = 50
PRECISION = 14
REGISTERS = 1 << PRECISION
_RANK_BITS = 64 - PRECISION
_ALPHA = 0.7213 / (1 + 1.079 / REGISTERS)
# HyperLogLog's switch to linear counting (raw estimate <= 2.5 registers) by its empty share, e^-2.5
_LINEAR_EMPTY = REGISTERS * math.exp(-2.5)
_NOT_IN_VERSION = re.compile(r"[^A-Za-z0-9._+-]")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


def eastern_date(moment: datetime.datetime) -> str:
    """The America/New_York date of an aware UTC moment, by the US rule (since 2007): daylight
    time from the second Sunday of March, 2:00 EST (07:00 UTC), to the first Sunday of November,
    2:00 EDT (06:00 UTC). Computed here because the server image and Windows have no tz database."""
    moment = moment.astimezone(datetime.timezone.utc)
    year = moment.year
    march = datetime.date(year, 3, 1)
    november = datetime.date(year, 11, 1)
    dst_start = march + datetime.timedelta(days=(6 - march.weekday()) % 7 + 7)
    dst_end = november + datetime.timedelta(days=(6 - november.weekday()) % 7)
    start = datetime.datetime.combine(dst_start, datetime.time(7), datetime.timezone.utc)
    end = datetime.datetime.combine(dst_end, datetime.time(6), datetime.timezone.utc)
    offset = 4 if start <= moment < end else 5
    return (moment - datetime.timedelta(hours=offset)).date().isoformat()


class _Sketch:
    """A HyperLogLog sketch: one byte register per bucket."""

    def __init__(self, registers: bytes | None = None):
        self.registers = bytearray(registers) if registers is not None else bytearray(REGISTERS)

    def add(self, digest: int) -> None:
        index = digest >> _RANK_BITS
        rest = digest & ((1 << _RANK_BITS) - 1)
        rank = _RANK_BITS - rest.bit_length() + 1
        if rank > self.registers[index]:
            self.registers[index] = rank

    def estimate(self) -> int:
        empty = self.registers.count(0)  # C speed: this runs for every sketch at each save
        if empty == REGISTERS:
            return 0
        if empty > _LINEAR_EMPTY:  # linear counting, the accurate estimate for small counts
            return round(REGISTERS * math.log(REGISTERS / empty))
        return round(_ALPHA * REGISTERS * REGISTERS / sum(2.0 ** -r for r in self.registers))

    def to_text(self) -> str:
        """The registers, zlib-compressed (mostly zeros), as base64."""
        return base64.b64encode(zlib.compress(bytes(self.registers), 6)).decode("ascii")

    @classmethod
    def from_text(cls, text: str) -> "_Sketch":
        raw = zlib.decompressobj().decompress(base64.b64decode(text.encode("ascii"), validate=True), REGISTERS + 1)
        if len(raw) != REGISTERS or max(raw) > _RANK_BITS + 1:
            raise ValueError("sketch registers")
        return cls(raw)


def _new_counts() -> dict[str, Any]:
    return {**dict.fromkeys(GROUPS, 0), "apps": {}, "hosted_calls": {}}


def _int(value: Any) -> int:
    return value if type(value) is int and 0 <= value < 2**53 else 0


def _clean_counts(day: Any) -> dict[str, Any] | None:
    if not isinstance(day, dict):
        return None
    clean = _new_counts()
    for group in GROUPS:
        clean[group] = _int(day.get(group))
    for field in ("apps", "hosted_calls"):
        if isinstance(day.get(field), dict):
            clean[field] = {str(name)[:40]: _int(count) for name, count in list(day[field].items())[:MAX_APPS + 1]}
    if day.get("partial") is True:
        clean["partial"] = True
    return clean


class DailyUsers:
    """Today's sketches and every kept day's counts. Synchronous, safe for single-threaded asyncio;
    the owner (stats.UsageStats) saves and serves it."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self.path: Path | None = None
        self._days: dict[str, dict[str, Any]] = {}
        self._date = ""
        self._salt = b""
        self._sketches: dict[str, _Sketch] = {}
        self._partial_first = True  # a day started without saved state (first run, lost file) is partial
        self._dirty = False

    def _today(self) -> str:
        return eastern_date(datetime.datetime.fromtimestamp(self._clock(), datetime.timezone.utc))

    def open(self, path: str | Path) -> None:
        """Load the counts, and today's salt and sketches, kept in path; write there from now on.
        An unreadable file starts from nothing (it holds estimates only) and is overwritten."""
        self.path = Path(path)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError, RecursionError) as e:
            logger.warning("Daily users file %s unreadable (%s); counting starts from 0", self.path, type(e).__name__)
            return
        if not isinstance(data, dict):
            return
        days = data.get("days") if isinstance(data.get("days"), dict) else {}
        self._days = {date: counts for date, counts in ((str(d), _clean_counts(c)) for d, c in days.items())
                      if counts is not None and _DATE.match(date)}
        self._partial_first = False  # saved state exists: a new day started now began at midnight
        current = data.get("current")
        today = self._today()
        if isinstance(current, dict) and current.get("date") == today and today in self._days:
            try:
                salt = bytes.fromhex(str(current.get("salt")))
                sketches = {str(name): _Sketch.from_text(text)
                            for name, text in (current.get("sketches") or {}).items() if isinstance(text, str)}
            except (ValueError, TypeError, AttributeError, zlib.error):
                logger.warning("Daily users: today's saved sketches unreadable; today counts from 0 again")
                self._days[today]["partial"] = True
            else:
                if len(salt) == 16:
                    self._date, self._salt, self._sketches = today, salt, sketches
        self._prune(today)

    def _prune(self, today: str) -> None:
        cutoff = (datetime.date.fromisoformat(today) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
        for date in [date for date in self._days if date <= cutoff]:
            del self._days[date]
            self._dirty = True

    def _roll(self, today: str) -> dict[str, Any]:
        """Today's counts, starting a new day (new salt, empty sketches) when the Eastern day changed."""
        if today != self._date:
            self._date, self._salt, self._sketches = today, secrets.token_bytes(16), {}
            if today not in self._days:
                self._days[today] = _new_counts()
                if self._partial_first:
                    self._days[today]["partial"] = True
            self._partial_first = False
            self._prune(today)
            self._dirty = True
        return self._days[today]

    def record(self, address: str | None, app: str | None, version: Any = None, *, platform: bool = False) -> None:
        """One tool call from address (its /64 for IPv6; None: not over HTTP, not counted) through
        app (a clean_app_name form; None: unknown) at version (the clientInfo version)."""
        if not address:
            return
        counts = self._roll(self._today())
        name = app or "unknown"
        if platform:
            hosted = counts["hosted_calls"]
            if name not in hosted and len(hosted) >= MAX_APPS:
                name = "other"
            hosted[name] = hosted.get(name, 0) + 1
            self._dirty = True
            return
        version = _NOT_IN_VERSION.sub("", str(version or ""))[:32]
        key = f"{address}\0{name}\0{version}".encode("utf-8", "surrogatepass")
        digest = int.from_bytes(hashlib.blake2b(key, key=self._salt, digest_size=8).digest(), "big")
        if name not in counts["apps"] and len(counts["apps"]) >= MAX_APPS:
            name = "other"
        counts["apps"].setdefault(name, 0)
        groups = ["users", f"app:{name}"]
        if app is not None:
            groups.append("in_apps" if app.casefold() in EMBEDDING_APPS else "direct")
        for group in groups:
            self._sketches.setdefault(group, _Sketch()).add(digest)
        self._dirty = True

    def _refresh(self) -> None:
        """Copy today's sketch estimates into today's counts."""
        if not self._date or self._date not in self._days:
            return
        counts = self._days[self._date]
        for group in GROUPS:
            counts[group] = self._sketches[group].estimate() if group in self._sketches else 0
        for name in counts["apps"]:
            sketch = self._sketches.get(f"app:{name}")
            counts["apps"][name] = sketch.estimate() if sketch else 0

    def snapshot(self) -> tuple[Path, str] | None:
        """(path, text) to write when something changed, else None."""
        today = self._today()
        if today != self._date and self._date:
            self._roll(today)  # an idle rollover still drops yesterday's salt from the file
        if self.path is None or not self._dirty:
            return None
        self._refresh()
        current = None
        if self._date:
            current = {"date": self._date, "salt": self._salt.hex(),
                       "sketches": {name: sketch.to_text() for name, sketch in sorted(self._sketches.items())}}
        self._dirty = False
        return self.path, json.dumps({"days": self._days, "current": current}, sort_keys=True)

    def mark_unsaved(self) -> None:
        self._dirty = True

    def view(self, days: int) -> list[dict[str, Any]]:
        """For /mcp/stats: the newest `days` Eastern days' counts, newest first."""
        self._refresh()
        out = []
        for date in sorted(self._days, reverse=True)[:days]:
            counts = self._days[date]
            out.append({"date": date, **{group: counts[group] for group in GROUPS},
                        "apps": dict(sorted(counts["apps"].items(), key=lambda item: (-item[1], item[0]))),
                        "hosted_calls": dict(sorted(counts["hosted_calls"].items(),
                                                    key=lambda item: (-item[1], item[0]))),
                        "complete": date < self._today() and not counts.get("partial", False)})
        return out
