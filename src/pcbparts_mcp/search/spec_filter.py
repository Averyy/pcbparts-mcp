"""Spec filter definitions and attribute mappings for parametric search."""

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from ..parsers import (
    parse_resistance,
    parse_capacitance,
    parse_inductance,
    parse_voltage,
    parse_current,
    parse_tolerance,
    parse_power,
    parse_frequency,
    parse_ppm,
    parse_memory_size,
    parse_noise_filter,
)


# =============================================================================
# SPEC TO COLUMN MAPPING
# =============================================================================
# Maps spec filter names (and aliases) to pre-computed database columns.
# When a spec filter matches a column, we use SQL numeric queries instead of
# LIKE patterns on JSON, which is much faster and uses indexes.
#
# Format: spec_name -> (column_name, parser_function)

SPEC_TO_COLUMN: dict[str, tuple[str, Any]] = {
    # Passives - Resistance
    "Resistance": ("resistance_ohms", parse_resistance),

    # Passives - Capacitance
    "Capacitance": ("capacitance_f", parse_capacitance),

    # Passives - Inductance
    "Inductance": ("inductance_h", parse_inductance),
    "DC Resistance(DCR)": ("dcr_ohms", parse_resistance),
    "DCR": ("dcr_ohms", parse_resistance),
    "Current - Saturation(Isat)": ("isat_a", parse_current),
    "Current - Saturation (Isat)": ("isat_a", parse_current),
    "Isat": ("isat_a", parse_current),

    # Voltage
    "Voltage Rating": ("voltage_max_v", parse_voltage),
    "Voltage": ("voltage_max_v", parse_voltage),

    # Current
    "Current Rating": ("current_max_a", parse_current),
    "Hold Current": ("hold_current_a", parse_current),

    # Tolerance
    "Tolerance": ("tolerance_pct", parse_tolerance),

    # Power
    "Power(Watts)": ("power_w", parse_power),
    "Power": ("power_w", parse_power),
    "Pd - Power Dissipation": ("power_w", parse_power),

    # MOSFETs
    "Drain to Source Voltage": ("vds_max_v", parse_voltage),
    "Vds": ("vds_max_v", parse_voltage),
    "Current - Continuous Drain(Id)": ("id_max_a", parse_current),
    "Id": ("id_max_a", parse_current),
    "RDS(on)": ("rds_on_ohms", parse_resistance),
    "Rds(on)": ("rds_on_ohms", parse_resistance),

    # Diodes
    "Voltage - DC Reverse(Vr)": ("vr_max_v", parse_voltage),
    "Vr": ("vr_max_v", parse_voltage),
    "Current - Rectified": ("if_max_a", parse_current),
    "If": ("if_max_a", parse_current),
    "Voltage - Forward(Vf@If)": ("vf_v", parse_voltage),
    "Vf": ("vf_v", parse_voltage),

    # Voltage Regulators
    "Output Voltage": ("vout_v", parse_voltage),
    "Vout": ("vout_v", parse_voltage),
    "Output Current": ("iout_max_a", parse_current),
    "Iout": ("iout_max_a", parse_current),
    "Voltage Dropout": ("vdropout_v", parse_voltage),
    "Quiescent Current(Iq)": ("iq_ua", parse_current),
    "Quiescent Current": ("iq_ua", parse_current),
    "standby current": ("iq_ua", parse_current),
    "Supply Current (Iq)": ("iq_ua", parse_current),
    # LDO output noise in volts rms ("30uVrms"; "0.003%Vout" converted at the part's own fixed output); a filter's
    # value may be written in nV, uV or mV, with or without rms
    "Noise": ("noise_v", parse_noise_filter),

    # ADC/DAC
    "Sampling Rate": ("sample_rate_hz", parse_frequency),

    # Crystals
    "Load Capacitance": ("load_capacitance_pf", parse_capacitance),
    "Frequency Stability": ("freq_tolerance_ppm", parse_ppm),

    # Op-Amps
    "Gain Bandwidth Product": ("gbw_hz", parse_frequency),

    # Capacitors
    "Ripple Current": ("ripple_current_a", parse_current),
    "Equivalent Series Resistance(ESR)": ("esr_ohms", parse_resistance),
    "ESR": ("esr_ohms", parse_resistance),

    # MCU (the build fills these columns with parse_memory_size; filters must parse the same way)
    "Flash": ("flash_size_bytes", parse_memory_size),
    "Program Memory Size": ("flash_size_bytes", parse_memory_size),
    "Program Storage Size": ("flash_size_bytes", parse_memory_size),
    "SRAM": ("ram_size_bytes", parse_memory_size),
    "RAM Size": ("ram_size_bytes", parse_memory_size),
    "Speed": ("clock_speed_hz", parse_frequency),
    "CPU Maximum Speed": ("clock_speed_hz", parse_frequency),

    # Memory ICs
    "Capacity": ("memory_capacity_bits", parse_memory_size),
    "Memory Size": ("memory_capacity_bits", parse_memory_size),

    # Battery Chargers
    "Charging Current": ("charge_current_a", parse_current),
    "Charge Current - Max": ("charge_current_a", parse_current),

    # TVS / ESD
    "Clamping Voltage": ("clamping_voltage_v", parse_voltage),
    "Reverse Stand-Off Voltage (Vrwm)": ("standoff_voltage_v", parse_voltage),
    "Peak Pulse Power(Ppk)": ("surge_power_w", parse_power),
}


