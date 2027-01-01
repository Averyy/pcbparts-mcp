"""Hi-Link mmWave radar sensor scraper."""

import logging
import re
from html import unescape
from pathlib import Path

import wafer

from .common import RefusedPages, make_sensor_entry, make_session, raise_if_refused, write_source_json

# Keywords in Hi-Link titles/descriptions that indicate additional measures
HILINK_EXTRA_MEASURES = {
    "distance": ["liquid level", "ranging", "range measurement", "distance"],
    "biometric": ["heartbeat", "respiratory", "breathing", "heart rate", "sleep monitor"],
    "magnetic_field": ["magnetometer", "magnetic", "compass", "9-axis", "9 axis", "10-axis", "10 axis"],
    "pressure": ["barometer", "barometric", "pressure", "10-axis", "10 axis"],
}

# Phrases in a product's own text (the Introduction tab) saying it measures distance: "enabling
# ranging, angle measurement", "Distance measurement accuracy 0.15 m", "Ranging accuracy". Not the
# bare word "distance": a Doppler switch's "Sensing distance: hanging height 4-5m" (LD020) is its
# detection range, not a measurement it reports.
INTRO_DISTANCE_RE = re.compile(
    r"\branging\b|\bdistance measurement|\bdistance,\s*angle|\brange measurement", re.IGNORECASE
)

# Interfaces named in a product's own text. "serial": "TTL serial port", "supports serial output".
# Word starts, not substrings: "RESPIRATORY" holds "SPI"; "UARTs", "GPIO19", "IIC1_SCL" count.
HILINK_PROTOCOLS = [
    ("uart", re.compile(r"\bUART|\bserial\b", re.IGNORECASE)),
    ("gpio", re.compile(r"\bGPIO", re.IGNORECASE)),
    ("i2c", re.compile(r"\bI2C|\bIIC", re.IGNORECASE)),
    ("spi", re.compile(r"\bSPI\b", re.IGNORECASE)),
    ("rs485", re.compile(r"\bRS-?485\b", re.IGNORECASE)),
]

# The output every radar in a band has, which most pages show only in images (checked 2026-12-02).
# 5.8 and 10 GHz modules are X-band Doppler switches with an OUT pin that goes high on motion
# (LD012 "Inductive OUT=1", LD020/LD021 "OUT: TTL high level output", LD1040/LD1040C "OUT:
# high/low level output"); none reports over a UART unless its page says so (LD1040C's TX/RX).
# 24, 60 and 79 GHz modules are FMCW radars whose MCU reports over a UART (LD2410D "TTL serial
# port command", LD2411 TXD/RXD, LD2423 "TTL serial port tool", LD6001's TTL serial RX/TX pins).
BAND_PROTOCOLS = {"5.8GHz": "gpio", "10GHz": "gpio", "24GHz": "uart", "60GHz": "uart", "79GHz": "uart"}


logger = logging.getLogger(__name__)

BASE_URL = "https://www.hlktech.net"

# Categories to scrape — each has its own listing URL pattern
CATEGORIES = {
    "RadarModule": {
        "default_measures": ["motion", "radar"],
        "sensor_type": "radar",
    },
    "GyroscopeModule": {
        "default_measures": ["acceleration", "gyroscope"],
        "sensor_type": "imu",
    },
}
LISTING_URL = BASE_URL + "/index.php?id=product&cate={category}&pageid={page}"

# Regex for Hi-Link model numbers (LD-series radar + AS-series IMU)
MODEL_RE = re.compile(
    r'\b(LD\d{3,5}[A-Z0-9]*|HLK-LD\d{3,5}[A-Z0-9]*|'
    r'AS\d{3}(?:-\d+)?|HLK-AS\d{3}(?:-\d+)?)\b',
    re.IGNORECASE,
)

# Non-sensor products to skip
SKIP_KEYWORDS = {"test kit", "testing kit", "testing board", "test board",
                 "bracket", "cable", "adapter", "power supply"}


def _make_sensor_id(model_name: str) -> str:
    """Create sensor ID from Hi-Link model name.

    Normalizes HLK-LD2410 → ld2410, HLK-AS201-9 → as2019 (strip HLK- prefix, lowercase).
    """
    s = model_name.lower()
    s = re.sub(r'^hlk-', '', s)
    return re.sub(r'[^a-z0-9]', '', s)


