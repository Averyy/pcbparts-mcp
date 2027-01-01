#!/usr/bin/env python3
"""Verify the last sensor scrape produced fresh, sane data for every source.

Reads data/sensors/_scrape_status.json (written by scrape_sensors.py) and each
source's JSON, and exits 1 if any registered scraper failed, left stale data in
place, produced zero sensors, or logged too many errors. A site that refused the
scraper never fails the run: its last data stays, with a warning. Used in CI to
gate the deploy. A temporary catalog build also gates publication so incompatible
scrapes cannot commit data that breaks the Docker build, and a source whose
count dropped sharply gets its committed file back before the commit (the daily
catalog deploy ships whatever main has, whatever the deploy gate says).
"""

import argparse
import json
import os
import subprocess
import sys
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

# Allow importing scrapers package from this script's directory
sys.path.insert(0, str(Path(__file__).parent))

from scrapers import SCRAPERS
from build_sensor_db import build

MAX_SOURCE_ERRORS = 5
# A source finding this much less than its last scrape is a scraper broken by an upstream change,
# not parts leaving: ESPHome's sensor presets cut it from 222 to 159 (28%) on 2026-12-02 unnoticed.
# Monthly changes before that stayed under 10% (Hi-Link 37 -> 34, Best Modules 85 -> 80). Pages the
# scrape reported as errors count as found: MAX_SOURCE_ERRORS covers them, and 4 failed pages are
# already 19% of Benewake's 21. The drop is what a scraper lost without an error, as ESPHome did.
MAX_SOURCE_DROP = 0.15


