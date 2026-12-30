"""Reads the application log's daily files for the private GET /mcp/logs."""

import datetime
import ipaddress
import mmap
import re
from pathlib import Path
from typing import Callable, Iterator, Sequence

LEVELS = ("INFO", "WARNING", "ERROR", "CRITICAL")
DEFAULT_LINES = 500
MAX_LINES = 2000
MASK = "[address]"
_IPV6 = re.compile(r"(?<!\w)[0-9A-Fa-f:]*:[0-9A-Fa-f:.]*")
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\.?\d|\w)")


def _mask(match: re.Match) -> str:
    found = match.group()
    for end in range(len(found), max(len(found) - 4, 0), -1):
        try:
            ipaddress.ip_address(found[:end])
        except ValueError:
            continue
        return MASK + found[end:]
    return found


def mask_addresses(line: str) -> str:
    return _IPV4.sub(_mask, _IPV6.sub(_mask, line))


def utc_day(value: str | None, today: datetime.date) -> str:
    """value as YYYY-MM-DD (today when empty); ValueError for anything else, so it is safe in a file name."""
    if not value:
        return today.isoformat()
    if datetime.date.fromisoformat(value).isoformat() != value:
        raise ValueError("not YYYY-MM-DD")
    return value


def _lines_backwards(path: Path) -> Iterator[str]:
    try:
        with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
            end = len(data)
            while end > 0:
                start = data.rfind(b"\n", 0, end - 1) + 1
                yield data[start:end].decode("utf-8", "replace").rstrip("\r\n")
                end = start
    except (FileNotFoundError, ValueError):
        return


def _has(line: str, words: Sequence[str]) -> bool:
    folded = line.casefold()
    return any(word in folded for word in words)


def read_log(base: str, day: str, words: Sequence[str] = (), level: str = "INFO", limit: int = DEFAULT_LINES,
             clean: Callable[[str], str] = mask_addresses) -> dict:
    """The day's newest limit lines at level or above that contain any of words, oldest first; more: whether
    older ones match too. Words must be in the cleaned line, so a search can't find what cleaning hides."""
    path = Path(f"{base}.{day}")
    if not path.is_file():
        path = Path(base)
    wanted = LEVELS[LEVELS.index(level):]
    words = [word.casefold() for word in words if word]
    newest: list[str] = []
    for line in _lines_backwards(path):
        if not line.startswith(day) or line.partition(" ")[2].partition(" ")[0] not in wanted:
            continue
        if words and not _has(line, words):
            continue
        cleaned = clean(line)
        if words and not _has(cleaned, words):
            continue
        newest.append(cleaned)
        if len(newest) > limit:
            break
    return {"date": day, "more": len(newest) > limit, "lines": newest[:limit][::-1]}
