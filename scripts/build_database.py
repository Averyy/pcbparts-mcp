#!/usr/bin/env python3
"""
Build SQLite database from scraped JLCPCB component data.

Reads sorted part, stock and price files from data/catalog/ and creates a searchable
SQLite database with FTS5 full-text search. The scrape's price breaks
(data/catalog/price_tiers.tsv.gz, not in git) are loaded when present; without them the build
still succeeds and replies give the 1-piece price only. Parts that sold out (data/catalog/sold_out/)
go into their own table, outside search.

Usage:
    python scripts/build_database.py [--data-dir PATH] [--output PATH]

The database is built on deploy/startup and used for parametric searches.
"""

import argparse
from itertools import groupby
import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# Add parent directory to path for imports when running as script
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from pcbparts_mcp.catalog_files import (
    PRICE_TIERS_FILE, pack_tiers, price_tiers_scraped_at, read_catalog, read_price_tiers, read_sold_out, unpack_tiers,
)
from pcbparts_mcp.mounting import catalog_mounting, english_package  # noqa: E402
from pcbparts_mcp.parsers import (
    output_noise_vrms,
    parse_capacitance,
    parse_capacitance_pf,
    parse_current,
    parse_decibels,
    parse_freq_range,
    parse_frequency,
    parse_inductance,
    parse_integer,
    parse_luminosity,
    parse_memory_size,
    parse_noise_vrms,
    parse_numeric_range,
    parse_percentage,
    parse_power,
    parse_ppm,
    parse_resistance,
    parse_temp_range,
    parse_tolerance,
    parse_vgs_range,
    parse_vin_range,
    parse_voltage,
    parse_wavelength,
)
from pcbparts_mcp.easyeda_store import (
    PADS_SEED_FILE, SEED_FILE, PadsRow, SeedRow, read_pads_csv, read_seed_csv, seed_checked_at,
)
from pcbparts_mcp.mosfet import rds_gate_min
from pcbparts_mcp.search.mpn import MPN_KEY_SQL
from pcbparts_mcp.search.spec_filter import CONNECTOR_FILTER_COLUMNS, TEMPERATURE_RANGE_ATTRIBUTES, connector_value


# Attribute name -> (column_name, parser_function) mapping
# Multiple attribute names can map to the same column
ATTRIBUTE_TO_COLUMN: dict[str, tuple[str, Any]] = {
    # Passives - Resistance
    "Resistance": ("resistance_ohms", parse_resistance),

    # Passives - Capacitance
    "Capacitance": ("capacitance_f", parse_capacitance),

    # Passives - Inductance
    "Inductance": ("inductance_h", parse_inductance),
    "DC Resistance(DCR)": ("dcr_ohms", parse_resistance),
    "Current - Saturation(Isat)": ("isat_a", parse_current),
    "Current - Saturation (Isat)": ("isat_a", parse_current),
    "Saturation Current": ("isat_a", parse_current),

    # Voltage
    "Voltage Rating": ("voltage_max_v", parse_voltage),
    "Voltage - Supply": ("voltage_max_v", parse_voltage),
    "Voltage-Supply(Max)": ("voltage_max_v", parse_voltage),

    # Current
    "Current Rating": ("current_max_a", parse_current),
    "Hold Current": ("hold_current_a", parse_current),

    # Tolerance
    "Tolerance": ("tolerance_pct", parse_tolerance),

    # Power
    "Power(Watts)": ("power_w", parse_power),
    "Pd - Power Dissipation": ("power_w", parse_power),

    # MOSFETs
    "Drain to Source Voltage": ("vds_max_v", parse_voltage),
    "Gate Threshold Voltage (Vgs(th))": ("_vgs_th_range", parse_vgs_range),
    "Gate Threshold Voltage": ("_vgs_th_range", parse_vgs_range),
    "Current - Continuous Drain(Id)": ("id_max_a", parse_current),
    "RDS(on)": ("rds_on_ohms", parse_resistance),
    "Total Gate Charge(Qg)": ("qg_nc", parse_capacitance),  # Stored in Coulombs
    "Gate Charge(Qg)": ("qg_nc", parse_capacitance),  # the name LCSC lists (30,000 MOSFETs)

    # Diodes
    "Voltage - Forward(Vf@If)": ("vf_v", parse_voltage),
    "Voltage - DC Reverse(Vr)": ("vr_max_v", parse_voltage),
    "Current - Rectified": ("if_max_a", parse_current),

    # Voltage Regulators
    "Output Voltage": ("vout_v", parse_voltage),
    "Output Current": ("iout_max_a", parse_current),
    "Output Current(Max)": ("iout_max_a", parse_current),  # power modules
    "Iout": ("iout_max_a", parse_current),  # isolated converter ICs
    "Voltage Dropout": ("vdropout_v", parse_voltage),
    "Input Voltage": ("_vin_range", parse_vin_range),
    "Quiescent Current(Iq)": ("iq_ua", parse_current),
    "Quiescent Current": ("iq_ua", parse_current),
    "standby current": ("iq_ua", parse_current),
    "Supply Current (Iq)": ("iq_ua", parse_current),

    # Frequency
    "Frequency": ("_freq_range", parse_freq_range),
    "Frequency Range": ("_freq_range", parse_freq_range),

    # ADC/DAC
    "Resolution(Bits)": ("resolution_bits", parse_integer),
    "Number of Bits": ("resolution_bits", parse_integer),
    "Sampling Rate": ("sample_rate_hz", parse_frequency),

    # Crystals
    "Load Capacitance": ("load_capacitance_pf", parse_capacitance),
    "Frequency Stability": ("freq_tolerance_ppm", parse_ppm),

    # Connectors
    "Number of Rows": ("num_rows", parse_integer),

    # Op-Amps
    "Gain Bandwidth Product": ("gbw_hz", parse_frequency),
    "Slew Rate": ("slew_rate_vus", parse_voltage),  # V/µs
    "Input Offset Voltage": ("vos_uv", parse_voltage),
    "Common Mode Rejection Ratio(CMRR)": ("cmrr_db", parse_decibels),

    # Capacitors (electrolytic)
    "Ripple Current": ("ripple_current_a", parse_current),
    "Equivalent Series Resistance(ESR)": ("esr_ohms", parse_resistance),
    "Lifetime": ("lifetime_hours", parse_integer),

    # RF
    "Noise Figure": ("noise_figure_db", parse_decibels),
    "Gain": ("gain_db", parse_decibels),

    # MCU / Microcontrollers
    "Flash": ("flash_size_bytes", parse_memory_size),
    "Program Memory Size": ("flash_size_bytes", parse_memory_size),
    "Program Storage Size": ("flash_size_bytes", parse_memory_size),
    "SRAM": ("ram_size_bytes", parse_memory_size),
    "RAM Size": ("ram_size_bytes", parse_memory_size),
    "Speed": ("clock_speed_hz", parse_frequency),
    "Max Frequency": ("clock_speed_hz", parse_frequency),
    "Operating Frequency": ("clock_speed_hz", parse_frequency),
    "CPU Maximum Speed": ("clock_speed_hz", parse_frequency),

    # Memory ICs
    "Capacity": ("memory_capacity_bits", parse_memory_size),
    "Memory Size": ("memory_capacity_bits", parse_memory_size),

    # Battery Chargers
    "Charging Current": ("charge_current_a", parse_current),
    "Fast Charge Current": ("charge_current_a", parse_current),
    "Charge Current": ("charge_current_a", parse_current),
    "Charge Current - Max": ("charge_current_a", parse_current),

    # TVS / ESD Protection
    "Clamping Voltage@Ipp": ("clamping_voltage_v", parse_voltage),
    "Clamping Voltage": ("clamping_voltage_v", parse_voltage),
    "Reverse Stand-off Voltage(Vrwm)": ("standoff_voltage_v", parse_voltage),
    "Reverse Stand-Off Voltage (Vrwm)": ("standoff_voltage_v", parse_voltage),
    "Breakdown Voltage": ("standoff_voltage_v", parse_voltage),
    "Peak Pulse Power(Ppk)": ("surge_power_w", parse_power),
    "Peak Pulse Power (Ppk)": ("surge_power_w", parse_power),
    "Peak Pulse Power Dissipation (Ppp)": ("surge_power_w", parse_power),

    # Temperature Range
    **{name: ("_temp_range", parse_temp_range) for name in TEMPERATURE_RANGE_ATTRIBUTES},

    # LEDs
    "Dominant Wavelength": ("wavelength_nm", parse_wavelength),
    "Wavelength - Dominant": ("wavelength_nm", parse_wavelength),
    "Luminous Intensity": ("luminous_intensity_mcd", parse_luminosity),
    "Luminous Intensity (mcd)": ("luminous_intensity_mcd", parse_luminosity),
    "Forward Current(If)": ("forward_current_ma", parse_current),
    "Forward Current (If)": ("forward_current_ma", parse_current),
    "If - Forward Current": ("forward_current_ma", parse_current),

    # MOSFET additional
    "Input Capacitance(Ciss)": ("ciss_pf", parse_capacitance_pf),
    "Input Capacitance (Ciss)": ("ciss_pf", parse_capacitance_pf),
    "Ciss": ("ciss_pf", parse_capacitance_pf),

    # Power / Efficiency
    "Efficiency": ("efficiency_pct", parse_percentage),

    # LDO output noise in volts rms; a share of the output ("0.003%Vout") is converted below
    "Noise": ("noise_v", parse_noise_vrms),
}


