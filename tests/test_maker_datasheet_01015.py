"""0.10.15: jlc_get_part's snapshot reply gives the maker's datasheet link (maker_datasheet) where JLCPCB
lists one beside its own copy, which can be an old revision (TPS54331 C9865: TI's 2008 one, EN max 5 V
where the 2023 one says 6 V). Kept by the scrape, refreshed weekly like the prices. No network."""

import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import write_catalog_category
from wafer import RateLimited

import pcbparts_mcp.server as server
from pcbparts_mcp.catalog_files import (
    PRICE_TIERS_FILE, read_catalog, write_catalog, write_price_tiers, write_sold_out,
)
from pcbparts_mcp.client import JLCPCBClient
from pcbparts_mcp.datasheet_links import MAX_STORED_LINK, listed_link, stored_maker_datasheet
from pcbparts_mcp.db import ComponentDatabase
from pcbparts_mcp.easyeda_store import FootprintAnswer

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import scrape_components as scrape  # noqa: E402
from build_database import build_database  # noqa: E402
from search_baseline import offline  # noqa: E402

TI = "https://www.ti.com/lit/gpn/tps54331"
MOLEX = "https://www.molex.com/content/dam/molex/en-us/salesdrawingpdf/470/47053/470531000_sd.pdf?inline"
COPY = "https://jlc-prod-smt.oss-eu-central-1.aliyuncs.com/smtDataManualFile/1-C9865.pdf?x-oss-expires=1800"


class TestWhatIsKept:
    @pytest.mark.parametrize("listed,link", [
        ("https://www.ti.com/cn/lit/gpn/tps54331", TI),
        ("https://www.ti.com.cn/cn/lit/ds/symlink/tps54331.pdf?ts=1795971457008",
         "https://www.ti.com/lit/ds/symlink/tps54331.pdf"),
        (MOLEX + "\\", MOLEX)], ids=["gpn", "symlink", "molex"])
    @pytest.mark.parametrize("field", ["dataManualOfficialLink", "dataManualUrl"], ids=["official", "url"])
    def test_the_clean_link_beside_a_copy(self, field, listed, link):
        item = {"dataManualFileAccessIdUrl": COPY, field: listed}
        assert stored_maker_datasheet(item) == link
        assert scrape.transform_part({"componentCode": "C1", **item}, 7)["o"] == link

    @pytest.mark.parametrize("item", [
        {"dataManualOfficialLink": TI}, {"dataManualFileAccessIdUrl": "", "dataManualOfficialLink": TI},
        {"dataManualFileAccessIdUrl": COPY}, {"dataManualFileAccessIdUrl": COPY, "dataManualOfficialLink": ["x"]},
        {"dataManualFileAccessIdUrl": COPY, "dataManualOfficialLink": "https://[maker.example/x.pdf"},
        {"dataManualFileAccessIdUrl": COPY, "dataManualOfficialLink": "https://www.lcsc.com/datasheet/C1.pdf"},
        {"dataManualFileAccessIdUrl": COPY, "dataManualOfficialLink": "https://a.example/" + "x" * MAX_STORED_LINK},
        {"dataManualFileAccessIdUrl": COPY, "dataManualOfficialLink": "https://a.example/\ud83d.pdf"},
        {"dataManualFileAccessIdUrl": COPY, "dataManualOfficialLink": "https://a.example/x\ny.pdf"},
        {"dataManualFileAccessIdUrl": COPY, "dataManualOfficialLink": "https://a.example/x\x00.pdf"},
        {"dataManualFileAccessIdUrl": COPY, "dataManualOfficialLink": "https://a.example/x https://b.example/y"},
        {"dataManualFileAccessIdUrl": COPY, "dataManualUrl": "https://jlcpcb.com/api/file/downloadByFileSystemAccessId/85889"},
        {"dataManualFileAccessIdUrl": COPY, "dataManualUrl": COPY},
        {"dataManualFileAccessIdUrl": " ", "dataManualOfficialLink": TI},
        {"dataManualFileAccessIdUrl": [1], "dataManualOfficialLink": TI}],
        ids=["nocopy", "emptycopy", "nolink", "list", "badhost", "lcsc", "long", "surrogate", "newline", "nul", "two",
             "jlcpcb", "storage", "blankcopy", "listcopy"])
    def test_nothing_otherwise(self, item):
        assert stored_maker_datasheet(item) is None
        assert "o" not in scrape.transform_part({"componentCode": "C1", **item}, 7)

    def test_an_odd_link_never_stops_the_catalog_being_written(self, tmp_path):
        """Half an emoji in one listing's link raised UnicodeEncodeError and failed the whole scrape."""
        part = scrape.transform_part({"componentCode": "C1", "componentModelEn": "M", "stockCount": 50,
                                      "dataManualFileAccessIdUrl": COPY,
                                      "dataManualOfficialLink": "https://a.example/\ud83d.pdf"}, 2)
        write_catalog(tmp_path, {"power": [part]}, {"C1": None})
        assert [p["l"] for _, p in read_catalog(tmp_path)] == ["C1"]

    @pytest.mark.parametrize("run", ["\\", "%5c", " ", "\\%5C "], ids=["backslash", "encoded", "space", "mixed"])
    def test_long_runs_are_cleaned_in_few_steps(self, run):
        """A regex backtracked over these (20,000 backslashes before another character: 3 s)."""
        steps = []

        class Text(str):
            def strip(self):
                return self

            def rstrip(self, *args):
                steps.append(len(self))
                return Text(str.rstrip(self, *args))

            def __getitem__(self, key):
                return Text(str.__getitem__(self, key))

        assert listed_link(Text("https://a.example/" + run * 20_000 + "x")) == "https://a.example/" + run * 20_000 + "x"
        assert len(steps) == 2  # one look at the end
        assert listed_link("https://a.example/x" + run * 200) == "https://a.example/x"

    def test_the_scraper_loads_without_the_servers_packages(self):
        """The scrape workflow installs wafer alone: an import of client.py (or httpx, fastmcp) there
        would fail every scrape. A new interpreter, with those imports refused."""
        code = ("import sys\n"
                "class Refuse:\n"
                "    def find_spec(self, name, path=None, target=None):\n"
                "        if name.split('.')[0] in ('fastmcp', 'mcp', 'httpx', 'pydantic', 'starlette', 'uvicorn') "
                "or name in ('pcbparts_mcp.client', 'pcbparts_mcp.server'):\n"
                "            raise ImportError('refused: ' + name)\n"
                "sys.meta_path.insert(0, Refuse())\n"
                f"sys.path.insert(0, {str(Path(scrape.__file__).parent)!r})\n"
                "import scrape_components\n")
        ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert ran.returncode == 0, ran.stderr


