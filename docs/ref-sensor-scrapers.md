# Sensor scrapers reference

The scrapers in `scripts/scrapers/` each write `data/sensors/{source}.json`. `scripts/build_sensor_db.py` merges them into `data/sensor.db`, which the `sensor_recommend` tool searches.

## Files

| Path | Role |
|---|---|
| `scripts/scrape_sensors.py` | Runs the scrapers (`SCRAPERS` in `scrapers/__init__.py`) |
| `scripts/scrapers/common.py` | Shared helpers |
| `scripts/check_scrape_status.py` | CI gates |
| `scripts/build_sensor_db.py` | Merge, enrichment, SQLite with FTS5 |
| `src/pcbparts_mcp/sensor_db/` | Runtime search |
| `data/sensors/curated.json` | Reviewed field corrections, never written by scrapers |
| `data/sensors/ic_aliases.json` | Alias ID to canonical ID (evidence in `ic_alias_evidence.json`) |
| `data/sensors/name_aliases.json` | Extra search names per ID |
| `data/sensors/support_transfers.json` | Driver support shared with other parts |

## Sources

Listed in merge order (`SOURCE_ORDER`).

| Source | Platform tag | Reads | Gives |
|---|---|---|---|
| `arduino` | `arduino` | Library Index (JSON) | Names, popularity, maker, GitHub URL |
| `esphome` | `esphome` | Git clone of `dev` | Protocol, I2C address, measures |
| `circuitpython` | `circuitpython` | Adafruit bundle's `docs/drivers.rst` | Driver URLs |
| `micropython` | `micropython` | Awesome-MicroPython readme | GitHub URLs, measures by category |
| `tasmota` | `tasmota` | Supported Peripherals table | Protocol |
| `zephyr` | `zephyr` | Devicetree bindings (sparse clone) | Protocol, maker |
| `winsen` | none | Product pages | Gas and environmental: voltage, type, datasheet, protocol, lifecycle |
| `maxbotix` | none | Shopify JSON | Ultrasonic distance |
| `hilink` | none | Product pages | mmWave radar |
| `benewake` | none | Product pages | LiDAR |
| `atlas_scientific` | none | WooCommerce pages | Water quality (I2C, UART) |
| `bestmodules` | none | Holtek module pages | Voltage, protocol, type, datasheet |
| `sparkfun` | none | Magento GraphQL | ICs from product names |
| `dfrobot` | none | GitHub repos `DFRobot_{IC}` | ICs from repo names |

`sparkfun` and `dfrobot` are breakout boards. They add no protocols or measures to a part whose maker source already lists them, because a board's interface can be its own (a Qwiic board reading an analog sensor through an ADC). Nor do they fill maker, type, voltage or datasheet on a part another source has.

### Source traps

- **Arduino:** takes the Sensors category, plus Device Control libraries that describe a sensor. A Deneyap board-library title describes the whole board, so it only counts for a chip no other library covers (`chip_texts()`).
- **ESPHome:** measures come from component constants, `sensor_schema` presets and IMU motion flags. A device on an IMU's aux bus is its own part (`AUX_DEVICE_MEASURES`; unknown ones are logged). An upstream refactor can silently cut the count, which the drop gate catches.
- **CircuitPython:** reads GitHub, not Read the Docs, which answers GitHub Actions runners with a challenge (HTTP 429).
- **Winsen:** slow. Its category lists drop live products, so it also reads the site menu and re-fetches last run's product URLs. An incomplete page that would lose data is fetched again, then skipped as an error so the last record stays (`_checked_page()`). "Discontinued" in the title or Notes gives `lifecycle_status: obsolete` and any named successor. Heater rows (VH) are not supply voltage.
- **MaxBotix:** RETIRED listings are skipped (they become bare part-number lists). Outputs differ per model, so there is no maker-wide default.
- **Hi-Link:** read the product text, not the site menu. A page's list of the radar chip's IO is not the module's interface. 5.8 and 10 GHz Doppler switches have only an OUT pin (`gpio`). The LD1040 and LD1040C titles are swapped against their boards; `curated.json` holds their outputs.
- **Benewake:** interfaces come from the product menu's Interface row. A variant with its own manual and interface is its own record (`VARIANTS`).
- **Best Modules:** HTML comments are stripped first, or hidden list items end up in features.

## Running

```bash
uv run python -m scripts.scrape_sensors                     # all sources
uv run python -m scripts.scrape_sensors --source arduino    # one; the others' status is kept
```

- To refresh a refused source from your own machine, run it with `--source`, then commit its JSON file.
- ESPHome and Zephyr need `git`. DFRobot needs a logged-in `gh` (`GH_TOKEN` in CI).
- Winsen takes about 25 minutes.
- Each run writes `data/sensors/_scrape_status.json` (gitignored). A scraper that raises, or doesn't rewrite its file, is marked failed.

