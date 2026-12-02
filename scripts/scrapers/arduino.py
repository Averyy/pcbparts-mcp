"""Arduino Library Index sensor scraper."""

import logging
import re
from pathlib import Path

import wafer

from build_sensor_db import description_quality, strip_software_prefix

from .common import (
    _known_sensor_ids,
    attempt_cap,
    extract_manufacturer,
    has_ic_pattern,
    infer_measures,
    make_sensor_entry,
    normalize_sensor_id,
    write_source_json,
)

logger = logging.getLogger(__name__)

# Known IC → measures override. Checked BEFORE NON_SENSOR_PATTERNS and
# infer_measures to rescue popular sensor-adjacent ICs whose descriptions
# are too generic (e.g. ADS1115 described only as "ADC").
KNOWN_IC_MEASURES = {
    "ads1115": ["current", "voltage"],
    "ads1015": ["current", "voltage"],
    "ads1x15": ["current", "voltage"],
    "ads1110": ["current", "voltage"],
    "ads1220": ["current", "voltage"],
    # General-purpose ADCs whose text names no measure; listed under voltage (see
    # MEASURE_ADDITIONS in build_sensor_db.py). Without these they dropped as non-sensors.
    "ad7193": ["voltage"],
    "ad7194": ["voltage"],
    "ads122c04": ["voltage"],
    "mcp3427": ["voltage"],
    "tla2021": ["voltage"],
    "ina229": ["current", "voltage"],
    "max30102": ["biometric"],
    "as3935": ["weather"],
    "sr04": ["distance", "ultrasonic"],
    "hcsr04": ["distance", "ultrasonic"],
    "usd1": ["distance", "radar"],
    "vl53l0x": ["distance", "tof"],
    "vl53l1x": ["distance", "tof"],
    "vl53l4cd": ["distance", "tof"],
    "vl53l5cx": ["distance", "tof"],
    "vl6180x": ["distance", "tof"],
    "vl6180": ["distance", "tof"],
    "tmf8801": ["distance", "tof"],
    "tmf8820": ["distance", "tof"],
    "tmf8821": ["distance", "tof"],
    "tof10120": ["distance", "tof"],
    "opt3101": ["distance", "tof"],
}

# ICs that are NOT sensors — explicitly skip even if measures are detected.
# These are display drivers, DACs, etc. that get false positive measure matches.
SKIP_ICS = {"tm1637", "max7219", "ht16k33", "pca9685"}

# A Deneyap module library is titled after the whole board, which carries chips the title
# doesn't attribute: "Deneyap Temperature&Humidity, Barometer Sensor SHT4X" is an SHT4x beside an
# MS5637 barometer, and "Deneyap 9 Dof IMU MMC5603NJ, LSM6DSM" is a magnetometer beside an IMU. The
# board's measures and wording are not the first-named chip's, so they count only when no other
# library describes that chip. ("Deneyap Kart" is the dev board a chip library may run on.)
MODULE_LIBRARY = re.compile(r"\bDeneyap\b(?!\s+Kart)", re.IGNORECASE)


# Gas formulas the model regex also matches: a measured gas, never the part
GAS_FORMULAS = {"co2", "no2", "so2", "ch4", "nh3", "ch2o"}

# Arduino's model pattern: two capitals, an optional hyphen, digits ("VL53L8CX", "RCWL-1605")
IC_REGEX = re.compile(r'\b([A-Z]{2,}[\-]?[0-9]+[A-Z0-9]*)\b')

