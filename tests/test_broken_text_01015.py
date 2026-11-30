"""0.10.15: half an emoji in an upstream reply (JSON's "\\ud83d", an unpaired surrogate) is text Python
holds but nothing can send or store: one in a part's description failed the whole daily scrape, every
day until JLCPCB fixed it, and one in a live reply failed the tool call. It is read as U+FFFD, where
each reply is parsed. No network."""

import json
from pathlib import Path
import sqlite3
import sys
from contextlib import closing
from types import SimpleNamespace

import httpx
import pytest
from fastmcp import Client

import pcbparts_mcp.server as server
from pcbparts_mcp import cse, digikey
from pcbparts_mcp.catalog_files import read_catalog
from pcbparts_mcp.client import JLCPCBClient
from pcbparts_mcp.digikey import DigiKeyClient
from pcbparts_mcp.mouser import MouserClient
from pcbparts_mcp.pinout import parse_easyeda_footprint, parse_easyeda_pins
from pcbparts_mcp.text import without_surrogates

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import scrape_components as scrape  # noqa: E402
from build_database import build_database  # noqa: E402
from search_baseline import offline  # noqa: E402

BAD, READ = "half \ud83d emoji", "half � emoji"
ITEM = {"componentCode": "C1", "componentModelEn": BAD, "componentBrandEn": BAD, "componentSpecificationEn": BAD,
        "stockCount": 50, "componentLibraryType": "base", "componentPrices": [{"startNumber": 1, "productPrice": 0.1}],
        "describe": BAD, "attributes": [{"attribute_name_en": BAD, "attribute_value_name": BAD}],
        "componentProductType": 0, "dataManualUrl": f"https://www.lcsc.com/{BAD}.pdf"}


class Reply:
    """A wafer-like reply."""
    status_code = 200
    retries = rotations = 0
    challenge_type = None
    headers = {}

    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return json.loads(json.dumps(self.payload))  # the escape, as it arrives


class Session:
    def __init__(self, payload):
        self.payload = payload

    async def post(self, *args, **kwargs):
        return Reply(self.payload)

    get = post


def listing(*items):
    return {"code": 200, "data": {"componentPageInfo": {"list": list(items), "total": len(items)},
                                  "sortAndCountVoList": [{"componentSortKeyId": 1, "sortName": BAD, "componentCount": 1,
                                                          "childSortList": [{"componentSortKeyId": 2, "sortName": BAD}]}]}}


def sendable(value):
    json.dumps(value, ensure_ascii=False).encode("utf-8")  # raised UnicodeEncodeError
    return value


class TestScrape:
    async def test_the_scrape_publishes_and_the_database_builds(self, tmp_path):
        subcat = scrape.Subcategory(2, "Power", 1, "Power", "power", 1)
        parts, _ = await scrape.scrape_subcategory(subcat, Session(listing(ITEM)))
        scrape.write_scrape_outputs(tmp_path, [{"id": 1, "name": "Power"}], {"power": parts}, scrape.ScrapeProgress())
        (_, part), = read_catalog(tmp_path / "catalog")
        assert (part["d"], part["m"], part["f"], part["p"], part["a"]) == (READ, READ, READ, READ, [[READ, READ]])
        (tmp_path / "subcategories.json").write_text(json.dumps(
            {"2": {"name": "Power", "category_id": 1, "category_name": "Power"}}), encoding="utf-8")
        build_database(tmp_path, tmp_path / "c.db", verbose=False)
        with closing(sqlite3.connect(tmp_path / "c.db")) as conn:
            assert conn.execute("SELECT description FROM components").fetchall() == [(READ,)]

    async def test_category_names(self):
        categories = await scrape.fetch_categories(Session(listing()))
        assert categories[0]["name"] == READ and categories[0]["subcategories"][0]["name"] == READ


