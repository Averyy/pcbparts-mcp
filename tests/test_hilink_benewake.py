"""Tests for the Hi-Link and Benewake scrapers' page parsing (no network)."""

import json
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from scrapers import benewake, hilink
from scrapers.benewake import MODEL_RE
from scrapers.hilink import _extract_protocols, _infer_hilink_measures, _product_text

import build_sensor_db

# Every hlktech.net page carries the site menu, which lists other products by name.
MENU = ('<div class="nav"><a href="https://www.hlktech.net/index.php?id=1510"><p>WiFi6 OpenWrt AX3000 '
        'IPQ5018+QCA8337+QCN6102 Gigabit ports* 5 UART Gigabit Router WiFi Module HLK-RM68</p></a>'
        '<p>Bluetooth module BLE5.3 wireless serial port transparent transmission B50</p>'
        '<span style="display:none;">0</span></div>')
FOOTER = '<div class="footer"><h3>Contact Us</h3><p>I2C SPI GPIO UART ranging</p></div>'


def _page(intro: str) -> str:
    return (f"<html><body>{MENU}<h1>Radar module</h1>"
            f'<div class="am-tab-panel am-fade am-in am-active" id="content-intro"> <p>{intro}</p>'
            f"</div></div>{FOOTER}</body></html>")


LD2450S_INTRO = ("Moving target tracking refers to real-time tracking of the position of moving targets "
                 "within a detection area, enabling ranging, angle measurement and speed measurement of "
                 "moving targets. It supports serial port data output, plug-and-play.")
LD020_INTRO = ("HLK-LD020 is a motion sensing module designed based on an X-band radar chip. "
               "Sensing distance: hanging height 4-5m (sensing radius), wall mounted of 10-12 meters "
               "(radial). After 4 seconds of high output from the module's O port, turn off the light.")


class TestHilinkProductText:
    def test_intro_only(self):
        text = _product_text(_page("Hello &amp; <b>world</b>"))
        assert text == "Hello & world"

    def test_no_intro(self):
        assert _product_text(f"<html><body>{MENU}{FOOTER}</body></html>") == ""


class TestHilinkMeasures:
    RADAR = ["motion", "radar"]

    def test_intro_ranging_gives_distance(self):
        text = _product_text(_page(LD2450S_INTRO))
        assert _infer_hilink_measures("24G Human Motion Trajectory Tracking LD2450S", text, self.RADAR) == [
            "distance", "motion", "radar"]

    @pytest.mark.parametrize("phrase", [
        "Distance measurement accuracy - 0.15 - m",
        "Ranging accuracy - 0.15 - m",
        "the distance, angle and speed measurement of the moving target",
        "accurate measurement of parameters such as distance, angle, and velocity",
    ], ids=["ld2452", "ld2453", "ld2450", "ld2423"])
    def test_intro_phrases(self, phrase):
        assert "distance" in _infer_hilink_measures("Radar", _product_text(_page(phrase)), self.RADAR)

    def test_sensing_distance_is_not_ranging(self):
        text = _product_text(_page(LD020_INTRO))
        assert _infer_hilink_measures("5.8G X-band radar module LD020", text, self.RADAR) == ["motion", "radar"]

    def test_title_keywords_still_count(self):
        title = "24G liquid level detection radar sensor module LD2413"
        assert _infer_hilink_measures(title, "", self.RADAR) == ["distance", "motion", "radar"]

    def test_footer_not_read(self):
        assert _infer_hilink_measures("Radar", _product_text(_page("Human presence")), self.RADAR) == [
            "motion", "radar"]


