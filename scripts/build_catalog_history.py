import argparse
import json
import math
import sqlite3
import subprocess
import zlib
from collections import defaultdict
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data/history/build/catalog_history.db"
WINDOW = 31
SOLD_OUT = b"0\t"


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", "--no-lazy-fetch", *args], cwd=ROOT)


def snapshots():
    commits = git(
        "log",
        "--first-parent",
        "--max-count=128",
        "--format=%H",
        "--",
        "data/catalog/stock.tsv",
        "data/catalog/prices.tsv",
    )
    selected = []
    for revision in commits.decode("ascii").splitlines():
        manifest = json.loads(git("cat-file", "blob", f"{revision}:data/manifest.json"))
        if manifest.get("failed_subcategories"):
            continue
        stamp = datetime.fromisoformat(manifest["scraped_at"]).astimezone(UTC)
        day = stamp.date()
        if not selected:
            start = day - timedelta(days=WINDOW - 1)
        if day >= start:
            refresh = (
                datetime.fromisoformat(manifest["prices_updated_at"])
                .astimezone(UTC)
                .date()
            )
        elif day < refresh:
            break
        selected.append((stamp, revision, manifest))
    if not selected:
        raise ValueError("No complete catalog snapshots in Git history")
    return sorted(selected)


def omitted_codes(revision: str, manifest: dict) -> set[bytes]:
    omitted = set()
    for subcategory, gap in manifest.get("carried_forward", {}).items():
        path = f"data/catalog/parts/{gap['category']}/{subcategory}.jsonl"
        for line in git("cat-file", "blob", f"{revision}:{path}").splitlines():
            omitted.add(json.loads(line)["l"].encode("ascii"))
    return omitted


def sold_out_codes(revision: str) -> set[bytes]:
    codes = set()
    for path in git("ls-tree", "--name-only", revision, "data/catalog/sold_out/").splitlines():
        for line in git("cat-file", "blob", f"{revision}:{path.decode('utf-8')}").splitlines():
            if line.strip():
                codes.add(json.loads(line)[0].encode("ascii"))
    return codes


def apply_daily_prices(series, calendar, observations: Path) -> int:
    slots = {day: slot for slot, day, priced in calendar if priced < day}
    count = 0
    for code, part in json.loads(observations.read_bytes()).items():
        samples = series.get(code.encode("ascii"))
        if not samples or code != part["lcsc"]:
            continue
        for row in part["days"]:
            day, price = row["date"], row["price"]
            if day not in slots or row["prices_as_of"] != day:
                continue
            if row["stock"] is None or price is None or not math.isfinite(price):
                continue
            slot = slots[day]
            units = samples[slot].partition(b"\t")[0]
            if units == str(row["stock"]).encode("ascii"):
                samples[slot] = units + f"\t{price}\t{day}".encode("ascii")
                count += 1
    return count


def build_catalog_history(output: Path, observations: Path) -> None:
    sources = snapshots()
    series = defaultdict(lambda: [b""] * len(sources))
    calendar = []
    listed, gone = set(), set()
    for slot, (stamp, revision, manifest) in enumerate(sources):
        day = stamp.date().isoformat()
        priced = datetime.fromisoformat(manifest["prices_updated_at"]).astimezone(UTC)
        calendar.append((slot, day, priced.date().isoformat()))
        omitted = omitted_codes(revision, manifest)
        previous, listed = listed, set()
        stock = git(
            "cat-file", "blob", f"{revision}:data/catalog/stock.tsv"
        ).splitlines()
        prices = git(
            "cat-file", "blob", f"{revision}:data/catalog/prices.tsv"
        ).splitlines()
        if len(stock) != manifest["total_parts"] or not stock:
            raise ValueError(f"Incomplete stock snapshot on {day}")
        for stock_row, price_row in zip(stock, prices, strict=True):
            code, units = stock_row.split(b"\t")
            price_code, price = price_row.split(b"\t")
            if price_code != code:
                raise ValueError(f"Stock and price codes differ on {day}")
            listed.add(code)
            if code not in omitted:
                samples = series[code]
                sample = units + b"\t" + price
                samples[slot] = (
                    samples[slot - 1]
                    if slot and sample == samples[slot - 1]
                    else sample
                )
        gone = (gone | previous | sold_out_codes(revision)) - listed
        for code in gone:
            series[code][slot] = SOLD_OUT
        print(
            f"{day}: {len(stock) - len(omitted):,} parts, {len(gone):,} sold out, prices from {priced.date()}",
            flush=True,
        )
        del stock, prices

    write_index(output, observations, calendar, series)


def write_index(output: Path, observations: Path, calendar: list, series: dict) -> None:
    start = date.fromisoformat(calendar[-1][1]) - timedelta(days=WINDOW - 1)
    slots = {day: slot for slot, day, _ in calendar if day >= start.isoformat()}
    for samples in series.values():
        previous = None
        source = calendar[0][2]
        for slot, day, weekly in calendar:
            amount = samples[slot].partition(b"\t")[2]
            if amount:
                source = day if slot and previous != amount else max(source, weekly)
                if source != weekly:
                    samples[slot] += b"\t" + source.encode("ascii")
            previous = amount
        samples[:] = [samples[slot] for slot in slots.values()]
    calendar = [
        (index, day, calendar[slot][2]) for index, (day, slot) in enumerate(slots.items())
    ]
    if observations.is_file():
        count = apply_daily_prices(series, calendar, observations)
        print(f"Applied {count:,} matching daily prices from {observations}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as folder:
        target = Path(folder) / output.name
        with closing(sqlite3.connect(target)) as db:
            db.execute(
                "CREATE TABLE snapshots (slot INTEGER PRIMARY KEY, date TEXT, prices_as_of TEXT)"
            )
            db.executemany("INSERT INTO snapshots VALUES (?,?,?)", calendar)
            db.execute(
                "CREATE TABLE history (lcsc TEXT PRIMARY KEY, samples BLOB NOT NULL) WITHOUT ROWID"
            )
            db.executemany(
                "INSERT INTO history VALUES (?,?)",
                (
                    (
                        code.decode("ascii"),
                        zlib.compress(b"\n".join(series[code]), level=1),
                    )
                    for code in sorted(series)
                    if any(series[code])
                ),
            )
            db.commit()
            codes = db.total_changes - len(calendar)
        target.replace(output)
    print(
        f"{output}: {codes:,} codes on {len(calendar)} dates, {output.stat().st_size:,} bytes"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Index the last 31 days of committed catalog snapshots."
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--observations", type=Path, default=ROOT / "data/part_observations.json"
    )
    args = parser.parse_args()
    build_catalog_history(args.output, args.observations)
