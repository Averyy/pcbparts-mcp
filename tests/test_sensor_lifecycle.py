"""Sensor lifecycle_status (part_lifecycle's nrnd/last_time_buy/obsolete) and successor: the
Winsen scraper, the build's merge and curated fields, sensor_recommend's replies and order
(no network)."""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from scrapers import winsen
from scrapers.common import make_sensor_entry
from scrapers.winsen import BASE_URL, _lifecycle

from pcbparts_mcp.sensor_db.search import search_sensors


def _notes(cell: str) -> str:
    """A Winsen summary table whose Notes row holds `cell` (MH-T7042A, GM-302B, ZM01: 2026-12)."""
    return ('<table class="table table-striped"><tbody>'
            '<tr><td class="font-weight-semibold">Model:</td><td>X</td></tr>'
            f'<tr><td class="font-weight-semibold">\nNotes:\n</td><td>\n{cell}\n</td></tr>'
            '</tbody></table>')


@pytest.mark.parametrize("title,stripped", [
    ("(Discontinued) MH-711A Infrared CO2 Gas Sensor", "MH-711A Infrared CO2 Gas Sensor"),
    ("(Discontinued)MH-Z19B NDIR CO2 Module", "MH-Z19B NDIR CO2 Module"),
    ("(discontinued) ZRT510 Refrigerant R290 Sensor Module", "ZRT510 Refrigerant R290 Sensor Module"),
    ("（Discontinued） ZE801-NH3 Malodorous Gases Odor Sensor Module", "ZE801-NH3 Malodorous Gases Odor Sensor Module"),
])
def test_title_prefix_is_read_and_stripped(title, stripped):
    assert _lifecycle(title, "<html></html>") == (stripped, "obsolete", None)


@pytest.mark.parametrize("cell,successor", [
    # A product link names the successor
    ('<b style="color:red">This product has been discontinued and find more '
     '<a href="https://www.winsen-sensor.com/product/mh-t8041a.html">MH-T8041A</a></b>', "MH-T8041A"),
    ('<b>This product has been discontinued and find more '
     '<a href="https://www.winsen-sensor.com/product/gm-302c.html">here</a></b>', "GM-302C"),
    # The model, not the product words after it (FR03, 2026-12)
    ('<b>This product has been discontinued and find more '
     '<a href="https://www.winsen-sensor.com/product/frn03p.html">FRn03P Flow Sensor</a></b>', "FRn03P"),
    ('<b>This product has been discontinued and find more '
     '<a href="https://www.winsen-sensor.com/product/rp911.html">RP911 Series Pyroelectric Flame Sensor</a></b>',
     "RP911"),
    # A category link names none
    ('<b style="color:red">This product has been discontinued and find more '
     '<a href="https://www.winsen-sensor.com/voc-sensor/">VOC sensors</a></b>', None),
    ('<b style="color:red">This product has been discontinued.</b>', None),
    ("This product has been discontinued and find more MH-T8041A", "MH-T8041A"),
    ("This product has been discontinued and find more CO2 sensors", None),
])
def test_notes_row_flags_the_part_and_names_a_linked_product(cell, successor):
    title = "MH-T7042A Infrared CH4 Gas Sensor"
    assert _lifecycle(title, f"<html>{_notes(cell)}</html>") == (title, "obsolete", successor)


def test_active_page_and_other_parts_cards_are_not_flagged():
    title = "MH-Z19C NDIR CO2 Module"
    cards = ('<div class="related"><h4>(Discontinued)MH-Z19B NDIR CO2 Module</h4>'
             "<p>This product has been discontinued</p></div>")
    assert _lifecycle(title, f"<html>{_notes('Customizable')}{cards}</html>") == (title, None, None)


def test_entry_keeps_a_successor_only_with_a_status():
    assert "successor" not in make_sensor_entry("x1", "X1", successor="X2")
    entry = make_sensor_entry("x1", "X1", lifecycle_status="obsolete", successor="X2")
    assert (entry["lifecycle_status"], entry["successor"]) == ("obsolete", "X2")
    for status in (None, "active"):
        entry = make_sensor_entry("x1", "X1", lifecycle_status=status, successor="X2")
        assert "lifecycle_status" not in entry and "successor" not in entry


class _Resp:
    def __init__(self, text: str):
        self.text, self.status_code = text, 200