class TestLiveReplies:
    @pytest.fixture
    async def client(self, monkeypatch):
        async def no_footprint(*args, **kwargs):
            return {"has_easyeda_footprint": None, "easyeda_symbol_uuid": None, "easyeda_footprint_uuid": None}

        with offline():
            async with Client(server.mcp) as client:
                live = server._client
                monkeypatch.setattr(live, "check_easyeda_footprint", no_footprint)
                monkeypatch.setattr(live, "_jlcpcb_session", Session(listing({**ITEM, "componentCode": "C99999999"})))
                monkeypatch.setattr(live, "_lcsc_session", Session({"code": 200, "result": None}))
                yield client

    @pytest.mark.parametrize("tool, args", [("jlc_get_part", {"lcsc": "C99999999", "live": True}),
                                            ("jlc_stock_check", {"query": "half"})], ids=["part", "stock"])
    async def test_tool_call_answers(self, client, tool, args):
        reply = await client.call_tool(tool, args, raise_on_error=False)
        assert not reply.is_error and READ in json.dumps(reply.structured_content, ensure_ascii=False)

    async def test_lcsc_product(self, monkeypatch):
        client = JLCPCBClient()
        monkeypatch.setattr(client, "_lcsc_session", Session({"code": 200, "result": {
            "productCode": "C1", "pdfUrl": None, "paramVOList": [{"paramNameEn": BAD, "paramValueEn": BAD}]}}))
        assert sendable(await client.lcsc_product("C1"))["paramVOList"] == [{"paramNameEn": READ, "paramValueEn": READ}]

    async def test_easyeda_component(self, monkeypatch):
        client = JLCPCBClient()
        monkeypatch.setattr(client, "_get_easyeda_session", lambda: Session(
            {"success": True, "result": {"title": BAD, "dataStr": {"shape": []}}}))
        assert sendable(await client.get_easyeda_component("a" * 32))["title"] == READ

    async def test_easyeda_footprint_check(self, monkeypatch):
        client = JLCPCBClient()
        monkeypatch.setattr(client, "_easyeda_products_session", Session(
            {"success": True, "result": {"uuid": BAD, "packageDetail": {"uuid": BAD}}}))
        info = sendable(await client.check_easyeda_footprint("C99999999"))
        assert info["has_easyeda_footprint"] in (True, None) and info["easyeda_symbol_uuid"] in (READ, None)

    async def test_easyeda_pads(self, monkeypatch):
        client = JLCPCBClient()
        pad = f"PAD~RECT~0~0~4~2~1~~{BAD}~0~~0~g1~0~~Y~0"
        monkeypatch.setattr(client, "_get_easyeda_land_session", lambda: Session(
            {"success": True, "result": {"dataStr": {"head": {}, "shape": [pad]}}}))
        pads, status = await client.footprint_pads("a" * 32)
        assert status == "fetched" and sendable(pads)[0]["number"] == READ


PIN = "P~show~0~1~100~100~180~gge1~0^^100~100^^M100,100h10~#0000FF^^1~110~105~0~{}~start~~~#0000FF^^1~100~100~0~1~end~~~#0000FF"
PAD = "PAD~RECT~0~0~4~2~1~~1~0~~0~g1~0~~Y~0"


class TestEasyEDAText:
    """dataStr can arrive as JSON text of its own, whose escapes are only read when it is parsed."""

    def test_pins(self):
        pins = parse_easyeda_pins({"dataStr": json.dumps({"shape": [PIN.format("\ud83dEN")]})})
        assert sendable(pins)[0]["name"] == "�EN"

    def test_footprint(self):
        parsed = parse_easyeda_footprint({"dataStr": json.dumps(
            {"head": {"c_para": {"package": BAD, "link": BAD}}, "shape": [PAD]})})
        assert sendable(parsed)["name"] == READ and parsed["source_link"] == READ


class TestHelper:
    def test_every_level_and_kind(self):
        value = {BAD: [BAD, (BAD, 1), {"k": BAD}], "n": 1.5, "b": True, "z": None}
        assert without_surrogates(value) == {READ: [READ, (READ, 1), {"k": READ}], "n": 1.5, "b": True, "z": None}

    @pytest.mark.parametrize("value", [{"a": ["10kΩ 制造商 😀", 1]}, "plain", [], {}, None, 3, ("x",)],
                             ids=["text", "ascii", "list", "dict", "null", "number", "tuple"])
    def test_good_values_are_the_same_object(self, value):
        assert without_surrogates(value) is value

    def test_deep_nesting_is_left_alone(self):
        value = BAD
        for _ in range(500):
            value = [value]
        assert without_surrogates(value) is value  # no RecursionError


def http(payload):
    return httpx.Response(200, content=json.dumps(payload).encode("ascii"), headers={"content-type": "application/json"})


