"""0.10.15: a subcategory name with its words in another order resolves ("Linear Voltage Regulators
(LDO)"), and a plural name follows its singular's alias ("ceramic capacitors" = SMD MLCCs)."""

import pytest
from fastmcp import Client

from pcbparts_mcp import server
from pcbparts_mcp.subcategory_aliases import resolve_subcategory_name

LDO = "voltage regulators - linear, low drop out (ldo) regulators"
SMD_MLCC = "multilayer ceramic capacitors mlcc - smd/smt"
NAMES = {LDO: 1, "contact voltage regulators": 2, SMD_MLCC: 3, "through hole ceramic capacitors": 4,
         "multilayer ceramic capacitors mlcc - leaded": 5, "widgets": 6, "widget gadgets": 7,
         "fuse holders": 8, "chip resistor - surface mount": 9}
ALIASES = {"ceramic capacitor": SMD_MLCC, "multilayer ceramic capacitor": SMD_MLCC, "widget": "widget gadgets"}


NAMES_WORDS = {**NAMES, "wire to board connector": 10, "board-to-board and backplane connector": 11,
               "silicon carbide field effect transistor (mosfet)": 12, "mosfets": 13, "trimmers, variable capacitors": 14,
               "potentiometers, variable resistors": 15, "timers / counters": 16, "555 timers / counters": 17}


@pytest.mark.parametrize("name", ["Connectors Wire To Board", "Connector, Wire to Board", "board wire to connectors"])
def test_the_same_words_in_any_order(name):
    assert resolve_subcategory_name(name, NAMES_WORDS, ALIASES) == 10


def test_any_order_plurals_and_filler_words():
    assert resolve_subcategory_name("Holders for Fuses", NAMES, ALIASES) == 8


@pytest.mark.parametrize("name", ["Board to Board Connectors", "MOSFET Transistors", "Field Effect Transistors",
                                  "Linear Switching Regulators", "Regulators Linear", "Regulatorz"])
def test_more_or_fewer_words_are_not_a_match(name):
    """0.10.15 before release: a name's words merely contained in a longer name resolved to the shortest such
    name, often another part type ("MOSFET Transistors" was only silicon carbide FETs)."""
    assert resolve_subcategory_name(name, NAMES_WORDS, ALIASES) is None


def test_two_names_with_the_same_words_are_not_a_match():
    names = {"connector wire to board": 1, "board to wire connector": 2}
    assert resolve_subcategory_name("wire board to connector", names, {}) is None


@pytest.mark.parametrize(("name", "expected"), [("Timers", 16), ("Trimmers", 14)])
def test_a_name_starting_with_the_plural_beats_an_alias_elsewhere(name, expected):
    aliases = {"timer": "555 timers / counters", "trimmer": "potentiometers, variable resistors"}
    assert resolve_subcategory_name(name, NAMES_WORDS, aliases) == expected


@pytest.mark.parametrize("name", ["Linear Voltage Regulators (LDO)", "LDO Voltage Regulators", "LDO regulators",
                                  "Low Dropout Regulators", "Linear Voltage Regulators"])
def test_the_real_aliases_take_ldo_names(name):
    assert resolve_subcategory_name(name, NAMES) == 1


@pytest.mark.parametrize("name", ["Resistors Chip", "Resistor Chip"])
def test_the_real_aliases_take_chip_resistor_names(name):
    assert resolve_subcategory_name(name, NAMES) == 9


@pytest.mark.parametrize(("name", "expected"), [
    ("Ceramic Capacitors", 3), ("ceramic capacitor", 3),
    ("Multilayer Ceramic Capacitors", 3), ("multilayer ceramic capacitor", 3)])
def test_a_plural_follows_its_singulars_alias(name, expected):
    assert resolve_subcategory_name(name, NAMES, ALIASES) == expected


def test_an_exact_name_still_wins_over_a_plural_alias():
    assert resolve_subcategory_name("Widgets", NAMES, ALIASES) == 6


