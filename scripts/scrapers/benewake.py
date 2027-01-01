"""Benewake LiDAR/ToF distance sensor scraper."""

import logging
import re
from pathlib import Path

import wafer

from .common import RefusedPages, attempt_cap, make_sensor_entry, make_session, raise_if_refused, write_source_json

logger = logging.getLogger(__name__)

BASE_URL = "https://en.benewake.com"

# Regex for extracting model name from page text.
# Matches Benewake model patterns: TF-Luna, TF02-Pro-W, TFA1200-L, Horn-RT, VLS-H5, NOVA20
# Allows multiple hyphen+short-alphanum groups to handle "TF02-Pro-W".
# Each hyphen group is max 5 chars to avoid matching slugs like "tfa1200-kilometer-..."
# NOVA needs its digits: TF-NOVA is a TF model, and a bare "Nova" is a product-line word.
# SR-series robot LiDARs are left out: SR18's page offers only a pre-order (2026-12).
MODEL_RE = re.compile(r'\b((?:TF|Horn|VL)[A-Za-z0-9]*(?:-[A-Za-z0-9]{1,5})*|NOVA\d+)\b', re.IGNORECASE)

# Some product titles use "TFMini Plus" (space-separated) — regex won't capture "Plus".
# Map known space-separated model names to their canonical forms.
TITLE_FIXUPS = {
    "TFMini Plus": "TFmini-Plus",
    "TFmini Plus": "TFmini-Plus",
    "Horn-X2 Pro": "Horn-X2-Pro",
    "Horn X2 Pro": "Horn-X2-Pro",
}

# Non-product slugs to skip
SKIP_SLUGS = {"IndustrialProduct", "about", "contact", "news", "support", "download"}
# Product pages left out on purpose: the SR-series robot LiDARs (SR18's page offers only a
# pre-order, 2026-12). Not fetched, so they aren't counted as pages the scrape failed to read.
LEFT_OUT_SLUG_RE = re.compile(r"SR\d+", re.IGNORECASE)

# A version sold under its own model name, with its own datasheet and manual, that the site lists
# only as documents on the parent's download page: the parent's product page and menu row name both
# versions' interfaces. The version gets its own record, and the parent loses its interfaces.
# TF02-Pro-W-485 (download page /DataDownload/index_pid_20_lcid_75.html): RS-485/Modbus only,
# DC 7-30 V; TF02-Pro-W itself is UART/I²C at 4.8-5.5 V. Not TF03/TF350: one manual covers
# their UART, RS-485 and CAN versions alike.
VARIANTS = {
    "tf02prow": [{
        "name": "TF02-Pro-W-485",
        "protocols": ["rs485"],
        "url": BASE_URL + "/uploadfiles/2025/04/20250430175656702.pdf",  # TF02-Pro-W-485 User Manual
        "description": ("TF02-Pro-W-485 is the RS-485 (Modbus) version of the TF02-Pro-W self-cleaning "
                        "LiDAR for bulk material level detection, with a wider input voltage and reverse "
                        "voltage protection."),
    }],
}


def _make_sensor_id(model_name: str) -> str:
    """Create a sensor ID from a Benewake model name.

    Simple lowercase + strip non-alphanumeric. No prefix/suffix stripping
    since Benewake product names ARE the sensor IDs.
    """
    return re.sub(r'[^a-z0-9]', '', model_name.lower())


# Interface names in the product menu -> protocol tags. Ethernet, GMSL and 1000Base-T have no
# tag in the catalog vocabulary, so those parts get none rather than a guessed serial bus.
INTERFACE_PROTOCOLS = [
    (re.compile(r"\bUART\b", re.I), "uart"),
    (re.compile(r"\bI²C\b|\bI2C\b|\bIIC\b", re.I), "i2c"),
    # "I/O": the switching-value output mode (TF-NOVA: "configured for I/O output mode")
    (re.compile(r"\bI/O\b", re.I), "gpio"),
    (re.compile(r"\bRS-?485\b", re.I), "rs485"),
    (re.compile(r"\bRS-?232\b", re.I), "rs232"),
    (re.compile(r"\bCAN\b"), "can"),
    (re.compile(r"\bSPI\b"), "spi"),
]


def product_interfaces(html: str) -> dict[str, list[str]]:
    """Protocols per product path from the product menu's "Interface" rows.

    Every page carries the menu, e.g. `<a class="pro3_list" href="/tf-nova">` ...
    `Interface<span>UART, I/O, I²C</span>`. A row that names no known bus maps to [].
    """
    interfaces = {}
    for href, body in re.findall(r'<a class="pro3_list" href="([^"]+)">(.*?)</a>', html, re.S):
        row = re.search(r"Interface\s*<span>(.*?)</span>", body, re.S)
        if row:
            interfaces[href] = sorted({tag for pattern, tag in INTERFACE_PROTOCOLS if pattern.search(row.group(1))})
    return interfaces