def extract_connector_columns(attributes: list) -> dict[str, Any]:
    """Precompute the same whole-value counts/pitch used by automatic filters.

    Keep series text verbatim: runtime uses SQLite upper/trim just as the old
    JSON expression did (Python's Unicode case/whitespace rules differ).
    """
    result: dict[str, Any] = {}
    for attr in attributes:
        if not isinstance(attr, (list, tuple)) or len(attr) != 2:
            continue
        name, value = attr
        if not isinstance(name, str):
            continue
        if name in CONNECTOR_FILTER_COLUMNS:
            result[CONNECTOR_FILTER_COLUMNS[name]] = connector_value(name, value)
        elif name == "Reference Series":
            result["reference_series"] = value
    return result


def extract_numeric_columns(attributes: list) -> dict[str, Any]:
    """Extract precomputed attribute values, including connector series text.

    Args:
        attributes: List of [name, value] pairs

    Returns:
        Dict of column_name -> parsed_value
    """
    result: dict[str, Any] = {}

    for attr in attributes:
        try:
            # Handle malformed attributes gracefully
            if not isinstance(attr, (list, tuple)) or len(attr) != 2:
                continue
            attr_name, attr_value = attr

            if attr_name not in ATTRIBUTE_TO_COLUMN:
                continue

            col_name, parser = ATTRIBUTE_TO_COLUMN[attr_name]

            # Handle special range columns
            if col_name == "_vgs_th_range":
                min_val, max_val = parser(attr_value)
                if min_val is not None:
                    result["vgs_th_min_v"] = min_val
                if max_val is not None:
                    result["vgs_th_max_v"] = max_val
            elif col_name == "_freq_range":
                min_val, max_val = parser(attr_value)
                if min_val is not None:
                    result["freq_min_hz"] = min_val
                if max_val is not None:
                    result["freq_max_hz"] = max_val
            elif col_name == "_vin_range":
                min_val, max_val = parser(attr_value)
                if min_val is not None:
                    result["vin_min_v"] = min_val
                if max_val is not None:
                    result["vin_max_v"] = max_val
            elif col_name == "_temp_range":
                min_val, max_val = parser(attr_value)
                if min_val is not None:
                    result["temp_min_c"] = min_val
                if max_val is not None:
                    result["temp_max_c"] = max_val
            else:
                # Bound columns must parse each endpoint, not the first number (or unit)
                # the scalar parser happens to find. Nominal-value columns stay scalar.
                if "_max_" in col_name or "_min_" in col_name:
                    low, high = parse_numeric_range(attr_value, parser)
                    parsed = high if "_max_" in col_name else low
                else:
                    parsed = parser(attr_value)
                if parsed is not None:
                    result[col_name] = parsed
        except (ValueError, TypeError, AttributeError):
            # Skip malformed or unparseable attributes
            continue

    result.update(extract_connector_columns(attributes))
    result["rds_gate_min_v"] = rds_gate_min(attributes)
    # LDO output noise listed as a share of the output ("0.003%Vout") needs the part's output voltage
    specs = {attr[0]: attr[1] for attr in attributes
             if isinstance(attr, (list, tuple)) and len(attr) == 2 and isinstance(attr[1], str)}
    if result.get("noise_v") is None and "Noise" in specs:
        result["noise_v"] = output_noise_vrms(specs["Noise"], specs.get("Output Voltage"), specs.get("Output Type"))
    return result


