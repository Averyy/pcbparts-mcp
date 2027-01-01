"""Winsen scraper: incomplete product pages, listing discovery from the site menu, and the
measures of products no gas rule describes (no network)."""

import functools
import json
import logging
import sys
from pathlib import Path

import pytest
import wafer

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from scrapers import common
from scrapers import winsen
from scrapers.winsen import (
    BASE_URL,
    _checked_page,
    _classify_sensor,
    _menu_listing_links,
    _page_problem,
)

# The parts of ZM01's page (2026-12) the scraper reads: summary table, datasheet link, then the
# Specifications table under its heading, before "Technical Support:".
SUMMARY = """<table class="table table-striped"><tbody>
<tr><td class="font-weight-semibold">Target:</td><td>VOC</td></tr>
<tr><td class="font-weight-semibold">Model:</td><td>ZM01</td></tr>
<tr><td class="font-weight-semibold">Detection range:</td><td>0-5ppm</td></tr>
<tr><td class="font-weight-semibold">Detection principle:</td><td>Module，semiconductor，MEMS</td></tr>
</tbody></table></div>
<hr class="solid my-2">
<i class="fas fa-file-pdf text-5"></i> <a class="" href="/d/files/manual/zm01.pdf" target="_blank">ZM01 Manual download</a>
"""
SPEC_HEADING = '<h4 class="text-6 pb-2">Specifications</h4>\n<style>.table-container table { width: 100%; }</style>\n'
SPEC_TABLE = """<p><div class="table-container"><table class="table table-hover  table-bordered"><tbody>
<tr><td>Working voltage</td><td>2.5&plusmn;0.1V</td><td>Working current</td><td>&le;25mA</td></tr>
<tr><td>Output mode</td><td>I2C slave mode</td><td>Default address</td><td>0x55</td></tr>
</tbody></table><br /></div></p>
"""
SUPPORT = '<h4 class="text-6 pb-2">Technical Support:</h4>\n<div class="accordion">FAQ</div>\n'
TAIL = "<script>(function(){})();</script></body>\n</html>"


def _page(spec_table: str = SPEC_TABLE) -> str:
    return ("<html><head><title>ZM01 MEMS VOC Gas Sensor Module</title></head><body><div>"
            + SUMMARY + SPEC_HEADING + spec_table + SUPPORT + TAIL)


COMPLETE = _page()
URL = f"{BASE_URL}/product/zm01.html"
EARLIER = {"id": "zm01", "voltage": "2.4-2.6", "protocol": ["i2c"], "urls": [URL]}


class _Resp:
    def __init__(self, text: str, status_code: int = 200):
        self.text, self.status_code = text, status_code


class _Session:
    """Answers get() from a {url: [responses]} script, recording the URLs asked for."""

    def __init__(self, pages: dict[str, list]):
        self.pages = {url: list(answers) for url, answers in pages.items()}
        self.asked: list[str] = []

    def get(self, url, **kwargs):
        self.asked.append(url)
        answer = self.pages[url].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_complete_page_has_no_problem():
    assert _page_problem(COMPLETE) is None
    from scrapers.winsen import _extract_protocols, _extract_specs, _extract_voltage
    specs = _extract_specs(COMPLETE)
    assert _extract_voltage(specs) == "2.4-2.6" and _extract_protocols(COMPLETE, specs) == ["i2c"]


def test_pages_cut_short_or_without_a_spec_table_are_flagged():
    cut = COMPLETE[:COMPLETE.index(SPEC_HEADING)]
    assert _page_problem(cut) == "no </html> at the end"
    assert _page_problem(COMPLETE[:COMPLETE.index("<tr><td>Output mode")]) == "no </html> at the end"
    assert _page_problem(_page(spec_table="<p>See the manual.</p>\n")) == "no table under Specifications"
    assert _page_problem(_page(spec_table=SPEC_TABLE.replace("</table>", ""))) == "unclosed table"
    assert _page_problem(COMPLETE.replace(SPEC_HEADING, "")) == "no Specifications heading"
    # The spec table must sit under its heading, not after Technical Support
    assert _page_problem(_page(spec_table="").replace(SUPPORT, SUPPORT + SPEC_TABLE)) == (
        "no table under Specifications")