CATEGORIES = [{"id": 1, "name": "Power"}]
DAY1 = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def row(code, link=None, **fields):
    return {"l": code, "c": 2, "s": 50, "$": 0.1, "t": "b", "d": "regulator", **({"o": link} if link else {}), **fields}


class TestScrape:
    def run(self, root, day, *rows):
        scrape.write_scrape_outputs(root, CATEGORIES, {"power": [dict(r) for r in rows]}, scrape.ScrapeProgress(),
                                    now=DAY1 + timedelta(days=day))
        return {part["l"]: part.get("o") for _, part in read_catalog(root / "catalog")}

    def test_kept_for_a_week_then_refreshed(self, tmp_path):
        assert self.run(tmp_path, 0, row("C1", TI), row("C2"), row("C3", MOLEX)) == {"C1": TI, "C2": None, "C3": MOLEX}
        path = tmp_path / "catalog" / "parts" / "power" / "2.jsonl"
        before = path.read_bytes()
        # The listing's link changes form or is missing: the part files stay byte-identical
        assert self.run(tmp_path, 1, row("C1", TI + "x"), row("C2"), row("C3")) == {"C1": TI, "C2": None, "C3": MOLEX}
        assert path.read_bytes() == before
        assert self.run(tmp_path, 2, row("C1", TI), row("C2", TI), row("C3"))["C2"] == TI  # a new one at once
        assert self.run(tmp_path, 7, row("C1", TI + "x"), row("C2", TI), row("C3")) == {
            "C1": TI + "x", "C2": TI, "C3": None}

    def test_a_part_with_no_datasheet_left_keeps_no_link(self, tmp_path):
        """The reply would say JLCPCB lists no datasheet beside a link from its listing."""
        self.run(tmp_path, 0, row("C1", TI))
        assert self.run(tmp_path, 1, row("C1", n=1)) == {"C1": None}

    @pytest.mark.parametrize("day", [1, 7], ids=["held", "refresh"])
    def test_gap_parts_keep_theirs(self, tmp_path, day):
        # Three subcategories missing at once: a scrape gap, so their rows are carried over
        full = [row(f"C{sub}{i:04d}", TI if i == 1 else None, c=sub) for sub in (2, 3, 4) for i in range(300)]
        rest = [row(f"C9{i:04d}", c=9) for i in range(50)]
        self.run(tmp_path, 0, *full, *rest)
        links = self.run(tmp_path, day, *rest)
        assert len(links) == 950 and {code for code, link in links.items() if link} == {"C20001", "C30001", "C40001"}

    def test_first_scrape_after_the_upgrade(self, tmp_path):
        assert self.run(tmp_path, 0, row("C1")) == {"C1": None}
        assert self.run(tmp_path, 1, row("C1", TI)) == {"C1": TI}

    def test_not_kept_for_a_sold_out_part(self, tmp_path):
        self.run(tmp_path, 0, row("C1", TI), row("C2"))
        assert self.run(tmp_path, 1, row("C2")) == {"C2": None}
        sold = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "catalog" / "sold_out").glob("*.jsonl"))
        assert "C1" in sold and "ti.com" not in sold