_VALID_OPERATORS = frozenset({"=", ">=", "<=", ">", "<"})

# Specs whose values are often ranges or lists ("2.7V~5.5V", "1.71V~1.89V、2.25V~5.5V", an
# adjustable regulator's "0.8V~5V"). Filters on them are compared in Python against each range
# (= : inside one; >= : one reaches it; <= : one goes down to it), never on a column, which holds
# only one bound or nominal value and cannot represent inclusion or gaps.
RANGE_SPECS: frozenset[str] = frozenset({
    "Voltage - Supply", "Voltage - Supply(VCCA)", "Voltage - Supply(VCCB)", "Output Voltage",
    "Single supply", "Single Supply",
    "Vin",  # isolated converter ICs: "3.3V、5V"
    "Output Power",  # audio amps list each load: "1.8W×1@8Ω、2.9W×1@4Ω"
    "Number of Cells",  # programmable chargers: "1~4"
    "Threshold Voltage",  # dual supervisors list two: "2.63V、2.93V"
    "Frequency - Center",  # multi-band filters list each centre: "1.5611GHz、1.57542GHz、1.602GHz"
    "Frequency Range", "Frequency range",
    "Voltage(AC)",
})

LISTED_AS_TEXT: frozenset[str] = frozenset({
    "Frequency Range", "Frequency range", "Voltage(AC)", "Varistor Voltage", "Varistor Rating"})

PART_NUMBER_SPECS: frozenset[str] = frozenset({"Module Flash", "Module PSRAM", "Disc Diameter"})

NOMINAL_RANGE_SPECS: frozenset[str] = frozenset({"Varistor Rating", "Varistor Voltage"})

# Names of a part's rated operating temperature range, all parsed into temp_min_c/temp_max_c
TEMPERATURE_RANGE_ATTRIBUTES: tuple[str, ...] = (
    "Operating Temperature", "Operating Temperature Range", "Operating temperature",
    "operating temperature", "Operating Temperature\t-", "Operating Temperature range",
    "working temperature", "WorkingTemperature", "Operating Junction Temperature Range",
)

# String specs whose values list several items ("Boost、Buck"): "=" matches any one item
# "SMA、FAKRA" has SMA; a cellular module's "NB-IoT、CAT-M" has Cat-M
# Logic gates: "AND Gate、NAND Gate", "TTL Compatible CMOS、Schmitt trigger"; Features: "Soft-start、OVP"
LIST_SPECS: frozenset[str] = frozenset({"Topology", "Type", "type", "RF Series", "Class", "Communication System",
                                        "Logic Type", "Input type", "Features"})

# A colour word and the catalog's names for its shades. Discrete LEDs list 198 Green, 470 Emerald
# Green and 490 Yellow Green parts; the only Basic green LED (C2297) is Emerald Green.
COLOR_SHADES: dict[str, tuple[str, ...]] = {
    "green": ("Green", "Emerald Green", "Yellow Green"),
    "white": ("White", "Cold White", "Warm White"),
}
# "Illumination Color = Red + Green": a part with exactly these colours ("Red, Emerald Green");
# "any" stands for any one colour ("bicolor" alone is "any + any")
COLOR_COMBO_SEPARATOR = "+"
COLOR_ANY = "any"


