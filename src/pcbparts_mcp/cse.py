"""ComponentSearchEngine (SamacSys) client using the alligator JSON API.

Uses rs.componentsearchengine.com/alligatorHandler.php — no auth required.
Returns ECAD model availability, datasheets, pin counts, and part metadata.

Authenticated endpoint for KiCad model downloads:
rs.componentsearchengine.com/ga/model.php — requires CSEARCH_USER/CSEARCH_PASS.
"""

import asyncio
import contextlib
import html
import io
import logging
import math
import re
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

from . import stats
from .cache import RetryGuard, TTLCache, retry_after_seconds
from .client import _sent
from .cse_archive import MAX_ZIP_SIZE as _MAX_ZIP_SIZE, extract_kicad
from .cse_store import CSEStore, query_key
from .lifecycle import makers_match
from .search.mpn import mpn_key
from .shielded import Shielded
from .text import without_surrogates
from .config import (
    CSE_CONCURRENT_LIMIT,
    CSE_RATE_LIMIT,
    CSE_STATUS_RETRY_DELAY,
    CSE_QUOTA_RETRY_SECONDS,
    CSE_REQUEST_TIMEOUT,
    CSE_CACHE_TTL,
    CSE_KICAD_CACHE_TTL,
    CSE_KICAD_CACHE_MAX_SIZE,
    CSE_USER,
    CSE_PASS,
    CSE_EXTRA_LOGINS,
)

logger = logging.getLogger(__name__)

# RS subdomain works without auth (other subdomains block with "Irregular activity type 2")
_CSE_API_URL = "https://rs.componentsearchengine.com/alligatorHandler.php"
# Authenticated model download endpoint (HTTP Basic Auth)
_CSE_MODEL_URL = "https://rs.componentsearchengine.com/ga/model.php"

# Max results per page from the API
_PAGE_SIZE = 10

# A 5xx reply's Retry-After asking for longer than this means no retry (as DigiKey's)
_RETRY_AFTER_MAX = 3.0

# A 5xx whose own attempt took longer than this isn't sent again: a hung backend (SamacSys's took about
# 20 s each on 2026-11-27), where a retry would double the wait. Healthy replies are often slower, so
# the timeouts stay as they are.
CSE_SLOW_ERROR_SECONDS = 10.0

# Retries stay off after this many failed attempts in a row (timeouts included), until one is answered
CSE_FAILURES_IN_A_ROW = 2

# After server errors (HTTP 5xx) or dropped connections on CSE_FAILURES_IN_A_ROW different calls within
# CSE_OUTAGE_WINDOW_SECONDS, nothing is sent for CSE_OUTAGE_PAUSE_SECONDS (calls fail at once), then one
# request goes out as a probe: answered, requests go out as usual; failed, a longer pause starts, the
# next of CSE_OUTAGE_LONGER_PAUSES after each failed probe (the last repeats). SamacSys's backend hung
# from 2026-11-27, each call waiting 20-30 s to fail, and its API answered 503s for days: 5-minute
# pauses kept a caller waiting on a probe 12 times an hour. Not a call's own retry, a timeout (healthy
# calls take up to a minute), an unreadable reply or a bad archive: one call for one odd part paused
# everyone's for 5 minutes. 0 turns the pause off.
CSE_OUTAGE_PAUSE_SECONDS = 300
CSE_OUTAGE_LONGER_PAUSES = (1800, 3600)
CSE_OUTAGE_WINDOW_SECONDS = 300


def wait_text(seconds: float) -> str:
    """A wait in whole seconds under a minute, else whole minutes, rounded up."""
    seconds = max(1, math.ceil(seconds))
    return f"{math.ceil(seconds / 60)} min" if seconds >= 60 else f"{seconds} s"


# The tools' errors when SamacSys is down (a server error, a dropped connection or the pause) start
# "CSE is down, sorry: " (tool_outcomes: reason cse_down). Written out at each reply, so the usage tests'
# inventory of error replies sees them.


class CSEDown(ValueError):
    """A search SamacSys didn't answer: a server error (HTTP 5xx) or a dropped connection, after any
    retry. str(): the failure as logged; error: the tools' reply; wait: CSEClient._down_wait()."""

    def __init__(self, failure: str, cause: str, wait: str):
        super().__init__(failure)
        self.cause, self.wait = cause, wait

    @property
    def error(self) -> dict[str, str]:
        return {"error": f"CSE is down, sorry: {self.cause} Try again in {self.wait}."}


class CSEUnavailable(ValueError):
    """No request was sent: SamacSys stopped answering and this server's requests are paused
    (CSE_OUTAGE_PAUSE_SECONDS, then CSE_OUTAGE_LONGER_PAUSES), or the one probe after the pause is
    still out. retry_in: seconds until this server asks again (at most a request's timeout while the
    probe is out); error: the tools' reply."""

    def __init__(self, retry_in: float):
        self.retry_in = retry_in
        super().__init__(f"CSE requests paused: SamacSys isn't answering; next try in {wait_text(retry_in)}")

    @property
    def wait(self) -> str:
        return wait_text(self.retry_in)

    @property
    def error(self) -> dict[str, str]:
        return {"error": "CSE is down, sorry: SamacSys isn't answering, so this server has paused its requests "
                         f"to it. Try again in {self.wait}."}