SUBCATEGORIES = {"2": {"name": "DC-DC Converters", "category_id": 1, "category_name": "Power"},
                 "5": {"name": "Headers", "category_id": 8, "category_name": "Connectors"}}
CATALOG = [
    {"l": "C9865", "m": "TPS54331DR", "f": "Texas Instruments", "p": "SOIC-8", "s": 900, "t": "e", "c": 2, "$": 0.5,
     "d": "3A buck", "a": [["Output Current", "3A"]], "x": 0, "o": TI},
    {"l": "C2", "m": "MP1584EN", "f": "MPS", "p": "SOIC-8", "s": 500, "t": "e", "c": 2, "$": 0.4, "d": "3A buck",
     "a": [["Output Current", "3A"]], "x": 0},
]
OTHER = [{"l": "C240840", "m": "470531000", "f": "MOLEX", "p": "SMD", "s": 40, "t": "e", "c": 5, "$": 0.3, "d": "header",
          "a": [], "x": 0, "o": MOLEX}]
GONE = {"C3": {"l": "C3", "g": "2026-11-16", "s": 15, "$": 0.7, "t": "e", "c": 2, "m": "TPS54332", "f": "Texas Instruments",
               "p": "SOIC-8", "d": "buck"}}
AS_OF = "2026-11-30T11:50:00+00:00"


def build(root):
    write_catalog_category(root, "connectors", OTHER)
    write_catalog_category(root, "power", CATALOG)
    (root / "subcategories.json").write_text(json.dumps(SUBCATEGORIES), encoding="utf-8")
    (root / "manifest.json").write_text(json.dumps({"scraped_at": AS_OF, "prices_updated_at": AS_OF, "categories": {}}),
                                        encoding="utf-8")
    write_sold_out(root / "catalog", GONE)
    write_price_tiers(root / "catalog" / PRICE_TIERS_FILE, {"C9865": "1:0.5,100:0.4", "C2": "1:0.4"}, AS_OF)
    return build_database(root, root / "c.db", verbose=False)


def open_db(root):
    return ComponentDatabase(db_path=root / "c.db", data_dir=root)


class TestDatabase:
    def test_apart_from_components(self, tmp_path):
        assert build(tmp_path)["maker_datasheets"] == 2
        with closing(sqlite3.connect(tmp_path / "c.db")) as conn:
            # Both categories', not only the first
            assert dict(conn.execute("SELECT * FROM maker_datasheets")) == {"C9865": TI, "C240840": MOLEX}
            assert "ti.com" not in str(conn.execute("SELECT * FROM components").fetchall())
        db = open_db(tmp_path)
        try:
            assert db.get_maker_datasheet("c9865") == TI
            assert db.get_maker_datasheet("C2") is None and db.get_maker_datasheet("C404") is None
        finally:
            db.close()  # before the temporary directory goes (Windows)

    @pytest.mark.parametrize("value", [123, ["x"], {"a": 1}, "", None, True], ids=["int", "list", "dict", "empty", "null", "bool"])
    def test_a_stored_value_that_is_no_link_is_ignored(self, tmp_path, monkeypatch, value):
        monkeypatch.setitem(OTHER[0], "o", value)
        assert build(tmp_path)["maker_datasheets"] == 1

    def test_a_database_without_the_table(self, tmp_path):
        build(tmp_path)
        with closing(sqlite3.connect(tmp_path / "c.db")) as conn:
            conn.execute("DROP TABLE maker_datasheets")
            conn.commit()
        db = open_db(tmp_path)
        try:
            assert db.get_maker_datasheet("C9865") is None
        finally:
            db.close()