# Numeric columns to add to schema (order matters for SQL)
NUMERIC_COLUMNS = [
    # Passives
    "resistance_ohms REAL",
    "capacitance_f REAL",
    "inductance_h REAL",
    "dcr_ohms REAL",
    "isat_a REAL",
    "voltage_max_v REAL",
    "current_max_a REAL",
    "hold_current_a REAL",
    "tolerance_pct REAL",
    "power_w REAL",
    # MOSFETs
    "vds_max_v REAL",
    "vgs_th_min_v REAL",
    "vgs_th_max_v REAL",
    "id_max_a REAL",
    "rds_on_ohms REAL",
    "rds_gate_min_v REAL",
    "qg_nc REAL",
    # Diodes
    "vf_v REAL",
    "vr_max_v REAL",
    "if_max_a REAL",
    # Regulators
    "vout_v REAL",
    "iout_max_a REAL",
    "vdropout_v REAL",
    "vin_min_v REAL",
    "vin_max_v REAL",
    "iq_ua REAL",
    # Frequency
    "freq_min_hz REAL",
    "freq_max_hz REAL",
    # ADC/DAC
    "resolution_bits INTEGER",
    "sample_rate_hz REAL",
    # Crystals
    "load_capacitance_pf REAL",
    "freq_tolerance_ppm REAL",
    # Connectors
    "num_pins INTEGER",
    "pitch_mm REAL",
    "num_contacts INTEGER",
    "num_positions INTEGER",
    "num_positions_or_pins INTEGER",
    "num_rows INTEGER",
    # Op-Amps
    "gbw_hz REAL",
    "slew_rate_vus REAL",
    "vos_uv REAL",
    "cmrr_db REAL",
    # Capacitors
    "ripple_current_a REAL",
    "esr_ohms REAL",
    "lifetime_hours REAL",
    # RF
    "noise_figure_db REAL",
    "gain_db REAL",
    # MCU / Microcontrollers
    "flash_size_bytes REAL",
    "ram_size_bytes REAL",
    "clock_speed_hz REAL",
    # Memory ICs
    "memory_capacity_bits REAL",
    # Battery Chargers
    "charge_current_a REAL",
    # TVS / ESD Protection
    "clamping_voltage_v REAL",
    "standoff_voltage_v REAL",
    "surge_power_w REAL",
    # Temperature Range
    "temp_min_c REAL",
    "temp_max_c REAL",
    # LEDs
    "wavelength_nm REAL",
    "luminous_intensity_mcd REAL",
    "forward_current_ma REAL",
    # MOSFET additional
    "ciss_pf REAL",
    # Power / Efficiency
    "efficiency_pct REAL",
    # LDO output noise, volts rms
    "noise_v REAL",
]

# Column names only (for INSERT)
NUMERIC_COLUMN_NAMES = [col.split()[0] for col in NUMERIC_COLUMNS]
ATTRIBUTE_COLUMNS = NUMERIC_COLUMNS + ["reference_series TEXT"]
ATTRIBUTE_COLUMN_NAMES = NUMERIC_COLUMN_NAMES + ["reference_series"]


def pcba_columns(part: dict[str, Any]) -> tuple[str | None, int | None]:
    """(pcba_type, no_datasheet) from a scraped part: 'e' Economic and Standard, 's' Standard only.

    Both are None for data scraped before they were kept ("x" missing), so nothing is claimed
    about those parts. Product types other than 0 and 2 haven't been seen and stay unknown.
    """
    if "x" not in part:
        return None, None
    return {0: "e", 2: "s"}.get(part["x"]), int(bool(part.get("n")))


def create_connector_indexes(conn: sqlite3.Connection) -> None:
    """Index count/pitch combinations without changing unfiltered attribute samples."""
    for name, columns in (
        ("pitch", "pitch_mm, num_pins"),
        ("contacts", "num_contacts, pitch_mm"),
        ("positions", "num_positions, pitch_mm"),
        ("positions_or_pins", "num_positions_or_pins, pitch_mm"),
    ):
        conn.execute(
            f"CREATE INDEX IF NOT EXISTS idx_connector_{name} "
            f"ON components(subcategory_id, {columns}) WHERE {columns.split(',')[0]} IS NOT NULL"
        )


def create_mosfet_gate_index(conn: sqlite3.Connection) -> None:
    """Keep the evidence index partial so unrelated attribute sampling is unchanged."""
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_mosfet_gate ON components(subcategory_id, rds_gate_min_v) "
        "WHERE rds_gate_min_v IS NOT NULL"
    )


def migrate_mosfet_gate_column(conn: sqlite3.Connection) -> int:
    """Backfill gate evidence with the fresh-build parser; caller owns the transaction."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(components)")}
    if "rds_gate_min_v" not in columns:
        conn.execute("ALTER TABLE components ADD COLUMN rds_gate_min_v REAL")
    rows = conn.execute("SELECT rowid, attributes FROM components")
    count = 0
    while batch := rows.fetchmany(1000):
        conn.executemany(
            "UPDATE components SET rds_gate_min_v = ? WHERE rowid = ?",
            [(rds_gate_min(json.loads(attributes or "[]")), rowid) for rowid, attributes in batch],
        )
        count += len(batch)
    create_mosfet_gate_index(conn)
    return count


def migrate_connector_columns(conn: sqlite3.Connection) -> int:
    """Backfill an existing DB with the build's connector parser and indexes.

    The caller owns the transaction. Re-running is safe; old num_pins/pitch_mm
    must also be reparsed because their former parsers accepted composites.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(components)")}
    definitions = {definition.split()[0]: definition for definition in ATTRIBUTE_COLUMNS}
    names = [*CONNECTOR_FILTER_COLUMNS.values(), "reference_series"]
    for name in names:
        if name not in columns:
            conn.execute(f"ALTER TABLE components ADD COLUMN {definitions[name]}")
    update = f"UPDATE components SET {', '.join(name + ' = ?' for name in names)} WHERE rowid = ?"
    rows = conn.execute("SELECT rowid, attributes FROM components")
    count = 0
    while batch := rows.fetchmany(1000):
        values = []
        for rowid, attributes in batch:
            parsed = extract_connector_columns(json.loads(attributes or "[]"))
            values.append((*[parsed.get(name) for name in names], rowid))
        conn.executemany(update, values)
        count += len(batch)
    create_connector_indexes(conn)
    return count


