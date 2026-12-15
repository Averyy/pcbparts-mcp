"""Update the website's rolling stock and unit-price history after a validated catalog scrape."""

import argparse
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pcbparts_mcp.catalog_files import (
    PRICE_TIERS_FILE,
    price_tiers_scraped_at,
    read_catalog,
    read_price_tiers,
    read_sold_out,
)
from pcbparts_mcp.mounting import english_package

WINDOW_DAYS = 90


def utc_time(stamp: str) -> datetime:
    value = datetime.fromisoformat(stamp)
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def read_observations(data_dir: Path, tracked: dict) -> tuple[date, dict]:
    manifest = json.loads((data_dir / "manifest.json").read_bytes())
    scraped = utc_time(manifest["scraped_at"])
    priced = utc_time(manifest["prices_updated_at"])
    catalog = data_dir / "catalog"
    listed = {}
    count = 0
    for _, part in read_catalog(catalog):
        count += 1
        if part["l"] in tracked:
            listed[part["l"]] = part
    if (
        not count
        or count != manifest["total_parts"]
        or manifest.get("failed_subcategories")
    ):
        raise ValueError("Incomplete catalog")

    carried = manifest.get("carried_forward", {})
    daily = {}
    tiers = catalog / PRICE_TIERS_FILE
    if tiers.exists() and (scraped > priced or carried):
        try:
            if utc_time(price_tiers_scraped_at(tiers)) == scraped:
                daily = {
                    code: breaks[0][1]
                    for code, breaks in read_price_tiers(tiers)
                    if code in listed
                }
        except ValueError as exc:
            print(
                f"::warning title=Website history::Using weekly prices because price tiers failed validation: {exc}"
            )

    observations = {}
    for code, part in listed.items():
        if part["m"] != tracked[code]["mpn"]:
            print(
                f"::warning title=Catalog guide::Skipping {code} after part number change"
            )
            continue
        if str(part["c"]) in carried and code not in daily:
            continue
        use_daily = code in daily and scraped > priced
        price = daily[code] if use_daily else part["$"]
        stamp = scraped if use_daily else priced
        observations[code] = {
            "stock": part["s"],
            "price": price,
            "prices_as_of": stamp.date().isoformat() if price is not None else None,
        }
        tracked[code].update(
            manufacturer=part.get("f"),
            package=english_package(part.get("p")),
            library_type=part.get("t"),
            pcba_type={0: "e", 2: "s"}.get(part.get("x")),
        )
    for row in read_sold_out(catalog):
        code = row["l"]
        if code in tracked and code not in listed and row["m"] == tracked[code]["mpn"]:
            observations[code] = {"stock": 0, "price": None, "prices_as_of": None}
    return scraped.date(), observations


def record_part_history(data_dir: Path, output: Path) -> None:
    tracked = json.loads(output.read_bytes())
    today, observations = read_observations(data_dir, tracked)
    missing = {"stock": None, "price": None, "prices_as_of": None}
    for code, part in tracked.items():
        history = {date.fromisoformat(row["date"]): row for row in part["days"]}
        if part["lcsc"] != code or any(day > today for day in history):
            raise ValueError(f"Cannot update {code} with the {today} catalog")
        latest = observations.get(code, missing)
        history[today] = dict(date=today.isoformat(), **latest)
        length = min(WINDOW_DAYS, (today - min(history)).days + 1)
        dates = (today - timedelta(days=i) for i in reversed(range(length)))
        part.update(stock=latest["stock"], price=latest["price"])
        part["days"] = [
            history.get(day, dict(date=day.isoformat(), **missing)) for day in dates
        ]

    temp = output.with_suffix(".json.tmp")
    try:
        temp.write_text(
            json.dumps(tracked, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    print(f"{today}: recorded {len(observations)} of {len(tracked)} tracked parts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    record_part_history(
        args.data_dir, args.output or args.data_dir / "part_observations.json"
    )