def test_complete_page_is_parsed_without_a_refetch():
    session = _Session({})
    assert _checked_page(session, URL, COMPLETE, EARLIER) == COMPLETE
    assert session.asked == []


@pytest.mark.parametrize("earlier", [None, {"id": "zm01", "urls": [URL]}])
def test_incomplete_page_without_an_earlier_supply_or_protocol_is_parsed_as_it_came(earlier):
    """Nothing to lose: no refetch, no error."""
    cut = COMPLETE[:COMPLETE.index(SPEC_HEADING)]
    session = _Session({})
    assert _checked_page(session, URL, cut, earlier) == cut
    assert session.asked == []


def test_incomplete_page_is_refetched_once():
    cut = COMPLETE[:COMPLETE.index(SPEC_HEADING)]
    session = _Session({URL: [_Resp(COMPLETE)]})
    assert _checked_page(session, URL, cut, EARLIER) == COMPLETE
    assert session.asked == [URL]


@pytest.mark.parametrize("answer", [_Resp("<html><title>ZM01</title>"), _Resp("", 503), TimeoutError("slow")])
def test_page_still_incomplete_after_the_refetch_is_skipped(answer):
    cut = COMPLETE[:COMPLETE.index(SPEC_HEADING)]
    session = _Session({URL: [answer]})
    assert _checked_page(session, URL, cut, {"id": "zm01", "voltage": "2.4-2.6"}) is None
    assert session.asked == [URL]


def _run_scrape(tmp_path, monkeypatch, listed: list[str], pages: dict[str, list], previous: list[dict],
                gone: frozenset = frozenset()):
    (tmp_path / "winsen.json").write_text(json.dumps({
        "source": "winsen", "scraped_at": "2026-11-01T06:00:00+00:00", "stats": {"sensor_count": len(previous)},
        "missed_scrapes": {}, "sensors": previous}), encoding="utf-8")
    session = _Session(pages)
    monkeypatch.setattr(winsen, "make_session", lambda *a, **k: session)
    monkeypatch.setattr(winsen, "_discover_product_urls", lambda s: listed)
    checked = []
    monkeypatch.setattr(winsen, "write_source_json", functools.partial(
        common.write_source_json, links_gone=lambda urls: checked.append(urls) or set(urls) <= gone))
    winsen.scrape_winsen(tmp_path)
    data = json.loads((tmp_path / "winsen.json").read_text(encoding="utf-8"))
    return data, session, checked


def test_scrape_keeps_last_record_for_a_page_incomplete_twice(tmp_path, monkeypatch):
    """The 11 pages of 2026-12-02: skipped with an error, and the carry keeps last month's record."""
    cut = COMPLETE[:COMPLETE.index(SPEC_HEADING)]
    other = f"{BASE_URL}/product/zm03.html"
    zm03 = _page().replace("ZM01", "ZM03").replace("zm01", "zm03")
    data, session, _ = _run_scrape(
        tmp_path, monkeypatch, [other, URL], {URL: [_Resp(cut), _Resp(cut)], other: [_Resp(zm03)]},
        [dict(EARLIER, name="ZM01", measures=["gas", "voc"], platforms=[])])
    assert session.asked == [URL, URL, other]
    assert data["stats"]["errors"] == 1
    kept = {s["id"]: s for s in data["sensors"]}
    assert kept["zm01"]["voltage"] == "2.4-2.6" and kept["zm01"]["protocol"] == ["i2c"]
    assert data["missed_scrapes"] == {"zm01": 1}
    assert kept["zm03"]["voltage"] == "2.4-2.6"


