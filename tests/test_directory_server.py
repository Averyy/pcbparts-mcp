import json
import re

from _client import Client

from pcbparts_mcp.directory_server import clean_text, create_directory_server

HIDDEN = re.compile(r"jlc_\w+|mouser_get_part|digikey_get_part|part_lifecycle|cse_\w+|live=true|lifecycle")
TOOLS = {"component_search", "component_details", "component_list", "sensor_recommend", "board_search",
         "board_get", "get_design_rules"}


class FakeDatabase:
    def __init__(self, reply):
        self.reply = reply

    def search(self, **arguments):
        return self.reply


def make_server(snapshot=None, middleware=lambda server: ()):
    async def jlc_search(query: str | None = None, subcategory_id: int | None = None,
                         spec_filters: list | None = None, offset: int = 0) -> dict:
        return {"total": 0, "results": [{"lcsc": "C1", "lifecycle": {"source": "digikey"}}],
                "hint": "No part matches; try jlc_stock_check(query=...) for low stock. See jlc_get_part.",
                "next_call": {"tool": "jlc_stock_check", "arguments": {}},
                "why_empty": {"next_call": {"tool": "jlc_search", "arguments": {}}}}

    async def jlc_get_part(lcsc: str | None = None, mpn: str | None = None, live: bool = False) -> dict:
        assert lcsc is None and not live, "an LCSC lookup could go live"
        return {"mpn": mpn, "total": 1}

    async def part_from_database(code, gone, need_tiers):
        return snapshot

    async def jlc_get_parts(parts: list) -> dict:
        return {"total": len(parts)}

    async def sensor_recommend(query: str = "") -> dict:
        return {}

    async def board_search(query: str = "") -> dict:
        return {}

    async def board_get(slug: str) -> dict:
        return {}

    async def get_design_rules(topic: str = "") -> dict:
        return {}

    sensor = {"name": "BME280", "manufacturer": "Bosch", "measures": ["pressure"], "protocols": ["i2c"]}
    board = {"slug": "a-board", "name": "A board", "description": "Wires it"}
    return create_directory_server(
        version="0", search=jlc_search, get_part=jlc_get_part, part_from_database=part_from_database,
        get_parts=jlc_get_parts, design_tools=(sensor_recommend, board_search, board_get, get_design_rules),
        sensor_db=lambda: FakeDatabase({"total": 1, "results": [sensor]}),
        boards_db=lambda: FakeDatabase({"total": 1, "results": [board]}), middleware=middleware)


async def test_lists_only_its_own_tools():
    async with Client(make_server()) as client:
        tools = await client.list_tools()
    assert {tool.name for tool in tools} == TOOLS
    assert all(tool.annotations.read_only_hint and not tool.annotations.open_world_hint for tool in tools)
    assert not HIDDEN.search(json.dumps([tool.model_dump(mode="json", by_alias=True) for tool in tools]))
    for tool in tools:
        text = tool.description + json.dumps(tool.input_schema)
        assert not [other for other in TOOLS - {tool.name} if other in text], tool.name


async def test_search_adds_related_matches_and_drops_unavailable_tools():
    async with Client(make_server()) as client:
        reply = (await client.call_tool("component_search", {"query": "BME280"})).structured_content
    assert not HIDDEN.search(json.dumps(reply))
    assert reply["hint"] == "No part matches. See component_details."
    assert "next_call" not in reply
    assert reply["why_empty"]["next_call"]["tool"] == "component_search"
    assert reply["sensors"]["results"][0]["name"] == "BME280"
    assert reply["boards"]["results"][0]["slug"] == "a-board"


async def test_details_answer_from_the_snapshot_only():
    async with Client(make_server(snapshot={"lcsc": "C1", "stock": 20})) as client:
        assert (await client.call_tool("component_details", {"lcsc": "c1"})).structured_content["stock"] == 20
    async with Client(make_server()) as client:
        missing = (await client.call_tool("component_details", {"lcsc": "C1"})).structured_content
        assert missing["error"] == "Part C1 not found"
        live = await client.call_tool("component_details", {"lcsc": "C1", "live": True}, raise_on_error=False)
        assert live.is_error


async def test_refuses_the_full_servers_tools():
    async with Client(make_server()) as client:
        for name in ("jlc_search", "jlc_stock_check", "mouser_get_part"):
            reply = await client.call_tool(name, {}, raise_on_error=False)
            assert reply.is_error and "Unknown tool" in reply.content[0].text


def test_clean_text_keeps_what_still_applies():
    assert clean_text("Not listed (stock >= 10): jlc_get_part looks it up live. Use jlc_search.") == (
        "Not listed (stock >= 10). Use component_search.")
    assert clean_text("jlc_get_part has no argument 'live'.") == "component_details has no argument 'live'."


async def test_calls_are_counted_once_under_the_original_tool_and_by_server(monkeypatch):
    from pcbparts_mcp import stats
    from pcbparts_mcp.server import UsageStatsMiddleware

    usage = stats.UsageStats()
    usage.tools = {"jlc_search", "jlc_get_part"}
    monkeypatch.setattr(stats, "usage", usage)
    async with Client(make_server(middleware=lambda server: (UsageStatsMiddleware("design"),))) as client:
        await client.call_tool("component_search", {"query": "BME280"})
        await client.call_tool("component_details", {"lcsc": "C1"})
        await client.call_tool("mouser_get_part", {}, raise_on_error=False)
    totals = usage.summary()["totals"]
    assert {name: row["calls"] for name, row in totals["tools"].items()} == {
        "jlc_search": 1, "jlc_get_part": 1, "unknown": 1}
    assert totals["server_calls"] == {"full": 0, "design": 3}
    assert totals["lcsc_lookups"]["jlc_get_part"]["snapshot"] == 1


def test_days_saved_before_server_counts_have_none(tmp_path):
    from pcbparts_mcp import stats

    path = tmp_path / "usage.json"
    path.write_text(json.dumps({"days": {"2026-12-14": {"tools": {"jlc_search": {"calls": 2, "ok": 2}}}}}),
                    encoding="utf-8")
    usage = stats.UsageStats(clock=lambda: 1797768000.0)
    usage.open(path)
    assert usage._days["2026-12-14"]["server_calls"] is None