class TestHilinkProtocols:
    def test_menu_uart_not_read(self):
        # The menu's "5 UART Gigabit Router" and "serial port ... B50" name other products
        assert _extract_protocols("Radar module LD020", _product_text(_page(LD020_INTRO))) == []

    def test_serial_port_is_uart(self):
        assert _extract_protocols("LD2450S", _product_text(_page(LD2450S_INTRO))) == ["uart"]

    def test_title_counts(self):
        title = "10G radar sensing module HLK-LD1040 uart output with MCU"
        assert _extract_protocols(title, "") == ["uart"]

    def test_stated_interfaces(self):
        text = _product_text(_page("Support SPI, Uart, and I2C standard communication interfaces"))
        assert _extract_protocols("LD8001B", text) == ["i2c", "spi", "uart"]

    def test_rs485_and_gpio(self):
        text = _product_text(_page("Support RS485 interface and TTL serial port; IO1 I/O GPIO1/Reserved"))
        assert _extract_protocols("LD2415H", text) == ["gpio", "rs485", "uart"]

    def test_spi_needs_a_word(self):
        # "RESPIRATORY" holds the letters SPI
        assert _extract_protocols("60G Respiratory and Heartbeat Detection Radar", "") == []

    @pytest.mark.parametrize("title, text, band, expected", [
        # X-band Doppler switches: an OUT pin, no UART unless the page names one
        ("5.8G X-band radar module LD020", LD020_INTRO, "5.8GHz", ["gpio"]),
        ("10G radar sensing module HLK-LD1040C IFC output", "", "10GHz", ["gpio"]),
        # FMCW modules report over a UART besides what the page names
        ("24G intelligent toilet radar LD2411", "outputting GPIO signals through the detected movements",
         "24GHz", ["gpio", "uart"]),
        ("60G radar sensor module LD6001", "Working voltage 5 V", "60GHz", ["uart"]),
        ("79G liquid level detection sensor LD8001B", "Support SPI, Uart, and I2C", "79GHz", ["i2c", "spi", "uart"]),
        # No band in the title: only what the text says
        ("HLK-LD2412 HLK-LD2410B/LD2410/LD2410C upgrade version", "", None, []),
    ], ids=["ld020", "ld1040c", "ld2411", "ld6001", "ld8001b", "no-band"])
    def test_band_output(self, title, text, band, expected):
        assert _extract_protocols(title, _product_text(_page(text)), band) == expected


@pytest.mark.parametrize("stype, expected", [("radar", set()), ("imu", {"uart"})])
def test_build_gives_no_uart_default_to_hilink_radars(stype, expected):
    # The scraper supplies radar outputs by band; a UART default made Doppler switches UART parts
    merged = {"ld9999": {"protocols": set(), "sources": ["hilink"], "type": stype}}
    build_sensor_db.enrich_protocols(merged, quiet=True)
    assert merged["ld9999"]["protocols"] == expected


class _FakeResp:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code

    def raise_for_status(self):
        pass


class _FakeSession:
    def __init__(self, pages):
        self.pages = pages

    def get(self, url, **kwargs):
        return _FakeResp(self.pages[url]) if url in self.pages else _FakeResp("", 404)


def test_scrape_hilink_uses_product_text(monkeypatch, tmp_path):
    listing = hilink.LISTING_URL.format(category="RadarModule", page=1)
    pages = {
        listing: ('<a href="https://www.hlktech.net/index.php?id=1641" title="Hi-Link 24G Human Motion '
                  'Trajectory Tracking LD2450S Radar Module">'
                  '<a href="https://www.hlktech.net/index.php?id=1283" title="Hi-link 5.8G X-band moving '
                  'induction sensor radar module LD020">'),
        "https://www.hlktech.net/index.php?id=1641": _page(LD2450S_INTRO),
        "https://www.hlktech.net/index.php?id=1283": _page(LD020_INTRO),
    }
    monkeypatch.setattr(hilink, "make_session", lambda *a, **k: _FakeSession(pages))
    hilink.scrape_hilink(tmp_path)
    sensors = {s["id"]: s for s in json.loads((tmp_path / "hilink.json").read_text(encoding="utf-8"))["sensors"]}
    assert sensors["ld2450s"]["measures"] == ["distance", "motion", "radar"]
    assert sensors["ld2450s"]["protocol"] == ["uart"]
    assert sensors["ld020"]["measures"] == ["motion", "radar"]
    # The menu's UART isn't read; a 5.8 GHz Doppler switch has an OUT pin
    assert sensors["ld020"]["protocol"] == ["gpio"]



