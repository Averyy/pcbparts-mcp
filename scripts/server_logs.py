"""Print a server's application log over HTTPS (GET /mcp/logs), in this computer's time zone.

    uv run python scripts/server_logs.py mouser "part lookup failed" --hours 3
    uv run python scripts/server_logs.py --level warning --hours 24
"""

import argparse
import datetime
import os
import re
import sys
from pathlib import Path

import httpx

UTC = datetime.timezone.utc
STAMP = "%Y-%m-%dT%H:%M:%SZ"


def token(path: str | None) -> str:
    if not path:
        return os.getenv("STATS_TOKEN", "")
    found = re.search(r"^STATS_TOKEN=(\S+)", Path(path).read_text(encoding="utf-8"), re.M)
    return found.group(1).strip("\"'") if found else ""


def fetch(client: httpx.Client, words: list[str], level: str, lines: int, start: datetime.datetime,
          end: datetime.datetime) -> tuple[list[str], bool]:
    """The lines from start on, through end's UTC day, oldest first; and whether older ones since start were left out."""
    kept: list[str] = []
    since = start.strftime(STAMP)
    left_out = False
    day = start.date()
    while day <= end.date():
        reply = client.get("/mcp/logs", params={"date": day.isoformat(), "match": words, "level": level, "lines": lines})
        if reply.status_code != 200:
            raise SystemExit(f"HTTP {reply.status_code}: {reply.text[:300]}")
        body = reply.json()
        found = body["lines"]
        left_out |= body["more"] and found[0][:20] > since
        kept += [line for line in found if line[:20] >= since]
        day += datetime.timedelta(days=1)
    return kept, left_out


def local(line: str, zone: datetime.tzinfo | None = None) -> str:
    at = datetime.datetime.strptime(line[:20], STAMP).replace(tzinfo=UTC).astimezone(zone)
    text = "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in line[20:])
    return f"{at:%Y-%m-%d %H:%M:%S %Z}{text}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("words", nargs="*", help="keep lines containing any of these (any case); none: every line")
    parser.add_argument("--hours", type=float, default=12, help="how far back to look (default 12)")
    parser.add_argument("--level", default="info", choices=["info", "warning", "error", "critical"])
    parser.add_argument("--lines", type=int, default=500, help="the newest lines of each UTC day, up to 2000")
    parser.add_argument("--url", default="https://pcbparts.dev")
    parser.add_argument("--token-file", help="a file with a STATS_TOKEN=... line (default: the STATS_TOKEN variable)")
    args = parser.parse_args()
    secret = token(args.token_file)
    if not secret:
        raise SystemExit("STATS_TOKEN is required: set it or give --token-file")
    end = datetime.datetime.now(UTC)
    start = end - datetime.timedelta(hours=args.hours)
    with httpx.Client(base_url=args.url, headers={"Authorization": f"Bearer {secret}"}, timeout=30) as client:
        try:
            lines, left_out = fetch(client, args.words, args.level, args.lines, start, end)
        except httpx.HTTPError as error:
            raise SystemExit(f"{args.url} didn't answer: {type(error).__name__}: {error}")
    for line in lines:
        print(local(line))
    if left_out:
        print("Older matching lines aren't shown: raise --lines (up to 2000) or narrow the words", file=sys.stderr)
    if not lines:
        print("No matching lines", file=sys.stderr)


if __name__ == "__main__":
    main()