def test_scrape_keeps_last_records_whose_pages_are_refused(tmp_path, monkeypatch):
    """One page of MQ131's two, and the second copy of a page that came cut short."""
    high, low = f"{BASE_URL}/product/zm01-h.html", f"{BASE_URL}/product/zm01-l.html"
    cut_url = f"{BASE_URL}/product/zm02.html"
    others = [f"{BASE_URL}/product/zm1{n}.html" for n in range(12)]
    previous = [
        {"id": "zm01", "name": "ZM01", "measures": ["gas"], "platforms": [], "urls": [high, low]},
        {"id": "zm02", "name": "ZM02", "measures": ["gas"], "platforms": [], "urls": [cut_url], "voltage": "5"},
    ]

    def refusal(url):
        return wafer.WaferResponse(status_code=403, content=b"", headers={}, url=url)

    data, _, _ = _run_scrape(
        tmp_path, monkeypatch, [high, low, cut_url, *others],
        {high: [refusal(high)], low: [_Resp(COMPLETE)], cut_url: [_Resp(COMPLETE[:900]), refusal(cut_url)],
         **{url: [_Resp(_page().replace("ZM01", f"ZM1{n}"))] for n, url in enumerate(others)}}, previous)
    assert [s for s in data["sensors"] if s["id"] in ("zm01", "zm02")] == previous
    assert data["missed_scrapes"] == {} and data["stats"]["errors"] == data["stats"]["refused"] == 2


def test_scrape_refetches_last_scrape_pages_no_listing_links(tmp_path, monkeypatch):
    """ZH101 left Winsen's listings in 2026-12 while its page stayed up: it is scraped from the
    last file's URL. A last-scrape page that is gone is not an error; its record is dropped."""
    zh101 = f"{BASE_URL}/product/zh101.html"
    dead = f"{BASE_URL}/product/zx999.html"
    zh101_page = _page().replace("ZM01 MEMS VOC Gas Sensor Module", "ZH101- Light and Rainfall Composite Sensor")
    zh101_page = zh101_page.replace("ZM01", "ZH101").replace("zm01", "zh101")
    previous = [
        {"id": "zh101", "name": "ZH101", "measures": ["gas"], "platforms": [], "urls": [zh101]},
        {"id": "zx999", "name": "ZX999", "measures": ["gas"], "platforms": [], "urls": [dead]},
    ]
    data, session, checked = _run_scrape(
        tmp_path, monkeypatch, [URL], {URL: [_Resp(COMPLETE)], zh101: [_Resp(zh101_page)], dead: [_Resp("", 404)]},
        previous, gone=frozenset([dead]))
    assert sorted(session.asked) == sorted([URL, zh101, dead])
    assert data["stats"]["errors"] == 0
    assert sorted(s["id"] for s in data["sensors"]) == ["zh101", "zm01"]
    assert checked == [[dead]]


def test_a_listed_page_that_is_gone_is_a_dead_link_not_an_error(tmp_path, monkeypatch, caplog):
    """Winsen's menu linked three deleted pages in 2026-12: each run spent 3 of its 5 allowed errors
    on them. A 503 is still an error."""
    dead, busy = f"{BASE_URL}/product/zed100.html", f"{BASE_URL}/product/zx503.html"
    with caplog.at_level(logging.WARNING, logger=winsen.__name__):
        data, _, _ = _run_scrape(tmp_path, monkeypatch, [URL, dead, busy],
                                 {URL: [_Resp(COMPLETE)], dead: [_Resp("", 404)], busy: [_Resp("", 503)]}, [])
    assert data["stats"]["errors"] == 1
    assert [s["id"] for s in data["sensors"]] == ["zm01"]
    assert any("dead links on Winsen's site" in m and "zed100" in m for m in caplog.messages)