class FailingSession:
    async def post(self, url, json=None, **kwargs):
        raise RateLimited("https://jlcpcb.com")

    get = post


@pytest.fixture
async def env(tmp_path, monkeypatch):
    build(tmp_path)
    with closing(sqlite3.connect(tmp_path / "c.db")) as conn:
        conn.execute("INSERT INTO maker_datasheets VALUES ('C3', ?)", (TI,))  # a gone part's: never given
        conn.commit()
    db = open_db(tmp_path)
    client = JLCPCBClient()
    client._jlcpcb_session = client._lcsc_session = client._easyeda_products_session = FailingSession()
    client.set_categories([{"id": 1, "name": "Power", "subcategories": []}])
    client.set_easyeda_seed(lambda code: FootprintAnswer(True, "a" * 32, "b" * 32, 1.0))
    monkeypatch.setattr(server, "_client", client)
    monkeypatch.setattr(server, "get_db", lambda: db)
    monkeypatch.setattr(server, "_datasheet_link_base", lambda: "https://pcbparts.dev")
    with offline():
        yield db
    db.close()


class TestReplies:
    async def test_beside_the_copy(self, env):
        reply = await server.jlc_get_part(lcsc="c9865")
        assert reply["maker_datasheet"] == TI
        assert reply["datasheet_pdf"] == "https://pcbparts.dev/mcp/datasheet/C9865"
        keys = list(reply)
        assert keys.index("maker_datasheet") == keys.index("datasheet_pdf") + 1
        assert "maker_datasheet" in reply["hint"]
        assert "maker_datasheet" not in await server.jlc_get_part(lcsc="C2")

    async def test_direct_mode_has_it_without_datasheet_pdf(self, env, monkeypatch):
        monkeypatch.setattr(server, "_datasheet_link_base", lambda: None)
        reply = await server.jlc_get_part(lcsc="C9865")
        assert reply["maker_datasheet"] == TI and "datasheet_pdf" not in reply

    async def test_a_failed_live_lookup_has_it_too(self, env):
        reply = await server.jlc_get_part(lcsc="C9865", live=True)
        assert reply["live_failed"] is True and reply["maker_datasheet"] == TI

    async def test_gone_part_has_none(self, env):
        reply = await server.jlc_get_part(lcsc="C3", live=True)
        assert reply["gone"] is True and "maker_datasheet" not in reply

    async def test_no_other_reply_grows(self, env):
        replies = [await server.jlc_search(query="buck"), await server.jlc_get_parts(["C9865", "TPS54331DR"]),
                   await server.jlc_get_part(mpn="TPS54331DR"), await server.jlc_stock_check(query="C9865")]
        assert "C9865" in str(replies[0]) and replies[3]["live_failed"] is True
        assert all("maker_datasheet" not in json.dumps(reply, default=str) for reply in replies)


JLC_FILE = "https://jlcpcb.com/api/file/downloadByFileSystemAccessId/8588905303245541376"