def _outcome(exc: httpx.HTTPError) -> str:
    """For the pause (CSEClient._record): a dropped or refused connection is an outage, a timeout
    proves nothing, any other error is SamacSys answering."""
    if _transient_error(exc):
        return "outage"
    return "silent" if isinstance(exc, httpx.TimeoutException) else "answered"


def _failed(exc: httpx.HTTPError) -> bool:
    """A failure for the failures-in-a-row rule: a transient error, or a timeout."""
    return _transient_error(exc) or isinstance(exc, httpx.TimeoutException)


def _transient_error(exc: httpx.HTTPError) -> bool:
    """A dropped or refused connection may pass; a timeout isn't sent again (as Mouser's and
    DigiKey's aren't): a slow SamacSys would cost a second wait as long as the first."""
    return isinstance(exc, httpx.TransportError) and not isinstance(exc, httpx.TimeoutException)


def _json_object(response: httpx.Response) -> dict[str, Any] | None:
    """The reply's JSON object; None when the body isn't one (empty, not JSON, or another JSON value)."""
    try:
        data = without_surrogates(response.json())
    except (ValueError, RecursionError):  # JSONDecodeError, undecodable bytes, absurd nesting
        return None
    return data if isinstance(data, dict) else None


def _search_cache_key(query: str, offset: int) -> str:
    return f"cse:{query_key(query)}:{offset}"


def _body_text(content: bytes) -> str:
    return " ".join(re.sub(r"<[^>]*>", " ", html.unescape(content.decode("utf-8", errors="replace"))).split())


def _logins() -> list[tuple[str, str]]:
    """The SamacSys logins in the order downloads use them: CSEARCH_USER/CSEARCH_PASS, then any
    extra ones (config.cse_extra_logins); none without the first. Read at each use."""
    if not CSE_USER or not CSE_PASS:
        return []
    return [(CSE_USER, CSE_PASS), *CSE_EXTRA_LOGINS]


@dataclass
class _Login:
    """A login's download state, in memory only. Logs name a login by its number, never its user."""
    paused_until: float = 0.0  # its next try after a quota refusal
    refused_since: float | None = None  # the first quota refusal since it last downloaded
    refused_at: float = float("-inf")  # the latest: a reply to an earlier send doesn't end the pause
    auth_failed: bool = False  # a 401: skipped while a login that hasn't had one is left
    auth_failed_at: float = float("-inf")  # the latest 401: a reply to an earlier send doesn't undo it

    def refusal_stands(self) -> bool:
        """Whether a quota refusal or 401 still holds (only a download sent after it ends one)."""
        return self.refused_since is not None or self.auth_failed


def _clean_body(content: bytes) -> str:
    """One safe log/reply line, with neither a Basic-auth login nor email addresses."""
    text = re.sub(r"[\w.!#$%&'*+/=?^`{|}~-]+@[\w.-]+\.[A-Za-z]{2,}", "***", _body_text(content))
    secrets = {CSE_USER, CSE_PASS, *(part for login in CSE_EXTRA_LOGINS for part in login)}
    for secret in sorted(secrets, key=lambda secret: (len(secret), secret), reverse=True):
        if secret:
            for form in (secret, _body_text(secret.encode("utf-8"))):
                if form:
                    text = re.sub(re.escape(form), "***", text, flags=re.I)
    return text


