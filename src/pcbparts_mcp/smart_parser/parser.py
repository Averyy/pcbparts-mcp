"""Main parser for smart natural language queries."""

import itertools
import re
from dataclasses import dataclass, field, replace
from typing import Any

from ..search.spec_filter import BatterySizeFilter, ConnectorFilter, ScopedTextFilter, SpecFilter, switch_circuit
from ..search.spec_sort import SpecSort, extract_sort_phrase
from ..subcategory_aliases import (
    BATTERY_HOLDER_SUBCATEGORIES, _BATTERY_HOLDER_WORDS, _POWER_MUX_WORDS, LEADED_CERAMICS, SUBCATEGORY_GROUPS, can_bus_query,
)
from .packages import extract_package, extract_package_choices
from .values import ExtractedValue, extract_values, normalize_value_notation, value_digits
from .models import extract_model_number
from .types import PD_ROLE_PATTERN, SCHMITT_KEYWORDS, extract_component_type, extract_mounting_type
from .semantic import (
    SemanticFilter, combine_colors, extract_gate_drive, extract_semantic_descriptors, remove_noise_words,
    CONNECTOR_NOISE_WORDS,
)
from .mapping import FUSE_ATTRIBUTE_MAP, RatedFuseFilter, map_value_to_spec, infer_subcategory_from_values
from .connectors import extract_connector_series, extract_connector_manufacturer, ConnectorSpec


@dataclass
class ParsedQuery:
    """Result of parsing a smart query string."""
    original: str
    remaining_text: str  # For FTS search
    subcategory: str | None = None
    subcategories: list[str] | None = None  # a generic word's group ("inductor": four subcategories)
    spec_filters: list[Any] = field(default_factory=list)  # List of SpecFilter
    preferred_specs: list[SpecFilter] = field(default_factory=list)  # Sparse PD attributes rank in SQL
    gate_drive_v: float | None = None
    spec_sort: SpecSort | None = None  # "lowest Iq": sort by that spec
    package: str | None = None
    packages: list[str] = field(default_factory=list)
    model_number: str | None = None
    mounting_type: str | None = None  # "SMD" or "Through Hole"
    connector_spec: ConnectorSpec | None = None  # Extracted connector series/brand
    detected: dict[str, Any] = field(default_factory=dict)


# Keyword -> (words, subcategory): within that subcategory only parts whose text has the words
_SCOPED_TEXT = {
    **dict.fromkeys(("ideal diode", "ideal diodes", *_POWER_MUX_WORDS), ("ideal diode", ("power distribution switches",))),
    **dict.fromkeys(("lora", "lora transceiver", "lora chip"), ("lora", ("rf transceiver ics",))),
    # Only 2 of the 25 Battery accessories listings say "holder"; C5375990 says "Battery base"
    **dict.fromkeys(_BATTERY_HOLDER_WORDS, ("holder", ("battery accessories",), ("battery base",))),
}

_BATTERY_SIZES = tuple(
    (size, re.compile(r"(?<![\w-])(?:" + words + r")(?![\w-])", re.IGNORECASE))
    for size, words in (
        ("AA", r"AA|14500|No\.?\s*5"),
        ("AAA", r"AAA|10440|No\.?\s*7"),
        ("C", r"C|No\.?\s*2"),
        ("D", r"D|No\.?\s*1"),
        ("coin", r"coin(?:\s+cell)?|button\s+cell"),
    )
)

_TEMP_UNIT = r"(?:\s*(?:°|º|deg(?:rees?)?)\s*C|\s*℃)"
_TEMP_START = r"(?:(?<![\w.])([+-])|(?<![\w.+-]))(\d{1,3})"
_TEMP_RANGE = re.compile(
    _TEMP_START + rf"(?:{_TEMP_UNIT}|C)?\s*(?:~|\.\.|\bto\b)\s*([+-]?)(\d{{1,3}})(?:{_TEMP_UNIT}|C)(?!\w)",
    re.IGNORECASE)
_TEMP_SINGLE = re.compile(_TEMP_START + rf"(?:{_TEMP_UNIT}|(C))(?!\w)", re.IGNORECASE)


def extract_temperatures(query: str) -> tuple[list[SpecFilter], str]:
    """Temperatures with a unit become Operating Temperature filters: "-40°C" -> <= -40 (rated down
    to it), "105C" -> >= 105, "-40~85℃" -> = -40~85 (covers both). A bare "C" needs a sign or 50+
    ("1C" is a charge rate); a number without a unit stays text."""
    query = query.replace("\u2212", "-").replace("\u2013", "-")
    filters: list[SpecFilter] = []

    def signed(sign: str | None, digits: str) -> int:
        return -int(digits) if sign == "-" else int(digits)

    def take_range(m: re.Match) -> str:
        low, high = signed(m.group(1), m.group(2)), signed(m.group(3), m.group(4))
        filters.append(SpecFilter("Operating Temperature", "=", f"{min(low, high)}~{max(low, high)}"))
        return " "

    def take_single(m: re.Match) -> str:
        value = signed(m.group(1), m.group(2))
        if m.group(3) and not m.group(1) and value < 50:
            return m.group(0)
        filters.append(SpecFilter("Operating Temperature", "<=" if value <= 0 else ">=", str(value)))
        return " "

    query = _TEMP_RANGE.sub(take_range, query)
    query = _TEMP_SINGLE.sub(take_single, query)
    return filters, re.sub(r"\s+", " ", query).strip()