def is_color_combo(spec_filter: "SpecFilter") -> bool:
    return (spec_filter.name.lower() == "illumination color" and spec_filter.operator == "="
            and COLOR_COMBO_SEPARATOR in spec_filter.value)


@dataclass
class SpecFilter:
    """Filter for a component specification/attribute.

    Examples:
        SpecFilter("Capacitance", ">=", "10uF")
        SpecFilter("Voltage Rating", "<=", "50V")
        SpecFilter("Resistance", "=", "10k")
        SpecFilter("Type", "=", "N-Channel")
    """
    name: str
    operator: Literal["=", ">=", "<=", ">", "<"]
    value: str

    def __post_init__(self) -> None:
        """Validate name/value are strings and operator is one of the allowed values."""
        if not isinstance(self.name, str) or not isinstance(self.value, str):
            raise ValueError("SpecFilter name and value must be strings")
        if self.operator not in _VALID_OPERATORS:
            raise ValueError(
                f"Invalid operator '{self.operator}'. "
                f"Must be one of: {', '.join(sorted(_VALID_OPERATORS))}"
            )

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "op": self.operator, "value": self.value}


PostFilter = tuple[SpecFilter, set[str], Any, float | None]


@dataclass
class PostFilterGroup:
    """OR alternatives, each retaining its single-filter SQL and Python checks."""

    alternatives: list[tuple[str, list[Any], list[PostFilter]]]


PostFilterMetadata = PostFilter | PostFilterGroup


class ConnectorFilter(SpecFilter):
    """A parsed connector count/pitch, compared numerically without changing explicit filters."""


FUSE_ATTRIBUTE_MAP = {
    "disposable fuses": {"current": ("Current Rating", "="), "voltage": "Voltage Rating (DC)"},
    "automotive fuses": {"current": ("Current Rating", "="), "voltage": "Voltage Rating (DC)"},
    "thermal fuses (tco)": {"current": ("Current Rating", "="), "voltage": "Voltage Rating"},
    "fuse/current protector": {"current": ("Current Rating", "="), "voltage": "Rated voltage"},
    "resettable fuses": {"current": "Hold Current", "voltage": "Voltage - Max"},
}


@dataclass
class FuseFilter(SpecFilter):
    """An automatic fuse rating, optionally scoped to one family in a broader search."""
    subcategory_id: int | None = None
    subcategory: str | None = None

    def for_subcategory(self, name: str, scope: int | None = None) -> "FuseFilter":
        quantity = "current" if self.name in ("Current Rating", "Hold Current") else "voltage"
        mapped = FUSE_ATTRIBUTE_MAP[name.lower()][quantity]
        attribute, operator = mapped if isinstance(mapped, tuple) else (mapped, ">=")
        return FuseFilter(attribute, operator, self.value, scope, name if scope is not None else None)

    def to_dict(self) -> dict[str, Any]:
        result = super().to_dict()
        # Name the family a scoped filter applies to; an ID means nothing to the caller
        if self.subcategory_id is not None:
            result["subcategory"] = self.subcategory or str(self.subcategory_id)
        return result


@dataclass
class ScopedTextFilter(SpecFilter):
    """Words a part's text must have, in one subcategory of a multi-type search only: "ideal diode"
    is every ORing controller but just the Power Distribution Switches that say so (LM66100).
    also: other wording that counts the same, as some listings say "battery base" for a holder."""
    subcategory: str = ""
    also: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"name": "text", "op": "=", "value": " or ".join((self.value, *self.also)), "subcategory": self.subcategory}


class BatterySizeFilter(SpecFilter):
    """A holder size matched in catalog text, including listings with blank size attributes."""

    @property
    def fts_query(self) -> str:
        return {
            "AA": '"aa" OR "no 5"',
            "AAA": '"aaa" OR "no 7"',
            "C": '"c" OR "no 2"',
            "D": '"d" OR "no 1"',
            "coin": '"coin" OR "button" OR "cr"*',
        }[self.value]