## Monthly CI run

`.github/workflows/scrape-sensors.yml` runs on the 1st at 06:00 UTC:

1. Scrape.
2. Commit gate (`check_scrape_status.py --build-only --hold-drops`): the catalog must build, and a source with a sharp drop gets its committed file back so its data never reaches `main`.
3. Commit and push `data/sensors/`.
4. Deploy gate (`check_scrape_status.py`): fails if a source failed, is stale, found nothing, logged more than 5 errors or dropped sharply, or if a curated ID has no record.
   - A site that refuses the scraper (403, 429, 5xx, a challenge, no answer, a failed clone or `gh api` call, unless the repository is gone) never fails the run and never costs data: the source keeps its last file, however old, with a warning on the run.
   - When only some product pages (or DFRobot's `library.properties` files) are refused, the rest are updated and every sensor with a refused page keeps its last record whole. Past 15% of the pages (`MAX_REFUSED_SHARE`) the whole last file stays.
   - When an ESPHome docs clone fails, sensors keep their last documentation links.
5. Deploy.

A sharp drop is over 15% fewer than last time (`MAX_SOURCE_DROP`), counting errored pages as found. It usually means an upstream change broke the scraper. If you have checked that the drop is real, dispatch the workflow with `allow_source_drop` (`--allow-drop`).

The deploy gate only blocks this workflow's deploy: the daily components deploy still ships whatever `main` has. The backstop there is the build's `MIN_SENSOR_COUNT` floor (1200).

## Missed sensors

Sources flicker, so `write_source_json()` keeps a sensor that drops out of a scrape and counts the misses in `missed_scrapes`.

- The third miss in a row removes it. It goes at once if all its pages answer 404 or 410.
- A rerun within 20 hours doesn't count again, and a sensor with a refused page isn't a miss.
- An ID that `normalize_sensor_id()` now maps to one this scrape found is a rename, not a miss. Any other ID scheme change keeps the old IDs for two more scrapes, so delete `{source}.json` before that run.
- `stats.sensor_count` is what this scrape found; `stats.kept_missing` counts the carried sensors, and `stats.refused_sensors` those carried because of a refused page (part of next month's drop check).

## Output schema

```json
{
  "source": "arduino",
  "source_url": "https://...",
  "scraper_version": "1.0.0",
  "scraped_at": "2026-03-01T...",
  "stats": {"sensor_count": 642, "previous_sensor_count": 640, "kept_missing": 1},
  "missed_scrapes": {"bmp085": 1},
  "sensors": [
    {
      "id": "bme280",
      "name": "BME280",
      "measures": ["humidity", "pressure", "temperature"],
      "platforms": ["arduino"],
      "popularity": 45,
      "description": "...",
      "protocol": ["i2c", "spi"],
      "i2c_address": ["0x76", "0x77"],
      "manufacturer": "Bosch",
      "datasheet_url": "...",
      "voltage": "1.8-3.6",
      "type": "ndir",
      "lifecycle_status": "obsolete",
      "successor": "GM-302C",
      "urls": ["https://..."]
    }
  ]
}
```

- `id` (only `[a-z0-9]`), `name`, `measures` and `platforms` are always present; the rest only when the source has them.
- `lifecycle_status` is `nrnd`, `last_time_buy` or `obsolete`; absent means active or unknown. `successor` only goes with a status.

## Merge and build

```bash
uv run python scripts/build_sensor_db.py [--data-dir data/] [--output data/sensor.db] [--quiet]
```

Order: load sources, resolve aliases and merge, enrich, transfer driver support, apply curated corrections, resolve successors, build.

- The build swaps the new file in only on success, and refuses fewer than `MIN_SENSOR_COUNT` sensors.
- The server builds `data/sensor.db` on first use when it is missing or lacks `REQUIRED_COLUMNS`. After a failed build, sensor calls fail for 5 minutes before it tries again. The image builds its own.
- `build_sensor_db.py` runs alone in the Docker build, so it imports nothing from `scripts/`; scrapers import from it. `strip_identity_prefixes()` exists in both it and `common.py`, and the two must match (`tests/test_docker_build_scripts.py`).
- **Lifecycle:** status and successor come together from one source. A maker beats a platform, a platform beats a board, and a source without a status clears none. Discontinued parts stay (reference designs still use them) and rank after active ones, exact ID matches first. A successor that is itself going away gives way to its own successor, or to none.
- **Descriptions:** hardware facts beat software prose, then source authority, then length (`description_rank()`). Breakout marketing never replaces a useful IC title. Zephyr binding instructions and bus suffixes are cut (`trim_zephyr_description()`).

## Measure rules

- Measures are the part's own sensing channels. ADC applications, external transducers, compensation inputs and calculated outputs add none.
- Calculated CO2 is `eco2`, not `co2`.
- Keep a sub-measure beside its parent where it applies (lidar with distance, radar with motion).
- "IMU", "6-axis" and "9-DoF" are not keywords, since they gave magnetometers a gyroscope. `infer_measures()` uses them only as a fallback.
- A CO2, particulate or power-monitor tag alone doesn't establish NDIR, laser or shunt technology.
- An Atlas probe is not its reader circuit, so don't give it the circuit's bus.
- Generic MCU IDs such as `rp2040` are excluded (`SKIP_IDS`).

## Curated corrections

`data/sensors/curated.json` is keyed by the canonical merged record ID. Use it for single, verified corrections. Fix a cause that affects a class of records in the scraper or build rule instead.

```json
{
  "ads1293": {
    "voltage": {
      "value": "2.7-5.5",
      "evidence": {
        "url": "https://www.ti.com/lit/ds/symlink/ads1293.pdf",
        "page": 4,
        "text": "Recommended Operating Conditions: analog supply VDD, 2.7 to 5.5 V"
      },
      "review_date": "2026-11-10"
    }
  }
}
```

- Every corrected field has `value`, `evidence` and `review_date` (`YYYY-MM-DD`).
- Fields: `name`, `description` (up to 200 characters), `manufacturer`, `type`, `voltage`, `datasheet_url`, `measures`, `protocols`, `lifecycle_status`, `successor`, `exclude`.
- `measures` and `protocols` are exact lists that replace the scraped ones; `[]` clears them.
- `manufacturer`, `type`, `voltage` and `datasheet_url` accept `null` to clear a wrong value.
- `lifecycle_status` `active` or `null` clears a scraped status and successor. A `successor` needs a status.
- `exclude` takes a boolean and needs a nonempty `reason`. It may stay after its record disappears, so a later scrape can't bring the part back.
- Evidence is a `url`, a `document` with `page`, or a scraper `source` with `text`. Keep the passage so it survives later scrapes; nothing re-fetches it.
- Corrections apply after all merging and enrichment and win for that field only.
- A bad entry fails the build and leaves the old database. An unknown ID only warns in the build, but fails the deploy gate and `tests/test_sensor_db.py`.

### Voltage

- A string in volts without a unit, such as `"2.4-2.6"`. `sensor_recommend` returns it unchanged and has no voltage filter.
- Operating supply only, never heater voltage, noise, resistance or absolute maximum. Passive elements have none (`null`).
- Nominal tolerances become ranges, and conflicting maker statements use their safe overlap. Separate supply options stay "or" modes, never one range.
- If the identity is unresolved or variants don't overlap, don't override.
- Record other supply rails in the evidence, and remove a superseded `VOLTAGE_TABLE` entry.

Scraped voltages go through `parse_supply_voltage()`, which needs an explicit supply label and a volt unit.

## Identity and driver support

- An ID names a physical part, module or family. Library vendor prefixes are stripped; model suffixes and family wildcards stay.
- `ic_aliases.json` merges verified wrappers and misspellings of one device, and is also applied to queries. Don't merge models into a family just because they share a driver.
- Explicit alias targets beat prefix stripping, which keeps published IDs such as `7semico2th` and `hlkfm22x`.
- A name uses a whole model token matching the ID. A shared prefix or a library's shortest title isn't enough; reviewed exceptions are curated names. Winsen needs the title and Model row to agree, and keeps the existing ID for client compatibility.
- `support_transfers.json` records drivers that cover several parts, with evidence. Only platform tags, URLs and sources are copied, never measures, descriptions or electrical fields. A target with only an `id` must already exist; full metadata can add a missing part. This keeps software such as BSEC out of the catalog.

## Adding a scraper

1. Create `scripts/scrapers/{name}.py` with `scrape_{name}(output_dir: Path)`, using the `common.py` helpers (`normalize_sensor_id`, `has_ic_pattern`, `infer_measures`, `make_sensor_entry`, `write_source_json`).
2. Register it in `SCRAPERS` (`scripts/scrapers/__init__.py`) and add it to `SOURCE_ORDER` in `build_sensor_db.py` (also `MAKER_SOURCES` for a maker, `TIER3_SOURCES` for breakout boards).
3. Use wafer for all HTTP. `timeout=` is a total across retries and rotations, so pair it with `attempt_timeout=`: use `attempt_cap(total)` or `make_session(request_timeout)`. Without it one hung request burns the budget and fails the source.
4. Override text inference for known ICs with a `KNOWN_IC_MEASURES` dict.
5. Write `{name}.json` on every successful run, even when unchanged.

## Tests

```bash
uv run pytest tests/test_sensor_merge.py tests/test_sensor_db.py tests/test_sensor_recommend.py -q
uv run pytest tests/test_sensor_recommend.py -q -m integration   # queries the local sensor.db only
```
