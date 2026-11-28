"""0.10.14: filter centre frequencies, filter and shield part types, LDO output noise, and the reporters'
calls. Catalog-backed tests check every result, not part numbers, so the daily data can change under them."""

import math
import sys
from pathlib import Path

import pytest

import pcbparts_mcp.server as server
from pcbparts_mcp.alternatives import _compare_values
from pcbparts_mcp.parsers import output_noise_vrms, parse_frequency, parse_noise_filter, parse_noise_vrms
from pcbparts_mcp.search.engine import _passes_post_filters, _range_passes
from pcbparts_mcp.search.query_builder import build_spec_filter_clauses
from pcbparts_mcp.search.spec_filter import SpecFilter, connector_value
from pcbparts_mcp.search.spec_sort import SpecSort
from pcbparts_mcp.smart_parser import parse_smart_query
from pcbparts_mcp.smart_parser.semantic import extract_semantic_descriptors

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from build_database import extract_numeric_columns  # noqa: E402

CENTER = "Frequency - Center"


async def search(query=None, **kwargs):
    result = await server.jlc_search(query=query, limit=kwargs.pop("limit", 50), **kwargs)
    assert "error" not in result, result.get("error")
    return result


def centres(part):
    return [parse_frequency(item) for item in part["specs"][CENTER].split("、")]


# --- centre frequencies -----------------------------------------------------------------------------

def _window(value, low, high):
    filters = [SpecFilter(CENTER, ">=", low), SpecFilter(CENTER, "<=", high)]
    _, _, metadata, ignored = build_spec_filter_clauses(filters)
    assert not ignored
    return _passes_post_filters({CENTER: value}, None, metadata)


def test_centre_frequency_lists_and_windows():
    # a multi-band GNSS filter is in the L1 window through one of its centres
    assert _window("1.5611GHz、1.57542GHz、1.602GHz", "1.57GHz", "1.58GHz")
    # a bound has no slack: 1.56GHz is outside 1.57-1.58GHz, 1.583GHz too
    assert not _window("1.56GHz", "1.57GHz", "1.58GHz")
    assert not _window("1.583GHz", "1.57GHz", "1.58GHz")
    # both bounds hold for the same listed centre
    assert not _window("100MHz、200MHz", "140MHz", "180MHz")
    assert _window("159.0125MHz", "140MHz", "180MHz")
    assert not _window("-", "140MHz", "180MHz")


@pytest.mark.parametrize("listed, wanted, passes", [
    ("428MHz", "433.92MHz", False), ("440MHz", "433.92MHz", False), ("433.92MHz", "433.92MHz", True),
    ("869MHz", "868MHz", True), ("37.9kHz", "38kHz", True), ("40kHz", "38kHz", False), ("450kHz", "455kHz", False),
    ("1.575GHz", "1575.42MHz", True), ("1.58GHz", "1575.42MHz", True), ("1.583GHz", "1575.42MHz", True)])
def test_centre_frequency_equals_allows_one_percent(listed, wanted, passes):
    # not the band-style 5% of a Frequency filter: 433.92MHz isn't 428MHz, 40kHz isn't a 38kHz receiver
    assert _range_passes(listed, parse_frequency, "=", parse_frequency(wanted)) is passes


async def test_saw_filter_centre_frequency_range():
    """The reporter's call: a range on Frequency - Center was ignored as text."""
    result = await search(subcategory_id=3255, spec_filters=[
        {"name": CENTER, "op": ">=", "value": "140MHz"}, {"name": CENTER, "op": "<=", "value": "180MHz"}], limit=20)
    assert not result.get("ignored_filters")
    if not result["total"]:
        pytest.skip("no SAW filter between 140 and 180 MHz is stocked")
    for part in result["results"]:
        assert any(140e6 <= f <= 180e6 for f in centres(part) if f), part["specs"][CENTER]


async def test_saw_filter_query_finds_the_part_type():
    """The reporter's call: "SAW filter" matched no part type and 162MHz went to Frequency."""
    result = await search("SAW filter 162MHz", limit=10)
    assert result["parsed"]["subcategory"] == "saw filters"
    assert result["parsed"]["adjusted_filters"] == [{
        "filter": "Frequency = 162MHz", "now": f"{CENTER} = 162MHz",
        "reason": "few or none of these parts list Frequency"}]
    if not result["total"]:
        pytest.skip("no SAW filter near 162 MHz is stocked")
    assert result["filters_applied"]["subcategory_resolved"] == "SAW Filters"
    assert result["filters_applied"]["spec_filters"] == [{"name": CENTER, "op": "=", "value": "162MHz"}]
    assert "hint" not in result
    for part in result["results"]:
        assert any(f and abs(f - 162e6) <= 162e6 * 0.01 for f in centres(part))