MENU = """<nav class="collapse"><ul class="nav nav-pills" id="mainNav">
<li><a href="/" class="nav-link">Home</a></li>
<li class="dropdown dropdown-mega"><a class="dropdown-item dropdown-toggle" href="https://www.winsen-sensor.com/co2-sensor/">Products</a>
<ul class="dropdown-menu"><li><div class="row">
<div class="col-lg-3"><span class="dropdown-mega-sub-title">Gas Sensor</span><ul class="dropdown-mega-sub-nav">
<li><a class="dropdown-item" href="https://www.winsen-sensor.com/indoor-air-quality/">IAQ sensor</a></li>
<li><a class="dropdown-item" href="https://www.winsen-sensor.com/nh3-sensor.html">NH3 Gas Sensor</a></li>
</ul></div>
<div class="col-lg-3"><span class="dropdown-mega-sub-title">Other Sensor</span><ul class="dropdown-mega-sub-nav">
<li><a class="dropdown-item" href="https://www.winsen-sensor.com/product/zmt510-a.html">Non-contact Boil-dry Protection Sensor</a></li>
</ul></div>
<div class="col-lg-3"><span class="dropdown-mega-sub-title">Application</span><ul class="dropdown-mega-sub-nav">
<li><a class="dropdown-item" href="https://www.winsen-sensor.com/new-energy-and-automotive/">Energy Storage</a></li>
</ul></div>
<div class="col-lg-3"><span class="dropdown-mega-sub-title">Test System</span><ul class="dropdown-mega-sub-nav">
<li><a class="dropdown-item" href="https://www.winsen-sensor.com/gas-sensor-test-system/">Gas Sensor Test System</a></li>
</ul></div></div></li></ul></li>
<li><a href="/about-us.html" class="nav-link">About Winsen</a></li>
<li class="dropdown"><a href="https://www.winsen-sensor.com/selection-guide/" class="dropdown-item dropdown-toggle">Application</a>
<ul class="dropdown-menu border-radius-0">
<li><a class="nav-link" href="https://www.winsen-sensor.com/selection-guide/automotive-sensor-solution.html">Automotive Sensor Solution</a></li>
<li><a class="nav-link" href="https://www.winsen-sensor.com/mining-sensor-solution.html">Mining Sensor Solutions </a></li>
</ul></li>
<li class="dropdown"><a href="#" class="dropdown-item dropdown-toggle">News</a>
<ul class="dropdown-menu border-radius-0">
<li><a class="nav-link" href="https://www.winsen-sensor.com/articles/">Blog</a></li>
<li><a class="nav-link" href="https://www.winsen-sensor.com/new_faq/">FAQ</a></li>
<li><a class="nav-link" href="https://www.winsen-sensor.com/knowledge">Sensor Knowledge</a></li>
<li><a class="dropdown-item" href="https://www.winsen-sensor.com/knowledge/ndir-sensor.html">NDIR</a></li>
<li><a class="nav-link" href="https://www.winsen-sensor.com/distributor-recruitment.html">Distributor Recruitment</a></li>
</ul></li>
<li><a href="https://manual.winsenelec.com/" class="nav-link" target="_blank">Download</a></li>
<li><a href="/contact-us.html" class="nav-link">Contact</a></li>
</ul></nav>
<div class="footer"><a href="https://www.winsen-sensor.com/footer-only/">Not in the menu</a></div>"""


def test_menu_links_are_the_listing_pages():
    assert _menu_listing_links(MENU) == [
        f"{BASE_URL}/co2-sensor/",
        f"{BASE_URL}/indoor-air-quality/",
        f"{BASE_URL}/nh3-sensor.html",
        f"{BASE_URL}/new-energy-and-automotive/",
        f"{BASE_URL}/selection-guide/",
        f"{BASE_URL}/selection-guide/automotive-sensor-solution.html",
        f"{BASE_URL}/mining-sensor-solution.html",
    ]
    assert _menu_listing_links("<html><body>no menu</body></html>") == []


def test_discovery_follows_menu_listings_once(monkeypatch):
    guide = f"{BASE_URL}/selection-guide/automotive-sensor-solution.html"
    texts = {guide: MENU + '<a href="https://www.winsen-sensor.com/product/zh101.html?searchid=5682">ZH101</a>'}
    fetched = []

    def fetch(session, url):
        fetched.append(url)
        return texts.get(url, MENU)

    monkeypatch.setattr(winsen, "CATEGORY_URLS", [f"{BASE_URL}/co2-sensor/", f"{BASE_URL}/flame-sensor/"])
    monkeypatch.setattr(winsen, "_fetch_category", fetch)
    found = winsen._discover_product_urls(None)
    assert found == [f"{BASE_URL}/product/zh101.html", f"{BASE_URL}/product/zmt510-a.html"]
    assert sorted(fetched) == sorted(set(fetched))  # each listing once
    assert set(fetched) == {f"{BASE_URL}/co2-sensor/", f"{BASE_URL}/flame-sensor/", *_menu_listing_links(MENU)}