def _discover_products(session: wafer.SyncSession, category: str) -> list[tuple[str, str]]:
    """Discover all product pages from the paginated listing for a category.

    Returns list of (url, title) tuples.
    """
    all_products = []
    seen_urls = set()

    for page in range(1, 20):  # safety limit
        url = LISTING_URL.format(category=category, page=page)
        resp = session.get(url, timeout=15)
        raise_if_refused(resp)
        if resp.status_code != 200:
            break

        html = resp.text
        # Extract product links with titles
        products = re.findall(
            r'<a href="(https://www\.hlktech\.net/index\.php\?id=\d+)" title="([^"]+)">',
            html,
        )
        if not products:
            break

        page_count = 0
        for prod_url, title in products:
            if prod_url not in seen_urls:
                seen_urls.add(prod_url)
                all_products.append((prod_url, title))
                page_count += 1

        if page_count == 0:
            break  # No new products on this page

    return all_products


def _product_text(html: str) -> str:
    """The product's own text on a detail page: its Introduction tab (#content-intro), as text.

    The rest of the page is the site menu and footer, which name other products ("5 UART Gigabit
    Router WiFi Module" is on every page), so it can't say what this product has.
    """
    start = html.find('id="content-intro"')
    if start < 0:
        return ""
    start = html.find(">", start) + 1
    end = html.find('class="footer"', start)
    end = html.rfind("<", start, end) if end > 0 else len(html)  # the footer's opening tag
    block = html[start:max(end, start)]
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", block))).strip()


# The radar chip's IO list some pages copy into the product text: "Available IOs: --- 1 SPI Channels
# --- 1 CAN2.0/CAN-FD --- 3 UARTs --- 1 I2Cs" (LD6002C) names the chip's pins, not the module's.
# Each item is up to four words, so the last one ends even when prose follows it.
_CHIP_IO_LIST = re.compile(
    r"\bAvailable\s+IOs?\s*:\s*(?:-{2,}\s*(?!-)\S+(?:\s+(?!-{2,})\S+){0,3}\s*)+", re.IGNORECASE
)


def _extract_protocols(title: str, product_text: str, band: str | None = None) -> list[str]:
    """Interfaces named in the product's title or its own text (see `_product_text`) outside a
    chip's IO list, plus the output its frequency band always has (`BAND_PROTOCOLS`)."""
    text = f"{title} {_CHIP_IO_LIST.sub(' ', product_text)}"
    found = {tag for tag, pattern in HILINK_PROTOCOLS if pattern.search(text)}
    if band in BAND_PROTOCOLS:
        found.add(BAND_PROTOCOLS[band])
    return sorted(found)


def _infer_hilink_measures(title: str, product_text: str, default_measures: list[str]) -> list[str]:
    """The category's measures, plus extras named in the title (liquid level, ranging, heartbeat,
    magnetometer...) and distance when the product's own text says it measures distance."""
    measures = set(default_measures)
    text_lower = title.lower()
    for measure, keywords in HILINK_EXTRA_MEASURES.items():
        if any(kw in text_lower for kw in keywords):
            measures.add(measure)
    if INTRO_DISTANCE_RE.search(product_text):
        measures.add("distance")
    return sorted(measures)


def _detect_frequency(title: str) -> str | None:
    """Detect radar frequency band from product title text.

    Uses title (not full HTML) to avoid false matches from navigation links.
    """
    text = title.lower()
    # Check most specific patterns first
    if "5.8g" in text:
        return "5.8GHz"
    if "60g" in text:
        return "60GHz"
    if "79g" in text or "80g" in text:
        return "79GHz"
    if "10g" in text:
        return "10GHz"
    if "24g" in text:
        return "24GHz"
    return None