# Max rows INSERT OR IGNORE may drop before the build is treated as corrupt and aborted.
# Benign cross-category duplicate LCSCs are rare (0 today); a large drop means a constraint
# violation / scraper regression, not duplicates.
MAX_IGNORED_ROWS = 100


def read_easyeda_seed(data_dir: Path) -> dict[str, SeedRow]:
    """data/easyeda/footprints.csv (scripts/build_easyeda_seed.py), validated; {} if it's missing.

    Read before the components load, so a malformed file fails the build in about a second
    instead of after the whole load.
    """
    seed_path = data_dir / SEED_FILE
    return read_seed_csv(seed_path) if seed_path.exists() else {}


def load_easyeda_seed(conn: sqlite3.Connection, rows: dict[str, SeedRow]) -> int:
    """Load the seed rows into easyeda_footprints. The server reads them through
    ComponentDatabase.get_easyeda_seed() so footprint answers for seeded parts need no EasyEDA
    request. The table is always created, empty without a seed. Returns the row count.
    """
    conn.execute("""
        CREATE TABLE easyeda_footprints (
            lcsc TEXT PRIMARY KEY,
            has_footprint INTEGER NOT NULL,
            symbol_uuid TEXT,
            footprint_uuid TEXT,
            checked_at INTEGER NOT NULL
        )
    """)
    conn.executemany(
        "INSERT INTO easyeda_footprints VALUES (?, ?, ?, ?, ?)",
        ((r.lcsc, int(r.has_footprint), r.symbol_uuid, r.footprint_uuid, seed_checked_at(r.checked))
         for r in rows.values()),
    )
    return len(rows)


def read_easyeda_pads(data_dir: Path) -> dict[str, PadsRow]:
    """data/easyeda/pads.csv (scripts/build_easyeda_pads.py), validated; {} if it's missing."""
    pads_path = data_dir / PADS_SEED_FILE
    return read_pads_csv(pads_path) if pads_path.exists() else {}


def load_easyeda_pads(conn: sqlite3.Connection, rows: dict[str, PadsRow]) -> int:
    """Load footprint pads into easyeda_pads for land checks (ComponentDatabase.get_easyeda_pads),
    so seeded footprints need no EasyEDA request. Always created, empty without a seed."""
    conn.execute("""
        CREATE TABLE easyeda_pads (
            footprint_uuid TEXT PRIMARY KEY,
            pads TEXT NOT NULL,
            fetched_at INTEGER NOT NULL
        ) WITHOUT ROWID
    """)
    conn.executemany(
        "INSERT INTO easyeda_pads VALUES (?, ?, ?)",
        ((r.footprint_uuid, r.pads, seed_checked_at(r.fetched)) for r in rows.values()),
    )
    return len(rows)


# A price tiers file's scrape time must fall in this window (UTC) to load: before 2025 nothing
# wrote one, and a time days ahead is a bad clock or a hand-made header
PRICE_TIERS_EARLIEST = datetime(2025, 1, 1, tzinfo=timezone.utc)
PRICE_TIERS_MAX_AHEAD = timedelta(days=2)


def _price_tiers_time(text: str, now: datetime) -> str:
    """The file header's scrape time in UTC ISO form ("2026-11-17T22:00:00+00:00"; a time without a
    zone is read as UTC), or ValueError when it can't be put in UTC or is implausible, so the
    server never has to read a time it can't use (_iso_utc gave up on "0001-01-01T00:00:00+14:00")."""
    try:
        moment = datetime.fromisoformat(text)
        moment = moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"scraped_at {text!r} isn't a usable time ({exc})") from None
    if not PRICE_TIERS_EARLIEST <= moment <= now + PRICE_TIERS_MAX_AHEAD:
        raise ValueError(f"scraped_at {text!r} is before 2025 or more than 2 days ahead")
    return moment.isoformat()


def load_price_tiers(conn: sqlite3.Connection, catalog_dir: Path,
                     now: datetime | None = None) -> tuple[int, str | None, str | None]:
    """Load the scrape's price breaks (catalog/price_tiers.tsv.gz) into price_tiers, one row per
    part listed in components, as pack_tiers text. The table is always created. The file is
    optional (it isn't in git: the image build downloads it as an Actions artifact), so a missing
    or malformed one leaves the table empty instead of failing the build, all or nothing: any error
    reading it (JSON nested past Python's limit raises RecursionError, not ValueError), or a scrape
    time that isn't plausible (_price_tiers_time; now: the build's time, for tests). Returns
    (parts loaded, the file's scrape time in UTC or None, why nothing was loaded or None)."""
    conn.execute("CREATE TABLE price_tiers (lcsc TEXT PRIMARY KEY, tiers TEXT NOT NULL) WITHOUT ROWID")
    path = catalog_dir / PRICE_TIERS_FILE
    if not path.exists():
        return 0, None, f"no {PRICE_TIERS_FILE}"
    try:
        scraped_at = _price_tiers_time(price_tiers_scraped_at(path), now or datetime.now(timezone.utc))
        batch = []
        for code, breaks in read_price_tiers(path):
            batch.append((code, pack_tiers(breaks)))
            if len(batch) >= 5000:
                conn.executemany("INSERT INTO price_tiers VALUES (?, ?)", batch)
                batch = []
        conn.executemany("INSERT INTO price_tiers VALUES (?, ?)", batch)
    except Exception as exc:  # an optional file: whatever is wrong with it, the build goes on without it
        conn.execute("DELETE FROM price_tiers")
        return 0, None, f"{PRICE_TIERS_FILE} not loaded: {type(exc).__name__}: {exc}"
    # A file from another day's scrape (an older artifact) lists parts this catalog doesn't
    conn.execute("DELETE FROM price_tiers WHERE lcsc NOT IN (SELECT lcsc FROM components)")
    count = conn.execute("SELECT COUNT(*) FROM price_tiers").fetchone()[0]
    return (count, scraped_at, None) if count else (0, None, f"{PRICE_TIERS_FILE} lists no catalog part")