@pytest.mark.parametrize("query, subcategory", [
    ("ceramic filter 455kHz", "Ceramic Filters"), ("crystal filter 21.4MHz", "Crystal Filters"),
    ("IR receiver 38kHz", "Infrared Remote Receiver (IRM)")])
async def test_filter_and_receiver_part_types_use_the_centre(query, subcategory):
    result = await search(query, limit=20)
    assert result["filters_applied"]["subcategory_resolved"] == subcategory
    [spec] = result["filters_applied"]["spec_filters"]
    assert spec["name"] == CENTER
    target = parse_frequency(spec["value"])
    for part in result["results"]:
        assert any(f and abs(f - target) <= target * 0.01 for f in centres(part))


def test_crystals_keep_frequency():
    parsed = parse_smart_query("crystal 16MHz 3225")
    assert parsed.subcategory == "crystals"
    assert [(f.name, f.value) for f in parsed.spec_filters] == [("Frequency", "16MHz")]


# --- shield cans --------------------------------------------------------------------------------------

@pytest.mark.parametrize("query", ["RF shield cover shielding can", "shield can", "shielding can", "RF shield",
                                   "shielding cover", "EMI shield", "shield frame", "RF shield can", "shielded can"])
def test_shield_words_are_a_part_type_not_can_bus(query):
    parsed = parse_smart_query(query)
    assert parsed.subcategory == "fields"
    assert not parsed.spec_filters
    assert parsed.remaining_text == ""


def test_can_after_shield_is_not_the_bus():
    assert extract_semantic_descriptors("ESP32 shield can")[0] == []
    assert extract_semantic_descriptors("shielding can")[0] == []
    assert extract_semantic_descriptors("shielded can")[0] == []
    for query in ("CAN bus MCU", "arduino shield CAN bus", "shield CAN interface"):
        [can] = extract_semantic_descriptors(query)[0]
        assert (can.spec_name, can.value) == ("Interface", "CAN")


@pytest.mark.parametrize("query, subcategory", [
    ("shield CAN interface MCU", "microcontrollers (mcu/mpu/soc)"), ("shield CAN MCU", "microcontrollers (mcu/mpu/soc)"),
    ("arduino shield CAN bus", None), ("shield CAN FD transceiver", None), ("CAN controller shield can", None)])
def test_shield_beside_can_bus_words_is_the_bus(query, subcategory):
    # the bus words are judged on the whole query, though "MCU" is taken out as the part type first
    parsed = parse_smart_query(query)
    assert parsed.subcategory == subcategory
    assert ("Interface", "CAN") in [(f.name, f.value) for f in parsed.spec_filters]
    assert "can" not in parsed.remaining_text.lower().split()


@pytest.mark.parametrize("query", ["shield can for 2.4GHz module", "shielding can module"])
def test_module_alone_keeps_the_shield_can(query):
    parsed = parse_smart_query(query)
    assert parsed.subcategory == "fields"
    assert not any(f.name == "Interface" for f in parsed.spec_filters)


@pytest.mark.parametrize("query", ["photodiode ir receiver", "IR receiver photodiodes", "photo diode",
                                   "photo-diode IR receiver", "IR receiver photo diodes"])
def test_photodiode_spellings(query):
    assert parse_smart_query(query).subcategory == "photodiodes"


def test_photodiode_ir_receiver_is_a_photodiode():
    assert parse_smart_query("photodiode ir receiver").subcategory == "photodiodes"
    assert parse_smart_query("IR receiver phototransistor").subcategory == "phototransistors"
    assert parse_smart_query("IR receiver 38kHz").subcategory == "infrared remote receiver (irm)"


async def test_shield_can_query():
    """The reporter's call: Interface = CAN and no results."""
    result = await search("RF shield cover shielding can", match_all_terms=False, limit=15)
    assert not result["filters_applied"]["spec_filters"]
    assert result["filters_applied"]["subcategory_resolved"] == "Fields"
    if not result["total"]:
        pytest.skip("no shield can is stocked")
    assert {part["subcategory"] for part in result["results"]} == {"Fields"}


# --- LDO output noise ---------------------------------------------------------------------------------

@pytest.mark.parametrize("text, volts", [
    ("30uVrms", 30e-6), ("40uV", 40e-6), ("10uVRMS", 10e-6), ("0.05mVrms", 50e-6), ("30uVrms、20uVrms", 30e-6),
    ("13.2uVrms、13.2uVpp", 13.2e-6), ("15μVRMS@f=10Hz to100KHz, (VOUT=3.3V), COUT=1μF", 15e-6),
    ("100uVpp", None), ("45mVpp", None), ("260nV", None), ("50mV", None), ("0.003%Vout", None), ("-", None)])
