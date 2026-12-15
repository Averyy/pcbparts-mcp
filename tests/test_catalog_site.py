import re
import sys
from html import unescape
from pathlib import Path
from xml.etree import ElementTree

from pcbparts_mcp.db import DEFAULT_DB_PATH

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_site import LANDING_PAGES, PAGES, ROOT, SENSORS, build, chrome, price_breaks, shared_asset_version


def test_published_pages_preserve_diagrams_and_have_one_canonical_url(tmp_path):
    build(DEFAULT_DB_PATH, ROOT / "data/part_observations.json", tmp_path)
    sitemap = ElementTree.parse(ROOT / "landing/sitemap.xml")
    urls = {
        node.text for node in sitemap.findall(".//{*}loc") if "/parts/" in node.text
    }
    published = set()
    for page in tmp_path.rglob("index.html"):
        html = page.read_text(encoding="utf-8")
        url = f"https://pcbparts.dev/parts/{page.relative_to(tmp_path).as_posix().removesuffix('index.html')}"
        assert re.findall(r'<link rel="canonical" href="(.*?)">', html) == [url]
        published.add(url)
        diagrams = re.findall(r"<svg\b.*?</svg\s*>", html, re.DOTALL)
        assert len(diagrams) == len(re.findall(r"<svg\b", html))
        for diagram in diagrams:
            ElementTree.fromstring(diagram)
    assert published == urls


def test_pages_preload_the_font_their_stylesheets_load(tmp_path):
    build(DEFAULT_DB_PATH, ROOT / "data/part_observations.json", tmp_path)
    loaded = {
        url
        for css in (tmp_path / "assets").glob("*.css")
        for url in re.findall(r"url\(([^)]+\.woff2[^)]*)\)", css.read_text(encoding="utf-8"))
    }
    preloads = {
        href
        for page in tmp_path.rglob("index.html")
        for href in re.findall(
            r'<link rel="preload" as="font"[^>]*href="([^"]+)"', page.read_text(encoding="utf-8")
        )
    }
    assert preloads and preloads <= loaded


def test_every_page_shares_one_header_and_footer(tmp_path):
    build(DEFAULT_DB_PATH, ROOT / "data/part_observations.json", tmp_path)
    header, footer = chrome()
    for name in LANDING_PAGES:
        html = (ROOT / "landing" / name).read_text(encoding="utf-8")
        assert header in html and footer in html, f"run scripts/build_site.py --chrome ({name})"
    guide = re.sub(r"\?v=\w+", "", (tmp_path / "bme280" / "index.html").read_text(encoding="utf-8"))
    assert footer in guide
    assert header.replace('href="/parts/bme280/"', 'href="/parts/bme280/" aria-current="page"') in guide


def test_shared_page_assets_carry_their_current_version():
    pages = [ROOT / "landing" / name for name in LANDING_PAGES] + [ROOT / "catalog_site/layout.html"]
    for page in pages:
        html = page.read_text(encoding="utf-8")
        assert not re.search(r"/home/(?:home|chrome)\.(?:css|js)(?!\?v=)", html), page.name
        for name, version in re.findall(r"/home/((?:home|chrome)\.(?:css|js))\?v=(\w+)", html):
            assert version == shared_asset_version(name), f"run scripts/build_site.py --chrome ({page.name})"


def test_repeated_price_breaks_are_shown_once():
    tiers = [(1, 11.6461), (100, 7.5964), (102, 7.5964), (104, 7.5964), (500, 7.0), (1000, 7.0)]
    assert price_breaks(tiers) == [(1, 11.6461), (100, 7.5964), (500, 7.0)]


def test_copyable_sensor_configs_preserve_esphome_yaml(tmp_path):
    build(DEFAULT_DB_PATH, ROOT / "data/part_observations.json", tmp_path)
    for name, sensor in SENSORS.items():
        slug = PAGES[name]["slug"]
        page = (tmp_path / slug / "index.html").read_text(encoding="utf-8")
        code = re.search(r"<pre><code>(.*?)</code></pre>", page, re.DOTALL)[1]
        assert unescape(re.sub("<[^>]+>", "", code)) == sensor["yaml"].rstrip()