CONNECTOR_FILTER_COLUMNS = {
    "Number of Pins": "num_pins",
    "Pitch": "pitch_mm",
    "Number of Contacts": "num_contacts",
    "Number of Positions": "num_positions",
    "Number of Positions or Pins": "num_positions_or_pins",
}
# The new columns also identify databases whose existing pin/pitch columns use
# connector_value, rather than the older permissive build parsers.
CONNECTOR_COLUMN_NAMES = frozenset({*CONNECTOR_FILTER_COLUMNS.values(), "reference_series"})


def connector_value(name: str, value: str | None) -> float | None:
    """Read a whole connector value: 2/2P/2-pin or 2/2.0mm/2.00mm; reject composites."""
    suffix = r"(?:mm)?" if name == "Pitch" else r"(?:p|[- ]?pins?|[- ]?contacts?|[- ]?positions?)?"
    match = re.fullmatch(rf"\s*(\d+(?:\.\d+)?)\s*{suffix}\s*", str(value or ""), re.IGNORECASE)
    if not match:
        return None
    number = float(match.group(1))
    return number if name == "Pitch" or number.is_integer() else None


_POLE_THROW_WORDS = {"single": 1, "one": 1, "double": 2, "dual": 2, "two": 2, "triple": 3, "three": 3, "four": 4,
                     "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
_POLE_THROW_LETTERS = {"s": 1, "d": 2, "t": 3}
_COUNT = r"(\d{1,2}|" + "|".join(_POLE_THROW_WORDS) + ")"
_CIRCUIT_LONG = re.compile(rf"\b{_COUNT}[\s-]*poles?[\s,/-]*{_COUNT}[\s-]*throws?\b", re.IGNORECASE)
_CIRCUIT_SHORT = re.compile(r"(?<![a-z0-9])([sdt]|\d{1,2})p([sdt]|\d{1,2})t(?:\s*[-/]?\s*(no|nc))?(?![a-z0-9])",
                            re.IGNORECASE)
_CONTACT = re.compile(r"\bnormally[\s-]+(open|closed)\b|(?<![a-z])(no|nc)(?![a-z])", re.IGNORECASE)


def _pole_throw_count(word: str) -> int:
    word = word.lower()
    return int(word) if word.isdigit() else _POLE_THROW_WORDS.get(word) or _POLE_THROW_LETTERS[word]


def switch_circuit(value: str | None) -> str | None:
    """A switch Circuit as poles and throws: "DP3T", "2P3T" and "Double pole triple throw" are all
    "2P3T"; "SPST-NO" is "1P1T-NO". JLCPCB writes the same circuit several ways (443 slide switches
    say "Double pole triple throw", 5 "DP3T"), so an exact match missed most of them."""
    text = str(value or "")
    contact = None
    if match := _CIRCUIT_LONG.search(text):
        poles, throws = _pole_throw_count(match.group(1)), _pole_throw_count(match.group(2))
    elif match := _CIRCUIT_SHORT.search(text):
        poles, throws = _pole_throw_count(match.group(1)), _pole_throw_count(match.group(2))
        contact = match.group(3)
    else:
        return None
    if contact is None and (found := _CONTACT.search(text[match.end():])):
        contact = found.group(1) or found.group(2)
    contact = {"open": "NO", "closed": "NC"}.get((contact or "").lower(), (contact or "").upper())
    return f"{poles}P{throws}T" + (f"-{contact}" if contact else "")


_RIGHT_ANGLE = re.compile(r"right[\s-]*angle|horizontal|side[\s-]*(?:insertion|view|entry|mount)", re.IGNORECASE)
_VERTICAL = re.compile(r"vertical|straight|top[\s-]*entry", re.IGNORECASE)


def connector_orientation(value: str | None) -> str | None:
    """A connector's Mounting Type as "right angle" or "vertical" ("Surface Mount, Right Angle",
    "Side insertion", "Straight"), or None when it doesn't say ("Through Hole")."""
    text = str(value or "")
    if _RIGHT_ANGLE.search(text):
        return "right angle"
    if _VERTICAL.search(text):
        return "vertical"
    return None


_DROPOUT_PAIR = re.compile(r"(\d+(?:\.\d+)?\s*[mµu]?V)\s*@\s*\(?\s*(\d+(?:\.\d+)?\s*[mµu]?A)\b", re.IGNORECASE)
_AT_LOAD = re.compile(r"^\s*(.+?)\s*(?:@|\bat\b)\s*\(?\s*([^()]+?)\s*\)?\s*$", re.IGNORECASE)


def dropout_load_filter(value: str) -> tuple[float, float] | None:
    """(dropout V, load A) from a "Voltage Dropout" filter value naming a load: "0.3V@500mA",
    "300mV at 0.5A". None for a plain value ("0.3V")."""
    match = _AT_LOAD.match(str(value))
    if not match:
        return None
    volts, amps = parse_voltage(match.group(1)), parse_current(match.group(2))
    if volts is None or not amps or amps <= 0:
        return None
    return volts, amps


def dropout_at_load(value: str | None, load_a: float) -> tuple[float, str, bool] | None:
    """An LDO's dropout at load_a from its listed "180mV@(300mA)" pairs: (volts, the pair used,
    scaled). Dropout rises with load, so a pair listed at load_a or above bounds it; below that
    the highest-current pair is scaled linearly (a PMOS pass element's dropout is current times
    its on-resistance; a bipolar one's rises less, so scaling overstates it). None when no pair
    gives a test current ("1.7V")."""
    pairs = []
    for v_text, a_text in _DROPOUT_PAIR.findall(str(value or "")):
        volts, amps = parse_voltage(v_text), parse_current(a_text)
        if volts is not None and amps:
            pairs.append((volts, amps, f"{v_text}@({a_text})"))
    if not pairs:
        return None
    at_or_above = [p for p in pairs if p[1] >= load_a * (1 - 1e-9)]
    if at_or_above:
        volts, _, text = min(at_or_above, key=lambda p: (p[1], p[0]))
        return volts, text, False
    volts, amps, text = max(pairs, key=lambda p: (p[1], -p[0]))
    return volts * load_a / amps, text, True


def dropout_loads(spec_filters: list[Any] | None) -> list[float]:
    """Load currents named by "Voltage Dropout <= 0.3V@500mA" filters (see dropout_load_filter)."""
    loads = []
    for f in spec_filters or []:
        if (getattr(f, "operator", None) in ("<=", "<")
                and "Voltage Dropout" in [f.name, *get_attribute_names(f.name)]
                and (load := dropout_load_filter(f.value))):
            loads.append(load[1])
    return loads


def dropout_at_load_json(attributes: str | None, load_a: float) -> float | None:
    """SQLite function dropout_at_load(attributes, load_a): dropout_at_load() of Voltage Dropout."""
    try:
        for name, value in json.loads(attributes or "[]"):
            if name == "Voltage Dropout":
                found = dropout_at_load(value, load_a)
                return found[0] if found else None
    except (TypeError, ValueError):
        return None
    return None


# Attribute name aliases - maps user-friendly names to actual DB attribute names
# This allows users to use short names like "Vgs(th)" instead of "Gate Threshold Voltage (Vgs(th))"
ATTRIBUTE_ALIASES: dict[str, list[str]] = {
    "Safety Class": ["Ratings"],
    "Varistor Rating": ["Varistor Voltage", "Maximum AC Volts"],
    "Varistor Voltage": ["Varistor Voltage"],
    "Maximum AC Volts": ["Maximum AC Volts"],
    # MOSFETs
    "Vgs(th)": ["Gate Threshold Voltage (Vgs(th))", "Gate Threshold Voltage"],
    "Gate Threshold": ["Gate Threshold Voltage (Vgs(th))", "Gate Threshold Voltage"],
    "Vds": ["Drain to Source Voltage"],
    "Id": ["Current - Continuous Drain(Id)"],
    "Rds(on)": ["RDS(on)"],

    # Diodes
    "Vr": ["Voltage - DC Reverse(Vr)"],
    "If": ["Current - Rectified"],
    "Vf": ["Voltage - Forward(Vf@If)"],

    # LDOs
    "Dropout": ["Voltage Dropout"],

    # Passives
    "Capacitance": ["Capacitance"],
    "Voltage": ["Voltage Rating"],
    "Tolerance": ["Tolerance"],
    "Power": ["Power(Watts)", "Pd - Power Dissipation"],
    "Resistance": ["Resistance"],
    "Inductance": ["Inductance"],
    "DCR": ["DC Resistance(DCR)"],
    "Isat": ["Current - Saturation(Isat)", "Current - Saturation (Isat)"],
    # Some electrolytics list only the seated height (no part lists both); others have it only
    # in the package string (DIMENSION_SPEC_FIELDS)
    "Height": ["Height", "Height - Seated (Max)"],

    "Program Storage Size": ["Program Storage Size", "Program Memory Size", "Flash"],

    # Timing
    "Frequency": ["Frequency"],
    "Frequency Range": ["Frequency Range", "Frequency range", "frequency range"],

    # BJTs
    "Vceo": ["Collector - Emitter Voltage VCEO"],
    "Ic": ["Current - Collector(Ic)"],

    # LDOs/Regulators
    # "Iq" as in query text ("LDO Iq < 100nA") and sort_spec; no catalog attribute is named Iq
    "Quiescent Current": ["Quiescent Current", "Quiescent Current(Iq)", "standby current", "Supply Current (Iq)",
                          "Iq"],
    "Vout": ["Output Voltage"],
    "Iout": ["Output Current"],
    "Output Noise": ["Noise"],
    # Power modules list "Output Current(Max)", isolated converter ICs "Iout" (all in iout_max_a)
    "Output Current": ["Output Current", "Output Current(Max)", "Iout"],

    # Supply range of an IC, whichever name it's under (level shifters list each side)
    "Supply Voltage": ["Voltage - Supply", "Voltage - Supply(VCCA)", "Voltage - Supply(VCCB)",
                       "Single supply", "Single Supply",  # op amps: "Single supply" 2V~44V
                       "Vin"],  # isolated converter ICs (UCC12050)

    # Isolated parts: modules and isolators list "Isolation Voltage(Vrms)", isolated gate drivers and
    # converter ICs a lower-case spelling
    "Isolation Voltage": ["Isolation Voltage(Vrms)", "Isolation Voltage", "Isolation voltage",
                          "Isolation voltage(Vrms)"],

    # Rated operating range ("-40℃~+85℃"), whichever name it's under. Diodes list only the junction
    # range; no part lists both. Filters on it use the temp_min_c/temp_max_c columns.
    "Operating Temperature": list(TEMPERATURE_RANGE_ATTRIBUTES),
}

# Reverse lookup: full attribute name -> list of aliases
# Built once at module load for O(1) lookup instead of O(n) iteration
_ATTR_FULL_TO_ALIASES: dict[str, list[str]] = {}
for _alias, _full_names in ATTRIBUTE_ALIASES.items():
    for _full_name in _full_names:
        if _full_name not in _ATTR_FULL_TO_ALIASES:
            _ATTR_FULL_TO_ALIASES[_full_name] = []
        _ATTR_FULL_TO_ALIASES[_full_name].append(_alias)


def escape_like(value: str) -> str:
    """Escape SQL LIKE wildcards (%, _) in user input.

    Uses backslash as the escape character, which must be specified
    in the LIKE clause with ESCAPE '\\'.
    """
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# Keep private alias for backward compatibility within this module
_escape_like = escape_like


def like_text(value: str) -> str:
    """Text as the attributes JSON stores it (non-ASCII as \\uXXXX: "Resistance @ 25\\u2103",
    "50\\u03a9"), escaped for LIKE. Plain text never matched names or values like those."""
    return escape_like(json.dumps(value)[1:-1])


def _is_integer(value: float, tol: float = 1e-9) -> bool:
    """Check if a float value is effectively an integer.

    Args:
        value: The float to check
        tol: Tolerance for floating point comparison

    Returns:
        True if value is within tolerance of its rounded value
    """
    return abs(value - round(value)) < tol


def generate_value_patterns(spec_name: str, value: str, parsed_value: float | None) -> list[str]:
    """Generate SQL LIKE patterns that match the actual spec value in JSON.

    For Resistance="82k", generates patterns like:
    - '%"Resistance", "82k%'   (matches "82kOhm", "82kohm")
    - '%"Resistance", "82K%'   (case variant)

    NOTE: Most numeric specs now use pre-computed columns via SPEC_TO_COLUMN,
    which is faster than LIKE patterns. This function is used as a fallback
    for specs without dedicated columns.

    Args:
        spec_name: Attribute name (e.g., "Resistance")
        value: User-provided value (e.g., "82k")
        parsed_value: Numeric value in base units (e.g., 82000)

    Returns:
        List of SQL LIKE patterns (limit 3 per attribute for query efficiency)
    """
    if parsed_value is None:
        return []

    name_escaped = like_text(spec_name)

    # Generate only the most likely patterns (limit to 3 for SQL efficiency)
    # Post-filtering will handle edge cases
    value_escaped = like_text(value.rstrip("OhmOHMohm"))

    # Primary pattern: user's input as-is
    patterns = [f'%"{name_escaped}", "{value_escaped}%']

    # Secondary pattern: opposite case for the suffix (k/K, m/M)
    value_lower = value_escaped.lower()
    value_upper = value_escaped.upper()
    if value_lower != value_upper:
        # Add the opposite case variant
        if value_escaped == value_lower:
            patterns.append(f'%"{name_escaped}", "{value_upper}%')
        else:
            patterns.append(f'%"{name_escaped}", "{value_lower}%')

    # Tertiary pattern: normalized value (for edge cases)
    spec_name_lower = spec_name.lower()
    if "resistance" in spec_name_lower and parsed_value >= 1000:
        k_val = parsed_value / 1000
        if _is_integer(k_val):
            patterns.append(f'%"{name_escaped}", "{int(round(k_val))}k%')
    elif "capacitance" in spec_name_lower:
        uf = parsed_value * 1e6
        if uf >= 1:
            if _is_integer(uf):
                patterns.append(f'%"{name_escaped}", "{int(round(uf))}u%')
    elif "tolerance" in spec_name_lower:
        # Tolerance uses +- prefix
        pct = parsed_value
        if _is_integer(pct):
            patterns.append(f'%"{name_escaped}", "\\\\u00b1{int(round(pct))}\\%%')

    patterns = patterns[:3]  # Limit to 3 patterns max
    # The same value in the catalog's other unit spellings ("0.5A" is listed as "500mA"): only the
    # numeric post-filter can tell them apart, and it never sees rows this prefilter drops
    for spelling in unit_spellings(value, parsed_value):
        pattern = f'%"{name_escaped}", "{like_text(spelling)}%'
        if pattern not in patterns:
            patterns.append(pattern)
    return patterns


_UNIT_VALUE = re.compile(r"^\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)\s*[pnuµμmkKMG]?(A|V|W|Hz|F|H)\s*$")
_UNIT_PREFIXES = (("G", 1e9), ("M", 1e6), ("k", 1e3), ("", 1.0), ("m", 1e-3), ("u", 1e-6), ("µ", 1e-6),
                  ("n", 1e-9), ("p", 1e-12))


def unit_spellings(value: str, parsed_value: float | None) -> list[str]:
    """A value with an SI unit written with each prefix that gives a plain number from 0.001 to
    9999: 0.5A -> 0.5A, 500mA. Other values (ranges, ratios, codes) give none."""
    match = _UNIT_VALUE.match(value or "")
    if not match or not parsed_value:
        return []
    spellings = []
    for prefix, scale in _UNIT_PREFIXES:
        number = parsed_value / scale
        text = f"{number:.6g}"
        if 1e-3 <= abs(number) < 1e4 and "e" not in text:
            spellings.append(f"{text}{prefix}{match[1]}")
    return spellings


def get_attribute_names(name: str) -> list[str]:
    """Get all possible attribute names for a given name (including aliases).

    Args:
        name: The attribute name or alias to look up

    Returns:
        List of possible attribute names
    """
    from ..alternatives import SPEC_PARSERS

    # Check if this is an alias (e.g., "Vds" -> ["Drain to Source Voltage"])
    if name in ATTRIBUTE_ALIASES:
        return ATTRIBUTE_ALIASES[name]
    # Check if this is already a full attribute name (has parser)
    if name in SPEC_PARSERS:
        return [name]
    # Check if this full name maps to any aliases using O(1) reverse lookup
    if name in _ATTR_FULL_TO_ALIASES:
        # Get all names in the alias group
        first_alias = _ATTR_FULL_TO_ALIASES[name][0]
        return ATTRIBUTE_ALIASES[first_alias]
    # No alias found, return as-is
    return [name]