# "Device Control" files sensor drivers among its motor, relay and actuator ones: ST's VL53L3CX to
# VL53L8CH and VL6180 drivers, PM2005Lib, RCWL_1X05 and Adafruit's VCNL4020 (2026-12). Such a
# library counts only when the clause naming its first model calls it a sensor of something:
# "LOPORO robotics library (TB6612FNG, 3 ultrasonics, 6-sensor line bar, ...)" names a motor driver.
DEVICE_CONTROL = "Device Control"
_CLAUSE_BREAK = re.compile(r"[,;]|\.\s")
# "Allows controlling the VL53L4ED (Time-of-Flight)": a ToF part is a sensor by its technology
_SENSOR_WORD = re.compile(r"\bsensors?\b|\btime[- ]of[- ]flight\b", re.IGNORECASE)
_HTML_TAG = re.compile(r'<[^>]+>')
# STM32duino's "Allows controlling the VL53L8CX (Time-of-Flight 8x8 multizone ranging sensor ...)"
_ALLOWS_CONTROLLING = re.compile(r"^Allows controlling (?:the )?(?P<model>[A-Z][A-Z0-9-]*\d[A-Z0-9-]*) \((?P<what>.+)\)$")


def sentence_of(lib: dict) -> str:
    """A library's one-line description as plain text."""
    return _HTML_TAG.sub('', lib.get("sentence", "")).strip()


def without_library_verb(description: str) -> str:
    """The part and ST's own words for it, once chosen: still library prose when ranked, so it
    doesn't replace another library's description ("VL53L1X Time-of-Flight and gesture detection
    sensor" is ST's old wording; its product page says ranging sensor)."""
    return _ALLOWS_CONTROLLING.sub(r"\g<model> \g<what>", description)


def describes_sensor(sentence: str) -> bool:
    """Whether the clause holding the sentence's first model calls it a sensor with a measure."""
    model = IC_REGEX.search(sentence)
    if not model:
        return False
    start = max((m.end() for m in _CLAUSE_BREAK.finditer(sentence, 0, model.start())), default=0)
    end = _CLAUSE_BREAK.search(sentence, model.end())
    clause = sentence[start:end.start() if end else len(sentence)]
    return bool(_SENSOR_WORD.search(clause) and infer_measures(clause))


# A model written without digits ("Driver for Honeywell MPR / MPRLS I2C pressure sensors"): an
# all-capitals word of four or more letters that is already a known id (mprls from CircuitPython,
# wsenpads from Zephyr). Three-letter words are mostly acronyms ("DHT and BMP sensors").
_CAPS_WORD = re.compile(r"\b[A-Z][A-Z-]{2,}[A-Z]\b")


def known_word_model(sentence: str) -> str | None:
    """The first all-capitals word in a sentence that is a known sensor id."""
    known = _known_sensor_ids()
    for word in _CAPS_WORD.finditer(sentence):
        candidate = re.sub(r"[^a-z0-9]", "", word.group().lower())
        if len(re.sub(r"[^a-z]", "", candidate)) >= 4 and candidate in known:
            return candidate
    return None


# ErdiLRF 0.1.8 (2026-12) moved its models out of the sentence: "Driver for ERDI 905 nm laser
# rangefinder modules over UART." / "Supports both published ERDI protocol families: the 8-byte 55 AA
# command/response protocol (LR/LRF-A1/SPD1200 series) and ...". A paragraph that says it supports
# one model, already known, names the part when the sentence describes a sensor and names none.
# Paragraphs naming several models (AirGradient's PMS5003, S8, SGP41...) or one only by way of
# example ("Feed it temperature readings (for example from a DS18B20 probe)") don't count.
_SUPPORTS = re.compile(r"\bsupport(?:s|ed|ing)?\b", re.IGNORECASE)


def supported_known_model(sentence: str, paragraph: str) -> str | None:
    """The single known model a paragraph says the library supports, for a sensor sentence."""
    support = _SUPPORTS.search(paragraph)
    if not support or not infer_measures(sentence):
        return None
    models = [m for m in IC_REGEX.finditer(paragraph)
              if (mid := normalize_sensor_id(m.group(1))) and has_ic_pattern(mid)]
    ids = {normalize_sensor_id(m.group(1)) for m in models}
    if len(ids) != 1 or models[0].start() < support.end():
        return None
    (model,) = ids
    return model if model in _known_sensor_ids() else None