def _utc_iso(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _warn_nonzip(response: httpx.Response, part_id: int | str, elapsed: float) -> str:
    cleaned = _clean_body(response.content)
    logger.warning("CSE model download for part %s: HTTP %s; content type %s; %s bytes; %.3f seconds; %s",
                   part_id, response.status_code, response.headers.get("content-type", ""),
                   len(response.content), elapsed, cleaned[:200])
    return cleaned


def _normalize_part(part: dict) -> dict:
    """Normalize an alligator API part into our standard format."""
    # Has3D: "Y" = yes, "E" = external/exists, "N" or "" = no
    has_3d_val = part.get("Has3D", "")
    has_3d = has_3d_val in ("Y", "E")

    # ECAD model URL present means symbol/footprint available
    ecad_url = part.get("ECAD_M", "")
    has_model = bool(ecad_url)

    # Quality: 0-4 integer, 0 means no model
    quality = 0
    try:
        quality = int(part.get("Quality", 0))
    except (ValueError, TypeError):
        pass

    # Datasheet URL
    datasheet = part.get("Datasheet") or None

    # Image: prefer large, fall back to small
    image_url = part.get("ImageL") or part.get("ImageS") or None
    if image_url and not image_url.startswith("http"):
        image_url = f"https:{image_url}" if image_url.startswith("//") else None

    return {
        "source": "cse",
        "mfr_part_number": part.get("PartNo", ""),
        "manufacturer": part.get("Manuf", ""),
        "description": part.get("Desc", ""),
        "datasheet_url": datasheet,
        "has_model": has_model,
        "has_3d": has_3d,
        "model_quality": quality,
        "cse_part_id": part.get("PartID"),
        "pin_count": part.get("PinCount", 0),
        "image_url": image_url,
    }


_MPN_SEPARATORS = frozenset("- _/")
_PACKING_SUFFIX_MAX = 5  # key characters a query may add to a listed number: TR, -13, /OT, #PBF, -REEL7


def _clean_break(number: str, length: int) -> bool:
    """Whether a part number cut after `length` key characters (mpn_key's) breaks cleanly: at a
    separator, or anywhere but between two digits (ABS10 isn't ABS1 with a suffix)."""
    kept = [(i, ch) for i, ch in enumerate(number) if ch not in _MPN_SEPARATORS]
    if not 0 < length < len(kept):
        return True
    (before, last), (after, following) = kept[length - 1], kept[length]
    return after - before > 1 or not (last.isdigit() and following.isdigit())


def _match_tier(query: str, part: dict[str, Any]) -> int:
    """Exact number, an extension (ABS10 → ABS10_HF), then the query with a packing suffix
    (LM358PWR → LM358PW); 3 means unrelated, such as a row that names the query only in its
    description."""
    query_key = mpn_key(query.strip())
    number = (part.get("mfr_part_number") or "").strip()
    key = mpn_key(number)
    if query_key and key:
        if key == query_key:
            return 0
        if key.startswith(query_key) and _clean_break(number, len(query_key)):
            return 1
        if (query_key.startswith(key) and len(query_key) - len(key) <= _PACKING_SUFFIX_MAX
                and _clean_break(query.strip(), len(key))):
            return 2
    return 3


def _candidate(part: dict[str, Any]) -> dict[str, Any]:
    return {key: part.get(key) for key in ("mfr_part_number", "manufacturer", "description", "cse_part_id")}


class CSEClient:
    """Async client for ComponentSearchEngine (SamacSys) search.

    Uses the alligator JSON API on the RS subdomain.
    No API key or authentication required.
    """

    def __init__(self, store_path: str | None = None, *, clock: Callable[[], float] | None = None,
                 sleep: Callable[[float], Awaitable[Any]] | None = None,
                 monotonic: Callable[[], float] | None = None):
        """sleep: the wait before a request goes out again (CSE_STATUS_RETRY_DELAY, or a 5xx's
        Retry-After up to 3 s); monotonic: times each attempt (CSE_SLOW_ERROR_SECONDS); tests pass
        fakes."""
        self._clock = clock or time.time
        self._sleep = sleep or asyncio.sleep
        self._monotonic = monotonic or time.monotonic
        # No retries during an outage, as Mouser and DigiKey (every sent request's outcome counts),
        # nor after CSE_FAILURES_IN_A_ROW failed attempts: SamacSys gets too few calls for the rate rule
        self._guard = RetryGuard("CSE", self._clock, logger, consecutive=CSE_FAILURES_IN_A_ROW)
        # Requests paused after failures in a row (_record, _outage_gate): since when, until when,
        # and the call whose request is the probe after the pause
        self._outage_since: float | None = None
        self._outage_until = 0.0
        self._outage_pauses = 0  # failed probes in this outage: picks the pause (_outage_pause)
        self._outages: list[tuple[float, object]] = []  # (when, call) of recent outage failures
        self._probe: object | None = None
        # The pause kept in the store for the next restart (_save_outage): a change not written yet,
        # and the task writing it
        self._outage_dirty = False
        self._outage_saver: asyncio.Task | None = None
        self._requests = Shielded()
        # Downloads stay on one login until SamacSys refuses it, then move to the next one that
        # isn't paused (_login_to_use). The state is per login, in _logins() order.
        self._login_states: list[_Login] = []
        self._current = 0
        self._quota_probe: asyncio.Lock | None = None
        self._cache = TTLCache(ttl=CSE_CACHE_TTL)
        self._kicad_cache = TTLCache(ttl=CSE_KICAD_CACHE_TTL, max_size=CSE_KICAD_CACHE_MAX_SIZE)
        # Answers that outlive this process (cse_store.py), behind the memory caches. Only the server
        # passes a path, so tests and scripts never write to a real store.
        self._store = CSEStore(store_path) if store_path else None
        if self._store is not None:
            self._store.prune()
            self._restore_outage()
        self._semaphore: asyncio.Semaphore | None = None
        self._http: httpx.AsyncClient | None = None

    def _get_semaphore(self) -> asyncio.Semaphore:
        # Safe in single-threaded asyncio: no await between None check and assignment
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(CSE_CONCURRENT_LIMIT)
        return self._semaphore

    @contextlib.asynccontextmanager
    async def _slot(self):
        """One of the CSE_CONCURRENT_LIMIT request slots; the wait for it goes to /mcp/stats."""
        semaphore = self._get_semaphore()
        waiting_since = self._monotonic()
        try:
            await semaphore.acquire()
        finally:
            stats.count_cse_time("slot_waits", self._monotonic() - waiting_since)
        try:
            yield
        finally:
            semaphore.release()

    async def _timed(self, kind: str, request: Awaitable[httpx.Response]) -> tuple[httpx.Response, float]:
        """The request's reply and its run time in seconds, counted in /mcp/stats by kind, whatever its outcome."""
        started = self._monotonic()
        try:
            response = await _sent("cse", request)
        finally:
            elapsed = self._monotonic() - started
            stats.count_cse_time(kind, elapsed)
        return response, elapsed

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=CSE_REQUEST_TIMEOUT)
        return self._http

    async def _cached_search(self, query: str, offset: int = 0) -> dict[str, Any] | None:
        cache_key = _search_cache_key(query, offset)
        cached = self._cache.get(cache_key)
        if cached is None and self._store:
            cached = await asyncio.to_thread(self._store.get_search, query, offset)
            if cached is not None:
                self._cache.set(cache_key, cached)
        if cached is not None:
            stats.count_upstream("cse", "cached")
        return cached

    async def search(self, query: str, offset: int = 0) -> dict[str, Any]:
        """Search CSE by MPN or keyword.

        Args:
            query: Part number or keyword to search for
            offset: Result offset for pagination (increments of 10)

        Returns:
            Dict with results list and total count

        Raises ValueError when SamacSys gives no usable answer, and CSEUnavailable (a ValueError) at
        once, sending nothing, while requests are paused (_outage_gate).
        """
        cached = await self._cached_search(query, offset)
        if cached is not None:
            return cached
        return await self._requests.run(self._search(query, offset))

    async def _search(self, query: str, offset: int) -> dict[str, Any]:
        params = {
            "searchString": query,
            "country": "US",
        }
        if offset > 0:
            params["offset"] = str(offset)

        call = object()  # this call, in case its request is the probe after a pause
        try:
            data = await self._search_data(params, call)
        finally:
            self._end_probe(call)

        raw_parts = data.get("parts", [])

        # Deduplicate by MPN+manufacturer
        parts = []
        seen: set[tuple[str, str]] = set()
        for raw in raw_parts:
            normalized = _normalize_part(raw)
            key = (normalized["mfr_part_number"], normalized["manufacturer"])
            if key not in seen:
                seen.add(key)
                parts.append(normalized)

        # partCount is unreliable (often 0), so use len(parts) as fallback
        total = data.get("partCount", 0)
        if not total:
            total = len(parts)

        result = {
            "results": parts,
            "total": total,
        }

        self._cache.set(_search_cache_key(query, offset), result)
        if self._store:
            await asyncio.to_thread(self._store.put_search, query, offset, result)
        return result

    async def _search_data(self, params: dict[str, str], call: object) -> dict[str, Any]:
        """The search reply's JSON object, from at most two requests (search())."""
        # A first request for a query can come back with another status (F0R0, R0F0), holding real
        # parts or unrelated ones ("blorptastic9": 10 random parts); asking again gave "Success" in
        # all 8 checks, 2026-11-09. Reporting that first answer as empty made parts look missing.
        # A 5xx, a dropped connection or an unreadable reply is also asked once more, unless the
        # retry guard is on (_retry_wait). Either way a search sends at most two requests.
        statuses = 0  # answers with a status other than Success
        retrying = False  # this send repeats a transient failure: upstream.cse.retries
        for attempt in range(2):
            last = attempt == 1
            try:
                self._outage_gate()  # before waiting for the semaphore
                async with self._slot():
                    self._outage_gate(call)
                    if retrying:
                        stats.count_upstream("cse", "retries")
                        retrying = False
                    if statuses:
                        stats.count_cse_asked_again()
                    response, elapsed = await self._timed(
                        "searches", self._get_http().get(_CSE_API_URL, params=params))
                    await asyncio.sleep(CSE_RATE_LIMIT)
            except httpx.HTTPError as exc:
                transient = _transient_error(exc)
                self._record(transient=transient, failed=_failed(exc), outcome=_outcome(exc), call=call)
                failure = "CSE API request failed (network/connection error)"
                if transient and not last and await self._retry_wait(f"search: {type(exc).__name__}", None):
                    retrying = True
                    continue
                if transient:  # a timeout proves nothing: healthy searches can take a minute
                    raise CSEDown(failure, "SamacSys's search couldn't be reached (connection failed).",
                                  self._down_wait()) from None
                raise ValueError(failure) from None

            if response.status_code >= 400:
                transient = response.status_code >= 500
                self._record(transient=transient, outcome="outage" if transient else "answered", call=call)
                failure = f"CSE API returned HTTP {response.status_code}"
                if transient and not last and await self._retry_wait(
                        f"search: HTTP {response.status_code}", response, elapsed):
                    retrying = True
                    continue
                if transient:
                    raise CSEDown(failure, f"SamacSys's search returned HTTP {response.status_code}.",
                                  self._down_wait())
                raise ValueError(failure)
            data = _json_object(response)
            if data is None:  # not JSON, or not an object: a redirect page, a cut-off body
                self._record(transient=True, call=call)
                failure = f"CSE API returned an unreadable reply (HTTP {response.status_code})"
                if not last and await self._retry_wait(f"search: unreadable reply, HTTP {response.status_code}", None):
                    retrying = True
                    continue
                raise ValueError(failure)
            self._record(transient=False, call=call)
            if data.get("status") == "Success":
                break
            logger.warning(f"CSE API returned non-success status: {data.get('status')}")
            statuses += 1
            if not last:  # SamacSys answered: asked again whatever the retry guard says, as before
                await self._sleep(CSE_STATUS_RETRY_DELAY)
        else:
            raise ValueError("CSE API gave no usable answer (status other than Success, twice)" if statuses == 2
                             else "CSE API gave no usable answer (status other than Success)")
        return data

    async def get_kicad(self, query: str | None = None, part_id: int | None = None,
                        manufacturer: str | None = None) -> dict[str, Any]:
        """Download and extract KiCad symbol + footprint for a part.

        Args:
            query: MPN to search for (used to find part_id if not provided)
            part_id: CSE part ID (from a previous cse_search result)
            manufacturer: Maker to match when resolving query

        Returns:
            Dict with kicad_symbol, kicad_footprint text content, plus part metadata
        """
        if not CSE_USER or not CSE_PASS:
            return {"error": "CSE credentials not configured. Set CSEARCH_USER and CSEARCH_PASS in environment."}

        # Resolve part_id from query if needed
        resolved_part_id = part_id
        part_info: dict[str, Any] = {}

        if not resolved_part_id:
            if not query:
                return {"error": "Must provide either query or part_id"}

            try:
                search_result = await self.search(query)
            except CSEUnavailable as exc:
                return self._unavailable(exc)
            results = search_result.get("results", [])
            manufacturer = (manufacturer or "").strip() or None
            if not results:
                return {"error": f"No parts found for '{query}'"}
            models = [r for r in results if r.get("has_model") and r.get("cse_part_id")]
            if not models:
                return {"error": f"No ECAD model available for '{query}'"}
            # sorted is stable: SamacSys's order decides between matches in the same tier.
            related = sorted((r for r in models if _match_tier(query, r) < 3),
                             key=lambda r: _match_tier(query, r))
            matches = [r for r in related if not manufacturer or makers_match(r.get("manufacturer"), manufacturer)]
            if not matches:
                maker = f" by '{manufacturer}'" if manufacturer else ""
                return {"error": f"No ECAD model available for '{query}'{maker} matching that part number. "
                                 "Pass a candidate's cse_part_id as part_id to choose it explicitly.",
                        "candidates": [_candidate(r) for r in (related or models)[:5]]}

            part_info = dict(matches[0])  # search rows are cached; never attach query-specific fields to them
            resolved_part_id = part_info["cse_part_id"]
            if not manufacturer:
                others = [_candidate(r) for r in related[1:]
                          if r.get("manufacturer") and part_info.get("manufacturer")
                          and not makers_match(r["manufacturer"], part_info["manufacturer"])][:5]
                if others:
                    part_info["other_matches"] = others
                    part_info["note"] = ("This part number is listed by several makers; pass another candidate's "
                                         "cse_part_id as part_id, or give manufacturer, to choose another one.")

        # Check kicad cache
        cache_key = f"kicad:{resolved_part_id}"
        cached = self._kicad_cache.get(cache_key)
        if cached is None and self._store:
            cached = await asyncio.to_thread(self._store.get_kicad, resolved_part_id)
            if cached is not None:
                self._kicad_cache.set(cache_key, cached)
        if cached is not None:
            stats.count_upstream("cse", "cached")
            return {
                "part_id": resolved_part_id,
                **part_info,
                "kicad_symbol": cached.get("kicad_symbol"),
                "kicad_footprint": cached.get("kicad_footprint"),
            }

        return await self._requests.run(self._download_when_allowed(resolved_part_id, part_info))

    async def _download_when_allowed(self, resolved_part_id: int | str, part_info: dict[str, Any]) -> dict[str, Any]:
        # Only one probe goes out after a quota pause; other callers still get stored files above.
        if self._refused_since is not None:
            if self._downloads_paused():
                return await self._quota_error(resolved_part_id, part_info)
            if self._quota_probe is None:
                self._quota_probe = asyncio.Lock()
            async with self._quota_probe:
                return await self._download_kicad(resolved_part_id, part_info)
        return await self._download_kicad(resolved_part_id, part_info)

    def login_count(self) -> int:
        """The SamacSys logins configured for model downloads."""
        return len(_logins())

    def _states(self) -> list[_Login]:
        count = len(_logins())
        self._login_states.extend(_Login() for _ in range(count - len(self._login_states)))
        return self._login_states[:count]

    def _usable(self) -> list[int]:
        """The logins downloads may use: those without a 401, or each one when every one has had
        one (a call then tries one of them, as with a single login)."""
        states = self._states()
        return [i for i, state in enumerate(states) if not state.auth_failed] or list(range(len(states)))

    @property
    def _quota_until(self) -> float:
        """When downloads may go out again: the earliest next try of the usable logins, in the
        past while one of them isn't paused. Setting it sets every login's."""
        states = self._states()
        return min((states[i].paused_until for i in self._usable()), default=0.0)

    @_quota_until.setter
    def _quota_until(self, until: float) -> None:
        for state in self._states():
            state.paused_until = until

    @property
    def _refused_since(self) -> float | None:
        """When quota refusals began, once every usable login has one; else None. Setting it sets
        every login's."""
        states = self._states()
        since = [states[i].refused_since for i in self._usable()]
        return None if not since or None in since else min(since)

    @_refused_since.setter
    def _refused_since(self, since: float | None) -> None:
        for state in self._states():
            state.refused_since = since

    def _login_to_use(self, refused: set[int]) -> int | None:
        """The login the next download goes out with: the current one, else the next usable one
        in order that isn't paused, nor refused in this call with that refusal still standing (it
        becomes the current one). None when there's none."""
        states, usable, now = self._states(), self._usable(), self._clock()
        if self._current >= len(states):
            self._current = 0
        for offset in range(len(states)):
            index = (self._current + offset) % len(states)
            if (index in usable and now >= states[index].paused_until
                    and not (index in refused and states[index].refusal_stands())):
                if index != self._current:
                    logger.info("CSE downloads moved to login %d", index + 1)
                    self._current = index
                return index
        return None

    def _downloads_paused(self) -> bool:
        return (self._clock() < self._quota_until
                or self._quota_probe is not None and self._quota_probe.locked())

    async def _wanted(self, part_id: int | str, reason: str, part_info: dict[str, Any]) -> dict[str, Any]:
        """Keep backfill requests only for parts identified by a CSE search, never arbitrary IDs."""
        if self._store:
            if not part_info:
                part_info = await asyncio.to_thread(self._store.part_info, part_id)
            if part_info:
                await asyncio.to_thread(self._store.mark_wanted, part_id, reason, part_info, now=self._clock())
        return part_info

    async def _quota_error(self, part_id: int | str, part_info: dict[str, Any]) -> dict[str, Any]:
        stats.count_upstream("cse", "rate_limited")
        part_info = await self._wanted(part_id, "quota", part_info)
        retry = (f"Try again at {_utc_iso(self._quota_until)} (UTC), when this server next checks the quota."
                 if self._clock() < self._quota_until else
                 "This server is checking whether downloads are available again; try again shortly.")
        return {"part_id": part_id, **part_info,
                "error": "SamacSys's daily model download limit for this shared server is used up; "
                         f"the KiCad model couldn't be downloaded. {retry} "
                         "KiCad files pcbparts already has stored still work."}

    def _record(self, *, transient: bool, failed: bool | None = None, outcome: str = "answered",
                call: object | None = None) -> None:
        """Record a sent request's outcome on the retry guard (RetryGuard.record), and for the pause:
        outcome "outage" (an HTTP 5xx or a dropped connection), "silent" (a timeout: proves nothing) or
        "answered" (anything SamacSys sent back). Outages on CSE_FAILURES_IN_A_ROW different calls (call:
        the tool call it was sent for) within CSE_OUTAGE_WINDOW_SECONDS pause requests for
        CSE_OUTAGE_PAUSE_SECONDS from now; one on the probe after a pause, for the next of
        CSE_OUTAGE_LONGER_PAUSES (the last repeats); an answer ends a pause."""
        self._guard.record(transient=transient, failed=failed)
        now = self._clock()
        if outcome == "silent":
            return
        if outcome == "outage":
            self._outages = [(at, by) for at, by in self._outages if now - at < CSE_OUTAGE_WINDOW_SECONDS]
            self._outages.append((now, call if call is not None else object()))
            calls = len({id(by) for _, by in self._outages})
            if CSE_OUTAGE_PAUSE_SECONDS > 0 and (self._outage_since is not None or calls >= CSE_FAILURES_IN_A_ROW):
                if self._outage_since is None:
                    self._outage_since, self._outage_pauses = now, 0
                    logger.warning("CSE requests paused for %d s after server errors on %d calls in a row; calls "
                                   "fail at once until SamacSys answers a probe", CSE_OUTAGE_PAUSE_SECONDS, calls)
                elif call is not None and call is self._probe and now >= self._outage_until:
                    # the probe after a pause failed (once: its pause is set): a longer one
                    self._outage_pauses += 1
                    logger.warning("CSE requests paused for %d s more: the probe after the pause got a server "
                                   "error; paused since %s", self._outage_pause(), _utc_iso(self._outage_since))
                self._outage_until = now + self._outage_pause()
                self._save_outage()
            return
        self._outages = []
        if self._outage_since is not None:
            logger.info("CSE requests resumed at %s: SamacSys answered; paused since %s",
                        _utc_iso(now), _utc_iso(self._outage_since))
            self._outage_since, self._outage_until, self._outage_pauses = None, 0.0, 0
            self._save_outage()

    def _restore_outage(self) -> None:
        """Pick up a pause stored before a restart: the daily data deploy restarts the server, and
        SamacSys's outages have lasted days. One still running goes on (calls fail at once); one over
        leaves the next call as its probe, and a failed probe moves to the next longer pause."""
        stored = self._store.get_outage() if self._store is not None else None
        if stored is None or CSE_OUTAGE_PAUSE_SECONDS <= 0:
            return
        self._outage_since, self._outage_until, self._outage_pauses = stored
        logger.warning("CSE requests still paused after a restart: SamacSys stopped answering at %s; "
                       "next try at %s", _utc_iso(self._outage_since),
                       _utc_iso(max(self._outage_until, self._clock())))

    def _save_outage(self) -> None:
        """Write the pause, or its end, to the store for the next restart: off the event loop, one
        write at a time, the last state always written last."""
        if self._store is None:
            return
        self._outage_dirty = True
        if self._outage_saver is None:
            self._outage_saver = asyncio.get_running_loop().create_task(self._write_outage())

    async def _write_outage(self) -> None:
        try:
            while self._outage_dirty:
                self._outage_dirty = False
                state = None if self._outage_since is None else (
                    self._outage_since, self._outage_until, self._outage_pauses)
                await asyncio.to_thread(self._store.put_outage, state)
        except Exception as exc:  # the store logs its own SQLite errors; nothing may stop close()
            logger.warning("CSE outage pause not stored: %s", exc)
        finally:
            self._outage_saver = None

    def _down_wait(self) -> str:
        """For a reply saying SamacSys is down, after its failure is recorded: the pause that failure
        started or restarted (a failed probe's longer one), else "a few minutes"."""
        left = self._outage_until - self._clock()
        return wait_text(left) if self._outage_since is not None and left > 0 else "a few minutes"

    def _outage_pause(self) -> float:
        """The current pause's length: the first, or the longer one for the failed probes so far."""
        pauses = (CSE_OUTAGE_PAUSE_SECONDS, *CSE_OUTAGE_LONGER_PAUSES)
        return pauses[min(self._outage_pauses, len(pauses) - 1)]

    def _outage_gate(self, call: object | None = None) -> None:
        """Raise CSEUnavailable instead of a send while requests are paused, or while the probe after
        the pause is out. Given the call (right before its send), the first send after the pause
        becomes the probe."""
        if self._outage_since is None:
            return
        now = self._clock()
        if now < self._outage_until:
            raise CSEUnavailable(self._outage_until - now)
        if self._probe is not None and self._probe is not call:
            raise CSEUnavailable(CSE_REQUEST_TIMEOUT)
        if call is not None:
            self._probe = call

    def _end_probe(self, call: object) -> None:
        """A call is over: its probe, if it sent one, is no longer out (its outcome is recorded)."""
        if self._probe is call:
            self._probe = None

    @staticmethod
    def _unavailable(exc: CSEUnavailable) -> dict[str, Any]:
        return exc.error

    def _retry_delay(self, what: str, response: httpx.Response | None, elapsed: float | None) -> float | None:
        """Seconds to wait before a failed request goes out again; None for no retry: the retry
        guard is on (an outage, or failures in a row), requests are paused or this is the probe after
        the pause (a pause kept across a restart comes with a fresh guard), a 5xx took longer than
        CSE_SLOW_ERROR_SECONDS (elapsed: that attempt's seconds), or its Retry-After asks for longer
        than _RETRY_AFTER_MAX."""
        if self._guard.disabled() or self._outage_since is not None:
            return None
        if response is not None and response.status_code >= 500:
            if elapsed is not None and elapsed > CSE_SLOW_ERROR_SECONDS:
                logger.warning("CSE request failed (%s) after %.1f s; not sent again: a slow server error",
                               what, elapsed)
                return None
            after = retry_after_seconds(response.headers, self._clock())
            if after is not None:  # unusable: the usual delay
                return after if after <= _RETRY_AFTER_MAX else None
        return CSE_STATUS_RETRY_DELAY

    async def _retry_wait(self, what: str, response: httpx.Response | None, elapsed: float | None = None) -> bool:
        """Whether a request that failed transiently goes out once more, after waiting (_retry_delay);
        False without waiting when there's no retry, or after it when an outage began meanwhile."""
        delay = self._retry_delay(what, response, elapsed)
        if delay is None:
            return False
        logger.warning("CSE request failed (%s); sending it again in %g s", what, delay)
        await self._sleep(delay)
        return not self._guard.disabled() and self._outage_since is None

    async def _quota_refused(self, index: int) -> None:
        """Pause a login SamacSys refused for its daily quota until its next try."""
        state, now = self._states()[index], self._clock()
        state.paused_until, state.refused_at = now + CSE_QUOTA_RETRY_SECONDS, now
        if state.refused_since is None:
            state.refused_since = now
        recent = await asyncio.to_thread(self._store.kicad_last_24h, now) if self._store else 0
        logger.warning("CSE daily download quota refused at %s for login %d: %s downloads stored in the last 24 h%s; "
                       "next try at %s", _utc_iso(now), index + 1, recent,
                       " (all logins together)" if len(self._states()) > 1 else "", _utc_iso(state.paused_until))

    def _auth_refused(self, index: int) -> bool:
        """Set aside a login SamacSys answered 401 for; whether a login without a 401 is left."""
        states = self._states()
        states[index].auth_failed_at = self._clock()
        if not states[index].auth_failed:
            states[index].auth_failed = True
            logger.error("CSE login %d failed authentication (HTTP 401): check its user and password", index + 1)
        if all(state.auth_failed for state in states):
            if self._current == index:  # the next call tries the next one
                self._current = (index + 1) % len(states)
            return False
        return True

    def _downloaded(self, index: int, sent_at: float) -> None:
        """A login's download worked: it's no longer refused nor failing authentication, unless that
        refusal or 401 came after the download was sent. The quota reset fell between the last
        refusal and this acceptance."""
        state = self._states()[index]
        if state.auth_failed and sent_at >= state.auth_failed_at:
            state.auth_failed = False
            logger.info("CSE login %d authenticated again", index + 1)
        if state.refused_since is not None and sent_at >= state.refused_at:
            logger.info("CSE downloads accepted again at %s for login %d; refused since %s, last refused %s",
                        _utc_iso(self._clock()), index + 1, _utc_iso(state.refused_since),
                        _utc_iso(state.refused_at))
            state.refused_since = None
            state.paused_until = 0.0

    async def _download_kicad(self, resolved_part_id: int | str, part_info: dict[str, Any]) -> dict[str, Any]:
        call = object()  # this call, in case its request is the probe after a pause
        try:
            return await self._download(resolved_part_id, part_info, call)
        finally:
            self._end_probe(call)

    async def _download(self, resolved_part_id: int | str, part_info: dict[str, Any], call: object) -> dict[str, Any]:
        # A 5xx (not one about the quota), a dropped connection or a reply that is neither a ZIP nor
        # SamacSys's own "Error: ..." text is sent once more (_retry_wait): at most two such requests.
        # A login refused for its daily quota or with a 401 is set aside and the same download goes
        # out at once with the next login, if there is one: that isn't a retry.
        retrying = False  # this send repeats a transient failure: upstream.cse.retries
        retried = False  # that one retry is spent
        refused: set[int] = set()  # logins refused in this call
        while True:
            last = retried
            # Check again inside the semaphore: a download ahead of this one may have refused quota, or
            # failed and paused requests.
            try:
                self._outage_gate()  # before waiting for the semaphore
                async with self._slot():
                    index = self._login_to_use(refused)
                    if index is None:
                        return await self._quota_error(resolved_part_id, part_info)
                    self._outage_gate(call)
                    if retrying:
                        stats.count_upstream("cse", "retries")
                        retrying = False
                    sent_at = self._clock()
                    response, elapsed = await self._timed("downloads", self._get_http().get(
                        _CSE_MODEL_URL,
                        params={"partID": str(resolved_part_id)},
                        auth=_logins()[index],
                        timeout=30,
                    ))
                    await asyncio.sleep(CSE_RATE_LIMIT)
            except httpx.HTTPError as exc:
                transient = _transient_error(exc)
                self._record(transient=transient, failed=_failed(exc), outcome=_outcome(exc), call=call)
                if transient and not last and await self._retry_wait(f"model download: {type(exc).__name__}", None):
                    retried = retrying = True
                    continue
                if transient:  # a timeout proves nothing, as for searches
                    return {"error": "CSE is down, sorry: SamacSys's model download couldn't be reached "
                                     f"(connection failed). Try again in {self._down_wait()}."}
                return {"error": "CSE model download failed (network/connection error)"}
            except CSEUnavailable as exc:
                return self._unavailable(exc)

            # Log non-ZIP HTTP errors too, while retaining their existing authentication/HTTP replies.
            nonzip_logged = False
            if isinstance(response.content, bytes) and not zipfile.is_zipfile(io.BytesIO(response.content)):
                _warn_nonzip(response, resolved_part_id, elapsed)
                nonzip_logged = True
            if response.status_code == 401:
                self._record(transient=False, call=call)
                refused.add(index)
                if not self._auth_refused(index):
                    return {"error": "CSE authentication failed. Check CSEARCH_USER and CSEARCH_PASS."}
                if self._login_to_use(refused) is None:
                    return await self._quota_error(resolved_part_id, part_info)
                continue
            if response.status_code != 200:
                # A quota refusal is never sent again, whatever its status
                transient = (response.status_code >= 500 and not (
                    isinstance(response.content, bytes) and "quota" in _body_text(response.content).lower()))
                self._record(transient=transient, outcome="outage" if transient else "answered", call=call)
                if transient and not last and await self._retry_wait(
                        f"model download: HTTP {response.status_code}", response, elapsed):
                    retried = retrying = True
                    continue
                if transient:
                    return {"error": f"CSE is down, sorry: SamacSys's model download returned HTTP "
                                     f"{response.status_code}. Try again in {self._down_wait()}."}
                return {"error": f"CSE model download failed (HTTP {response.status_code})"}

            # Check response size to prevent zip bombs
            content_length = len(response.content)
            if content_length > _MAX_ZIP_SIZE:
                self._record(transient=False, call=call)
                return {"error": f"CSE model download too large ({content_length} bytes, max {_MAX_ZIP_SIZE})"}

            try:
                kicad_files = extract_kicad(response.content)
            except zipfile.BadZipFile:
                text = _body_text(response.content)
                cleaned = (_clean_body(response.content) if nonzip_logged else
                           _warn_nonzip(response, resolved_part_id, elapsed))
                if "quota" in text.lower():
                    self._record(transient=False, call=call)
                    refused.add(index)
                    await self._quota_refused(index)
                    if self._login_to_use(refused) is None:
                        return await self._quota_error(resolved_part_id, part_info)
                    continue
                if text.lower().startswith("error:"):
                    self._record(transient=False, call=call)
                    if re.search(r"no\s+part\s+data\s+(?:is\s+)?available", text, re.I):
                        return {"error": f"No ECAD model available for part {resolved_part_id}"}
                    await self._wanted(resolved_part_id, "refused", part_info)
                    return {"error": f"CSE refused the model download for part {resolved_part_id}: {cleaned[:150]}"}
                self._record(transient=True, call=call)  # an HTML page or a cut-off archive: SamacSys answered
                if not last and await self._retry_wait("model download: not a ZIP file", None):
                    retried = retrying = True
                    continue
                await self._wanted(resolved_part_id, "invalid_zip", part_info)
                return {"error": "CSE returned invalid zip file"}
            self._record(transient=False, call=call)
            break

        self._downloaded(index, sent_at)
        if not kicad_files:
            return {"error": f"No KiCad files found in model archive for part {resolved_part_id}"}

        # Cache the extracted text (zip is discarded)
        self._kicad_cache.set(f"kicad:{resolved_part_id}", kicad_files)
        if self._store:
            await asyncio.to_thread(self._store.put_kicad, resolved_part_id, kicad_files, fetched_at=self._clock())

        return {
            "part_id": resolved_part_id,
            **part_info,
            "kicad_symbol": kicad_files.get("kicad_symbol"),
            "kicad_footprint": kicad_files.get("kicad_footprint"),
        }

    def store_counts(self) -> dict[str, int] | None:
        """Stored searches and KiCad parts, or None when there's no usable store (memory only)."""
        return self._store.counts() if self._store is not None and self._store.enabled else None

    async def close(self) -> None:
        """Cancel requests still in flight, then close the HTTP client and the store, after a pause write still going."""
        await self._requests.close()
        if self._http:
            await self._http.aclose()
            self._http = None
        if self._outage_saver is not None:
            await self._outage_saver
        if self._store is not None:
            await asyncio.to_thread(self._store.close)