def refresh_prices(conn: sqlite3.Connection, tiers_scraped_at: str, prices_as_of: str | None) -> int:
    """Set each part's 1-piece price to its first price break when the breaks (load_price_tiers,
    daily) were scraped after prices.tsv (weekly, to keep git small), so a reply's price agrees with
    its prices and price sorts use today's price. Breaks older than prices.tsv (an older artifact)
    change nothing. A part without breaks keeps its weekly price. Runs before idx_price is created.
    Returns the parts priced from breaks (0: prices.tsv stays, with its date)."""
    try:
        weekly = datetime.fromisoformat(prices_as_of) if prices_as_of else None
    except ValueError:
        weekly = None
    if weekly is not None and weekly.tzinfo is None:
        weekly = weekly.replace(tzinfo=timezone.utc)
    if weekly is not None and datetime.fromisoformat(tiers_scraped_at) <= weekly:
        return 0
    # In Python, not a CAST in SQL: the float is the one json wrote, as in prices
    first = ((unpack_tiers(tiers)[0][1], code) for code, tiers in conn.execute("SELECT lcsc, tiers FROM price_tiers"))
    return conn.executemany("UPDATE components SET price = ? WHERE lcsc = ?", first).rowcount


def load_sold_out(conn: sqlite3.Connection, catalog_dir: Path) -> int:
    """Load the parts kept after they sold out (catalog/sold_out/, committed; none without it) into
    sold_out: a slim table apart from components, so search, its counts and full-text search never
    see them; jlc_get_parts, jlc_get_part(mpn) and jlc_stock_history read it. Always created. Runs
    before the components load, so a malformed file fails the build at once. Returns the rows loaded."""
    conn.execute("""
        CREATE TABLE sold_out (
            lcsc TEXT PRIMARY KEY,
            mpn TEXT,
            manufacturer TEXT,
            package TEXT,
            library_type TEXT CHECK(library_type IN ('b', 'p', 'e')),
            subcategory_id INTEGER,
            price REAL,
            description TEXT,
            last_stock INTEGER,
            gone_since TEXT NOT NULL
        )
    """)
    insert = "INSERT INTO sold_out VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    batch = []
    count = 0
    for row in read_sold_out(catalog_dir):
        batch.append((row["l"], row["m"], row["f"], english_package(row["p"]), row["t"], row["c"], row["$"],
                      row["d"], row["s"], row["g"]))
        if len(batch) >= 5000:
            conn.executemany(insert, batch)
            count += len(batch)
            batch = []
    conn.executemany(insert, batch)
    return count + len(batch)


def create_mpns_by_stock(conn: sqlite3.Connection) -> None:
    """Every part number, best-stocked first by position, for ComponentDatabase.mpns_containing: about
    16 MB to read for a fragment that matches nothing, instead of the components table's 900 MB."""
    conn.execute("CREATE TABLE mpns_by_stock (position INTEGER PRIMARY KEY, stock INTEGER, mpn TEXT)")
    conn.execute("INSERT INTO mpns_by_stock (stock, mpn) SELECT stock, mpn FROM components "
                 "WHERE mpn IS NOT NULL ORDER BY stock DESC, rowid DESC")


def index_sold_out(conn: sqlite3.Connection) -> int:
    """After the components load: drop sold-out rows the catalog lists (a part back in stock is a
    catalog part; the scrape drops them too), then index part numbers as components are. Returns the
    rows kept."""
    conn.execute("DELETE FROM sold_out WHERE lcsc IN (SELECT lcsc FROM components)")
    conn.execute("CREATE INDEX idx_sold_out_mpn_lower ON sold_out(LOWER(mpn))")
    conn.execute(f"CREATE INDEX idx_sold_out_mpn_key ON sold_out({MPN_KEY_SQL})")
    return conn.execute("SELECT COUNT(*) FROM sold_out").fetchone()[0]


def build_database(data_dir: Path, db_path: Path, verbose: bool = True) -> dict:
    """
    Build SQLite database from compressed JSON files.

    Builds into a temp file and atomically replaces db_path on success; on any failure
    (Ctrl-C included) the temp is removed and the old DB is left intact.
    Returns stats dict with counts and timing.
    """
    # Build to a temp path and atomically replace on success — an interrupted build then
    # never leaves a missing/corrupt db_path; the old DB keeps serving until the new one is
    # complete. (Mirrors build_history_db.py / build_boards_db.py.)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(".db.tmp")
    for suffix in ("", "-wal", "-shm"):
        Path(str(tmp_path) + suffix).unlink(missing_ok=True)  # clear stale tmp from a prior crash

    try:
        return _build_into_tmp(data_dir, db_path, tmp_path, verbose)
    except BaseException:
        # BaseException so Ctrl-C/SystemExit clean up too — never leave a half-written
        # tmp (or its sidecars) on disk; the next run would clear it anyway, but a failed
        # build shouldn't strand a multi-hundred-MB file.
        for suffix in ("", "-wal", "-shm"):
            Path(str(tmp_path) + suffix).unlink(missing_ok=True)
        raise


def _build_into_tmp(data_dir: Path, db_path: Path, tmp_path: Path, verbose: bool) -> dict:
    """Build the database into tmp_path, then atomically move it to db_path."""
    start_time = time.time()

    if verbose:
        print(f"Building database from {data_dir}")
        print(f"Output: {db_path}")

    conn = sqlite3.connect(tmp_path)
    try:
        return _fill_tmp_and_swap(conn, data_dir, db_path, tmp_path, verbose, start_time)
    finally:
        # Already closed on success. On failure it must close before build_database() deletes
        # the tmp: Windows can't delete an open file (WinError 32) and that error would mask
        # the real one.
        conn.close()