def _discover_product_urls() -> tuple[list[str], dict[str, list[str]]]:
    """Discover product page URLs, and each listed product's interfaces, from the homepage."""
    resp = wafer.get(BASE_URL + "/", timeout=15, attempt_timeout=attempt_cap(15))
    resp.raise_for_status()
    html = resp.text

    urls = set()

    # Pattern 1: /Slug/index.html (most products)
    for slug in re.findall(r'href="/([^/"]+)/index\.html"', html):
        if slug not in SKIP_SLUGS and not LEFT_OUT_SLUG_RE.fullmatch(slug):
            urls.add(f"/{slug}/index.html")

    # Pattern 2: /tf-something or /tfXXX-something (alternate product pages)
    for path in re.findall(r'href="(/(?:tf|TF|horn|Horn|vl|VL)[^"]*)"', html):
        # Skip index.html ones already captured
        if "/index.html" not in path:
            urls.add(path)

    return sorted(urls), product_interfaces(html)


def _extract_protocols_from_meta(description: str) -> list[str]:
    """Extract protocols mentioned in the meta description."""
    if not description:
        return []
    protocols = set()
    if "UART" in description.upper():
        protocols.add("uart")
    if "I2C" in description.upper() or "I²C" in description:
        protocols.add("i2c")
    if "SPI" in description.upper():
        protocols.add("spi")
    if "RS-485" in description.upper() or "RS485" in description.upper() or "Modbus" in description:
        protocols.add("rs485")
    # CAN bus: case-sensitive for standalone "CAN", plus "can/" pattern (e.g. "can/rs485")
    if re.search(r'\bCAN\b|DroneCAN\b|\bcan/', description):
        protocols.add("can")
    return sorted(protocols)


def scrape_benewake(output_dir: Path) -> None:
    """Scrape Benewake product pages for LiDAR/ToF distance sensors."""
    source_url = BASE_URL
    logger.info("Discovering Benewake products from homepage...")

    product_paths, interfaces = _discover_product_urls()
    logger.info(f"Found {len(product_paths)} product pages")

    session = make_session(15)
    sensors = []
    errors = 0
    refused = RefusedPages(len(product_paths))

    for path in product_paths:
        url = BASE_URL + path
        try:
            resp = session.get(url, timeout=15)
            raise_if_refused(resp)
            if resp.status_code != 200:
                logger.warning(f"Benewake {path}: HTTP {resp.status_code}")
                errors += 1
                continue

            html = resp.text

            # Extract title and meta description
            title_match = re.search(r'<title>([^<]+)', html)
            title = title_match.group(1) if title_match else ""
            meta_match = re.search(r'<meta[^>]+name="description"[^>]+content="([^"]+)"', html)
            description = meta_match.group(1).strip() if meta_match else None

            # Apply fixups for space-separated names (e.g., "TFMini Plus" → "TFmini-Plus")
            def apply_fixups(text: str) -> str:
                for old, new in TITLE_FIXUPS.items():
                    text = text.replace(old, new)
                return text

            # Extract model name: try meta description first (has canonical names),
            # then title, then URL slug
            model_match = None
            if description:
                model_match = MODEL_RE.search(apply_fixups(description))
            if not model_match:
                model_match = MODEL_RE.search(apply_fixups(title))
            if not model_match:
                slug = path.split("/")[1] if "/" in path else path.lstrip("/")
                model_match = MODEL_RE.search(slug)
            if not model_match:
                logger.debug(f"Benewake {path}: no model name found")
                errors += 1
                continue

            model_name = model_match.group(1)
            sensor_id = _make_sensor_id(model_name)
            if not sensor_id or len(sensor_id) < 3:
                errors += 1
                continue

            # Truncate description
            if description and len(description) > 200:
                description = description[:197] + "..."

            # The product menu's Interface row is the spec; the meta description is a fallback
            # for a product the menu doesn't list
            protocols = (interfaces[path] if path in interfaces
                         else product_interfaces(html).get(path, _extract_protocols_from_meta(description)))
            variants = VARIANTS.get(sensor_id, [])
            for variant in variants:
                protocols = [p for p in protocols if p not in variant["protocols"]]

            sensors.append(make_sensor_entry(
                sensor_id=sensor_id,
                name=model_name,
                measures=["distance", "lidar"],
                platforms=[],
                urls=[url],
                description=description,
                manufacturer="Benewake",
                sensor_type="tof",
                protocol=protocols or None,
            ))
            for variant in variants:
                sensors.append(make_sensor_entry(
                    sensor_id=_make_sensor_id(variant["name"]),
                    name=variant["name"],
                    measures=["distance", "lidar"],
                    platforms=[],
                    urls=[variant["url"], url],
                    description=variant["description"],
                    manufacturer="Benewake",
                    sensor_type="tof",
                    protocol=variant["protocols"],
                ))

        except Exception as e:
            logger.warning(f"Benewake {path}: {e}")
            errors += 1
            refused.add(e, url)

    # Deduplicate by sensor_id (keep first seen)
    seen = {}
    deduped = []
    for s in sensors:
        sid = s["id"]
        if sid not in seen:
            seen[sid] = s
            deduped.append(s)
    sensors = deduped

    logger.info(f"Scraped {len(sensors)} Benewake sensors ({errors} errors)")
    stats = {
        "sensor_count": len(sensors),
        "total_pages_checked": len(product_paths),
        "errors": errors,
        "refused": refused.count,
    }
    write_source_json("benewake", source_url, sensors, stats, output_dir, refused=refused)