def chip_texts(texts: list[str]) -> list[str]:
    """Texts describing the chip itself: module-board titles only when nothing else does."""
    return [t for t in texts if not MODULE_LIBRARY.search(t)] or texts


def scrape_arduino(output_dir: Path) -> None:
    """Scrape Arduino Library Index for sensor ICs."""
    url = "https://downloads.arduino.cc/libraries/library_index.json"
    logger.info(f"Downloading Arduino Library Index...")
    resp = wafer.get(url, timeout=120, attempt_timeout=attempt_cap(120))
    resp.raise_for_status()
    data = resp.json()

    # Dedup to latest version per library name
    latest = {}
    for lib in data["libraries"]:
        name = lib["name"]
        version_str = lib.get("version", "0.0.0")
        try:
            version_tuple = tuple(int(x) for x in version_str.split("."))
        except (ValueError, AttributeError):
            version_tuple = (0,)
        if name not in latest or version_tuple > latest[name][0]:
            latest[name] = (version_tuple, lib)

    # The Sensors category, and the Device Control libraries that describe a sensor
    sensor_libs = [lib for _, (_, lib) in latest.items() if lib.get("category") == "Sensors" or (
        lib.get("category") == DEVICE_CONTROL
        and describes_sensor(sentence_of(lib)))]
    logger.info(f"Found {len(sensor_libs)} unique sensor libraries")

    # Extract ICs and aggregate
    ic_regex = IC_REGEX
    # A family written with a lowercase x ("SCD4x"); used only where the first model is a gas formula,
    # since everywhere else it would re-identify reviewed records (SHT31 as sht3x, ENS16x...)
    ic_regex_x = re.compile(r'\b([A-Z]{2,}[\-]?[0-9]+[A-Z0-9]*x?)\b')
    ic_data: dict[str, dict] = {}  # normalized_id -> aggregated data

    for lib in sensor_libs:
        lib_name = lib["name"]
        sentence = sentence_of(lib)
        paragraph = _HTML_TAG.sub('', lib.get("paragraph", "")).strip()
        repo = lib.get("repository", "")

        # A particle-size token at the start of a sentence (e.g. PM1) is not
        # the model when a single library-title model also appears later.
        ic_id = None
        title_ids = {normalize_sensor_id(m.group(1)) for m in ic_regex.finditer(lib_name)}
        sentence_ids = {normalize_sensor_id(m.group(1)) for m in ic_regex.finditer(sentence)}
        first_sentence_model = ic_regex.search(sentence)
        if len(title_ids) == 1 and first_sentence_model and re.fullmatch(
            r"PM\d+", first_sentence_model.group(1),
        ):
            title_id = next(iter(title_ids))
            if title_id and has_ic_pattern(title_id) and title_id in sentence_ids:
                ic_id = title_id

        # Otherwise retain the sentence's model: a library title can name a
        # sibling or family, and must not silently re-identify that record.
        if not ic_id and sentence:
            m = ic_regex.search(sentence)
            if m:
                candidate = normalize_sensor_id(m.group(1))
                if candidate and has_ic_pattern(candidate):
                    ic_id = candidate
            # "Library for the Sensirion SCD4x CO2 sensor": the gas isn't the model (DevLab_SCD4x was
            # filed under co2, 2026-12). Take the first other model, family "x" included, if any.
            if ic_id in GAS_FORMULAS:
                for m in ic_regex_x.finditer(sentence):
                    candidate = normalize_sensor_id(m.group(1))
                    if candidate and candidate not in GAS_FORMULAS and has_ic_pattern(candidate):
                        ic_id = candidate
                        break

        # Strategy 2: regex on library name (extracts IC from multi-word names)
        if not ic_id:
            m = ic_regex.search(lib_name)
            if m:
                candidate = normalize_sensor_id(m.group(1))
                if candidate and has_ic_pattern(candidate):
                    ic_id = candidate

        # Strategy 3: normalize full library name (fallback for names like "BME280")
        # Max 15 chars — longer results are mangled library names, not IC IDs
        if not ic_id:
            normalized = normalize_sensor_id(lib_name)
            if normalized and has_ic_pattern(normalized) and len(normalized) <= 15:
                ic_id = normalized

        # Strategies 4 and 5, for a library nothing above identifies: a known model written
        # without digits, then the one known model its paragraph says it supports
        if not ic_id:
            ic_id = known_word_model(sentence) or supported_known_model(sentence, paragraph)

        if not ic_id:
            continue

        # Aggregate
        if ic_id not in ic_data:
            ic_data[ic_id] = {
                "names": [],
                "sentences": [],
                "paragraphs": [],
                "urls": [],
                "count": 0,
            }
        entry = ic_data[ic_id]
        entry["names"].append(lib_name)
        if sentence:
            entry["sentences"].append(sentence)
        if paragraph:
            entry["paragraphs"].append(paragraph)
        if repo and repo not in entry["urls"]:
            entry["urls"].append(repo)
        entry["count"] += 1

    # Non-sensor description patterns — ICs in the "Sensors" category that aren't sensors.
    # Note: no trailing \b — many patterns are prefixes (e.g. "conver" matching "converter")
    NON_SENSOR_PATTERNS = re.compile(
        r'(?:^|\W)(?:'
        r'digital.?potentiometer|digipot|'
        r'digital.?analog.?conver|(?<!\w)dac\b|d/a conver|da conversion|'
        r'analog.?(?:to.?)?digital.?conver|(?<!\w)adc\b|a/d conver|precision analog conver|'
        r'real.?time.?clock|(?<!\w)rtc\b|'
        r'fuel.?gauge|battery.?monitor|battery.?charger|battery.?gas.?gauge|battery shield|'
        r'decoder|demultiplexer|multiplexer|analogue? switch|'
        r'matrix.?switch|cross.?point|'
        r'display.?driver|led.?driver|lcd.?driver|oled.?driver|led.?sink|'
        r'pwm.?driver|constant.?current.?led|rgb.?led(?!\s*sensor)|'
        r'(?<!\w)rfid\b|nfc.?reader|'
        r'barcode|qr.?code|'
        r'fingerprint|'
        r'haptic.?driver|'
        r'motor.?driver|motor.?control|servo.?driver|stepper|'
        r'bluetooth.?module|ble.?module|'
        r'(?<!\w)eeprom\b|(?<!\w)fram\b|flash.?memory|'
        r'io.?expander|port.?expander|gpio.?expander|i/o.?expander|'
        r'speech.?recogn|voice.?recogn|'
        r'ir.?(?:remote|receiver|transmit|library)|rmt.?(?:pheripheral|peripheral)|'
        r'binary.?counter|shift.?register|'
        r'relay.?driver|relay.?module|'
        r'power.?supply|voltage.?regulator|'
        r'clock.?generator|oscillator.?driver|'
        r'(?<!\w)can\b.?(?:controller|transceiver|bus)|'
        r'usb.?(?:hub|switch|controller)|'
        r'ethernet.?(?:controller|switch)|'
        r'audio.?(?:codec|amplifier|dac|player)|stereo.?audio|'
        r'gps.?receiver.?module|'
        r'(?<!\w)camera\b|capture.?image|'
        r'joystick(?!\s*sensor)|game.?port|ps2.?(?:shield|library)|'
        r'i2c.?(?:hub|scanner|adapter|bus.?device|to.?1.?wire|switch|toggle|button)|'
        r'1.?wire.?adapter|'
        r'(?<!\w)encryption\b|'
        r'(?<!\w)lin.?bus\b|'
        r'unique.?identif|(?<!\w)uid\b|'
        r'test.?platform|design.?project|'
        r'colored.?light|neopixel|dotstar|'
        r'4.?20ma.?receiver|'
        r'(?<!\w)lcd\b|'
        r'(?<!\w)i2c.?gpio\b|'
        r'(?:12|24).?(?:bit|channel).?(?:pwm|dac)|'
        r'expansion.?(?:board|module)|'
        r'mouse.?sensor|trackpad'
        r')', re.IGNORECASE)

    # Build sensor entries
    sensors = []
    skipped_nonsensor = 0
    skipped_no_measures = 0
    for ic_id, agg in sorted(ic_data.items()):
        if ic_id in SKIP_ICS:
            skipped_nonsensor += 1
            continue

        sentences = chip_texts(agg["sentences"])
        # Prefer hardware text to library prose before using length as a tie-breaker.
        best_desc = max(sentences, key=lambda d: (description_quality(d), len(d))) if sentences else None
        library_title = bool(best_desc and strip_software_prefix(best_desc) != best_desc)
        if best_desc:
            best_desc = without_library_verb(strip_software_prefix(best_desc))
        if best_desc and len(best_desc) > 200:
            best_desc = best_desc[:197] + "..."

        # Check KNOWN_IC_MEASURES first (overrides text inference and NON_SENSOR_PATTERNS)
        if ic_id in KNOWN_IC_MEASURES:
            measures = KNOWN_IC_MEASURES[ic_id]
        else:
            # Use the single most descriptive sentence for each IC: the sentence that
            # matches the most measure keywords is likely the one describing the IC's
            # actual capabilities, not an application-level library description.
            # This avoids aggregation noise (e.g., "gesture recognition with MPU6050").
            best_measures = []
            for sentence in sentences:
                m = infer_measures(sentence)
                if len(m) > len(best_measures):
                    best_measures = m
            measures = best_measures

            # If no measures from sentences, try combined text of the chip's descriptions,
            # then of every description (a module board title as the last resort)
            if not measures:
                measures = infer_measures(" ".join(sentences + chip_texts(agg["paragraphs"])))
            if not measures:
                combined = " ".join(agg["sentences"] + agg["paragraphs"])
                measures = infer_measures(combined)

            # Filter out non-sensor ICs: if no measures AND description matches non-sensor patterns, skip
            if not measures:
                all_text = " ".join(agg["sentences"] + agg["paragraphs"])
                if NON_SENSOR_PATTERNS.search(all_text):
                    skipped_nonsensor += 1
                    continue
                # Drop entries with no identifiable measures — quality over quantity.
                # These will be recovered in M2 via cross-referencing with other sources.
                skipped_no_measures += 1
                continue

        # A library can cover several models; its title is not the part name.
        best_name = ic_id.upper()

        # Extract manufacturer from descriptions
        manufacturer = None
        for sentence in agg["sentences"]:
            manufacturer = extract_manufacturer(sentence)
            if manufacturer:
                break
        if not manufacturer:
            for paragraph in agg["paragraphs"]:
                manufacturer = extract_manufacturer(paragraph)
                if manufacturer:
                    break

        sensors.append(make_sensor_entry(
            sensor_id=ic_id,
            name=best_name,
            measures=measures,
            popularity=agg["count"],
            platforms=["arduino"],
            urls=agg["urls"][:10],
            description=best_desc,
            manufacturer=manufacturer,
        ))
        if library_title:
            sensors[-1]["description_is_library_title"] = True

    logger.info(f"Filtered out {skipped_nonsensor} non-sensor ICs, dropped {skipped_no_measures} with no identifiable measures")
    stats = {
        "sensor_count": len(sensors),
        "total_libs_checked": len(sensor_libs),
        "skipped_no_ic": len(sensor_libs) - sum(e["count"] for e in ic_data.values()),
        "skipped_nonsensor": skipped_nonsensor,
        "skipped_no_measures": skipped_no_measures,
    }
    write_source_json("arduino", url, sensors, stats, output_dir)