def _parse_iso(value) -> datetime | None:
    """Parse an ISO timestamp, treating naive values as UTC. None if invalid."""
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def kept_after_refusal(key: str, entry: dict, sensors_dir: Path) -> str | None:
    """The warning for a source whose site refused this scrape: its last data stays in use, however old.
    None when it wasn't refused or there is no data to keep."""
    if not entry.get("refused"):
        return None
    try:
        data = json.loads((sensors_dir / f"{key}.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or not data.get("sensors"):
        return None
    return f"{key}: {entry.get('error') or 'refused'}; kept its data from {str(data.get('scraped_at'))[:10]}"


def check_status(status: dict, sensors_dir: Path, keys=None, allow_drop: bool = False,
                 warnings: list[str] | None = None) -> list[str]:
    """Return one failure message per problem source. Empty list = all good. What a refusal kept (the
    source's last data, or the last records of a few refused pages) goes to `warnings` instead.

    Checks, for each scraper key:
    - a status entry exists and reports ok
    - {key}.json exists, parses, and its scraped_at is not older than run_at
      (stale = the scraper silently left last run's data in place)
    - stats.sensor_count > 0 and stats.errors, less stats.refused, <= MAX_SOURCE_ERRORS
    - stats.sensor_count plus stats.errors no more than MAX_SOURCE_DROP below
      stats.previous_sensor_count
    """
    failures: list[str] = []
    sources = status.get("sources", {})
    run_at = _parse_iso(status.get("run_at"))
    if run_at is None:
        failures.append(f"status file has no valid run_at: {status.get('run_at')!r}")

    for key in (keys if keys is not None else SCRAPERS):
        entry = sources.get(key)
        if entry is None:
            failures.append(f"{key}: no status entry (scraper did not run)")
            continue
        if not entry.get("ok"):
            if kept := kept_after_refusal(key, entry, sensors_dir):
                if warnings is not None:
                    warnings.append(kept)
                continue
            failures.append(f"{key}: scrape failed: {entry.get('error') or 'unknown error'}")
            continue

        source_file = sensors_dir / f"{key}.json"
        if not source_file.exists():
            failures.append(f"{key}: {source_file.name} is missing")
            continue
        try:
            data = json.loads(source_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
            failures.append(f"{key}: cannot read {source_file.name}: {e}")
            continue

        scraped_at = _parse_iso(data.get("scraped_at"))
        if scraped_at is None:
            failures.append(f"{key}: {source_file.name} has no valid scraped_at")
        elif run_at is not None and scraped_at < run_at:
            failures.append(
                f"{key}: stale data — scraped_at {data.get('scraped_at')} "
                f"predates run_at {status.get('run_at')}"
            )

        stats = data.get("stats", {})
        refused = stats.get("refused", 0)
        errors = stats.get("errors", 0) - refused
        if refused and warnings is not None:
            warnings.append(f"{key}: {refused} pages refused; kept the last data from them")
        if stats.get("sensor_count", 0) == 0:
            failures.append(f"{key}: sensor_count is 0")
        elif not allow_drop and (drop := drop_failure(key, stats)):
            failures.append(drop)
        if errors > MAX_SOURCE_ERRORS:
            failures.append(f"{key}: {errors} scrape errors (max {MAX_SOURCE_ERRORS})")

    return failures


def drop_failure(key: str, stats: dict) -> str | None:
    """A source's silent drop: its count plus its reported errors over MAX_SOURCE_DROP below the
    last scrape's count (stats.previous_sensor_count), or None."""
    count, previous = stats.get("sensor_count", 0), stats.get("previous_sensor_count")
    errors = stats.get("errors", 0)
    failed = errors if isinstance(errors, int) and errors > 0 else 0
    # Nothing found is a drop too (every page gone after a URL scheme change)
    if not (isinstance(count, int) and isinstance(previous, int) and previous > 0 and count >= 0):
        return None
    if count + failed >= previous * (1 - MAX_SOURCE_DROP):
        return None
    with_errors = f" and {failed} errors" if failed else ""
    return (f"{key}: found {count} sensors{with_errors}, {1 - (count + failed) / previous:.0%} "
            f"fewer than the last scrape's {previous} (max {MAX_SOURCE_DROP:.0%}): check the scraper")


def _git_restore(path: Path) -> bool:
    """Put back the committed copy of a file."""
    result = subprocess.run(["git", "checkout", "HEAD", "--", str(path)], capture_output=True, text=True)
    return result.returncode == 0


def hold_dropped_sources(sensors_dir: Path, keys=None, restore=_git_restore) -> list[str]:
    """Before the commit: put back the committed file of each source with a silent drop, so its
    data never reaches main; the deploy gate then fails on its stale file. Returns failures for
    sources that couldn't be put back (a first scrape: nothing committed). restore=None (a run
    by hand, without --hold-drops) puts nothing back: each drop is a failure, so a developer's
    uncommitted scrape is never thrown away."""
    failures: list[str] = []
    for key in (keys if keys is not None else SCRAPERS):
        source_file = sensors_dir / f"{key}.json"
        try:
            stats = json.loads(source_file.read_text(encoding="utf-8")).get("stats", {})
        except (OSError, json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            continue  # the status check reports unreadable files
        drop = drop_failure(key, stats) if isinstance(stats, dict) else None
        if drop is None:
            continue
        if restore is None:
            failures.append(f"{drop} (--allow-drop accepts a drop you have checked)")
        elif restore(source_file):
            print(f"HOLD: {drop}; kept the committed {source_file.name}")
        else:
            failures.append(f"{drop}; the committed {source_file.name} couldn't be restored")
    return failures


def check_catalog_build(sensors_dir: Path, allow_stale: bool = False) -> list[str]:
    """Validate curated compatibility without replacing the deployed database.

    A curated ID with no record (a reviewed part that left every source) fails the check
    unless `allow_stale`. The pre-commit gate allows it, so the month's data still lands;
    the status check after the commit doesn't, so the deploy waits for curated.json.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="sensor-catalog-") as directory:
            # build() reads <data_dir>/sensors; stage the given directory there so a custom
            # --sensors-dir is the one validated, whatever its name.
            data_dir = Path(directory) / "data"
            shutil.copytree(sensors_dir, data_dir / "sensors")
            output = Path(directory) / "sensor.db"
            build(data_dir, output, verbose=False)
            # closing(): sqlite3's own context manager doesn't close, and Windows can't delete
            # the temporary directory while the database is open.
            with closing(sqlite3.connect(output)) as conn:
                ids = {row[0] for row in conn.execute("SELECT id FROM sensors")}
    except Exception as error:
        return [f"catalog build failed: {error}"]
    curated_path = sensors_dir / "curated.json"
    curated = json.loads(curated_path.read_text(encoding="utf-8")) if curated_path.exists() else {}
    stale = sorted(sid for sid, fields in curated.items()
                   if sid not in ids and not (fields.get("exclude") or {}).get("value"))
    if not stale:
        return []
    message = f"curated sensor IDs with no catalog record: {', '.join(stale)}"
    if allow_stale:
        print(f"WARN: {message} (fix data/sensors/curated.json before deploying)")
        return []
    return [message]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check that the last sensor scrape run succeeded for all sources"
    )
    parser.add_argument("--sensors-dir", type=Path, default=Path("data/sensors"))
    parser.add_argument("--build-only", action="store_true",
                        help="Before publication: check sources for a sharp drop, then gate on a "
                             "temporary catalog build; check freshness separately")
    parser.add_argument("--hold-drops", action="store_true",
                        help="With --build-only, in CI: put back (git checkout) the committed file of a "
                             "source with a sharp drop instead of failing")
    parser.add_argument("--allow-drop", action="store_true",
                        help="Accept a source's drop over MAX_SOURCE_DROP (a real one you have checked)")
    args = parser.parse_args()

    if args.build_only:
        failures = [] if args.allow_drop else hold_dropped_sources(
            args.sensors_dir, restore=_git_restore if args.hold_drops else None)
        failures += check_catalog_build(args.sensors_dir, allow_stale=True)
        for failure in failures:
            print(f"FAIL: {failure}")
        if not failures:
            print("OK: sensor catalog builds successfully")
        return int(bool(failures))

    status_path = args.sensors_dir / "_scrape_status.json"
    if not status_path.exists():
        print(f"FAIL: {status_path} not found — did scrape_sensors.py run?")
        return 1
    try:
        status = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"FAIL: cannot read {status_path}: {e}")
        return 1

    warnings: list[str] = []
    failures = check_status(status, args.sensors_dir, allow_drop=args.allow_drop, warnings=warnings)
    failures.extend(check_catalog_build(args.sensors_dir))
    for warning in warnings:
        print(f"{'::warning::' if os.getenv('GITHUB_ACTIONS') else 'WARN: '}{warning}")
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(f"OK: {len(SCRAPERS)} sensor sources checked, {len(warnings)} with data kept after a refusal")
    return 0


if __name__ == "__main__":
    sys.exit(main())