def test_light_and_rain_sensor_measures_come_from_its_range():
    """ZH101 (2026-12 page): no rule matches its title, and the target default called it gas."""
    specs = {
        "target_gas": "Water & Light",
        "detection_principle": "Total reflection of light",
        "detection_range": "Rainfall：7*7mm（Rainfall detection area） Lighting directly above：1000～50000lx"
                           "（Light intensity detection range） Front light：1000～100000lx（Light intensity detection"
                           " range） Temperature：-40～85℃ Humidity：0～100%RH",
    }
    assert _classify_sensor("ZH101- Light and Rainfall Composite Sensor", specs) == (
        ["humidity", "light", "rain", "temperature"], None)
    # A target no keyword names is still a gas sensor
    assert _classify_sensor("MH-T5052B Infrared Sulfur Hexafluoride Sensor",
                            {"target_gas": "SF6", "detection_range": "0~2000ppm"})[0] == ["gas"]


@pytest.mark.parametrize("title,specs,expected", [
    ("MQ-7B Semiconductor Sensor for Carbon Monoxide",
     {"target_gas": "Carbon Monoxide", "detection_principle": "Semiconductor"}, (["co", "gas"], "semiconductor")),
    ("MP-7 Carbon Monoxide GAS SENSOR", {"target_gas": "CO gas"}, (["co", "gas"], None)),
    ("ME2-CO Electrochemical Carbon Monoxide Sensor", {}, (["co", "gas"], "electrochemical")),
    ("ZE33 Water Heater Gas Leakage and Incomplete Combustion Detection Module",
     {"target_gas": "CO, CH4"}, (["co", "gas"], None)),
    ("Atmospheric Monitoring Sensor Module ZEHS04", {"target_gas": "CO, SO2, NO2, O3 (Scalable PM2.5, PM10)"},
     (["co", "gas", "ozone", "particulate"], "laser")),
])
def test_carbon_monoxide_spelled_out_or_listed_as_a_target(title, specs, expected):
    assert _classify_sensor(title, specs) == expected


@pytest.mark.parametrize("title,target", [
    ("MH-Z19C NDIR CO2 Sensor", "CO2"),
    ("MH-Z1911A NDIR CO₂ Sensor", "CO₂"),
    ("ZC01 Methane CH4 Sensor Module for Mine Use", "Coal mine methane, co-existing gases"),
])
def test_carbon_dioxide_and_lower_case_co_are_not_carbon_monoxide(title, target):
    assert "co" not in _classify_sensor(title, {"target_gas": target})[0]


def test_pyroelectric_flame_sensors_are_not_motion_sensors():
    """RD-913FB1 and the RPFA913CC-CG (2026-12) say "pyroelectric effect": a flame's flicker, not motion."""
    assert _classify_sensor("RPFA913CC Pyro-electric Flame sensor", {"detection_principle": "pyroelectric effect"}) == (
        ["flame"], "pyroelectric")
    assert _classify_sensor("RDB223 Pyroelectric Infrared PIR Sensor", {"detection_principle": "pyroelectric effect"}) == (
        ["motion", "pir"], "pir")


@pytest.mark.parametrize("title,specs,measures,sensor_type", [
    ("Gas Flow Sensor FR03", {"target_gas": "Mass gas flow monitoring of gas medium in the pipe",
                              "detection_principle": "MEMS thermal principle"}, ["flow"], "mems"),
    ("FR08-H0A Thermal Mass Gas Flow Sensor", {"target_gas": "Dry, non-corrosive gas"}, ["flow"], None),
    ("Residential Ultrasonic Gas Flow Meter",
     {"target_gas": "CH4 methane, Natural Gas, LPG Gas and other combustible gas",
      "detection_principle": "Ultrasonic"}, ["flow"], "ultrasonic"),
])
def test_a_flow_meters_medium_is_not_a_measure(title, specs, measures, sensor_type):
    """FR03-FR20 and WSUS-CGL meter the flow of a gas; they don't detect one (2026-12 review)."""
    from scrapers.winsen import _classify_sensor
    found, found_type = _classify_sensor(title, specs)
    assert sorted(found) == measures
    if sensor_type:
        assert found_type == sensor_type