def _fill_tmp_and_swap(conn: sqlite3.Connection, data_dir: Path, db_path: Path, tmp_path: Path,
                       verbose: bool, start_time: float) -> dict:
    """Load every category into the open tmp DB, then atomically move it to db_path."""
    seed = read_easyeda_seed(data_dir)
    pads = read_easyeda_pads(data_dir)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    sold_out_read = load_sold_out(conn, data_dir / "catalog")

    # Build CREATE TABLE with precomputed attribute columns
    numeric_cols_sql = ",\n            ".join(ATTRIBUTE_COLUMNS)
    conn.execute(f"""
        CREATE TABLE components (
            lcsc TEXT PRIMARY KEY,
            mpn TEXT,
            manufacturer TEXT,
            package TEXT,
            stock INTEGER,
            library_type TEXT CHECK(library_type IN ('b', 'p', 'e')),
            subcategory_id INTEGER,
            price REAL,
            description TEXT,
            attributes TEXT,
            pcba_type TEXT CHECK(pcba_type IN ('e', 's')),
            no_datasheet INTEGER,
            mounting TEXT,
            {numeric_cols_sql}
        )
    """)

    # Create subcategories table
    conn.execute("""
        CREATE TABLE subcategories (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            category_id INTEGER NOT NULL,
            category_name TEXT NOT NULL
        )
    """)

    conn.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    # The maker's datasheet link where the scrape kept one ("o", a few percent of parts): apart from
    # components, so rows that don't list it never read it (ComponentDatabase.get_maker_datasheet)
    conn.execute("CREATE TABLE maker_datasheets (lcsc TEXT PRIMARY KEY, url TEXT NOT NULL) WITHOUT ROWID")

    # Create categories table (derived from subcategories)
    conn.execute("""
        CREATE TABLE categories (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            slug TEXT NOT NULL
        )
    """)

    # Load subcategories
    subcategories_file = data_dir / "subcategories.json"
    if subcategories_file.exists():
        with open(subcategories_file, encoding="utf-8") as f:
            subcats = json.load(f)

        # Track unique categories
        categories_seen = {}

        for subcat_id, info in subcats.items():
            conn.execute(
                "INSERT INTO subcategories VALUES (?, ?, ?, ?)",
                (int(subcat_id), info["name"], info["category_id"], info["category_name"])
            )

            # Track category
            cat_id = info["category_id"]
            if cat_id not in categories_seen:
                categories_seen[cat_id] = info["category_name"]

        if verbose:
            print(f"Loaded {len(subcats)} subcategories")

    part_types = {row[0]: (row[1], row[2]) for row in conn.execute("SELECT id, name, category_name FROM subcategories")}

    # Load manifest for category slugs
    manifest_file = data_dir / "manifest.json"
    if manifest_file.exists():
        with open(manifest_file, encoding="utf-8") as f:
            manifest = json.load(f)

        for slug, cat_info in manifest.get("categories", {}).items():
            conn.execute(
                "INSERT OR REPLACE INTO categories VALUES (?, ?, ?)",
                (cat_info["id"], cat_info["name"], slug)
            )
        # When the stock and prices were scraped: jlc_search replies give it as data_as_of
        if manifest.get("scraped_at"):
            conn.execute("INSERT OR REPLACE INTO metadata VALUES ('scraped_at', ?)", (manifest["scraped_at"],))
        # Prices are refreshed weekly since 0.9.0: jlc_search replies give the last refresh as prices_as_of
        if manifest.get("prices_updated_at"):
            conn.execute("INSERT OR REPLACE INTO metadata VALUES ('prices_as_of', ?)", (manifest["prices_updated_at"],))

    listed_attributes: set[tuple[str, int]] = set()

    # Load the catalog, including empty categories listed only in the manifest.
    catalog_dir = data_dir / "catalog"
    total_parts = 0
    # English package -> JLCPCB's own spellings of it, for live package filters (jlc_stock_check)
    package_spellings: set[tuple[str, str]] = set()
    category_counts = {slug: 0 for slug in manifest.get("categories", {})} if manifest_file.exists() else {}
    BATCH_SIZE = 1000  # Insert in batches for better performance

    for cat_slug, parts in groupby(read_catalog(catalog_dir), key=lambda item: item[0]):
        count = 0
        batch = []

        # Build column names for INSERT
        base_cols = ["lcsc", "mpn", "manufacturer", "package", "stock", "library_type",
                     "subcategory_id", "price", "description", "attributes", "pcba_type", "no_datasheet", "mounting"]
        all_cols = base_cols + ATTRIBUTE_COLUMN_NAMES
        placeholders = ", ".join(["?"] * len(all_cols))
        # OR IGNORE: a cross-category duplicate LCSC (same part under two categories) would
        # otherwise raise IntegrityError on the lcsc PRIMARY KEY and abort the whole build.
        # First-inserted wins (deterministic under sorted catalog categories); count-check below logs any.
        insert_sql = f"INSERT OR IGNORE INTO components ({', '.join(all_cols)}) VALUES ({placeholders})"
        links = []

        for _, part in parts:
            attrs = part.get("a", [])

            # Extract numeric values from attributes
            numeric_values = extract_numeric_columns(attrs)
            if (subcategory_id := part.get("c")) is not None:
                listed_attributes.update((attr[0].lower(), subcategory_id) for attr in attrs)

            package = english_package(part.get("p"))
            if package != part.get("p"):
                package_spellings.add((package, part["p"]))

            subcategory, category = part_types.get(part.get("c"), (None, None))

            # Build row tuple
            row = [
                part["l"],
                part.get("m"),
                part.get("f"),
                package,
                part.get("s"),
                part.get("t"),
                part.get("c"),
                part.get("$"),
                part.get("d"),
                json.dumps(attrs),
                *pcba_columns(part),
                catalog_mounting(package, category, subcategory, part.get("d")),
            ]
            # Add precomputed attribute values (None if not parsed)
            for col_name in ATTRIBUTE_COLUMN_NAMES:
                row.append(numeric_values.get(col_name))

            batch.append(tuple(row))
            count += 1
            if isinstance(link := part.get("o"), str) and link:
                links.append((part["l"], link))

            # Insert batch when full
            if len(batch) >= BATCH_SIZE:
                conn.executemany(insert_sql, batch)
                batch = []

        # Insert remaining parts
        if batch:
            conn.executemany(insert_sql, batch)
        conn.executemany("INSERT OR IGNORE INTO maker_datasheets VALUES (?, ?)", links)

        category_counts[cat_slug] = count
        total_parts += count

        if verbose and count > 0:
            print(f"  {cat_slug}: {count:,} parts")

    conn.execute("CREATE TABLE attribute_subcategories (name TEXT NOT NULL, subcategory_id INTEGER NOT NULL, "
                 "PRIMARY KEY (name, subcategory_id)) WITHOUT ROWID")
    conn.executemany("INSERT INTO attribute_subcategories VALUES (?, ?)", sorted(listed_attributes))

    # JLCPCB's live search still filters on its own spelling ("插件,12.6x4.4mm" for "Plugin,12.6x4.4mm")
    conn.execute("CREATE TABLE package_spellings (package TEXT NOT NULL, upstream TEXT NOT NULL, "
                 "PRIMARY KEY (package, upstream))")
    conn.executemany("INSERT INTO package_spellings VALUES (?, ?)", sorted(package_spellings))

    # Whether replies have every price break, and from which scrape (they may be older or newer
    # than the catalog's stock): ComponentDatabase.price_tiers_as_of()
    tier_parts, tiers_scraped_at, tiers_missing = load_price_tiers(conn, catalog_dir)
    conn.executemany("INSERT OR REPLACE INTO metadata VALUES (?, ?)", [
        ("price_tiers_loaded", "1" if tier_parts else "0"), ("price_tiers_parts", str(tier_parts))])
    if tiers_scraped_at:
        conn.execute("INSERT OR REPLACE INTO metadata VALUES ('price_tiers_scraped_at', ?)", (tiers_scraped_at,))
        # price from today's breaks too, not only prices: prices_as_of is then their date
        priced = dict(conn.execute("SELECT key, value FROM metadata WHERE key IN ('scraped_at', 'prices_as_of')"))
        if refresh_prices(conn, tiers_scraped_at, priced.get("prices_as_of") or priced.get("scraped_at")):
            conn.execute("INSERT OR REPLACE INTO metadata VALUES ('prices_as_of', ?)", (tiers_scraped_at,))
    if tiers_missing and (verbose or (catalog_dir / PRICE_TIERS_FILE).exists()):
        # A file that didn't load always shows; a self-hoster's build has none, which is normal
        print(f"WARNING: {tiers_missing}; replies list the 1-piece price only")

    if verbose:
        print(f"Total parts loaded: {total_parts:,}")
        print("Creating indexes...")

    # Create indexes for common queries
    conn.execute("CREATE INDEX idx_subcategory ON components(subcategory_id)")
    conn.execute("CREATE INDEX idx_stock ON components(stock)")
    create_mpns_by_stock(conn)
    conn.execute("CREATE INDEX idx_library_type ON components(library_type)")
    conn.execute("CREATE INDEX idx_package ON components(package)")
    conn.execute("CREATE INDEX idx_manufacturer ON components(manufacturer)")
    # jlc_search's manufacturer filters compare LOWER(manufacturer): without this a maker-only search
    # read every part in stock (about 650 ms)
    conn.execute("CREATE INDEX idx_manufacturer_lower ON components(LOWER(manufacturer))")
    conn.execute("CREATE INDEX idx_mpn ON components(mpn)")
    # Match lookup.py's ASCII-only case-insensitive exact and normalized MPN queries.
    conn.execute("CREATE INDEX idx_mpn_lower ON components(LOWER(mpn))")
    conn.execute(f"CREATE INDEX idx_mpn_key ON components({MPN_KEY_SQL})")
    conn.execute("CREATE INDEX idx_price ON components(price)")

    # Composite indexes for common filter combinations
    conn.execute("CREATE INDEX idx_subcat_stock ON components(subcategory_id, stock)")
    conn.execute("CREATE INDEX idx_subcat_libtype ON components(subcategory_id, library_type)")
    conn.execute("CREATE INDEX idx_subcat_pcba ON components(subcategory_id, pcba_type) WHERE pcba_type IS NOT NULL")

    # Indexes for numeric columns (partial indexes for non-NULL values)
    if verbose:
        print("Creating numeric column indexes...")
    conn.execute("CREATE INDEX idx_resistance ON components(resistance_ohms) WHERE resistance_ohms IS NOT NULL")
    conn.execute("CREATE INDEX idx_capacitance ON components(capacitance_f) WHERE capacitance_f IS NOT NULL")
    conn.execute("CREATE INDEX idx_inductance ON components(inductance_h) WHERE inductance_h IS NOT NULL")
    conn.execute("CREATE INDEX idx_voltage_max ON components(voltage_max_v) WHERE voltage_max_v IS NOT NULL")
    conn.execute("CREATE INDEX idx_current_max ON components(current_max_a) WHERE current_max_a IS NOT NULL")
    conn.execute("CREATE INDEX idx_hold_current ON components(hold_current_a) WHERE hold_current_a IS NOT NULL")
    conn.execute("CREATE INDEX idx_vds ON components(vds_max_v) WHERE vds_max_v IS NOT NULL")
    conn.execute("CREATE INDEX idx_rds_on ON components(rds_on_ohms) WHERE rds_on_ohms IS NOT NULL")
    create_mosfet_gate_index(conn)
    conn.execute("CREATE INDEX idx_freq_max ON components(freq_max_hz) WHERE freq_max_hz IS NOT NULL")
    conn.execute("CREATE INDEX idx_resolution ON components(resolution_bits) WHERE resolution_bits IS NOT NULL")
    conn.execute("CREATE INDEX idx_num_pins ON components(num_pins) WHERE num_pins IS NOT NULL")
    create_connector_indexes(conn)
    conn.execute("CREATE INDEX idx_vout ON components(vout_v) WHERE vout_v IS NOT NULL")
    conn.execute("CREATE INDEX idx_iq ON components(iq_ua) WHERE iq_ua IS NOT NULL")
    # MCU indexes
    conn.execute("CREATE INDEX idx_flash ON components(flash_size_bytes) WHERE flash_size_bytes IS NOT NULL")
    conn.execute("CREATE INDEX idx_ram ON components(ram_size_bytes) WHERE ram_size_bytes IS NOT NULL")
    conn.execute("CREATE INDEX idx_clock ON components(clock_speed_hz) WHERE clock_speed_hz IS NOT NULL")
    # Memory IC index
    conn.execute("CREATE INDEX idx_memory ON components(memory_capacity_bits) WHERE memory_capacity_bits IS NOT NULL")
    # TVS/ESD indexes
    conn.execute("CREATE INDEX idx_clamping ON components(clamping_voltage_v) WHERE clamping_voltage_v IS NOT NULL")
    conn.execute("CREATE INDEX idx_standoff ON components(standoff_voltage_v) WHERE standoff_voltage_v IS NOT NULL")
    # Battery charger index
    conn.execute("CREATE INDEX idx_charge_current ON components(charge_current_a) WHERE charge_current_a IS NOT NULL")
    # Temperature range indexes
    conn.execute("CREATE INDEX idx_temp_min ON components(temp_min_c) WHERE temp_min_c IS NOT NULL")
    conn.execute("CREATE INDEX idx_temp_max ON components(temp_max_c) WHERE temp_max_c IS NOT NULL")

    if verbose:
        print("Creating FTS5 full-text search index...")

    # Create FTS5 index for text search
    # Store content directly for reliable searching
    conn.execute("""
        CREATE VIRTUAL TABLE components_fts USING fts5(
            lcsc,
            mpn,
            manufacturer,
            description
        )
    """)

    # Populate FTS index directly from components table
    conn.execute("""
        INSERT INTO components_fts(lcsc, mpn, manufacturer, description)
        SELECT lcsc, mpn, manufacturer, description FROM components
    """)

    seed_rows = load_easyeda_seed(conn, seed)
    pads_rows = load_easyeda_pads(conn, pads)
    sold_out_rows = index_sold_out(conn)
    conn.execute("INSERT OR REPLACE INTO metadata VALUES ('sold_out_parts', ?)", (str(sold_out_rows),))
    maker_links = conn.execute("SELECT COUNT(*) FROM maker_datasheets").fetchone()[0]
    if verbose:
        print(f"EasyEDA footprint seed: {seed_rows:,} rows; footprint pads: {pads_rows:,}")
        print(f"Sold-out parts: {sold_out_rows:,}" + (f" ({sold_out_read - sold_out_rows:,} dropped: "
              "the catalog lists them)" if sold_out_read > sold_out_rows else ""))
        print(f"Maker datasheet links: {maker_links:,}")
        if tier_parts:
            print(f"Price breaks: {tier_parts:,} parts, scraped {tiers_scraped_at}")
        print("Optimizing database...")

    # Commit all changes first
    conn.commit()

    # Analyze for query optimization
    conn.execute("ANALYZE")

    # Vacuum to reclaim space and optimize (must be outside transaction)
    conn.execute("VACUUM")

    # Get final stats
    cursor = conn.execute("SELECT COUNT(*) FROM components")
    final_count = cursor.fetchone()[0]

    # OR IGNORE drops PK-duplicate rows (expected: a handful of cross-category duplicate LCSCs)
    # but ALSO silently drops any row violating a constraint (e.g. a bad library_type from a
    # scraper regression). A small gap is benign; a large gap is real data loss — fail loudly
    # rather than ship a truncated DB.
    if final_count != total_parts:
        ignored = total_parts - final_count
        if ignored > MAX_IGNORED_ROWS:
            conn.close()
            raise ValueError(
                f"{ignored} rows dropped by INSERT OR IGNORE (> {MAX_IGNORED_ROWS}) — likely a "
                f"constraint violation or scraper bug, not benign cross-category duplicates. "
                f"Aborting build (old DB left intact)."
            )
        print(f"WARNING: {ignored} row(s) dropped by INSERT OR IGNORE — cross-category duplicate "
              f"LCSC (first file alphabetically wins) or a constraint violation")

    cursor = conn.execute("SELECT page_count * page_size FROM pragma_page_count(), pragma_page_size()")
    db_size = cursor.fetchone()[0]

    conn.close()

    # Drop any stale sidecars of the OLD db first, then atomically move the new build into place —
    # a reader can then never see the new file alongside a stale -wal/-shm from a prior crash.
    for suffix in ("-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    tmp_path.replace(db_path)

    elapsed = time.time() - start_time

    stats = {
        "total_parts": final_count,
        "easyeda_seed_rows": seed_rows,
        "easyeda_pads_rows": pads_rows,
        "price_tier_parts": tier_parts,
        "price_tiers_scraped_at": tiers_scraped_at,
        "maker_datasheets": maker_links,
        "sold_out_parts": sold_out_rows,
        "categories": len(category_counts),
        "category_counts": category_counts,
        "db_size_bytes": db_size,
        "db_size_mb": round(db_size / (1024 * 1024), 2),
        "build_time_seconds": round(elapsed, 2),
    }

    if verbose:
        print()
        print("=" * 50)
        print("DATABASE BUILD COMPLETE")
        print("=" * 50)
        print(f"Parts: {final_count:,}")
        print(f"Categories: {len(category_counts)}")
        print(f"Database size: {stats['db_size_mb']} MB")
        print(f"Build time: {elapsed:.1f} seconds")
        print(f"Output: {db_path}")

    return stats


def main():
    parser = argparse.ArgumentParser(description="Build component database")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Data directory with scraped files (default: data/)",
    )
    parser.add_argument(
        "--output", "-o",
        type=Path,
        default=Path("data/components.db"),
        help="Output database path (default: data/components.db)",
    )
    parser.add_argument(
        "--quiet", "-q",
        action="store_true",
        help="Suppress output",
    )
    args = parser.parse_args()

    if not args.data_dir.exists():
        print(f"Error: Data directory not found: {args.data_dir}")
        return 1

    catalog_dir = args.data_dir / "catalog"
    if not catalog_dir.exists():
        print(f"Error: Catalog directory not found: {catalog_dir}")
        return 1

    build_database(args.data_dir, args.output, verbose=not args.quiet)
    return 0


if __name__ == "__main__":
    exit(main())