def test_scrape_writes_flag_and_clean_description(tmp_path, monkeypatch):
    url = f"{BASE_URL}/product/mh-z19b.html"
    page = ("<html><head><title>(Discontinued)MH-Z19B NDIR CO2 Module</title></head><body>"
            + _notes('<b>This product has been discontinued and find more '
                     '<a href="https://www.winsen-sensor.com/co2-sensor/">CO2 sensors</a></b>')
                .replace("<td>X</td>", "<td>MH-Z19B</td>")
            + '<h4 class="text-6 pb-2">Specifications</h4><table><tr><td>Output signal</td><td>UART</td></tr></table>'
            + "<h4>Technical Support:</h4></body>\n</html>")

    class Session:
        def get(self, asked, **kwargs):
            assert asked == url
            return _Resp(page)

    monkeypatch.setattr(winsen, "make_session", lambda *a, **k: Session())
    monkeypatch.setattr(winsen, "_discover_product_urls", lambda s: [url])
    winsen.scrape_winsen(tmp_path)
    record = json.loads((tmp_path / "winsen.json").read_text(encoding="utf-8"))["sensors"][0]
    assert (record["id"], record["name"]) == ("mhz19b", "MH-Z19B")
    assert record["description"] == "MH-Z19B NDIR CO2 Module"
    assert record["lifecycle_status"] == "obsolete" and "successor" not in record


# -- build --------------------------------------------------------------------------------------

@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    import build_sensor_db as builder

    monkeypatch.setattr(builder, "MIN_SENSOR_COUNT", 0)
    (tmp_path / "sensors").mkdir()
    for source in builder.SOURCE_ORDER:
        _write(tmp_path, source, [])
    return tmp_path


def _write(data_dir: Path, source: str, sensors: list[dict]) -> None:
    (data_dir / "sensors" / f"{source}.json").write_text(json.dumps({"sensors": sensors}), encoding="utf-8")


def _part(sid: str, **fields) -> dict:
    return {"id": sid, "name": sid.upper(), "measures": ["co2", "gas"], "platforms": [], **fields}


def _field(value, **extra):
    return {"value": value, "evidence": {
        "url": "https://www.example.com/part.html", "page_or_section": "Status", "quote": "Obsolete"},
        "review_date": "2026-12-02", **extra}


def _built(data_dir: Path) -> dict[str, tuple]:
    from build_sensor_db import build

    output = data_dir / "sensor.db"
    build(data_dir, output, verbose=False)
    with closing(sqlite3.connect(output)) as conn:
        return {sid: (status, successor) for sid, status, successor
                in conn.execute("SELECT id, lifecycle_status, successor FROM sensors")}


def test_build_merges_status_maker_over_platform_over_board(data_dir):
    _write(data_dir, "arduino", [
        _part("p1", lifecycle_status="nrnd", successor="FROM-PLATFORM", platforms=["arduino"]),
        _part("p2", lifecycle_status="last_time_buy", platforms=["arduino"]),
        _part("p3", lifecycle_status="obsolete", successor="FROM-PLATFORM", platforms=["arduino"]),
        _part("p4", platforms=["arduino"], successor="NO-STATUS"),
    ])
    _write(data_dir, "winsen", [
        _part("p1", lifecycle_status="obsolete", successor="FROM-MAKER"),
        _part("p2", lifecycle_status="active"),  # same as absent: the platform's status stays
        _part("p5", lifecycle_status="discontinued"),  # not part_lifecycle's value
    ])
    _write(data_dir, "sparkfun", [_part("p3", lifecycle_status="nrnd", successor="BOARD-SUCCESSOR"),
                                  _part("p6", lifecycle_status="obsolete")])
    assert _built(data_dir) == {
        "p1": ("obsolete", "FROM-MAKER"), "p2": ("last_time_buy", None),
        "p3": ("obsolete", "FROM-PLATFORM"), "p4": (None, None), "p5": (None, None),
        # a board alone is a status nothing else contradicts
        "p6": ("obsolete", None),
    }


def test_curated_status_and_successor_set_and_clear_over_every_source(data_dir):
    _write(data_dir, "winsen", [_part("p1"), _part("p2", lifecycle_status="obsolete", successor="P3"),
                                _part("p3", lifecycle_status="obsolete", successor="P5"),
                                _part("p4", lifecycle_status="obsolete", successor="P5"), _part("p5")])
    (data_dir / "sensors" / "curated.json").write_text(json.dumps({
        "p1": {"lifecycle_status": _field("nrnd"), "successor": _field("P1-NEXT")},
        "p2": {"lifecycle_status": _field("active", reason="the maker sells it again")},
        "p3": {"lifecycle_status": _field("last_time_buy")},  # the scraped successor stays
        "p4": {"successor": _field(None)},
        "p5": {"successor": _field("P6")},  # no status: dropped with a warning
    }), encoding="utf-8")
    assert _built(data_dir) == {"p1": ("nrnd", "P1-NEXT"), "p2": (None, None), "p3": ("last_time_buy", "P5"),
                                "p4": ("obsolete", None), "p5": (None, None)}