def test_scrape_hilink_failed_page_keeps_band_output(monkeypatch, tmp_path):
    listing = hilink.LISTING_URL.format(category="RadarModule", page=1)
    pages = {listing: ('<a href="https://www.hlktech.net/index.php?id=1313" title="Hi-link 60G radar sensor '
                       'module LD6001">')}  # its detail page answers 404
    monkeypatch.setattr(hilink, "make_session", lambda *a, **k: _FakeSession(pages))
    hilink.scrape_hilink(tmp_path)
    [sensor] = json.loads((tmp_path / "hilink.json").read_text(encoding="utf-8"))["sensors"]
    assert (sensor["id"], sensor["protocol"]) == ("ld6001", ["uart"])


def test_refused_pages_keep_the_last_records(monkeypatch, tmp_path):
    import wafer
    from check_scrape_status import check_status

    links = {f"ld{n}": f"https://www.hlktech.net/index.php?id={n}" for n in range(6001, 6011)}
    refused: set[str] = set()

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def get(self, url, **kwargs):
            if url == hilink.LISTING_URL.format(category="RadarModule", page=1):
                return _FakeResp("".join(f'<a href="{link}" title="Hi-link 24G radar sensor module {name.upper()}">'
                                         for name, link in links.items()))
            if url in refused:
                return wafer.WaferResponse(status_code=403, content=b"", headers={}, url=url)
            return _FakeResp(_page(LD2450S_INTRO)) if url in links.values() else _FakeResp("", 404)

    monkeypatch.setattr(hilink, "make_session", lambda *a, **k: Session())
    monkeypatch.setattr(wafer, "SyncSession", lambda *a, **k: Session())
    path = tmp_path / "hilink.json"

    def scrape():
        hilink.scrape_hilink(tmp_path)
        return json.loads(path.read_text(encoding="utf-8"))

    def month_passes():
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**data, "scraped_at": "2026-01-01T06:00:00+00:00"}), encoding="utf-8")

    first = scrape()["sensors"]
    assert len(first) == 10
    refused.add(links["ld6001"])
    for _ in range(4):
        month_passes()
        kept = scrape()
        assert kept["sensors"] == first
    status = {"run_at": "2026-01-01T06:00:00+00:00", "sources": {"hilink": {"ok": True, "error": None}}}
    warnings: list[str] = []
    assert check_status(status, tmp_path, keys=["hilink"], warnings=warnings) == []
    assert len(warnings) == 1

    refused.update(links.values())
    before = path.read_bytes()
    with pytest.raises(Exception, match="refused"):
        hilink.scrape_hilink(tmp_path)
    assert path.read_bytes() == before


class TestBenewakeModelRe:
    @pytest.mark.parametrize("text, model", [
        ("NOVA20 is a short-range, lightweight, multi-beam LiDAR", "NOVA20"),
        ("TF-Luna is a single-point ranging LiDAR", "TF-Luna"),
        ("TF02-Pro-W is a single-point ranging LiDAR", "TF02-Pro-W"),
        ("TF-NOVA multi-point LiDAR", "TF-NOVA"),
        ("TFA1200-L long range", "TFA1200-L"),
        ("Horn-X2-Pro automotive", "Horn-X2-Pro"),
        ("VLS-H5 underwater", "VLS-H5"),
    ], ids=["nova20", "tfluna", "tf02prow", "tfnova", "tfa1200l", "hornx2pro", "vlsh5"])
    def test_models(self, text, model):
        assert MODEL_RE.search(text).group(1) == model

    @pytest.mark.parametrize("text", [
        "Compact 360° 3D LiDAR",  # SR18's title: pre-order only, not scraped
        "Nova series overview",
    ], ids=["sr18", "bare-nova"])
    def test_not_models(self, text):
        assert MODEL_RE.search(text) is None