def test_a_gas_sensor_keeps_gas():
    from scrapers.winsen import _classify_sensor
    assert "gas" in _classify_sensor("MQ-2 Smoke Gas Sensor", {"target_gas": "LPG, smoke"})[0]


def test_the_summary_range_fills_the_description_only():
    """ZM01's spec table has its range in a four-cell row's second pair; the summary's "Detection
    range" fills the description (it lost "Range:" in 2026-12), not the measures."""
    from scrapers.winsen import _build_description, _extract_specs
    summary = ('<table><tr><td>Target:</td><td>VOC</td></tr><tr><td>Model:</td><td>ZM01</td></tr>'
               '<tr><td>Detection range:</td><td>0-5ppm</td></tr></table>')
    spec = ('<table><tr><td>Working voltage</td><td>2.5±0.1V</td><td>Working current</td><td>≤25mA</td></tr>'
            '<tr><td>Max heating power</td><td>80mW</td><td>Detection range</td><td>5ppm（alcohol）</td></tr></table>')
    specs = _extract_specs(f"<html>{summary}{spec}</html>")
    assert "detection_range" not in specs and specs["summary_range"] == "0-5ppm"
    assert _build_description("ZM01 MEMS VOC Gas Sensor Module", specs).endswith("Range: 0-5ppm")
    no_range = summary.replace("0-5ppm", "See Manul")
    assert "summary_range" not in _extract_specs(f"<html>{no_range}{spec}</html>")


def test_a_gas_detector_with_a_flow_sensor_keeps_gas(monkeypatch):
    from scrapers import winsen as scraper
    monkeypatch.setattr(scraper, "_classify_measures", lambda title, specs: (["flow", "gas"], None))
    assert scraper._classify_sensor("Gas Leak Detector with Flow Sensor", {})[0] == ["flow", "gas"]
    assert scraper._classify_sensor("Gas Flow Sensor FR03", {})[0] == ["flow"]


def test_a_range_without_a_number_gives_way_to_the_summarys():
    from scrapers.winsen import _build_description
    specs = {"detection_range": "See manual", "summary_range": "0-5ppm"}
    assert _build_description("ZM01 Module", specs) == "ZM01 Module. Range: 0-5ppm"
    assert _build_description("WPAS12 Sensor", {"detection_range": "Pamb"}) == "WPAS12 Sensor"


@pytest.mark.parametrize("title,specs,sensor_type", [
    ("Residential Gas Flow Meter", {"target_gas": "Natural Gas, LPG and other combustible gas"}, None),
    ("Hydrogen Flow Sensor", {"target_gas": "H2"}, None),
    ("Residential Ultrasonic Gas Flow Meter", {"target_gas": "CH4 methane"}, "ultrasonic"),
    ("Gas Flow Sensor FR03", {"detection_principle": "MEMS thermal principle"}, "mems"),
])
def test_a_flow_meters_type_is_not_its_gases(title, specs, sensor_type):
    """Without a principle row the metered gas set the type (catalytic, electrochemical)."""
    from scrapers.winsen import _classify_sensor
    measures, found = _classify_sensor(title, specs)
    assert "flow" in measures and "gas" not in measures and found == sensor_type


@pytest.mark.parametrize("principle", ["Ultrasonic", "Ultrasound", "ultrasound"])
def test_an_ultrasound_principle_is_ultrasonic(principle):
    """US1000 says "Ultrasonic", US1001 and US1010 "Ultrasound": one family, one type."""
    from scrapers.winsen import _type_from_principle
    assert _type_from_principle(principle) == "ultrasonic"