def parse_smart_query(query: str, *, strict: bool = False, subcategory_hint: str | None = None) -> ParsedQuery:
    """Parse a natural language query into structured filters.

    This is a complete rewrite of the original parser with:
    1. Better token classification
    2. Category-aware attribute mapping
    3. Semantic descriptor handling
    4. Comprehensive package patterns
    5. Smart FTS fallback

    Examples:
        "10k resistor 0603 1%" -> R=10k, package=0603, tolerance=1%
        "100V mosfet" -> subcategory=mosfets, Vds>=100V
        "schottky diode SOD-123 1A" -> subcategory=schottky, package=SOD-123, If>=1A
        "TP4056 lithium battery charger" -> model=TP4056, fts="TP4056"

    Args:
        query: The natural language search query
        subcategory_hint: Explicit searched subcategory, used for fuse ratings and gate drive

    Returns:
        ParsedQuery with structured filters
    """
    result = ParsedQuery(original=query, remaining_text=query)
    detected: dict[str, Any] = {}
    remaining = query.replace("µ", "u").replace("μ", "u").replace("Ω", "ohm")

    # "-40°C", "105C", "-40~85℃": the rated operating range. Before model numbers, which would
    # take "-40C" apart; the minus would also be lost as an orphaned hyphen.
    temperature_filters, remaining = extract_temperatures(remaining)
    if temperature_filters:
        result.spec_filters.extend(temperature_filters)
        detected["temperature"] = [f"{f.operator} {f.value}°C" for f in temperature_filters]

    # LED12 is a BOM reference here, not an IC model. Normalize before model
    # extraction, but only in the LED/diode conflict covered by this rule.
    if re.search(r'\bdiodes?\b', remaining, re.IGNORECASE):
        remaining = re.sub(r'\bLED\d+\b', 'LED', remaining, flags=re.IGNORECASE)

    # "lowest Iq", "highest Isat": a sort, not words to search (before the model number, so "most
    # flash STM32" keeps STM32 as the part number)
    spec_sort, sort_words, remaining = extract_sort_phrase(remaining)
    if spec_sort:
        result.spec_sort = spec_sort
        detected["sort"] = {"spec": spec_sort.spec.label, "order": "desc" if spec_sort.descending else "asc",
                            "from": sort_words}

    # Negation must not become the only positive model term. Exclusions are not
    # supported by the search contract, so keep this as an actionable parse error.
    negated = re.search(r"\b(?:not|except|excluding|without)\s+([A-Za-z][A-Za-z0-9+./-]*\d[A-Za-z0-9+./-]*)", remaining, re.I)
    if negated:
        detected["unsupported_negation"] = negated.group(0)

    # Step 1: Extract model number (if present, it becomes the primary search term)
    if (subcategory_hint or "").lower() == "varistors" or re.search(r"\b(?:varistors?|mov)\b", remaining, re.IGNORECASE):
        remaining = _AC_VOLTS.sub(r"\1V", remaining)
    remaining = _safety_capacitor(remaining, subcategory_hint, result, detected)
    model, remaining = extract_model_number(remaining)
    if model:
        result.model_number = model
        detected["model_number"] = model

    remaining = normalize_value_notation(remaining, subcategory_hint=subcategory_hint)
    for pattern, key, value in (
        (r"\b(?:no assembly fee|no fee)\b", "library_type", "no_fee"),
        (r"\bbasic(?: part)?\b", "library_type", "basic"),
        (r"\bpreferred\b", "library_type", "preferred"),
        (r"\b(?:cheapest|lowest price)\b", "sort_by", "price"),
    ):
        if re.search(pattern, remaining, re.IGNORECASE):
            detected[key] = value
            remaining = re.sub(pattern, " ", remaining, flags=re.IGNORECASE)

    # Step 2: Extract package. SMA/SMB/SMC are diode packages (DO-214) and coax connector series.
    coax_series = _sm_series_is_connector(remaining, subcategory_hint)
    skip_packages = ("diode_pkg",) if coax_series else ()
    # M4/M7/M8 are diode package names (SMA, SMB) only beside a diode: "ARM Cortex M4 microcontroller"
    # searched SMA microcontrollers and found nothing, and "M4 screw" SMA parts
    if not re.search(r"diode|rectifier|schottky|zener|\btvs\b|\besd\b|1n400\d",
                     f"{remaining} {subcategory_hint or ''}", re.IGNORECASE):
        skip_packages = (*skip_packages, "mxx_diode_pkg")
    result.packages, remaining = extract_package_choices(remaining, skip=skip_packages)
    if result.packages:
        detected["packages"] = result.packages
        package, pkg_suggested_subcat = None, None
    else:
        package, remaining, pkg_suggested_subcat = extract_package(remaining, skip=skip_packages)
    if package:
        result.package = package
        detected["package"] = package

    # Step 2b: Extract mounting type (PTH/THT -> Through Hole, SMD/SMT -> SMD)
    mounting_type, remaining = extract_mounting_type(remaining)
    if mounting_type:
        result.mounting_type = mounting_type
        detected["mounting_type"] = mounting_type

    # Step 2c: Extract connector series and brand aliases BEFORE component type extraction
    # This must happen early because keywords like "jst sh", "qwiic" are also in subcategory_aliases
    # and would otherwise be consumed as generic "wire to board connector" without series info
    connector_spec, remaining = extract_connector_series(remaining)
    if connector_spec:
        result.connector_spec = connector_spec
        result.subcategory = "wire to board connector"
        detected["connector_spec"] = {
            "series": connector_spec.series,
            "pitch": connector_spec.pitch,
            "pins": connector_spec.pins,
        }
        detected["subcategory"] = result.subcategory

    # Step 3: Extract component type (subcategory)
    memory_is_spec = bool(model) or bool(re.search(r"\b(module|microcontroller|mcu)\b", remaining, re.IGNORECASE))
    if not subcategory_hint and not result.subcategory and _is_rf_cable(remaining):
        subcategory, matched_keyword = "rf cables", "rf cable"
        remaining = _ufl_as_ipex(re.sub(r"\s+", " ", _RF_CABLE_STRIP.sub(" ", remaining)).strip())
    else:
        subcategory, remaining, matched_keyword = extract_component_type(
            remaining, memory_is_spec=memory_is_spec, model=model, subcategory_hint=subcategory_hint,
            can_bus=can_bus_query(query))
    if subcategory == _COAX and (subcategory_hint or "").lower() in _RF_SERIES_CONTEXT - {_COAX}:
        # In RF Cables or Antennas, "SMA"/"IPEX" is the connector the description names ("IPEX to SMA"),
        # not a coax connector search; as an RF Series filter it was dropped there and matched every part
        remaining = _ufl_as_ipex(" ".join([*_RF_SERIES_WORD.findall(matched_keyword or ""), remaining]).strip())
        subcategory = matched_keyword = None
    if (model and model.upper().startswith("ESP32") and not subcategory
            and re.search(r"\b(?:flash|psram|modules?)\b", remaining, re.IGNORECASE)):
        # "ESP32-C3 module": the bare chip ranked first. Espressif modules are filed under WiFi,
        # RF and Bluetooth Modules (ESP32-C3-MINI-1 is an RF Module).
        subcategory, matched_keyword = "wifi modules", "esp32 module"
        remaining = re.sub(r"\bmodules?\b", " ", remaining, flags=re.IGNORECASE)
    elif (model and re.fullmatch(r"ESP32(?:-[A-Z0-9]+)?", model, re.IGNORECASE) and not subcategory
            and not result.package and (chip := _ESP32_CHIP_WORDS.search(remaining))):
        # "ESP32-S3 chip QFN": the four S3 chips are filed under three part types (one as a WiFi
        # Module), and the words weren't searched, so modules came back. The chips are all QFN.
        # Not for module numbers (ESP32-S3-MINI-1) or a BOM's "IC" category word.
        result.package = detected["package"] = "QFN"
        detected.setdefault("semantic", []).append(f"{chip.group(0)} (-> QFN package: the chip, not a module)")
        remaining = re.sub(r"\s+", " ", _ESP32_CHIP_WORDS.sub(" ", remaining)).strip()
    if (not subcategory and not subcategory_hint and not result.subcategory and not model
            and (plain := re.fullmatch(r"(?:(micro|push|reset|momentary)[\s-]*)?switch(?:es)?", remaining.strip(), re.IGNORECASE))):
        matched_keyword = {None: "switch", "micro": "micro switch"}.get(plain[1] and plain[1].lower(), "push switch")
        subcategory, remaining = SUBCATEGORY_GROUPS[matched_keyword][0], ""
    if subcategory:
        result.subcategory = subcategory
        detected["component_type"] = matched_keyword
        detected["subcategory"] = subcategory
        group = SUBCATEGORY_GROUPS.get((matched_keyword or "").lower())
        if group:
            result.subcategories = list(group)
            detected["subcategories"] = result.subcategories

        # Special case: if keyword contains type info, add the Type filter
        # e.g., "n-channel mosfet" should add Type=N-Channel
        if matched_keyword:
            kw_lower = matched_keyword.lower()
            if "n-channel" in kw_lower or kw_lower == "nmos":
                result.spec_filters.append(SpecFilter("Type", "=", "N-Channel"))
                detected.setdefault("semantic", []).append("n-channel (from keyword)")
            elif "p-channel" in kw_lower or kw_lower == "pmos":
                result.spec_filters.append(SpecFilter("Type", "=", "P-Channel"))
                detected.setdefault("semantic", []).append("p-channel (from keyword)")
            elif kw_lower in ("npn", "npn transistor"):
                result.spec_filters.append(SpecFilter("Type", "=", "NPN"))
                detected.setdefault("semantic", []).append("npn (from keyword)")
            elif kw_lower in ("pnp", "pnp transistor"):
                result.spec_filters.append(SpecFilter("Type", "=", "PNP"))
                detected.setdefault("semantic", []).append("pnp (from keyword)")
            elif kw_lower in _SCOPED_TEXT:
                # A part type split across categories, one of which is broader than it: single-chip ideal
                # diodes (LM66100) are Power Distribution Switches, LoRa chips (SX1276) RF Transceiver ICs
                words, scopes, *also = _SCOPED_TEXT[kw_lower]
                result.spec_filters.extend(ScopedTextFilter("text", "=", words, scope, *also) for scope in scopes)
            elif kw_lower.startswith("class d"):
                result.spec_filters.append(SpecFilter("Class", "=", "Class D"))
                detected.setdefault("semantic", []).append("class d (from keyword)")
            elif kw_lower in SCHMITT_KEYWORDS:
                # Inverters call it "Input Type", the others "Input type" (matched either way);
                # some list it in Chinese, and several "=" values on one spec are OR'd
                result.spec_filters.extend(SpecFilter("Input type", "=", value) for value in ("Schmitt trigger", "施密特触发器"))
                detected.setdefault("semantic", []).append("schmitt (-> Input type=Schmitt trigger)")

        # Special case: "radial" or "through hole" with electrolytic -> leaded capacitors
        if subcategory.lower() == "aluminum electrolytic capacitors - smd":
            remaining_lower = remaining.lower()
            if re.search(r'\b(radial|through.?hole|pth|leaded)\b', remaining_lower):
                result.subcategory = "aluminum electrolytic capacitors - leaded"
                detected["subcategory"] = result.subcategory
                detected.setdefault("semantic", []).append("radial/through-hole (leaded)")
                # Remove the modifier from remaining text
                remaining = re.sub(r'\b(radial|through.?hole|pth|leaded)\b', '', remaining, flags=re.IGNORECASE).strip()
                remaining = re.sub(r'\s+', ' ', remaining)
    elif pkg_suggested_subcat:
        # Use package-suggested subcategory (e.g., USB-C -> USB connectors)
        result.subcategory = pkg_suggested_subcat
        detected["subcategory_from_package"] = pkg_suggested_subcat

    # Mounting can change an SMD-only default, but must not replace a compatible category.
    if mounting_type == "Through Hole":
        through_hole = {
            "chip resistor - surface mount": "through hole resistors",
            "aluminum electrolytic capacitors - smd": "aluminum electrolytic capacitors - leaded",
        }.get((result.subcategory or "").lower())
        if through_hole:
            result.subcategory = through_hole
            detected["subcategory"] = through_hole

    if ((result.subcategory or "").lower() == "multilayer ceramic capacitors mlcc - smd/smt"
            and (matched_keyword or "").lower() not in ("capacitor", "capacitors")
            and (mounting_type == "Through Hole" or re.search(r"\bradial\b", remaining, re.IGNORECASE))):
        result.subcategory, result.subcategories = LEADED_CERAMICS[0], list(LEADED_CERAMICS)
        detected["subcategory"], detected["subcategories"] = result.subcategory, result.subcategories
        remaining = re.sub(r"\s+", " ", re.sub(r"\bradial\b", " ", remaining, flags=re.IGNORECASE)).strip()

    # "SMA edge mount connector": the words around the series name a coax connector
    if coax_series and not result.subcategory and not subcategory_hint:
        result.subcategory = _COAX
        detected["subcategory"] = _COAX
        detected.setdefault("semantic", []).append(f"SMA/SMB/SMC with connector words (-> {_COAX})")

    # Step 3b: Regulator specifics: buck/boost, and voltages marked input or output
    subcat_now = (result.subcategory or "").lower()
    if (subcategory_hint or subcat_now).lower() in BATTERY_HOLDER_SUBCATEGORIES:
        for size, pattern in _BATTERY_SIZES:
            # "coin cell holder" is itself a part-type alias, already consumed above.
            if pattern.search(remaining) or pattern.search(matched_keyword or ""):
                result.spec_filters.append(BatterySizeFilter("Battery Size", "=", size))
                remaining = pattern.sub(" ", remaining)
        remaining = re.sub(r"\s+", " ", remaining).strip()
    pd_sink = False
    if subcat_now == "usb pd":
        pd_sink = bool(re.search(r'\b(?:sinks?|triggers?|receivers?)\b', remaining, re.IGNORECASE))
        pd_source = bool(re.search(r'\bsources?\b', remaining, re.IGNORECASE))
        dual_role = re.compile(r'\b(?:dual[-\s]+role|drp)\b', re.IGNORECASE)
        if dual_role.search(remaining):
            pd_sink = pd_source = True
            remaining = dual_role.sub(' ', remaining)
        if strict and pd_sink and pd_source:
            # Repeated Type filters are ORed by the search builder, so they cannot
            # honestly enforce both roles. Report this unsupported strict constraint.
            detected.setdefault("unsupported_constraints", []).append("PD sink and source together")
        for requested, kind in ((pd_sink, "Power Receiver Controller"), (pd_source, "Power Supply Controller")):
            if requested:
                target = result.spec_filters if strict else result.preferred_specs
                target.append(SpecFilter("Type", "=", kind))
        remaining = PD_ROLE_PATTERN.sub(' ', remaining)
    if subcat_now == "dc-dc converters":
        remaining = _add_topology(query, remaining, result, detected)
    if subcat_now in ("dc-dc converters", _LDO, "dc-dc power modules", "isolated power modules"):
        # Modules too: "5V to 12V isolated DC-DC" is a 5V-input, 12V-output module (B0512S)
        remaining = re.sub(r"\bnegative\s+(?=\d+(?:\.\d+)?\s*V\b)", "-", remaining, flags=re.I)
        remaining = _add_input_output_voltages(remaining, subcat_now, result, detected)
    if subcat_now == "translators, level shifters":
        pair = _VOLTAGE_TO_VOLTAGE.search(remaining)
        if pair:
            for side, value in zip(("VCCA", "VCCB"), pair.groups()):
                result.spec_filters.append(SpecFilter(f"Voltage - Supply({side})", "=", value.replace(" ", "")))
            remaining = remaining[:pair.start()] + " " + remaining[pair.end():]
    if matched_keyword == "fuel gauge":
        result.spec_filters.append(SpecFilter("The Chip Type", "=", "Monitoring IC"))
    if (subcategory_hint or subcat_now).lower() == "battery management" and re.search(
            r"\b(?:chargers?|charging\s+ic|charge\s+controller)\b", query, re.IGNORECASE):
        result.spec_filters.append(SpecFilter("The Chip Type", "=", "Charging IC"))
        detected.setdefault("semantic", []).append("charger (-> The Chip Type=Charging IC)")
    if (matched_keyword or "").lower().startswith("battery protection"):
        result.spec_filters.append(SpecFilter("The Chip Type", "=", "Protection IC"))
        detected.setdefault("semantic", []).append("battery protection (-> The Chip Type=Protection IC)")
    if subcat_now == "voltage reference" and re.search(r"\b[A-Z]{2,}\d{2,}\w*\s+series\b", query, re.IGNORECASE):
        remaining = re.sub(r"\s+", " ", re.sub(r"\bseries\b", " ", remaining, flags=re.IGNORECASE)).strip()
    if subcat_now == "voltage reference" and (kind := re.search(r"\b(series|shunt)\b", remaining, re.IGNORECASE)):
        result.spec_filters.append(SpecFilter("Reference Type", "=", "Series" if kind[1].lower() == "series" else "Parallel"))
        detected.setdefault("semantic", []).append(f"{kind[1]} (-> Reference Type={result.spec_filters[-1].value})")
        remaining = re.sub(r"\s+", " ", remaining[:kind.start()] + remaining[kind.end():]).strip()
    if subcat_now in ("wifi modules", "microcontrollers (mcu/mpu/soc)", "nor flash", "nand flash"):
        remaining = _add_memory_sizes(remaining, subcat_now, result, detected)
    if subcat_now == "usb connectors":
        _add_usb_type(query, result, detected)
    if subcat_now == "audio connectors":
        remaining = _add_audio_size(query, remaining, result, detected)
    if subcat_now == _CELLULAR:
        remaining = _add_cellular_network(query, remaining, result, detected)
    if _COAX in (subcat_now, (subcategory_hint or "").lower()):
        remaining = _add_rf_series(query, remaining, result, detected)
    if (header := next((s for s in (subcat_now, (subcategory_hint or "").lower()) if s in _HEADERS), None)):
        remaining = _add_header_lengths(remaining, header, result, detected)

    if "varistors" in (subcat_now, (subcategory_hint or "").lower()):
        remaining = _add_disc_size(remaining, result, detected)

    # Named comparisons must be consumed before a bare current/voltage gets its default
    # quantity and >= operator (Iq is not load current; Vf is not reverse voltage).
    remaining = _add_named_comparisons(remaining, result, detected)
    rating_subcategory = (subcategory_hint or result.subcategory or "").lower()
    remaining = _add_current_qualifiers(remaining, rating_subcategory, result, detected,
                                        subcategories=result.subcategories if not subcategory_hint else None)

    if (subcategory_hint or result.subcategory or "").lower() == "mosfets":
        result.gate_drive_v, remaining = extract_gate_drive(remaining)
        if result.gate_drive_v is not None:
            detected["gate_drive_v"] = result.gate_drive_v

    # Step 4: Extract numeric values
    connector_context = bool(result.connector_spec) or any(
        word in (subcategory_hint or subcat_now).lower()
        for word in ("connector", "header", "socket", "terminal block", "ffc cable")
    )
    values, remaining = extract_values(remaining, connector_context=connector_context and not strict,
                                       subcategory_hint=subcategory_hint or result.subcategory)
    if not connector_context:
        for value in values:
            if value.unit_type == "position_count" and re.fullmatch(r"\d+p", value.raw, re.IGNORECASE):
                detected.setdefault("semantic", []).append(
                    f"{value.raw} was read as {int(value.value)} pins; write {int(value.value)}pF for a capacitor")
    if (subcategory_hint or result.subcategory or "").lower() == "ferrite beads":
        resistances = [v for v in values if v.unit_type == "resistance"]
        frequencies = [v for v in values if v.unit_type == "frequency"]
        if len(resistances) == len(frequencies) == 1:
            result.spec_filters.append(SpecFilter("Impedance @ Frequency", "=",
                                                  f"{resistances[0].normalized}@{frequencies[0].normalized}"))
            values = [v for v in values if v not in resistances + frequencies]
            remaining = re.sub(r"\bat\b", " ", remaining, flags=re.I).strip()
    # Every "N mm" reads as a pitch, and two different pitches can never both match: "pin header
    # 2.54mm 5mm" found nothing. Search the first; report the others (strict can't drop them).
    pitches = [v for v in values if v.unit_type == "pitch"]
    extra_pitches = [v for v in pitches[1:] if v.normalized != pitches[0].normalized]
    for extra in extra_pitches:
        values.remove(extra)
        if strict:
            detected.setdefault("unsupported_constraints", []).append(extra.raw)
        else:
            detected.setdefault("not_searched", []).append(
                f"{extra.raw}: a part has one pitch, so only {pitches[0].raw} was searched as the pitch; name what "
                f"{extra.raw} measures (\"insulation height {extra.raw}\") or pass it in spec_filters")
    if values:
        detected["values"] = [{"raw": v.raw, "type": v.unit_type, "normalized": v.normalized} for v in values]

    # Step 4a-pre: Filter out dimension values for display components
    # Display resolutions like "128x64" look like dimensions but should not be treated as such
    if result.subcategory and 'display' in result.subcategory.lower():
        if strict:
            detected.setdefault("unsupported_constraints", []).extend(v.raw for v in values if v.unit_type == "dimensions")
        values = [v for v in values if v.unit_type != "dimensions"]
        if values:
            detected["values"] = [{"raw": v.raw, "type": v.unit_type, "normalized": v.normalized} for v in values]

    fuse_length = {"disposable fuses": "Length", "fuseholders": "Fuse Length"}.get(
        (subcategory_hint or result.subcategory or "").lower())
    for value in [v for v in values if v.unit_type == "dimensions" and fuse_length]:
        if size := re.match(r"(5(?:\.2)?|6(?:\.3\d?)?)x(\d{2}(?:\.\d+)?)(?!\d|x)", value.normalized.replace("mm", "")):
            values.remove(value)
            result.spec_filters.append(SpecFilter(fuse_length, "=", f"{size.group(2)}mm"))
            detected.setdefault("semantic", []).append(f"{value.raw} (-> {fuse_length}={size.group(2)}mm)")

    # Step 4a: Post-process standalone numbers as pin counts for connector types
    # This handles cases like "8 pin header" where "pin header" was extracted first,
    # leaving "8" alone which doesn't match the "N pin" pattern
    connector_words = ("header", "connector", "terminal", "socket", "plug", "receptacle")
    is_connector = matched_keyword and any(word in matched_keyword.lower() for word in connector_words)
    if is_connector and not any(v.unit_type == "pitch" for v in values) and (
            bare_pitch := re.search(r'(?<![\w.])(\d+\.\d+)(?![\w.])', remaining)) and (
            float(bare_pitch.group(1)) in _BARE_PITCHES):
        # "female header 2.54": a pitch without its mm. The "2" was read as a pin count and ".54" dropped
        values.append(ExtractedValue(raw=bare_pitch.group(0), value=float(bare_pitch.group(1)), unit_type="pitch",
                                     normalized=f"{bare_pitch.group(1)}mm"))
        detected.setdefault("values", []).append(
            {"raw": bare_pitch.group(0), "type": "pitch", "normalized": f"{bare_pitch.group(1)}mm"})
        remaining = re.sub(r'\s+', ' ', remaining[:bare_pitch.start()] + remaining[bare_pitch.end():]).strip()
    if is_connector:
        # Look for standalone numbers in remaining text that could be pin counts (not inside "2.54")
        standalone_num_match = re.search(r'(?<![\d.])\b(\d+)\b(?!\.\d)', remaining)
        if standalone_num_match:
            # Check if this number isn't already captured as a value
            num_val = int(standalone_num_match.group(1))
            # Only treat as pin count if reasonable (1-200 pins) and not already detected
            if 1 <= num_val <= 200:
                already_has_pin_count = any(v.unit_type == "pin_count" for v in values)
                if not already_has_pin_count:
                    values.append(ExtractedValue(
                        raw=standalone_num_match.group(0),
                        value=num_val,
                        unit_type="pin_count",
                        normalized=f"{num_val}P"
                    ))
                    detected.setdefault("values", []).append({
                        "raw": standalone_num_match.group(0),
                        "type": "pin_count",
                        "normalized": f"{num_val}P"
                    })
                    # Remove the number from remaining
                    remaining = remaining[:standalone_num_match.start()] + remaining[standalone_num_match.end():]
                    remaining = re.sub(r'\s+', ' ', remaining).strip()

    # Step 4b: Infer subcategory from values if not already set
    if not result.subcategory and values:
        inferred = infer_subcategory_from_values(values, result.package, f"{model or ''} {remaining}")
        if inferred:
            result.subcategory = inferred
            if inferred in ("crystals", "ntc thermistors"):
                subcategory = inferred
            detected["subcategory_inferred"] = inferred

    if (subcategory_hint or result.subcategory or "").lower() == "ntc thermistors":
        remaining = re.sub(r"(?<![\w.])B\s?=?\s?([2-4]\d{3})K?(?![\w.])", r"\1", remaining, flags=re.IGNORECASE)

    # Step 4c: Override subcategory based on keywords in remaining text
    # This handles cases like "10K trimmer" where value was detected first
    remaining_lower = remaining.lower()
    if re.search(r'\b(trimmer|potentiometer|trimpot|variable\s*resistor)\b', remaining_lower):
        # Potentiometer/trimmer keywords should override chip resistor inference
        if not result.subcategory or result.subcategory.lower() == "chip resistor - surface mount":
            result.subcategory = "potentiometers, variable resistors"
            detected["subcategory"] = result.subcategory
            detected.setdefault("semantic", []).append("potentiometer/trimmer (from keyword)")
            # Remove the keyword from remaining
            remaining = re.sub(r'\b(trimmer|potentiometer|trimpot|variable\s*resistor)\b', '', remaining, flags=re.IGNORECASE).strip()
            remaining = re.sub(r'\s+', ' ', remaining)

    # Step 4d: Handle standalone numbers as impedance for ferrite beads
    # "ferrite bead 0603 30" -> the "30" should be parsed as 30Ω impedance
    if result.subcategory and result.subcategory.lower() == "ferrite beads":
        standalone_num_match = re.search(r'\b(\d+)\b', remaining)
        if standalone_num_match:
            num_val = int(standalone_num_match.group(1))
            # Common ferrite bead impedance values: 10-2000Ω typically
            if 1 <= num_val <= 5000:
                # Check if we already have an impedance value
                already_has_impedance = any(v.unit_type == "resistance" for v in values)
                if not already_has_impedance:
                    values.append(ExtractedValue(
                        raw=standalone_num_match.group(0),
                        value=num_val,
                        unit_type="resistance",  # Will map to Impedance @ Frequency
                        normalized=f"{num_val}Ohm"
                    ))
                    detected.setdefault("values", []).append({
                        "raw": standalone_num_match.group(0),
                        "type": "impedance",
                        "normalized": f"{num_val}Ohm"
                    })
                    detected.setdefault("semantic", []).append(f"impedance={num_val}Ω (from standalone number)")
                    # Remove the number from remaining
                    remaining = remaining[:standalone_num_match.start()] + remaining[standalone_num_match.end():]
                    remaining = re.sub(r'\s+', ' ', remaining).strip()

    # Step 5: Extract semantic descriptors
    before_semantic = remaining
    semantic_filters, remaining = extract_semantic_descriptors(remaining, can_bus=can_bus_query(query))
    if semantic_filters:
        semantic = detected.setdefault("semantic", [])
        semantic.extend(source for source in dict.fromkeys(f.source for f in semantic_filters) if source not in semantic)
        semantic_filters = combine_colors(semantic_filters, before_semantic)
    # "2S lithium battery charger": the usual way to write a pack's cell count. It was left out, and
    # single-cell TP4056 chargers came first. Only for battery parts: elsewhere "2S" isn't a cell count.
    if (subcategory_hint or result.subcategory or "").lower() == "battery management":
        cells = re.search(r"(?<![\w.])([1-8])s(?!\w)", remaining, re.IGNORECASE)
        if cells and not any(f.spec_name == "Number of Cells" for f in semantic_filters):
            semantic_filters.append(SemanticFilter("Number of Cells", "=", cells.group(1), cells.group(0)))
            detected.setdefault("semantic", []).append(f"{cells.group(0)} (-> Number of Cells={cells.group(1)})")
            remaining = re.sub(r"\s+", " ", remaining[:cells.start()] + remaining[cells.end():]).strip()
    if (subcategory_hint or result.subcategory or "").lower() == "logic gates":
        semantic_filters, remaining = _logic_gate_filters(remaining, semantic_filters, detected)
    # "JST ZH ... right angle": the words narrow the search where descriptions have them, but JST's
    # don't, so they were dropped and a vertical part came first. Connectors list it in Mounting Type
    # ("Surface Mount, Right Angle", "Straight"; a third say neither), so it also ranks first.
    if _CONNECTOR_TYPE.search(subcategory_hint or result.subcategory or "") and (
            orientation := _ORIENTATION_WORDS.search(remaining)):
        wanted = "Right Angle" if orientation.group("right") else "Vertical"
        result.preferred_specs.append(SpecFilter("Mounting Type", "=", wanted))
        detected.setdefault("semantic", []).append(f"{orientation.group(0)} (-> {wanted.lower()} first)")
    if (subcategory_hint or result.subcategory or "").lower() == "power distribution switches":
        semantic_filters, remaining = _power_switch_features(remaining, matched_keyword, semantic_filters, detected)
    # "slide switch 2P3T": the catalog writes it DP3T, 2P3T or "Double pole triple throw", which the
    # Circuit filter compares as poles and throws; as text "2P3T" was dropped and SPDT parts came back
    if ((subcategory_hint or result.subcategory or "").lower() in _CIRCUIT_SUBCATEGORIES
            and (circuit := _CIRCUIT_WORDS.search(remaining)) and switch_circuit(circuit.group(0))):
        semantic_filters = [*semantic_filters, SemanticFilter("Circuit", "=", circuit.group(0), circuit.group(0))]
        detected.setdefault("semantic", []).append(f"{circuit.group(0)} (-> Circuit={switch_circuit(circuit.group(0))})")
        remaining = re.sub(r"\s+", " ", remaining[:circuit.start()] + remaining[circuit.end():]).strip()
    # "op amp single supply 5V": the supply voltage is matched against the Single supply range op amps
    # and comparators list, so the words aren't text to search (they were reported as left out)
    single_supply = re.compile(r"\bsingle[\s-]+suppl(?:y|ies)\b", re.IGNORECASE)
    wants_single_supply = bool(
        (subcategory_hint or result.subcategory or "").lower() in ("operational amplifier", "comparators")
        and single_supply.search(remaining))
    if wants_single_supply:
        remaining = re.sub(r"\s+", " ", single_supply.sub(" ", remaining)).strip()
        detected.setdefault("semantic", []).append("single supply (a supply voltage is matched against Single supply)")
    # "NE555 red", "STM32F103C8T6 blue pill": beside a part number with no part type, a colour isn't
    # an LED's. As an Illumination Color filter on every part it emptied the search, and the reply
    # said the part wasn't in stock. "KT-0603R red LED" names the part type and keeps it.
    unsearched_colours: list[str] = []
    if model and not result.subcategory and not subcategory_hint:
        unsearched_colours = list(dict.fromkeys(
            f.source for f in semantic_filters if f.spec_name == "Illumination Color"))
        if unsearched_colours:
            semantic_filters = [f for f in semantic_filters if f.spec_name != "Illumination Color"]
            detected["semantic"] = [s for s in detected["semantic"] if s not in unsearched_colours]
            if not detected["semantic"]:
                del detected["semantic"]
            if strict:
                remaining = f"{remaining} {' '.join(unsearched_colours)}".strip()

    # Step 6: Build spec filters from extracted values (category-aware)
    # Note: result.spec_filters may already have filters from Step 3 (keyword-based type filters)

    # Categories where dimensions should be treated as package filters, not spec filters
    # These components use package names like "SMD,4x4mm" rather than a "Dimensions" attribute
    dimension_as_package_categories = {
        "inductors (smd)", "power inductors", "inductors, coils, chokes",
        "led", "leds", "light emitting diodes",
    }
    subcat_lower = (result.subcategory or "").lower()
    if connector_context and not strict and result.connector_spec:
        # Explicit query values take precedence over the series/ecosystem defaults.
        if result.connector_spec.pitch and not any(v.unit_type == "pitch" for v in values):
            result.spec_filters.append(ConnectorFilter("Pitch", "=", f"{result.connector_spec.pitch:g}mm"))
        if result.connector_spec.pins and not any(v.unit_type in ("pin_count", "position_count") for v in values):
            result.spec_filters.append(ConnectorFilter("Number of Pins", "=", f"{result.connector_spec.pins}P"))

    # Comparisons use the original spelling/context, normalized once for all values.
    comparison_query = normalize_value_notation(query) if "<" in query or ">" in query else ""
    for value in values:
        if pd_sink and value.unit_type == "voltage":
            # This is the negotiated PD output, not the IC's own supply rail.
            target = result.spec_filters if strict else result.preferred_specs
            target.append(SpecFilter("Output Voltage", "=", value.normalized))
            continue
        # Special handling: dimensions become package filter for inductors/LEDs
        # e.g., "4x4mm" -> package="SMD,4x4mm" instead of Dimensions="4x4mm"
        if value.unit_type == "dimensions":
            if any(cat in subcat_lower for cat in dimension_as_package_categories):
                # Convert to package format used by JLCPCB (e.g., "SMD,4x4mm")
                if not result.package:
                    result.package = f"SMD,{value.normalized}"
                    detected["package_from_dimensions"] = result.package
                elif strict:
                    detected.setdefault("unsupported_constraints", []).append(value.raw)
                continue  # Don't add as spec filter

        # Count/pitch constraints are fitted to the searched subcategory's populated attributes
        # by jlc_search. Keep strict mode and other connector specs on their existing path.
        if connector_context and not strict and value.unit_type in ("pin_count", "position_count", "pitch"):
            spec_name, _ = map_value_to_spec(value, result.subcategory, matched_keyword)
            result.spec_filters.append(ConnectorFilter(spec_name, "=", value.normalized))
            continue
        if 'connector' in subcat_lower:
            if strict:
                detected.setdefault("unsupported_constraints", []).append(value.raw)
            elif value.unit_type == "dimensions" and subcat_lower == "dc power connectors":
                # 5.5x2.1mm is the plug size; jacks list contact diameters instead (a jack
                # for that plug lists a 6.4mm outside contact and a 2mm center pin).
                detected.setdefault("not_searched", []).append(
                    f"{value.raw}: JLCPCB lists DC jacks' contact diameters, not the plug size; "
                    "check the datasheet")
            continue

        # Explicit fuse subcategories override the generic keyword's electrical fields.
        fuse_subcategory = (subcategory_hint or result.subcategory or "").lower()
        is_fuse_rating = fuse_subcategory in FUSE_ATTRIBUTE_MAP and value.unit_type in ("current", "voltage")
        # A query naming no part type ("0.2pF" with subcategory_name ESD) maps by the caller's subcategory.
        # Only where that is the whole rule: beads and regulators read bare values in jlc_search.
        hinted = subcategory_hint if (subcategory_hint or "").lower() in _VALUES_BY_HINT else None
        spec_name, operator = map_value_to_spec(
            value, fuse_subcategory if is_fuse_rating else (subcategory or hinted), matched_keyword)
        if comparison_query and (written := _written_comparison(comparison_query, value.raw, operator)):
            operator = written
            remaining = re.sub(r'(?<!\S)(?:<=|>=|<|>)(?!\S)', ' ', remaining).strip()
        filter_type = RatedFuseFilter if is_fuse_rating else SpecFilter
        normalized = f"{value.value:g}V" if spec_name == "Charging Saturation Voltage" else value.normalized
        result.spec_filters.append(filter_type(spec_name, operator, normalized))

    # "op amp single supply" with no voltage: parts listing a single-supply range (NE5532 lists none)
    if wants_single_supply and not any(v.unit_type == "voltage" for v in values):
        result.spec_filters.append(SpecFilter("Supply Voltage", ">", "0V"))

    # Add semantic filters
    for sf in semantic_filters:
        name = "Channel Type" if subcat_now == "translators, level shifters" and sf.spec_name == "Polarity" else sf.spec_name
        result.spec_filters.append(SpecFilter(name, sf.operator, sf.value))

    # Step 6b: Handle "dual" for MOSFETs
    # "dual" is too common a word to add to NOISE_WORDS, but in MOSFET context
    # it means Number="2 N-Channel" or "2 P-Channel"
    if (result.subcategory and result.subcategory.lower() == "mosfets"
            and re.search(r'\bdual\b', remaining, re.IGNORECASE)):
        # Find which channel type was specified
        channel_type = None
        for sf in result.spec_filters:
            if sf.name == "Type" and sf.value in ("N-Channel", "P-Channel"):
                channel_type = sf.value
                break

        if channel_type:
            # Add Number filter for dual channel
            result.spec_filters.append(SpecFilter("Number", "=", f"2 {channel_type}"))
            detected.setdefault("semantic", []).append(f"dual (-> Number=2 {channel_type})")

        # Remove "dual" from remaining text to prevent FTS failure
        remaining = re.sub(r'\bdual\b', '', remaining, flags=re.IGNORECASE)
        remaining = re.sub(r'\s+', ' ', remaining).strip()

    # Step 6c: Handle "single row" / "double row" for pin headers
    # Convert "16 pin header single row" -> Pin Structure = "1x16P"
    header_keywords = ("header", "pin header", "male header", "female header")
    is_header = matched_keyword and any(kw in matched_keyword.lower() for kw in header_keywords)
    is_header = is_header or (result.subcategory and "header" in result.subcategory.lower())

    if is_header and re.search(r'\b(single|1)\s*row\b', remaining, re.IGNORECASE):
        # Find any "Number of Pins" filter and convert to "Pin Structure" with 1x prefix
        for i, sf in enumerate(result.spec_filters):
            if sf.name == "Number of Pins" and sf.value.endswith("P"):
                pin_count = sf.value[:-1]  # Remove "P" suffix
                if pin_count.isdigit():
                    result.spec_filters[i] = SpecFilter("Pin Structure", "=", f"1x{pin_count}P")
                    detected.setdefault("semantic", []).append(f"single row (-> Pin Structure=1x{pin_count}P)")
        # Remove "single row" from remaining text
        remaining = re.sub(r'\b(single|1)\s*row\b', '', remaining, flags=re.IGNORECASE)
        remaining = re.sub(r'\s+', ' ', remaining).strip()

    if is_header and re.search(r'\b(double|dual|2)\s*row\b', remaining, re.IGNORECASE):
        # Find any "Number of Pins" filter and convert to "Pin Structure" with 2x prefix
        # Note: for double row, the total pins = 2 * pins_per_row, so we need to divide
        for i, sf in enumerate(result.spec_filters):
            if sf.name == "Number of Pins" and sf.value.endswith("P"):
                pin_count = sf.value[:-1]
                if pin_count.isdigit():
                    total = int(pin_count)
                    pins_per_row = total // 2 if total % 2 == 0 else total
                    result.spec_filters[i] = SpecFilter("Pin Structure", "=", f"2x{pins_per_row}P")
                    detected.setdefault("semantic", []).append(f"double row (-> Pin Structure=2x{pins_per_row}P)")
        # Remove "double/dual row" from remaining text
        remaining = re.sub(r'\b(double|dual|2)\s*row\b', '', remaining, flags=re.IGNORECASE)
        remaining = re.sub(r'\s+', ' ', remaining).strip()

    # Step 7: Clean up remaining text
    # Step 7a: "magnetics" (an RJ45 jack with built-in transformers). JLCPCB marks only 23 jacks
    # "Filtered" and records magnetics nowhere else, so searching for that word hid the usual
    # magjacks (HR913550A, HR911130A, J1B1211CCD). Leave it out and say so.
    if not strict and subcategory and 'connector' in subcategory.lower() and re.search(r'\bmagnetics?\b', remaining, re.IGNORECASE):
        remaining = re.sub(r'\b(?:integrated\s+)?magnetics?\b', '', remaining, flags=re.IGNORECASE)
        remaining = re.sub(r'\s+', ' ', remaining).strip()
        detected.setdefault("not_searched", []).append(
            "magnetics: JLCPCB doesn't record it for most RJ45 jacks; check the datasheet")

    if not strict:
        remaining = remove_noise_words(remaining)

    # Step 7b: Remove connector-specific noise words when in connector context
    # Words like "power", "data", "signal" describe USB-C functionality but aren't searchable
    # Also applies to pin headers (male/female not indexed in descriptions)
    if not strict and subcategory and ('connector' in subcategory.lower() or 'header' in subcategory.lower()):
        words = remaining.split()
        remaining = ' '.join(w for w in words if w.lower() not in CONNECTOR_NOISE_WORDS)

    # Remove orphaned hyphens and single characters (e.g., "- -F" -> "")
    if not strict:
        remaining = re.sub(r'(?<![A-Za-z0-9]-)\b[A-Za-z]\b', '', remaining)
    # Orphaned hyphens. "BH-D" keeps its hyphen: as one FTS term it's the phrase "bh d*", while "BH D"
    # also matched BHC LEDs with any word starting with d.
    remaining = re.sub(r'\s*-\s*(?![A-Za-z]\b)|(?<![A-Za-z0-9])-', ' ', remaining)
    remaining = re.sub(r'(?<!\S)/+(?!\S)', ' ', remaining)  # Slashes left from "20V/4.2A/52mohm"
    remaining = re.sub(r'\s+', ' ', remaining).strip()

    unsupported = [
        token for token in re.findall(
            r"\b\d+(?:\.\d+)?(?:[a-zA-Z]+|\s+(?:[a-zA-Z]*[FHAVW]|[a-zA-Z]*ohm))\b",
            remaining,
        )
        # A digit run too long for a value is a part number searched as text (9774025151R)
        if not ((digits := re.fullmatch(r"(\d+)[a-zA-Z]+", token)) and not value_digits(digits.group(1)))
    ]
    if unsupported and not model:
        detected.setdefault("unsupported_constraints", []).extend(unsupported)

    # Step 8: Determine what to use for FTS search
    # If we have a model number, use ONLY that for FTS (high precision)
    # If we have structured filters, we may not need FTS at all
    if model:
        result.remaining_text = f"{model} {remaining}".strip() if strict else model
        # "WS2812B LED 2020": the 2020 vanished without a trace. A part number's own suffix
        # (the 3.3 of AMS1117-3.3) isn't a word beside it: the server ranks by the whole token.
        # "Ai-Thinker" reaches here as "Ai Thinker" (hyphens are dropped above), so compare its parts
        standalone = {w.lower() for t in query.split() if model.lower() not in t.lower()
                      for w in (t, *re.split(r"-+", t)) if w}
        unused = [*unsearched_colours, *(w for w in remaining.split() if w.lower() in standalone)]
        # "addressable RGB LED WS2812 SK6812": a second part number is searched only on its own
        other_parts = [w for w in unused if _PART_NUMBER_WORD.fullmatch(w)]
        unused = [w for w in unused if w not in other_parts]
        if not strict and other_parts:
            detected.setdefault("not_searched", []).append(
                f"{' '.join(other_parts)}: only the first part number ({model}) is searched; search "
                f"{'each' if len(other_parts) > 1 else 'it'} separately")
        if not strict and unused:
            detected.setdefault("not_searched", []).append(
                f"{' '.join(unused)}: words beside a part number aren't searched (strict=true keeps them)")
    elif remaining and len(remaining) >= 2:
        result.remaining_text = remaining
    elif (result.spec_filters or subcategory or result.package or result.packages or result.gate_drive_v is not None
          or result.spec_sort is not None):
        # Structured filters (or a sort: "highest GBW") exist, FTS may not be needed
        result.remaining_text = ""
    else:
        result.remaining_text = query  # Fall back to original

    # Strict mode retains its existing text constraints. Otherwise the series ranks in SQL
    # instead of excluding compatible parts that have no recorded Reference Series.
    if strict and result.connector_spec and result.connector_spec.fts_term:
        fts_term = result.connector_spec.fts_term
        if result.remaining_text:
            # Add series term if not already present
            if fts_term.lower() not in result.remaining_text.lower():
                result.remaining_text = f"{fts_term} {result.remaining_text}"
        else:
            result.remaining_text = fts_term

    if not strict and result.connector_spec:
        result.remaining_text = re.sub(r"\b(?:jst|connectors?)\b", " ", result.remaining_text, flags=re.IGNORECASE)
        result.remaining_text = re.sub(r"\s+", " ", result.remaining_text).strip()

    # "adjustable holder" describes the text to search, not a regulator's output type.
    if result.remaining_text and not (result.subcategory or result.subcategories or subcategory_hint or model):
        output_words = list(dict.fromkeys(
            f.source for f in semantic_filters
            if f.spec_name == "Output Type" and f.source in ("adjustable", "variable", "fixed")))
        if output_words:
            result.spec_filters = [f for f in result.spec_filters if f.name != "Output Type"]
            result.remaining_text = f"{' '.join(output_words)} {result.remaining_text}"
            detected["semantic"] = [s for s in detected["semantic"] if s not in output_words]
            if not detected["semantic"]:
                del detected["semantic"]

    # Attach ordering after parsing so a maker alone changes no text or filters.
    manufacturer = extract_connector_manufacturer(query)
    if manufacturer:
        result.connector_spec = replace(result.connector_spec or ConnectorSpec(), manufacturer=manufacturer)

    result.detected = detected

    return result