def test_the_real_aliases_send_plurals_where_singulars_go():
    from pcbparts_mcp.subcategory_aliases import SUBCATEGORY_ALIASES
    names = {SMD_MLCC: 3, "through hole ceramic capacitors": 4, "multilayer ceramic capacitors mlcc - leaded": 5}
    assert SUBCATEGORY_ALIASES["ceramic capacitor"] == SMD_MLCC
    assert resolve_subcategory_name("Ceramic Capacitors", names) == 3
    assert resolve_subcategory_name("Multilayer Ceramic Capacitors", names) == 3


async def test_the_reporters_ldo_name_searches_ldos():
    async with Client(server.mcp) as client:
        reply = (await client.call_tool("jlc_search", {
            "subcategory_name": "Linear Voltage Regulators (LDO)", "sort_by": "spec", "sort_spec": "Noise",
            "limit": 3}, raise_on_error=False)).structured_content or {}
    assert "error" not in reply, reply.get("error")
    results = reply.get("results") or []
    if not results:
        pytest.skip("no LDO in the snapshot")
    assert all("LDO" in (part.get("subcategory") or "") for part in results)


def _catalog_names():
    from pcbparts_mcp.db import get_db
    db = get_db()
    db._ensure_db()
    return db._subcategory_name_to_id


@pytest.mark.parametrize("name", ["Board to Board Connectors", "MOSFET Transistors", "MOSFET Transistor",
                                  "Field Effect Transistors", "Capacitors Electrolytic", "Capacitors Ceramic", "Power ICs",
                                  "Circuit Protection", "Serial Memory", "USB Cables", "Diode Rectifiers", "Pin Connectors",
                                  "Wires and cables"])
def test_real_names_that_were_errors_stay_errors(name):
    """The second review of 0.10.15 (with the real catalog's names): each was an error with similar
    names in 0.10.14 and went silently to another part type, several with no parts at all. A
    subcategory JLCPCB adds later whose name holds the whole name would be a fair answer."""
    names = _catalog_names()
    found = resolve_subcategory_name(name, names)
    assert found is None or name.lower() in {v: k for k, v in names.items()}[found]


@pytest.mark.parametrize(("name", "expected"), [
    ("Timers", "timers / counters"), ("Trimmers", "trimmers, variable capacitors"),
    ("Linear Voltage Regulators (LDO)", LDO), ("Resistors Chip", "chip resistor - surface mount"),
    ("ceramic capacitors", SMD_MLCC), ("Multilayer Ceramic Capacitors", SMD_MLCC), ("male headers", "pin headers"),
    # "motor driver" names a family (SUBCATEGORY_GROUPS): its alias is a 10-part member, so the plural
    # keeps 0.10.14's brushed DC motor drivers
    ("Motor Drivers", "brushed dc motor drivers"), ("ADCs", "analog to digital converters (adc)"),
    ("FPGAs", "programmable logic device (cplds/fpgas)")],
    ids=["timers", "trimmers", "ldo", "chip_r", "mlcc", "mlcc2", "headers", "motor", "adcs", "fpgas"])
def test_real_names(name, expected):
    names = _catalog_names()
    if expected not in names:
        pytest.skip(f"the catalog has no {expected!r}")
    assert resolve_subcategory_name(name, names) == names[expected]


def test_name_only_aliases_arent_query_keywords():
    """Opus review: alias keys are also query keywords, so "fpga config prom" became an FPGA search."""
    from pcbparts_mcp.smart_parser import parse_smart_query
    from pcbparts_mcp.subcategory_aliases import NAME_ONLY_ALIASES, SUBCATEGORY_ALIASES
    assert not set(NAME_ONLY_ALIASES) & set(SUBCATEGORY_ALIASES)
    for query in ("fpga config prom", "fpga configuration memory", "adcs spi", "low dropout regulator 3.3V 1A"):
        assert parse_smart_query(query).subcategory != "programmable logic device (cplds/fpgas)", query
    assert parse_smart_query("fpga config prom").subcategory is None