@pytest.mark.parametrize("fields,match", [
    ({"lifecycle_status": _field("discontinued")}, "p1.lifecycle_status"),
    ({"lifecycle_status": _field(["obsolete"])}, "p1.lifecycle_status"),
    ({"successor": _field("")}, "p1.successor"),
    ({"lifecycle_status": _field(None), "successor": _field("X2")}, "p1.successor"),
    ({"successor": _field("X2"), "lifecycle_status": _field("active")}, "p1.successor"),
])
def test_invalid_curated_lifecycle_fails_the_build(data_dir, fields, match):
    from build_sensor_db import build

    _write(data_dir, "winsen", [_part("p1")])
    (data_dir / "sensors" / "curated.json").write_text(json.dumps({"p1": fields}), encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        build(data_dir, data_dir / "sensor.db", verbose=False)


# -- sensor_recommend replies -------------------------------------------------------------------

def _search_db(data_dir: Path) -> sqlite3.Connection:
    from build_sensor_db import build

    _write(data_dir, "arduino", [
        _part("a100", platforms=["arduino"], description="Active CO2 sensor"),
        _part("d200", platforms=["arduino", "esphome"], measures=["gas"], description="Retired CO2 sensor"),
        _part("d300", platforms=["arduino", "esphome", "zephyr"], description="Retired CO2 sensor"),
        _part("a400", platforms=[], description="Active CO2 sensor"),
        _part("n500", platforms=["arduino", "esphome", "zephyr", "tasmota"], description="NRND CO2 sensor"),
    ])
    _write(data_dir, "winsen", [_part("d200", lifecycle_status="obsolete", successor="A100"),
                                _part("d300", lifecycle_status="last_time_buy"),
                                _part("n500", lifecycle_status="nrnd")])
    output = data_dir / "sensor.db"
    build(data_dir, output, verbose=False)
    return sqlite3.connect(output)


EXISTING_FIELDS = ["id", "name", "manufacturer", "type", "voltage", "datasheet_url", "platform_count",
                   "description", "source_tier", "measures", "protocols", "platforms", "urls"]


def test_reply_adds_lifecycle_status_and_successor_only_when_set(data_dir):
    with closing(_search_db(data_dir)) as conn:
        rows = {r["id"]: r for r in search_sensors(conn, measure="gas")["results"]}
    assert list(rows["a100"]) == EXISTING_FIELDS
    assert list(rows["d300"]) == EXISTING_FIELDS + ["lifecycle_status"]
    assert list(rows["d200"]) == EXISTING_FIELDS + ["lifecycle_status", "successor"]
    assert (rows["d200"]["lifecycle_status"], rows["d200"]["successor"]) == ("obsolete", "A100")
    assert rows["n500"]["lifecycle_status"] == "nrnd" and "lifecycle" not in rows["d200"]


def test_nrnd_last_time_buy_and_obsolete_rank_after_active_except_an_exact_match(data_dir):
    with closing(_search_db(data_dir)) as conn:
        # platform_count alone would give n500, d300, d200, a100, a400
        expected = ["a100", "a400", "n500", "d300", "d200"]
        assert [r["id"] for r in search_sensors(conn, measure="gas")["results"]] == expected
        assert [r["id"] for r in search_sensors(conn, query="CO2")["results"]] == expected
        assert [r["id"] for r in search_sensors(conn, query="d200")["results"]][0] == "d200"
        assert [r["id"] for r in search_sensors(conn, measure=["gas"], limit=2)["results"]] == ["a100", "a400"]
        # Two measures (GROUP BY): the same order
        assert [r["id"] for r in search_sensors(conn, measure=["gas", "co2"])["results"]] == expected


def test_a_database_built_by_an_older_version_is_rebuilt(tmp_path):
    """A checkout run from source keeps data/sensor.db between versions; its sensors table had no
    lifecycle_status, and every sensor_recommend search failed ("no such column")."""
    from pcbparts_mcp.sensor_db import REQUIRED_COLUMNS, SensorDatabase
    old = tmp_path / "sensor.db"
    with closing(sqlite3.connect(old)) as conn:
        conn.execute("CREATE TABLE sensors (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
        conn.commit()
    db = SensorDatabase(db_path=old, data_dir=Path(__file__).parent.parent / "data")
    try:
        result = db.search(query="MH-Z19B")
    finally:
        db.close()
    assert "error" not in result and result["results"][0]["id"] == "mhz19b"
    with closing(sqlite3.connect(old)) as conn:
        assert REQUIRED_COLUMNS <= {row[1] for row in conn.execute("PRAGMA table_info(sensors)")}


def test_a_locked_or_unreadable_database_check(tmp_path, monkeypatch):
    """A file locked by another process isn't rebuilt (the build couldn't replace it); one that isn't
    a database is."""
    import pcbparts_mcp.sensor_db as sensor_db
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database at all, just text" * 4)
    assert sensor_db._has_required_columns(bad) is False

    class Locked:
        def __init__(self, *a, **k):
            pass

        def execute(self, *a):
            raise sqlite3.OperationalError("database is locked")

        def close(self):
            pass

    monkeypatch.setattr(sensor_db.sqlite3, "connect", Locked)
    assert sensor_db._has_required_columns(bad) is True


def test_each_build_has_its_own_temp_file_and_old_ones_are_cleared(tmp_path, monkeypatch):
    """Two processes rebuilding an outdated sensor.db at once shared sensor.db.tmp, so one could swap
    in the other's half-built file. A crashed build's leftover goes after an hour; a fresh one stays."""
    import build_sensor_db as builder
    output = tmp_path / "sensor.db"
    stale = tmp_path / "sensor.111-aaaa.db.tmp"
    fresh = tmp_path / "sensor.222-bbbb.db.tmp"
    legacy = tmp_path / "sensor.db.tmp"
    for f in (stale, fresh, legacy):
        f.write_bytes(b"x")
    monkeypatch.setattr(builder.time, "time", lambda: 10_000.0)
    import os
    os.utime(stale, (5_000, 5_000))
    os.utime(legacy, (5_000, 5_000))
    os.utime(fresh, (9_900, 9_900))
    builder._remove_stale_tmp(output)
    assert not stale.exists() and not legacy.exists() and fresh.exists()
    seen = []
    monkeypatch.setattr(builder, "_build_into_tmp", lambda merged, out, tmp: seen.append(tmp.name))
    monkeypatch.setattr(builder, "MIN_SENSOR_COUNT", 0)
    builder.build_db({}, output, quiet=True)
    builder.build_db({}, output, quiet=True)
    assert len(set(seen)) == 2 and all(n.startswith("sensor.") and n.endswith(".db.tmp") for n in seen)


def test_a_failed_build_isnt_retried_on_every_call(tmp_path, monkeypatch):
    """On Windows another process holding sensor.db stops the swap: each call rebuilt for a second or
    two and failed the same way. Calls now fail at once until BUILD_RETRY_SECONDS have passed."""
    import pcbparts_mcp.sensor_db as sensor_db
    now = [0.0]
    builds = []

    def failing(data_dir, db_path):
        builds.append(db_path)
        raise RuntimeError("file in use")

    monkeypatch.setattr(sensor_db, "build_sensor_database", failing)
    db = sensor_db.SensorDatabase(db_path=tmp_path / "missing.db", data_dir=tmp_path, clock=lambda: now[0])
    for _ in range(3):
        with pytest.raises(RuntimeError):
            db._ensure_db()
    assert len(builds) == 1
    now[0] = sensor_db.BUILD_RETRY_SECONDS + 1
    with pytest.raises(RuntimeError, match="file in use"):
        db._ensure_db()
    assert len(builds) == 2
    db.close()


def _rec(name, status=None, successor=None, urls=()):
    return {"name": name, "lifecycle_status": status, "successor": successor, "urls": list(urls),
            "_search_names": {name}}


def test_a_discontinued_successor_gives_way_to_its_own():
    """Winsen names ZRT510 for ZP211, and ZRT510 is discontinued too (2026-12): the successor goes
    on to ZRT510's own, or to none. Matched by a page of its own when the id differs."""
    from build_sensor_db import resolve_successors
    merged = {
        "zp211": _rec("ZP211", "obsolete", "ZRT510"),
        "zrt510r290": _rec("ZRT510R290", "obsolete", None, ["https://www.winsen-sensor.com/product/zrt510.html"]),
        "mhz14a": _rec("MH-Z14A", "obsolete", "MH-Z16"),
        "mhz16": _rec("MH-Z16"),
        "a1": _rec("A1", "obsolete", "B1"),
        "b1": _rec("B1", "last_time_buy", "C1"),
        "c1": _rec("C1"),
        "x1": _rec("X1", "obsolete", "Y1"),
        "y1": _rec("Y1", "obsolete", "X1"),
        "m1": _rec("M1", "obsolete", "NOT-IN-CATALOG"),
    }
    assert resolve_successors(merged, {}) == 4
    assert merged["zp211"]["successor"] is None
    assert merged["mhz14a"]["successor"] == "MH-Z16"
    assert merged["a1"]["successor"] == "C1"
    assert merged["x1"]["successor"] is None and merged["y1"]["successor"] is None
    assert merged["m1"]["successor"] == "NOT-IN-CATALOG"
    # a curated successor is final, even one that is discontinued too
    reviewed = {"p1": _rec("P1", "obsolete", "ZRT510"),
                "zrt510r290": _rec("ZRT510R290", "obsolete", None, ["https://www.winsen-sensor.com/product/zrt510.html"])}
    assert resolve_successors(reviewed, {}, frozenset({"p1"})) == 0 and reviewed["p1"]["successor"] == "ZRT510"