def test_noise_forms(text, volts):
    value = parse_noise_vrms(text)
    assert value == volts if volts is None else math.isclose(value, volts)


@pytest.mark.parametrize("text, volts", [
    ("0.05mV", 50e-6), ("500nV", 500e-9), ("50uV", 50e-6), ("50µVrms", 50e-6), ("0.05mVrms", 50e-6),
    ("0.00005", 50e-6), ("5e-5", 50e-6), ("0.00005V", 50e-6), ("50uVpp", None), ("0.003%Vout", None)])
def test_noise_filter_values(text, volts):
    value = parse_noise_filter(text)
    assert value == volts if volts is None else math.isclose(value, volts)


@pytest.mark.parametrize("vout, kind, volts", [
    ("3.3V", "Fixed", 99e-6), ("1.2V", "Fixed", 36e-6), ("-5V", "Fixed", 150e-6), ("1.25V~13.8V", "Adjustable", None),
    ("1.25V", "Adjustable", None), ("3.3V、1.8V", "Fixed", None), ("-", "Fixed", None), (None, None, None)])
def test_noise_share_of_output(vout, kind, volts):
    value = output_noise_vrms("0.003%Vout", vout, kind)
    assert value == volts if volts is None else math.isclose(value, volts)


def test_build_fills_the_noise_column():
    attrs = [["Output Voltage", "3.3V"], ["Output Type", "Fixed"], ["Noise", "0.003%Vout"]]
    assert math.isclose(extract_numeric_columns(attrs)["noise_v"], 99e-6)
    assert math.isclose(extract_numeric_columns([["Noise", "30uVrms"]])["noise_v"], 30e-6)
    assert extract_numeric_columns([["Noise", "100uVpp"]])["noise_v"] is None
    assert "noise_v" not in extract_numeric_columns([["Output Voltage", "3.3V"]])


def test_noise_sort_names():
    for name in ("Noise", "Output Noise", "output noise voltage"):
        assert SpecSort.parse(name).spec.label == "Noise"
    spec = SpecSort.parse("Noise")
    assert spec.value_text({"Noise": "0.003%Vout", "Output Voltage": "3.3V", "Output Type": "Fixed"}) == \
        "0.003%Vout (99uVrms at 3.3V)"
    assert spec.value_text({"Noise": "0.003%Vout", "Output Voltage": "1.25V~13.8V", "Output Type": "Adjustable"}) is None
    assert spec.value_text({"Noise": "30uVrms"}) == "30uVrms"
    assert spec.value_text({"Noise": "100uVpp"}) is None


def _noise(part):
    specs = part["specs"]
    return output_noise_vrms(specs.get("Noise"), specs.get("Output Voltage"), specs.get("Output Type"))


async def test_ldo_noise_sort():
    """The reporter's call (subcategory by its alias): sort_spec "Output Noise" was unsupported."""
    result = await search(subcategory_name="LDO", spec_filters=[
        {"name": "Vout", "op": "=", "value": "3.3V"}, {"name": "Output Current", "op": ">=", "value": "0.15A"}],
        sort_by="spec", sort_spec="Output Noise", limit=50)
    assert result["sort"]["spec"] == "Noise"
    noise = [_noise(part) for part in result["results"]]
    listed = [n for n in noise if n is not None]
    if not listed:
        pytest.skip("no 3.3V LDO lists its noise")
    assert listed == sorted(listed)
    assert noise[:len(listed)] == listed  # parts without a figure come last
    for part, value in zip(result["results"], noise):
        assert (part["sort_value"] is None) == (value is None)


async def test_ldo_noise_filter():
    result = await search(subcategory_name="LDO", spec_filters=[
        {"name": "Vout", "op": "=", "value": "3.3V"}, {"name": "Noise", "op": "<=", "value": "99uVrms"}], limit=100)
    assert not result.get("ignored_filters")
    if not result["total"]:
        pytest.skip("no 3.3V LDO lists noise of 99uVrms or less")
    for part in result["results"]:
        assert _noise(part) <= 99e-6 * (1 + 1e-9)
    for value in ("0.099mV", "99000nV"):
        same = await search(subcategory_name="LDO", spec_filters=[
            {"name": "Vout", "op": "=", "value": "3.3V"}, {"name": "Noise", "op": "<=", "value": value}], limit=100)
        assert not same.get("ignored_filters") and same["total"] == result["total"]
    unread = await search(subcategory_name="LDO", spec_filters=[{"name": "Noise", "op": "<=", "value": "50uVpp"}], limit=1)
    assert unread["ignored_filters"] == [{"filter": "Noise <= 50uVpp", "reason": "couldn't read '50uVpp' as a value for Noise"}]