def test_scrape_benewake_finds_nova20(monkeypatch, tmp_path):
    menu = ('<a class="pro3_list" href="/NOVA20/index.html"><b>NOVA20</b>'
            'Interface<span>UART</span></a>')
    home = f'<html><body>{menu}<a href="/NOVA20/index.html">NOVA20</a></body></html>'
    nova = ('<html><head><title>NOVA20 Solid state multi-point lidar</title>'
            '<meta name="description" content="NOVA20 is a short-range, lightweight, multi-beam LiDAR '
            'that covers a 40° field of view."></head>'
            f'<body>{menu}</body></html>')
    monkeypatch.setattr(benewake, "wafer", types.SimpleNamespace(get=lambda *a, **k: _FakeResp(home)))
    monkeypatch.setattr(benewake, "make_session",
                        lambda *a, **k: _FakeSession({benewake.BASE_URL + "/NOVA20/index.html": nova}))
    benewake.scrape_benewake(tmp_path)
    sensors = json.loads((tmp_path / "benewake.json").read_text(encoding="utf-8"))["sensors"]
    assert [(s["id"], s["name"], s["protocol"]) for s in sensors] == [("nova20", "NOVA20", ["uart"])]


def test_scrape_benewake_splits_the_485_version(monkeypatch, tmp_path):
    # One product page and menu row ("UART, RS-485, I²C") for TF02-Pro-W and TF02-Pro-W-485, which has
    # its own manual: RS-485 only, DC 7-30 V. TF02-Pro-W itself is UART/I²C.
    menu = ('<a class="pro3_list" href="/TF02ProW/index.html"><b>TF02-Pro-W</b>'
            'Interface<span>UART, RS-485, I²C</span></a>')
    home = f'<html><body>{menu}<a href="/TF02ProW/index.html">TF02-Pro-W</a></body></html>'
    page = ('<html><head><title>Benewake TF02-Pro-W | Bulk Material Level Sensor</title>'
            '<meta name="description" content="TF02-Pro-W is a self-cleaning industrial LiDAR for bulk '
            'material level detection. 25m range, Modbus/RS-485 ready."></head>'
            f'<body>{menu}</body></html>')
    monkeypatch.setattr(benewake, "wafer", types.SimpleNamespace(get=lambda *a, **k: _FakeResp(home)))
    monkeypatch.setattr(benewake, "make_session",
                        lambda *a, **k: _FakeSession({benewake.BASE_URL + "/TF02ProW/index.html": page}))
    benewake.scrape_benewake(tmp_path)
    sensors = json.loads((tmp_path / "benewake.json").read_text(encoding="utf-8"))["sensors"]
    assert [(s["id"], s["name"], s["protocol"]) for s in sensors] == [
        ("tf02prow", "TF02-Pro-W", ["i2c", "uart"]),
        ("tf02prow485", "TF02-Pro-W-485", ["rs485"]),
    ]
    assert sensors[1]["urls"] == ["https://en.benewake.com/uploadfiles/2025/04/20250430175656702.pdf",
                                  "https://en.benewake.com/TF02ProW/index.html"]


def test_a_radar_chips_io_list_is_not_the_modules_interface():
    """LD6002C's page copies its radar chip's features: SPI and I2C are chip pins, not the module's
    (its pins are UART0 and TX2)."""
    from scrapers.hilink import _extract_protocols
    text = ("Built-in FMCW Chirp generation Available IOs: --- 1 SPI Channels --- 1 CAN2.0/CAN-FD --- 3 UARTs "
            "--- 1 I2Cs --- Interface for analog IF output Power management with low power mode")
    assert _extract_protocols("60G Fall Detection Radar Module HLK-LD6002C", text, "60GHz") == ["uart"]
    # the list's last item followed straight by prose
    ends = "Available IOs: --- 1 SPI Channels --- 1 I2Cs Power management with low power mode"
    assert _extract_protocols("HLK-LD6002C", ends, "60GHz") == ["uart"]
    assert _extract_protocols("HLK-LD8001B", "Support SPI, Uart, and I2C standard communication interfaces",
                              "79GHz") == ["i2c", "spi", "uart"]


def test_left_out_product_pages_are_not_fetched(monkeypatch):
    """SR18 (pre-order only) failed the model match on every run: an error each month, 1 of the 5
    allowed. Left out at discovery instead."""
    home = ('<html><a href="/SR18/index.html">SR18</a><a href="/TFLuna/index.html">TF-Luna</a>'
            '<a href="/about/index.html">About</a></html>')
    monkeypatch.setattr(benewake, "wafer", types.SimpleNamespace(get=lambda *a, **k: _FakeResp(home)))
    assert benewake._discover_product_urls()[0] == ["/TFLuna/index.html"]