def scrape_hilink(output_dir: Path) -> None:
    """Scrape Hi-Link sensor product pages (radar + gyroscope modules)."""
    source_url = BASE_URL + "/index.php?id=product"
    logger.info("Discovering Hi-Link sensor products...")

    session = make_session(15)

    # Discover products across all categories
    all_products = []
    product_categories = {}  # url -> category name
    for category in CATEGORIES:
        cat_products = _discover_products(session, category)
        logger.info(f"  {category}: {len(cat_products)} products")
        for prod_url, title in cat_products:
            product_categories[prod_url] = category
        all_products.extend(cat_products)

    logger.info(f"Found {len(all_products)} total sensor products")

    # First pass: extract model names from listing titles
    model_data: dict[str, dict] = {}
    skipped_non_sensor = 0

    for prod_url, title in all_products:
        title_lower = title.lower()
        category = product_categories.get(prod_url, "RadarModule")
        cat_config = CATEGORIES.get(category, CATEGORIES["RadarModule"])

        # Skip test kits, accessories
        if any(kw in title_lower for kw in SKIP_KEYWORDS):
            skipped_non_sensor += 1
            continue

        # Extract model names from title
        models = MODEL_RE.findall(title)
        if not models:
            continue

        # Use the FIRST model match
        model = models[0].upper()
        if model.startswith("HLK-"):
            model = model[4:]

        sensor_id = _make_sensor_id(model)
        if not sensor_id or len(sensor_id) < 3:
            continue

        if sensor_id not in model_data:
            model_data[sensor_id] = {
                "model": model,
                "urls": [],
                "titles": [],
                "detail_url": None,
                "category": category,
                "sensor_type": cat_config["sensor_type"],
                "default_measures": cat_config["default_measures"],
            }
        entry = model_data[sensor_id]
        if prod_url not in entry["urls"]:
            entry["urls"].append(prod_url)
        entry["titles"].append(title)
        if not entry["detail_url"]:
            entry["detail_url"] = prod_url

    logger.info(f"Found {len(model_data)} unique models, {skipped_non_sensor} non-sensor skipped")

    # Second pass: visit detail pages for richer data
    sensors = []
    errors = 0
    refused = RefusedPages(len(model_data))

    for sensor_id, data in sorted(model_data.items()):
        detail_url = data["detail_url"]
        if not detail_url:
            continue

        # Radar band from the product title (radar only), which also gives its output
        freq = _detect_frequency(data["titles"][0]) if data["category"] == "RadarModule" else None
        try:
            resp = session.get(detail_url, timeout=15)
            raise_if_refused(resp)
            if resp.status_code != 200:
                errors += 1
                sensors.append(make_sensor_entry(
                    sensor_id=sensor_id,
                    name=data["model"],
                    measures=data["default_measures"],
                    platforms=[],
                    urls=data["urls"][:3],
                    manufacturer="Hi-Link",
                    sensor_type=data["sensor_type"],
                    protocol=_extract_protocols(data["titles"][0], "", freq) or None,
                ))
                continue

            html = resp.text
            product_text = _product_text(html)
            if 'id="content-intro"' not in html:  # some tabs hold only images: that's no layout change
                logger.warning(f"Hi-Link {sensor_id}: no Introduction tab on {detail_url}")

            # Protocols from the title and the product's own text, not the site menu, and the band
            protocols = _extract_protocols(data["titles"][0], product_text, freq)

            # Build description
            desc = data["titles"][0]
            if freq:
                desc = f"{freq} {desc}"
            if len(desc) > 200:
                desc = desc[:197] + "..."

            # Measures: category defaults, extras from the title, distance from the product text
            measures = _infer_hilink_measures(desc, product_text, data["default_measures"])

            sensors.append(make_sensor_entry(
                sensor_id=sensor_id,
                name=data["model"],
                measures=measures,
                platforms=[],
                urls=data["urls"][:3],
                description=desc,
                manufacturer="Hi-Link",
                sensor_type=data["sensor_type"],
                protocol=protocols or None,
            ))

        except Exception as e:
            logger.warning(f"Hi-Link {sensor_id}: {e}")
            errors += 1
            if refused.add(e, detail_url, sensor_id):
                continue
            sensors.append(make_sensor_entry(
                sensor_id=sensor_id,
                name=data["model"],
                measures=data["default_measures"],
                platforms=[],
                urls=data["urls"][:3],
                manufacturer="Hi-Link",
                sensor_type=data["sensor_type"],
                protocol=_extract_protocols(data["titles"][0], "", freq) or None,
            ))

    logger.info(f"Scraped {len(sensors)} Hi-Link sensors ({errors} errors)")
    stats = {
        "sensor_count": len(sensors),
        "total_products": len(all_products),
        "skipped_non_sensor": skipped_non_sensor,
        "errors": errors,
        "refused": refused.count,
    }
    write_source_json("hilink", source_url, sensors, stats, output_dir, refused=refused)