class TestDistributors:
    @pytest.mark.parametrize("module", [digikey, cse], ids=["digikey", "cse"])
    def test_reply_object(self, module):
        assert sendable(module._json_object(http({"Products": [{"Description": BAD}]}))) == {
            "Products": [{"Description": READ}]}

    @pytest.mark.parametrize("module", [digikey, cse], ids=["digikey", "cse"])
    @pytest.mark.parametrize("body", [b"", b"[1]", b"<html>", b'"x"'], ids=["empty", "list", "html", "text"])
    def test_not_an_object_as_before(self, module, body):
        assert module._json_object(httpx.Response(200, content=body)) is None

    async def test_digikey_part_through_an_extension(self):
        class Ext:
            unmetered = True

            def can_answer_now(self):
                return True

            async def close(self):
                pass

            async def lookup(self, number, sent=None, charge=None):
                return SimpleNamespace(results=[{"mfr_part_number": number, "manufacturer": BAD}],
                                       statuses=[(number, BAD, "Active", None)])

        client = DigiKeyClient(client_id="id", client_secret="secret")
        client._ext = Ext()
        try:
            found = await client._fetch_ext("TPS54331", "digikey:TPS54331")
            assert sendable(found.reply)["results"][0]["manufacturer"] == READ
            assert all(reading.maker == READ for reading in client._ext_readings([("TPS54331", BAD, "Active", None)], 1.0))
        finally:
            await client.close()

    async def test_mouser_part(self):
        part = {"MouserPartNumber": "595-TPS54331", "ManufacturerPartNumber": "TPS54331", "Manufacturer": BAD, "Description": BAD,
                "PriceBreaks": [], "ProductAttributes": []}
        client = MouserClient("key")
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: http({"Errors": [], "SearchResults": {"NumberOfResult": 1, "Parts": [part]}})))
        try:
            assert READ in json.dumps(sendable(await client.get_part("TPS54331")), ensure_ascii=False)
        finally:
            await client.close()


class TestStoredBeforeTheUpgrade:
    """The stores write with json.dumps (ASCII escapes), so a broken character was stored without an error
    before 0.10.15 cleaned replies; read back, it failed the call (SamacSys searches are kept a year)."""

    def test_cse_search_and_kicad(self, tmp_path):
        from pcbparts_mcp.cse_store import CSEStore
        store = CSEStore(tmp_path / "cse.db")
        try:
            store.put_search("LM358", 0, {"results": [{"manufacturer": BAD}], "total": 1})
            store.put_kicad(1, {"kicad_symbol": BAD, "kicad_footprint": ""})
            assert sendable(store.get_search("LM358", 0))["results"][0]["manufacturer"] == READ
            assert sendable(store.get_kicad(1))["kicad_symbol"] == READ
        finally:
            store.close()

    def test_cse_part_info(self, tmp_path):
        """Read for a quota reply's part details: mark_wanted then failed to encode the broken text."""
        from pcbparts_mcp.cse_store import CSEStore
        store = CSEStore(tmp_path / "cse.db")
        try:
            store.put_search("LM358", 0, {"results": [{"cse_part_id": 7, "manufacturer": BAD}], "total": 1})
            assert sendable(store.part_info(7))["manufacturer"] == READ
        finally:
            store.close()

    def test_distributor_answer(self, tmp_path):
        from pcbparts_mcp.distributor_store import DistributorStore
        store = DistributorStore(tmp_path / "d.db")
        try:
            store.put_answer("mouser", "k", {"results": [{"description": BAD}]}, True)
            answer, _ = store.get_answer("mouser", "k")
            assert sendable(answer)["results"][0]["description"] == READ
        finally:
            store.close()

    def test_easyeda_pads(self):
        from pcbparts_mcp.easyeda_store import pack_pads, unpack_pads
        assert sendable(unpack_pads(pack_pads([{"number": BAD, "x": 0.0, "y": 0.0}])))[0]["number"] == READ


class TestScripts:
    def test_sensor_source_file_is_written_whole(self, tmp_path):
        """One such character in a scraped page left the source's file empty, which failed the sensor build."""
        sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
        from scrapers.common import write_source_json
        (tmp_path / "src.json").write_text('{"sensors": [], "stats": {}}', encoding="utf-8")
        write_source_json("src", "https://example.com", [{"id": "s1", "name": BAD}], {"sensor_count": 1}, tmp_path)
        written = json.loads((tmp_path / "src.json").read_text(encoding="utf-8"))
        assert written["sensors"][0]["name"] == READ and not list(tmp_path.glob("*.partial"))

    def test_a_failed_sensor_write_leaves_the_old_file(self, tmp_path, monkeypatch):
        sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
        from scrapers.common import write_source_json
        old = '{"sensors": [], "stats": {}}'
        (tmp_path / "src.json").write_text(old, encoding="utf-8")
        monkeypatch.setattr(Path, "replace", lambda self, target: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError):
            write_source_json("src", "https://example.com", [{"id": "s1", "name": "x"}], {"sensor_count": 1}, tmp_path)
        assert (tmp_path / "src.json").read_text(encoding="utf-8") == old and not list(tmp_path.glob("*.partial"))

    async def test_pads_script(self):
        import build_easyeda_pads as script
        pad = f"PAD~RECT~0~0~4~2~1~~{BAD}~0~~0~g1~0~~Y~0"
        packed = await script.fetch_pads(Session({"success": True, "result": {"dataStr": {"head": {}, "shape": [pad]}}}),
                                         "a" * 32)
        assert READ in json.loads(packed)[0][0]
        packed.encode("utf-8")