_LDO = "voltage regulators - linear, low drop out (ldo) regulators"
_VOLTAGE = r"((?:±|\+/-)?\d+(?:\.\d+)?\s*[mk]?V)\b"  # "5V to ±12V": a dual-rail output
# "24V input", "input 24V", "vin 24V"; "3.3V output", "5V out", "vout 3.3V"; "12V to 5V"
_INPUT_VOLTAGE = re.compile(rf"(?:\b(?:input|vin|from)\s*(?:voltage\s*)?(?:of\s*)?(?:up\s+to\s*)?{_VOLTAGE})|(?:{_VOLTAGE}\s*(?:max\s+)?(?:input|vin)\b)|(?:\bup\s+to\s*{_VOLTAGE}\s*in\b)", re.IGNORECASE)
_OUTPUT_VOLTAGE = re.compile(rf"(?:\b(?:output|vout|out)\s*(?:voltage\s*)?(?:of\s*)?{_VOLTAGE})|(?:{_VOLTAGE}\s*(?:output|out|vout)\b)", re.IGNORECASE)
_VOLTAGE_TO_VOLTAGE = re.compile(rf"{_VOLTAGE}\s*(?:to|->|→)\s*{_VOLTAGE}", re.IGNORECASE)


def _add_topology(text: str, remaining: str, result: ParsedQuery, detected: dict[str, Any]) -> str:
    """"buck converter" and "boost" picked DC-DC converters but not the topology, so "boost
    converter" listed buck converters first. Topology is listed per part ("Boost、Buck")."""
    lowered = text.lower()
    if re.search(r"\bbuck[- ]?boost\b", lowered):
        topology = "Buck-Boost"
    elif re.search(r"\b(buck|step[- ]?down)\b", lowered):
        topology = "Buck"
    elif re.search(r"\b(boost|step[- ]?up)\b", lowered):
        topology = "Boost"
    else:
        return remaining
    result.spec_filters.append(SpecFilter("Topology", "=", topology))
    detected.setdefault("semantic", []).append(f"{topology.lower()} (-> Topology={topology})")
    remaining = re.sub(r"\b(buck[- ]?boost|buck|boost|step[- ]?(?:down|up))\b", "", remaining, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", remaining).strip()


def _add_input_output_voltages(remaining: str, subcategory: str, result: ParsedQuery, detected: dict[str, Any]) -> str:
    """Voltages marked input or output, or "12V to 5V". Input is inside a DC-DC converter's
    supply range; an LDO lists only its maximum input, so that must reach it. Output is inside
    the output range (an adjustable part covers it)."""
    input_filter = ("Supply Voltage", ">=" if subcategory == _LDO else "=")
    output_filter = ("Vout", "=") if subcategory == _LDO else _EXACT_OUTPUT
    found: list[tuple[tuple[str, str], str]] = []

    def take(match: re.Match[str], spec: tuple[str, str]) -> str:
        found.append((spec, next(g for g in match.groups() if g)))
        return " "

    pair = _VOLTAGE_TO_VOLTAGE.search(remaining)
    if pair:
        found.append((input_filter, pair.group(1)))
        found.append((output_filter, pair.group(2)))
        remaining = remaining[:pair.start()] + " " + remaining[pair.end():]
    remaining = _INPUT_VOLTAGE.sub(lambda m: take(m, input_filter), remaining)
    remaining = _OUTPUT_VOLTAGE.sub(lambda m: take(m, output_filter), remaining)
    for (spec_name, operator), raw in found:
        value = re.sub(r"\s+", "", raw).replace("+/-", "±")
        result.spec_filters.append(SpecFilter(spec_name, operator, value))
        detected.setdefault("semantic", []).append(f"{raw} (-> {spec_name} {operator} {value})")
    return re.sub(r"\s+", " ", remaining).strip()


def _add_memory_sizes(remaining: str, subcategory: str, result: ParsedQuery, detected: dict[str, Any]) -> str:
    """Memory belongs to the selected MCU/module; bare flash still selects a memory IC.

    ESP32 module N/R codes are checked at search time; no database build change is needed.
    """
    size = r"(\d+(?:\.\d+)?\s*(?:[KM]B|[KM]bit))"
    pattern = re.compile(rf"\b{size}\s*(flash|psram)\b|\b(flash|psram)\s*{size}\b", re.IGNORECASE)

    def take(match: re.Match[str]) -> str:
        raw, kind = (match[1], match[2]) if match[1] else (match[4], match[3])
        if subcategory == "wifi modules":
            name = "Module PSRAM" if kind.lower() == "psram" else "Module Flash"
        elif subcategory == "microcontrollers (mcu/mpu/soc)":
            name = "SRAM" if kind.lower() == "psram" else "Program Storage Size"
        else:
            name = "Memory Size"
        value = raw.replace(" ", "")
        result.spec_filters.append(SpecFilter(name, ">=", value))
        detected.setdefault("semantic", []).append(f"{match[0]} (-> {name} >= {value})")
        return " "

    def take_size(match: re.Match[str]) -> str:
        result.spec_filters.append(SpecFilter("Memory Size", ">=", match[1].replace(" ", "")))
        return " "

    remaining = pattern.sub(take, remaining)
    if subcategory in ("nor flash", "nand flash"):
        # Component extraction already consumed "flash" in "SPI flash 16MB".
        remaining = re.sub(rf"\b{size}\b", take_size, remaining, flags=re.IGNORECASE)
    return remaining


_EXACT_OUTPUT = ("Output Voltage", "=")


def _written_comparison(query: str, raw: str, default: str) -> str | None:
    """A sign written before a value ("< 25V") when it points against the default operator, which
    made "capacitor 10uF < 25V" a Voltage >= 25V filter. ">50V" keeps the default >=. The raw value
    is spelled as extract_values read it ("< 10mΩ" holds 10mohm); query is already normalized."""
    match = re.search(rf"(<=|>=|<|>)\s*{re.escape(raw)}(?![\w.])", query)
    if not match or (default != "=" and match[1][0] == default[0]):
        return None
    return match[1]


_NAMED_COMPARISONS = [
    (re.compile(r"\b(?:quiescent\s+current(?:\s*\(Iq\))?|standby\s+current|Supply\s+Current\s*\(Iq\)|Iq)\s*(<=|>=|<|>|=)\s*(\d+(?:\.\d+)?\s*[num]?A)\b", re.IGNORECASE), "Quiescent Current"),
    (re.compile(r"\bVf\s*(<=|>=|<|>|=)\s*(\d+(?:\.\d+)?\s*[mk]?V)\b", re.IGNORECASE), "Vf"),
]


_HEADERS = ("pin headers", "female headers")
# Header lengths named in a query: (attribute, words for it, part types that list it). Without the
# name, "insulation height 5mm" read 5mm as a second Pitch, and two pitches never match.
_HEADER_LENGTHS = (
    ("Insulation Height", r"(?:insulation|insulator|plastic|body)\s+height", _HEADERS),
    ("Length of Mating Pin", r"length\s+of\s+(?:the\s+)?mating\s+pins?|mating\s+(?:pin\s+)?length", ("pin headers",)),
    ("Length of End Connection Pin",
     r"length\s+of\s+(?:the\s+)?end\s+connection\s+pins?|end\s+connection\s+pin\s+length|(?:solder\s+)?tail\s+length",
     ("pin headers",)),
)
_LENGTH_OPERATORS = (
    (">=", r">=|≥|at\s+least|min(?:imum)?"),
    ("<=", r"<=|≤|at\s+most|max(?:imum)?"),
    (">", r">|over|above|more\s+than|taller\s+than|longer\s+than"),
    ("<", r"<|under|below|less\s+than|shorter\s+than"),
    ("=", r"="),
)
_LENGTH_OPERATOR = "|".join(f"(?:{words})" for _, words in _LENGTH_OPERATORS)
_LENGTH_VALUE = r"(\d+(?:\.\d+)?)\s*mm\b"


# These catalog families list Peak Current separately from their continuous rating.
_PEAK_CURRENT_SUBCATEGORIES = frozenset({
    "brushed dc motor drivers", "brushless dc (bldc) motor driver", "relay / coil drivers",
    "intelligent power modules (ipm)", "polypropylene film capacitors (cbb)", "varistors",
    "esd and surge protection (tvs/esd)",
})
_CURRENT_VALUE = r"(\d+(?:\.\d+)?\s*[num]?A)\b"
_PEAK_OPERATORS = (*_LENGTH_OPERATORS, ("<=", r"up\s+to"))
_PEAK_OPERATOR = "|".join(f"(?:{words})" for _, words in _PEAK_OPERATORS)
_PEAK_CURRENT = re.compile(
    rf"(?<![\w.])(?:({_PEAK_OPERATOR})\s*)?"
    rf"(?:{_CURRENT_VALUE}\s+peak(?:\s+current)?\b"
    rf"|\bpeak(?:\s+current)?\b\s*(?:({_PEAK_OPERATOR})\s*)?{_CURRENT_VALUE})", re.IGNORECASE)
_FUSE_CURRENT_BEFORE = re.compile(rf"(?<!\w)({_LENGTH_OPERATOR})\s*{_CURRENT_VALUE}", re.IGNORECASE)
_FUSE_CURRENT_AFTER = re.compile(rf"(?<![\w.]){_CURRENT_VALUE}\s+or\s+more\b", re.IGNORECASE)


def _add_current_qualifiers(remaining: str, subcategory: str, result: ParsedQuery, detected: dict[str, Any],
                            *, subcategories: list[str] | None = None) -> str:
    """Consume peak-current requests and explicit fuse limits before bare-current mapping."""
    if any(name in _PEAK_CURRENT_SUBCATEGORIES for name in (subcategories or [subcategory])):
        def peak(match: re.Match) -> str:
            before, value_before, after, value_after = match.groups()
            raw = value_before or value_after
            written = before or after
            operator = next((op for op, words in _PEAK_OPERATORS
                             if written and re.fullmatch(words, written, re.IGNORECASE)), ">=")
            result.spec_filters.append(SpecFilter("Peak Current", operator, re.sub(r"\s+", "", raw)))
            detected.setdefault("semantic", []).append(f"{match.group(0)} (-> Peak Current {operator} {raw})")
            return " "
        remaining = _PEAK_CURRENT.sub(peak, remaining)

    if subcategory in FUSE_ATTRIBUTE_MAP:
        def fuse(match: re.Match) -> str:
            if match.re is _FUSE_CURRENT_AFTER:
                operator, raw = ">=", match.group(1)
            else:
                written, raw = match.groups()
                operator = next(op for op, words in _LENGTH_OPERATORS
                                if re.fullmatch(words, written, re.IGNORECASE))
            value = next(v for v in extract_values(raw)[0] if v.unit_type == "current")
            name, _ = map_value_to_spec(value, subcategory, None)
            result.spec_filters.append(RatedFuseFilter(name, operator, value.normalized))
            detected.setdefault("semantic", []).append(f"{match.group(0)} (-> {name} {operator} {value.normalized})")
            return " "
        remaining = _FUSE_CURRENT_BEFORE.sub(fuse, remaining)
        remaining = _FUSE_CURRENT_AFTER.sub(fuse, remaining)
    return re.sub(r"\s+", " ", remaining).strip()


def _add_header_lengths(remaining: str, subcategory: str, result: ParsedQuery, detected: dict[str, Any]) -> str:
    """"insulation height 5mm", "tail length at least 3mm", "8.5mm insulation height": the value is
    that attribute's, not a pitch. Only the part types that list the attribute take it."""
    for name, words, part_types in _HEADER_LENGTHS:
        if subcategory not in part_types:
            continue
        after = re.compile(rf"\b(?:{words})\s*(?:of|:)?\s*({_LENGTH_OPERATOR})?\s*{_LENGTH_VALUE}", re.IGNORECASE)
        before = re.compile(rf"(?<![\w.]){_LENGTH_VALUE}\s+(?:{words})\b", re.IGNORECASE)

        def take(match: re.Match[str]) -> str:
            written = match.group(1) if match.re is after else None
            value = match.group(2) if match.re is after else match.group(1)
            operator = next((op for op, op_words in _LENGTH_OPERATORS
                             if written and re.fullmatch(op_words, written.strip(), re.IGNORECASE)), "=")
            result.spec_filters.append(SpecFilter(name, operator, f"{value}mm"))
            detected.setdefault("semantic", []).append(f"{match.group(0)} (-> {name} {operator} {value}mm)")
            return " "

        remaining = before.sub(take, after.sub(take, remaining))
    return re.sub(r"\s+", " ", remaining).strip()


def _add_named_comparisons(remaining: str, result: ParsedQuery, detected: dict[str, Any]) -> str:
    """Keep the quantity and direction of explicit idle-current and forward-voltage limits."""
    for pattern, name in _NAMED_COMPARISONS:
        def take(match: re.Match[str]) -> str:
            operator, raw = match.groups()
            value = re.sub(r"\s+", "", raw)
            result.spec_filters.append(SpecFilter(name, operator, value))
            detected.setdefault("semantic", []).append(f"{match.group(0)} (-> {name} {operator} {value})")
            return " "
        remaining = pattern.sub(take, remaining)
    return re.sub(r"\s+", " ", remaining).strip()


# USB connectors list "Connector Type": Type-C, Type-A, Micro-B, Type-B, Mini-B
_USB_TYPES = [
    (re.compile(r"\b(?:micro[- ]?usb|micro[- ]?b|usb[- ]?micro)\b", re.IGNORECASE), "Micro-B"),
    (re.compile(r"\b(?:mini[- ]?usb|mini[- ]?b|usb[- ]?mini)\b", re.IGNORECASE), "Mini-B"),
    (re.compile(r"\b(?:usb[- ]?(?:type[- ]?)?c|type[- ]?c)\b", re.IGNORECASE), "Type-C"),
    (re.compile(r"\b(?:usb[- ]?(?:type[- ]?)?a|type[- ]?a)\b", re.IGNORECASE), "Type-A"),
    (re.compile(r"\b(?:usb[- ]?(?:type[- ]?)?b|type[- ]?b)\b", re.IGNORECASE), "Type-B"),
]


def _add_usb_type(query: str, result: ParsedQuery, detected: dict[str, Any]) -> None:
    """"USB-A receptacle" searched every USB connector (USB-C ones first, by stock)."""
    for pattern, connector_type in _USB_TYPES:
        if pattern.search(query):
            result.spec_filters.append(SpecFilter("Connector Type", "=", connector_type))
            detected.setdefault("semantic", []).append(f"usb {connector_type.lower()} (-> Connector Type={connector_type})")
            return


# Audio jacks and plugs are listed by plug size: Connector Type "2.5mm Headphone Jack", "6.35mm
# Headphone Plug", "4.4mm audio jack"
_AUDIO_SIZE = re.compile(r"(?<![\d.])(2\.5|3\.5|4\.4|6\.35|6\.3)\s*mm\b", re.IGNORECASE)


def _add_audio_size(query: str, remaining: str, result: ParsedQuery, detected: dict[str, Any]) -> str:
    """"2.5mm audio jack": read as a pin pitch, the size was left out (no audio jack lists a
    pitch) and 3.5mm jacks came back."""
    match = _AUDIO_SIZE.search(query)
    if not match:
        return remaining
    size = "6.35" if match.group(1) == "6.3" else match.group(1)
    kinds = ("Headphone Plug",) if re.search(r"\bplugs?\b", query, re.IGNORECASE) else ("Headphone Jack", "audio jack")
    result.spec_filters.extend(SpecFilter("Connector Type", "=", f"{size}mm {kind}") for kind in kinds)
    detected.setdefault("semantic", []).append(f"{match.group(0)} (-> Connector Type={size}mm {kinds[0]})")
    return re.sub(r"\s+", " ", _AUDIO_SIZE.sub(" ", remaining)).strip()


# Cellular modules list their networks as "Communication System" ("NB-IoT、CAT-M", "FDD-LTE、TDD-LTE、Cat.1")
_CELLULAR = "2g/3g/4g/5g modules"
_CELLULAR_NETWORKS = [
    (re.compile(r"\b(?:lte[-\s]?)?cat[-\s.]?m1?\b|\blte[-\s]?m\b|\bemtc\b", re.IGNORECASE), ("Cat-M",)),
    (re.compile(r"\bnb[-\s]?iot\b|\bcat[-\s.]?nb1?\b", re.IGNORECASE), ("NB-IoT", "Cat.NB1")),
    (re.compile(r"\b(?:lte[-\s]?)?cat[-\s.]?1(?:[-\s.]?bis)?\b", re.IGNORECASE), ("Cat.1", "LTE Cat 1")),
    (re.compile(r"\bgsm\b", re.IGNORECASE), ("GSM",)),
    (re.compile(r"\bgprs\b", re.IGNORECASE), ("GPRS",)),
]


def _add_cellular_network(query: str, remaining: str, result: ParsedQuery, detected: dict[str, Any]) -> str:
    """"LTE Cat-M module": the network the module must list. As words, "Cat-M" lost its M and
    found Cat.1 modules. Several networks are OR'd, like other "=" filters."""
    for pattern, names in _CELLULAR_NETWORKS:
        match = pattern.search(query)
        if not match:
            continue
        result.spec_filters.extend(SpecFilter("Communication System", "=", name) for name in names)
        detected.setdefault("semantic", []).append(f"{match.group(0)} (-> Communication System={names[0]})")
        remaining = pattern.sub(" ", remaining)
    return re.sub(r"\s+", " ", remaining).strip()


# Coax connectors list "RF Series": SMA, RP-SMA, BNC, IPEX (U.FL), MCX, MMCX, N Type, F Type, FAKRA
_RF_SERIES = [
    (re.compile(r"\brp[- ]?sma\b", re.IGNORECASE), "RP-SMA"),
    (re.compile(r"\bsma\b", re.IGNORECASE), "SMA"),
    (re.compile(r"\bsmb\b", re.IGNORECASE), "SMB"),
    (re.compile(r"\bsmc\b", re.IGNORECASE), "SMC"),
    (re.compile(r"\bsmp\b", re.IGNORECASE), "SMP"),
    (re.compile(r"\btnc\b", re.IGNORECASE), "TNC"),
    (re.compile(r"\b(?:u\.?fl|ipex|ipx)\b", re.IGNORECASE), "IPEX"),
    (re.compile(r"\bmmcx\b", re.IGNORECASE), "MMCX"),
    (re.compile(r"\bmcx\b", re.IGNORECASE), "MCX"),
    (re.compile(r"\bbnc\b", re.IGNORECASE), "BNC"),
    (re.compile(r"\bfakra\b", re.IGNORECASE), "FAKRA"),
    (re.compile(r"\bn[- ]?type\b", re.IGNORECASE), "N Type"),
    (re.compile(r"\bf[- ]?type\b", re.IGNORECASE), "F Type"),
]


def _add_rf_series(query: str, remaining: str, result: ParsedQuery, detected: dict[str, Any]) -> str:
    """"SMA connector ..." picked coax connectors but not the series, so U.FL ones came first.

    The series becomes a filter, so it leaves the text the description must contain.
    """
    for pattern, series in _RF_SERIES:
        if pattern.search(query):
            result.spec_filters.append(SpecFilter("RF Series", "=", series))
            detected.setdefault("semantic", []).append(f"{series} (-> RF Series={series})")
            return re.sub(r"\s+", " ", pattern.sub(" ", remaining)).strip()
    return remaining


_AC_VOLTS = re.compile(r"(?<![^\s(,/])(\d+(?:\.\d+)?)\s?V\s?(?:AC|rms)(?=[\s,;/)]|$)", re.IGNORECASE)
_SAFETY_CLASS = re.compile(
    r"(?<![\w-])(?:class[\s-]+)?((?:X[12]|Y[1-4])(?:\s*[,/]?\s*(?:X[12]|Y[1-4]))*)(?![\w-])(?:[\s-]+(?:class|rated)\b)?", re.IGNORECASE)
_SAFETY_WORDS = re.compile(
    r"\bsafety\b(?=.*\bcap)|\b(?:emi|rfi|interference)\s+suppression\b|\bclass[\s-]+[XY]\d|\b[XY]\d[\s-]+(?:class|rated)\b", re.IGNORECASE)
_CAPACITOR_WORDS = re.compile(
    r"\b(?:film|ceramic|safety|(?:emi|rfi|interference)\s+suppression|suppression|rated|capacitors?|caps?)\b", re.IGNORECASE)
_CAPACITANCE_VALUE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?([pnuµμ])f\b", re.IGNORECASE)
_PLAIN_VOLTS = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?V\b", re.IGNORECASE)
_AC_RATINGS = frozenset({250, 275, 300, 305, 310, 330, 350, 380, 400, 440, 480, 500, 760})
_X_CLASS = re.compile(r"^\W*(?i:x)[12]\s+(?i:(?:film\s+)?cap(?:acitor)?)\b|\bX[12]\s+(?i:(?:film\s+)?cap(?:acitor)?)\b|\b(?i:capacitor)\s+(?i:x)[12]\b")
_CHIP_CAPACITOR = re.compile(r"\b(?:0201|0402|0603|0805|1206|1210|x[5678][rst]|c0g|cog|np0|npo|y5v)\b", re.IGNORECASE)


def _is_safety_capacitor(text: str, classes: list[str]) -> bool:
    if _SAFETY_WORDS.search(text):
        return True
    values = [float(n) * {"p": 1e-12, "n": 1e-9}.get(unit.lower(), 1e-6) for n, unit in _CAPACITANCE_VALUE.findall(text)]
    capacitor = bool(values) or bool(re.search(r"\bcap(?:acitor)?s?\b", text, re.IGNORECASE))
    rest = re.sub(r"[\s,;/]+", "", _CAPACITANCE_VALUE.sub("", _CAPACITOR_WORDS.sub("", _AC_VOLTS.sub("", _SAFETY_CLASS.sub("", text)))))
    if _AC_VOLTS.search(text):
        return capacitor and bool(classes or values and not rest) or bool(classes) and not rest
    if not classes or not capacitor or _CHIP_CAPACITOR.search(text):
        return False
    volts = [float(v) for v in _PLAIN_VOLTS.findall(text)]
    named = {c[0].upper() for match in classes for c in re.findall(r"[XY]\d", match, re.IGNORECASE)}
    if named == {"X", "Y"}:
        return True
    if named == {"X"} and not _X_CLASS.search(text) and not (volts and set(volts) <= {275, 305, 310}):
        return False
    if volts:
        return all(v in _AC_RATINGS for v in volts) and all(v <= (1e-5 if "X" in named else 1e-7) for v in values)
    if re.search(r"\bcap(?:acitor)?s\b", text, re.IGNORECASE):
        return False
    return all(1e-9 <= v <= 1e-5 if "X" in named else 4.7e-10 <= v <= 1e-7 for v in values)


def _safety_capacitor(text: str, hint: str | None, result: ParsedQuery, detected: dict[str, Any]) -> str:
    """"X2 capacitor 275VAC 100nF": the class and the AC voltage are what safety capacitors list. "x2" is more
    often a quantity ("100nF 50V 0603 x2"), so a class needs an AC voltage or a value safety capacitors have."""
    if (hint or "safety capacitors").lower() != "safety capacitors":
        return text
    classes = [match[1] for match in _SAFETY_CLASS.finditer(text)]
    if not hint and not _is_safety_capacitor(text, classes):
        return text
    text = _AC_VOLTS.sub(r"\1V", text)
    if classes:
        listed = dict.fromkeys(c.upper() for match in classes for c in re.findall(r"[XY]\d", match, re.IGNORECASE))
        x, y = ([c for c in listed if c[0] == letter] or [None] for letter in "XY")
        for wanted in (",".join(filter(None, pair)) for pair in itertools.product(x, y)):
            result.spec_filters.append(SpecFilter("Safety Class", "=", wanted))
            detected.setdefault("semantic", []).append(f"{wanted} (-> Safety Class={wanted})")
        text = _SAFETY_CLASS.sub(" ", text)
    if hint:
        return re.sub(r"\s+", " ", text).strip()
    return f"safety capacitor {re.sub(r'\s+', ' ', _CAPACITOR_WORDS.sub(' ', text)).strip()}".strip()


_DISC_SIZE = re.compile(
    r"(?<![\w.=/-])(0?5|0?7|10|14|20|25|32|34|40|53)\s?(?:mm|D)\b(?!\s*(?:pitch|spacing))(?:\s+(?:disc|disk|diameter)\b)?",
    re.IGNORECASE)


def _add_disc_size(remaining: str, result: ParsedQuery, detected: dict[str, Any]) -> str:
    """"varistor 14mm" and "varistor 14D": the disc's diameter, not a pin spacing."""
    match = _DISC_SIZE.search(remaining)
    if not match or re.search(r"(?:pitch|spacing)\s*(?:of|:|=)?\s*$", remaining[:match.start()], re.IGNORECASE):
        return remaining
    size = f"{int(match[1])}mm"
    result.spec_filters.append(SpecFilter("Disc Diameter", "=", size))
    detected.setdefault("semantic", []).append(f"{match.group(0)} (-> Disc Diameter={size})")
    return re.sub(r"\s+", " ", remaining[:match.start()] + remaining[match.end():]).strip()


_COAX = "coaxial connectors (rf)"

# Explicit subcategories whose CATEGORY_ATTRIBUTE_MAP entry reads a bare value in the query
_VALUES_BY_HINT = frozenset({"esd and surge protection (tvs/esd)", "safety capacitors", "varistors", "voltage reference"})
_SM_SERIES = re.compile(r"\bsm[abc]\b", re.IGNORECASE)
_CONNECTOR_WORDS = re.compile(
    r"\b(?:connectors?|jacks?|plugs?|receptacles?|female|male|coax(?:ial)?|antennas?|edge[- ]?mount|bulkhead"
    r"|pigtails?|cables?)\b",
    re.IGNORECASE,
)
# Part types where SMA/SMB/SMC can only be the coax series: RF cables (IPEX to SMA) and antennas
# list it in the description, not as a package. "SMA IPEX" in RF Cables searched the diode package.
_RF_SERIES_CONTEXT = frozenset({_COAX, "rf cables", "coaxial cable (rf)", "antennas", "rf antennas"})
# "IPEX to SMA cable": a cable word with an RF connector or coax word is an RF cable, not a connector
_CABLE_WORDS = re.compile(r"\b(?:cables?|pigtails?)\b", re.IGNORECASE)
_RF_CABLE_CONTEXT = re.compile(
    r"\b(?:rp[- ]?)?sma\b|\b(?:ipex|ipx|u\.?fl|mhf\d?\w*|mmcx|mcx|bnc|fakra|n[- ]?type|coax(?:ial)?|rf|antennas?)\b",
    re.IGNORECASE,
)
_UFL = re.compile(r"\bu\.?fl\b", re.IGNORECASE)
_RF_SERIES_WORD = re.compile(r"\b(?:sma|u\.?fl|ipex|ipx|mhf\w*)\b", re.IGNORECASE)
_RF_CABLE_STRIP = re.compile(r"\b(?:cables?|pigtails?|coax(?:ial)?|rf|antennas?)\b", re.IGNORECASE)
_DIODE_WORDS = re.compile(r"\b(?:diodes?|rectifiers?|schottky|tvs|zener|esd|suppressors?)\b", re.IGNORECASE)


# A part number among the words: letters and a run of 3+ digits (SK6812, TLC555), not a value
# ("100mA", "2020") or an ordering option of the first ("N16R8" of ESP32-S3-WROOM-1)
_PART_NUMBER_WORD = re.compile(r"(?=[\w-]*[a-z])(?=[\w-]*\d{3})(?![\d.]+[a-z]{1,4}$)[a-z0-9][\w-]{3,}", re.IGNORECASE)
# Power Distribution Switches list protections only in Features ("Overvoltage Protection、Soft-start"),
# often not in the description (WS3222D's says 过压保护), so "OVP load switch" dropped "OVP" as text and
# returned high-side USB switches. Each word: its Features items as JLCPCB spells them.
_POWER_SWITCH_FEATURES = (
    (re.compile(r"\b(?:ovp|over[\s-]*voltage(?:[\s-]+protect(?:ion|ed))?)\b", re.IGNORECASE),
     ("Overvoltage Protection", "Over Voltage Protection", "过压保护")),
    (re.compile(r"\breverse[\s-]+current(?:[\s-]+(?:block(?:ing)?|protection))?\b", re.IGNORECASE),
     ("Reverse current blocking",)),
    (re.compile(r"\breverse[\s-]+(?:voltage|polarity)(?:[\s-]+protection)?\b", re.IGNORECASE),
     ("Reverse voltage protection", "反向电压保护")),
    (re.compile(r"\bsoft[\s-]*start\b", re.IGNORECASE), ("Soft-start", "软启动")),
    (re.compile(r"\b(?:(?:quick[\s-]+)?output[\s-]+discharge|qod)\b", re.IGNORECASE),
     ("Output discharge function", "输出放电功能")),
)


def _power_switch_features(remaining: str, matched_keyword: str | None, filters: list[SemanticFilter],
                           detected: dict[str, Any]) -> tuple[list[SemanticFilter], str]:
    """Protection words as Features filters; one word per call (several "=" on one spec are OR'd)."""
    for pattern, items in _POWER_SWITCH_FEATURES:
        match = pattern.search(remaining) or pattern.search(matched_keyword or "")
        if not match or any(f.spec_name == "Features" for f in filters):
            continue
        filters = [*filters, *(SemanticFilter("Features", "=", item, match.group(0)) for item in items)]
        detected.setdefault("semantic", []).append(f"{match.group(0)} (-> Features has {items[0]})")
        remaining = re.sub(r"\s+", " ", pattern.sub(" ", remaining)).strip()
        remaining = re.sub(r"\bprotection\b", " ", remaining, flags=re.IGNORECASE).strip()
    return filters, re.sub(r"\s+", " ", remaining).strip()


_ESP32_CHIP_WORDS = re.compile(r"\b(?:bare\s+)?(?:chips?|soc|qfn)\b", re.IGNORECASE)
# Header and connector pitches written without "mm" (values.py takes these with mm anywhere)
_BARE_PITCHES = frozenset({0.5, 0.8, 1.0, 1.25, 1.27, 1.5, 2.0, 2.5, 2.54, 3.5, 3.81, 3.96, 5.0, 5.08, 7.62})
_CONNECTOR_TYPE = re.compile(r"connector|header|terminal block|socket", re.IGNORECASE)
_ORIENTATION_WORDS = re.compile(
    r"\b(?:(?P<right>right[\s-]*angled?|horizontal|side[\s-]*(?:entry|mount)|90[\s-]*(?:°|deg(?:rees?)?)(?!\w))"
    r"|vertical|straight|top[\s-]*entry)\b", re.IGNORECASE)
# Switch part types that list a Circuit (SPST, DPDT, "Double pole triple throw")
_CIRCUIT_SUBCATEGORIES = frozenset({
    "tactile switches", "slide switches", "dip switches", "limit switches", "pushbutton switches", "rf switches",
    "toggle switches", "rocker switches", "keylock switches", "multi-directional switches"})
_CIRCUIT_WORDS = re.compile(
    r"(?<![\w.])(?:[sdt]|\d{1,2})p(?:[sdt]|\d{1,2})t(?:[-/]?n[oc])?(?![\w.])"
    r"|\b(?:\d{1,2}|single|one|double|dual|two|triple|three|four|five|six|eight|twelve)[\s-]*poles?[\s,/-]*"
    r"(?:\d{1,2}|single|one|double|two|triple|three|four|five|six|eight|twelve)[\s-]*throws?\b", re.IGNORECASE)
_GATE_TYPE = re.compile(r'\b(xnor|xor|nand|nor|and|or)(?:[\s-]+gates?)?\b', re.IGNORECASE)
_GATE_COUNT = re.compile(r'\b(single|dual|triple|quad|hex|octal)\b', re.IGNORECASE)
_GATE_COUNTS = {"single": "1", "dual": "2", "triple": "3", "quad": "4", "hex": "6", "octal": "8"}
_GATE_INPUTS = re.compile(r'(?<![\w.])([1-8])[\s-]*inputs?\b', re.IGNORECASE)
_SCHMITT = re.compile(r'\bschmitt(?:[\s-]+trigger(?:ed)?)?(?:[\s-]+inputs?)?\b', re.IGNORECASE)


def _logic_gate_filters(remaining: str, filters: list[SemanticFilter],
                        detected: dict[str, Any]) -> tuple[list[SemanticFilter], str]:
    """"74HC132 quad NAND schmitt": Logic Gates list the gate type, gate count, inputs per gate and
    Schmitt inputs as specs; the words aren't in their descriptions, so as text they were dropped."""
    found: list[tuple[re.Match, list[SemanticFilter], str]] = []
    gate = next((m for m in _GATE_TYPE.finditer(remaining)
                 if m.group(1).lower() not in ("and", "or") or re.search(r'gate', m.group(0), re.I)), None)
    if gate:
        kind = gate.group(1).upper()
        found.append((gate, [SemanticFilter("Logic Type", "=", f"{kind} Gate", gate.group(0))], f"Logic Type={kind} Gate"))
    if count := _GATE_COUNT.search(remaining):
        n = _GATE_COUNTS[count.group(1).lower()]
        found.append((count, [SemanticFilter("Number of Gates", "=", n, count.group(0))], f"Number of Gates={n}"))
    if inputs := _GATE_INPUTS.search(remaining):
        n = inputs.group(1)
        found.append((inputs, [SemanticFilter("Inputs per Gates", "=", n, inputs.group(0))], f"Inputs per Gates={n}"))
    if schmitt := _SCHMITT.search(remaining):
        # JLCPCB lists some in Chinese (施密特触发器); several "=" filters on one spec are OR'd
        found.append((schmitt, [SemanticFilter("Input type", "=", value, schmitt.group(0))
                                for value in ("Schmitt trigger", "施密特触发器")], "Input type=Schmitt trigger"))
    taken = {f.spec_name for f in filters}
    for match, new, note in sorted(found, key=lambda item: -item[0].start()):
        if new[0].spec_name in taken:
            continue
        filters = [*filters, *new]
        detected.setdefault("semantic", []).append(f"{match.group(0)} (-> {note})")
        remaining = remaining[:match.start()] + remaining[match.end():]
    remaining = re.sub(r'\bgates?\b', ' ', remaining, flags=re.IGNORECASE)
    return filters, re.sub(r'\s+', ' ', remaining).strip()


def _sm_series_is_connector(query: str, subcategory_hint: str | None) -> bool:
    """Whether SMA/SMB/SMC in the query is a coax connector series rather than a diode package.

    The caller's own subcategory decides; otherwise connector words without diode words do.
    "SMA edge mount connector" read SMA as the DO-214AC package and found nothing.
    """
    if not _SM_SERIES.search(query):
        return False
    if subcategory_hint:
        hint = subcategory_hint.lower()
        return "connector" in hint or hint in _RF_SERIES_CONTEXT
    return bool(_CONNECTOR_WORDS.search(query)) and not _DIODE_WORDS.search(query)


def _ufl_as_ipex(text: str) -> str:
    """RF cables and antennas name Hirose's U.FL by its IPEX (MHF1) equivalent: none of the 598 RF
    cables says U.FL, and as text "u.fl" matched words starting with "fl" ("Flexible")."""
    return _UFL.sub("IPEX", text)


def _is_rf_cable(query: str) -> bool:
    """"IPEX to SMA cable", "SMA pigtail", "RF cable 10cm": RF Cables, not Coaxial Connectors.

    The connector names stay in the text, which RF cable descriptions spell out ("IPEX to SMA").
    """
    return bool(_CABLE_WORDS.search(query)) and bool(_RF_CABLE_CONTEXT.search(query)) \
        and not _DIODE_WORDS.search(query)


def merge_spec_filters(
    manual_filters: list[Any] | None,
    auto_filters: list[Any] | None,
) -> list[Any] | None:
    """Merge manual and auto-detected spec filters.

    Manual filters take precedence for the same attribute name (case-insensitive).
    Auto-detected filters are added only if no manual filter exists for that attribute.

    Args:
        manual_filters: User-provided spec filters (take precedence)
        auto_filters: Auto-detected filters from smart parsing

    Returns:
        Merged list of filters, or None if both inputs are None/empty
    """
    if not auto_filters:
        return manual_filters
    if not manual_filters:
        return auto_filters

    # Manual filters take precedence - build set of their attribute names
    manual_names = {f.name.lower() for f in manual_filters}

    # Start with manual filters, add auto filters that don't conflict
    merged = list(manual_filters)
    for auto_filter in auto_filters:
        if auto_filter.name.lower() not in manual_names:
            merged.append(auto_filter)

    return merged if merged else None