class TestJlcpcbsOwnFile:
    """C5213 lists JLCPCB's own file as its datasheet link: never the maker's link, but still the redirect's."""

    def test_not_the_makers_link(self):
        from pcbparts_mcp.datasheet_links import maker_datasheet_link
        assert maker_datasheet_link(JLC_FILE, TI) == TI  # the next one is tried
        assert maker_datasheet_link(JLC_FILE) is None
        assert maker_datasheet_link(COPY) is None

    def test_live_reply(self):
        part = JLCPCBClient()._transform_part({"componentCode": "C1", "dataManualUrl": JLC_FILE}, slim=False)
        assert part["datasheet_pdf"] == JLC_FILE and "datasheet_pdf_expires" not in part  # unsigned: no expiry
        assert "maker_datasheet" not in part and "datasheet_note" not in part
        # With the maker's link too (C5213), the maker's comes first: jlcpcb.com may refuse plain downloaders
        both = JLCPCBClient()._transform_part({"componentCode": "C5213", "dataManualUrl": JLC_FILE,
                                               "dataManualOfficialLink": TI}, slim=False)
        assert both["maker_datasheet"] == TI and "datasheet_pdf" not in both and "datasheet_note" not in both

    async def test_no_lcsc_copy_beside_it(self, monkeypatch):
        """With LCSC asked, the reply said "JLCPCB has no datasheet" beside JLCPCB's own file."""
        client = JLCPCBClient()
        monkeypatch.setattr(client, "_jlcpcb_session", type("S", (), {"post": staticmethod(lambda *a, **k: None)})())

        async def request(url, params):
            return {"data": {"componentPageInfo": {"list": [
                {"componentCode": "C5213", "dataManualUrl": JLC_FILE, "attributes": [{"attribute_name_en": "x",
                                                                                     "attribute_value_name": "1"}]}]}}}

        async def lcsc_product(code):
            raise AssertionError("JLCPCB's own file is a datasheet: LCSC isn't asked")

        async def footprint(code):
            return {"has_easyeda_footprint": None, "easyeda_symbol_uuid": None, "easyeda_footprint_uuid": None}

        monkeypatch.setattr(client, "_request", request)
        monkeypatch.setattr(client, "lcsc_product", lcsc_product)
        monkeypatch.setattr(client, "check_easyeda_footprint", footprint)
        part = await client.get_part("C5213")
        assert part["datasheet_pdf"] == JLC_FILE and "datasheet_note" not in part
        assert await client.datasheet_pdf_url("C5213") == JLC_FILE  # the cached part gives the same link

    async def test_redirect_after_the_makers_link(self):
        client = JLCPCBClient()

        async def lcsc_product(code):
            raise AssertionError("JLCPCB's own file comes before asking LCSC")

        client.lcsc_product = lcsc_product
        assert await client._unsigned_datasheet("C1", {"dataManualUrl": JLC_FILE}) == JLC_FILE
        assert await client._unsigned_datasheet("C5213", {"dataManualUrl": JLC_FILE, "dataManualOfficialLink": TI}) == TI

    @pytest.mark.parametrize("url", ["https://m5stack-doc.oss-cn-shenzhen.aliyuncs.com/1/C1.pdf",
                                     "https://maker.example/jlcpcb.com.pdf"], ids=["other_bucket", "in_path"])
    def test_other_hosts_are_makers(self, url):
        """Every Aliyun bucket counted as JLCPCB's: M5Stack keeps its datasheets on one."""
        from pcbparts_mcp.datasheet_links import maker_datasheet_link
        assert maker_datasheet_link(url) == url
        assert stored_maker_datasheet({"dataManualFileAccessIdUrl": COPY, "dataManualOfficialLink": url}) == url

    @pytest.mark.parametrize("url", ["https://jlcpcb.com:443/api/file/x", "http://jlcpcb.com/api/file/x"],
                             ids=["port", "http"])
    def test_jlcpcb_hosts(self, url):
        from pcbparts_mcp.datasheet_links import jlcpcb_file_link, maker_datasheet_link
        assert maker_datasheet_link(url) is None and jlcpcb_file_link({"dataManualUrl": url}) == url

    def test_a_storage_link_isnt_taken_as_permanent(self):
        """JLCPCB's storage links are signed and expire: one listed as dataManualUrl would be served
        stale for an hour. Never the maker's either."""
        from pcbparts_mcp.datasheet_links import jlcpcb_file_link, maker_datasheet_link
        url = "https://jlc-prod-smt.oss-eu-central-1.aliyuncs.com/x.pdf?x-oss-expires=1800"
        assert maker_datasheet_link(url) is None and jlcpcb_file_link({"dataManualUrl": url}) is None


def test_an_unsigned_storage_link_is_jlcpcbs_own_file():
    """Opus review: 0.10.14 gave an unsigned jlc-*.aliyuncs.com link as the redirect; only a signed one
    (which expires) is left out."""
    from pcbparts_mcp.datasheet_links import jlcpcb_file_link, maker_datasheet_link
    url = "https://jlc-prod-smt.oss-eu-central-1.aliyuncs.com/smtDataManualFile/1-C1.pdf"
    assert jlcpcb_file_link({"dataManualUrl": url}) == url and maker_datasheet_link(url) is None
    part = JLCPCBClient()._transform_part({"componentCode": "C1", "dataManualUrl": url}, slim=False)
    assert part["datasheet_pdf"] == url and "datasheet_note" not in part
