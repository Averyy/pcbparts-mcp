"""Maxbotix ultrasonic/LiDAR sensor scraper (Shopify API)."""

import logging
import re
from html import unescape
from pathlib import Path

import wafer

from .common import attempt_cap, make_sensor_entry, normalize_sensor_id, write_source_json

logger = logging.getLogger(__name__)

# Products to skip (non-sensor items: accessories, mounting hardware, cables, etc.)
SKIP_KEYWORDS = {
    "subscription", "converter", "accessory", "cable", "bracket",
    "pin connector", "pin header", "discovery call", "options",
    "mounting", "hardware kit", "voltage regulator", "regulator",
    "maxtemp", "hr-maxtemp", "radio bridge", "power supply",
    "horn kit", "wr mounting", "snap-on horn",
}

# Product type -> sensor type mapping
PRODUCT_TYPE_MAP = {
    "tof lidar": "tof",
    "time of flight": "tof",
}

MB_MODEL_RE = re.compile(r'\b(MB\d{3,5}[A-Z]*)\b', re.IGNORECASE)

# Products that also report presence in a zone: ParkSonar/ProxSonar ("7-foot detection zone for
# proximity information", high/low output), vehicle detection ("a preset 1.5 m proximity zone")
# and ProxiView ("optical proximity sensing"). Plain rangefinders say none of these.
PROXIMITY_RE = re.compile(r"\bproximity\s+(?:information|zone|sens(?:ing|or))\b", re.IGNORECASE)


def product_measures(sensor_type: str, body: str) -> list[str]:
    """Distance for every rangefinder, plus proximity when the product reports a detection zone."""
    measures = ["distance", "lidar", "tof"] if sensor_type == "tof" else ["distance", "ultrasonic"]
    if PROXIMITY_RE.search(re.sub(r'<[^>]+>', ' ', unescape(body))):
        measures.append("proximity")
    return sorted(measures)


def product_protocols(title: str, body: str, model: str) -> list[str]:
    """Read product outputs, with documented family fallbacks for terse listings."""
    text = re.sub(r'<[^>]+>', ' ', unescape(body)).lower()
    title = title.lower()
    model = model.lower()
    if model in {"mb1710", "mb1711"} or "usb" in title:
        return ["usb"]
    if model == "mb1712" or "i2c" in title:
        return ["i2c"]
    if model == "mb8000":
        return ["i2c", "uart"]
    if "parksonar" in title or "lv-proxsonar" in title:
        return ["gpio", "uart"]
    if model in {"mb8460", "mb8480"}:
        return ["uart"]
    if "analog envelope" in text or "analog voltage envelope" in text or "maxsonar-ae" in title or "maxsonar-csa" in title:
        return ["analog", "uart"]
    if any(family in title for family in ("lv-maxsonar", "xl-maxsonar", "hrlv-maxsonar", "hrlv-shortrange", "irxl-maxsonar")):
        return ["analog", "pwm", "uart"]
    protocols = set()
    if "analog voltage" in text:
        protocols.add("analog")
    if "pulse-width" in text or "pulse width" in text:
        protocols.add("pwm")
    if "serial" in text or "uart" in text:
        protocols.add("uart")
    if "i2c" in text:
        protocols.add("i2c")
    return sorted(protocols)


def scrape_maxbotix(output_dir: Path) -> None:
    """Scrape Maxbotix Shopify store for ultrasonic/LiDAR distance sensors."""
    url = "https://www.maxbotix.com/products.json?limit=250"
    logger.info("Downloading Maxbotix product catalog...")
    resp = wafer.get(url, timeout=30, attempt_timeout=attempt_cap(30))
    resp.raise_for_status()
    data = resp.json()
    products = data.get("products", [])
    logger.info(f"Found {len(products)} Maxbotix products")

    sensors = []
    skipped_retired = 0
    skipped_non_sensor = 0
    skipped_no_model = 0

    for product in products:
        title = product.get("title", "")
        handle = product.get("handle", "")
        product_type = product.get("product_type", "")

        # Retired products stay out, unlike Winsen's discontinued ones: MaxBotix replaces a retired
        # product's listing with its part numbers ("This lists retired Products by Base Model MB7760
        # ..."), no description, output or supply, so a record would hold only a name. The two in
        # 2026-12 (4-20HR/4-20SC-MaxSonar-WR) name a 4-20 mA converter, MB7900, as their replacement.
        if "RETIRED" in title.upper():
            skipped_retired += 1
            continue

        # Skip non-sensor products
        title_lower = title.lower()
        if any(kw in title_lower for kw in SKIP_KEYWORDS):
            skipped_non_sensor += 1
            continue

        # Extract all MB model numbers from title and variant SKUs
        all_models = set()
        for m in MB_MODEL_RE.findall(title):
            all_models.add(m.upper())
        for variant in product.get("variants", []):
            sku = variant.get("sku") or ""
            for m in MB_MODEL_RE.findall(sku):
                all_models.add(m.upper())

        if not all_models:
            skipped_no_model += 1
            continue

        # Build product URL
        product_url = f"https://www.maxbotix.com/products/{handle}"

        # Determine sensor type from product_type
        sensor_type = "ultrasonic"  # default for Maxbotix
        pt_lower = product_type.lower()
        for pattern, stype in PRODUCT_TYPE_MAP.items():
            if pattern in pt_lower:
                sensor_type = stype
                break

        # Build description from body_html (strip tags, decode entities, truncate)
        body = product.get("body_html") or ""
        desc = re.sub(r'<[^>]+>', ' ', body).strip()
        desc = unescape(desc)
        desc = re.sub(r'\s+', ' ', desc)
        if len(desc) > 200:
            desc = desc[:197] + "..."
        if not desc:
            desc = None

        # Create one entry per model number
        for model in sorted(all_models):
            sensor_id = normalize_sensor_id(model)
            if not sensor_id:
                continue

            sensors.append(make_sensor_entry(
                sensor_id=sensor_id,
                name=model,
                measures=product_measures(sensor_type, body),
                platforms=[],
                urls=[product_url],
                description=desc,
                manufacturer="MaxBotix",
                sensor_type=sensor_type,
                protocol=product_protocols(title, body, model),
            ))

    # Deduplicate by sensor_id (same model can appear in multiple products)
    seen = {}
    deduped = []
    for s in sensors:
        sid = s["id"]
        if sid not in seen:
            seen[sid] = s
            deduped.append(s)
        else:
            # Merge URLs
            existing = seen[sid]
            for u in s.get("urls", []):
                if u not in existing.get("urls", []):
                    existing.setdefault("urls", []).append(u)
    sensors = deduped

    logger.info(f"Skipped {skipped_retired} retired, {skipped_non_sensor} non-sensor, {skipped_no_model} no-model products")
    stats = {
        "sensor_count": len(sensors),
        "total_products": len(products),
        "skipped_retired": skipped_retired,
        "skipped_non_sensor": skipped_non_sensor,
        "skipped_no_model": skipped_no_model,
    }
    write_source_json("maxbotix", url, sensors, stats, output_dir)