# --- pin counts in alternatives -----------------------------------------------------------------------

@pytest.mark.parametrize("spec, a, b", [("Number of Pins", "6", "6P"), ("Pins Structure", "1x6P", "6P"),
                                        ("Number of Contacts", "6", "6P")])
def test_pin_counts_without_p_match(spec, a, b):
    # C56347841 (LAILAN LAIL-6P1.0-SH-WT) lists Number of Pins "6" where others write "6P"
    assert _compare_values(a, b, spec) is True


# --- explicit pin counts in jlc_search ----------------------------------------------------------------

def test_explicit_counts_read_as_parsed_ones():
    clauses, params, _, ignored = build_spec_filter_clauses(
        [SpecFilter("Number of Pins", "=", "6P"), SpecFilter("Pitch", "=", "1mm")], connector_columns=True)
    assert clauses == ["AND num_pins = ?", "AND pitch_mm = ?"] and params == [6.0, 1.0] and not ignored
    # a value connector_value can't read stays a text match
    clauses, params, _, _ = build_spec_filter_clauses([SpecFilter("Number of Pins", "=", "2x5P")], connector_columns=True)
    assert "num_pins" not in clauses[0]


@pytest.mark.parametrize("value", ["6P", "6", "6p", "6Pin"])
async def test_explicit_pin_count_matches_with_or_without_p(value):
    result = await search(subcategory_id=2132, spec_filters=[
        {"name": "Number of Pins", "op": "=", "value": value}, {"name": "Pitch", "op": "=", "value": "1mm"}], limit=100)
    assert not result.get("ignored_filters")
    if not result["total"]:
        pytest.skip("no 6-pin 1mm wire-to-board connector is stocked")
    assert {connector_value("Number of Pins", part["specs"]["Number of Pins"]) for part in result["results"]} == {6}
    reference = await search(subcategory_id=2132, spec_filters=[
        {"name": "Number of Pins", "op": "=", "value": "6P"}, {"name": "Pitch", "op": "=", "value": "1mm"}], limit=100)
    assert result["total"] == reference["total"]


async def test_explicit_pin_count_leaves_out_composites():
    result = await search(subcategory_id=2132, spec_filters=[{"name": "Number of Pins", "op": "=", "value": "2P"}],
                          min_stock=0, limit=100)
    assert result["total"]
    assert all("Missing" not in part["specs"]["Number of Pins"] for part in result["results"])


@pytest.mark.parametrize("vout, limit", [("1.8V", "54uV"), ("2.5V", "75uV"), ("5V", "150uV")])
def test_share_of_output_sits_on_its_bound(vout, limit):
    # 0.003% x 1.8V is 5.4000000000000005e-05 unrounded: a "<= 54uV" filter left those parts out
    assert output_noise_vrms("0.003%Vout", vout, "Fixed") <= parse_noise_filter(limit)
    assert output_noise_vrms("0.003%Vout", vout, "Fixed") >= parse_noise_filter(limit)


@pytest.mark.parametrize("vout, limit", [("1.8V", "54uV"), ("2.5V", "75uV"), ("5V", "150uV")])
async def test_noise_bound_keeps_parts_on_it(vout, limit):
    share = [{"name": "Vout", "op": "=", "value": vout}, {"name": "Noise", "op": "=", "value": "0.003%Vout"}]
    listed = []
    for offset in (0, 100, 200):
        page = await search(subcategory_name="LDO", spec_filters=share, limit=100, offset=offset)
        listed += [p for p in page["results"] if _noise(p) is not None]  # fixed outputs only
    if not listed:
        pytest.skip(f"no fixed {vout} LDO lists 0.003%Vout")
    for op in ("<=", ">="):
        bound = await search(subcategory_name="LDO", limit=1,
                             spec_filters=[*share, {"name": "Noise", "op": op, "value": limit}])
        assert bound["total"] == len(listed)


async def test_unitless_noise_is_volts():
    volts = await search(subcategory_name="LDO", spec_filters=[{"name": "Noise", "op": "<=", "value": "0.00005"}], limit=1)
    micro = await search(subcategory_name="LDO", spec_filters=[{"name": "Noise", "op": "<=", "value": "50uV"}], limit=1)
    assert not volts.get("ignored_filters") and volts["total"] == micro["total"] > 0
