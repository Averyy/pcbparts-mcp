"""Arduino Library Index scraper: which libraries count and which model each one names (2026-12)."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from scrapers import arduino  # noqa: E402


def _scrape(tmp_path, monkeypatch, libraries, known=None):
    for lib in libraries:
        lib.setdefault("version", "1.0.0")
        lib.setdefault("category", "Sensors")
        lib.setdefault("repository", f"https://github.com/example/{lib['name'].replace(' ', '_')}.git")
    monkeypatch.setattr(arduino.wafer, "get", lambda *a, **kw: SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: {"libraries": libraries}))
    if known is not None:
        monkeypatch.setattr(arduino, "_known_sensor_ids", lambda: frozenset(known))
    arduino.scrape_arduino(tmp_path)
    data = json.loads((tmp_path / "arduino.json").read_text(encoding="utf-8"))
    return {s["id"]: s for s in data["sensors"]}


def test_device_control_sensor_libraries_count(tmp_path, monkeypatch):
    """ST files its VL53L*/VL6180 drivers under Device Control; a motor driver named first in a
    robotics library's list doesn't count, nor does a motor driver library."""
    dc = "Device Control"
    sensors = _scrape(tmp_path, monkeypatch, [
        {"name": "STM32duino VL53L8CX", "category": dc, "sentence":
         "Allows controlling the VL53L8CX (Time-of-Flight 8x8 multizone ranging sensor with wide field view)"},
        {"name": "STM32duino VL53L4ED", "category": dc, "sentence": "Allows controlling the VL53L4ED (Time-of-Flight)"},
        {"name": "RCWL_1X05", "category": dc, "sentence": "A library for the I2C mode of ultrasonic distance "
         "sensors RCWL-1605, RCWL-1005, and probably HC-SR04P"},
        {"name": "LOPORO", "category": dc, "sentence": "LOPORO robotics library (TB6612FNG, 3 ultrasonics, "
         "6-sensor line bar, PID, Spanish actions)."},
        {"name": "TB6612FNG_XCR", "category": dc, "sentence":
         "Advanced TB6612FNG motor driver library with servo-style API, sumo mode, and manual control."},
        {"name": "DS1631", "category": dc, "sentence": "Use the Maxim Integrated DS1631 I2C Thermometer"},
        {"name": "Some Display", "category": "Display", "sentence": "Driver for the SSD1306 OLED light sensor display"},
    ])
    assert sensors["vl53l8cx"]["measures"] == ["distance", "tof"]
    assert sensors["vl53l8cx"]["description"] == (
        "VL53L8CX Time-of-Flight 8x8 multizone ranging sensor with wide field view")
    assert sensors["vl53l4ed"]["measures"] == ["distance", "tof"]
    assert sensors["rcwl1605"]["measures"] == ["distance", "ultrasonic"]
    assert not {"tb6612fng", "ds1631", "ssd1306"} & set(sensors)


def test_describes_sensor_reads_the_clause_naming_the_model():
    assert arduino.describes_sensor("Use interrupts to read HC-SRO4 distance sensors")
    assert arduino.describes_sensor("Library for the PM2005 laser particle sensor module.")
    assert not arduino.describes_sensor("LOPORO robotics library (TB6612FNG, 3 ultrasonics, 6-sensor line bar).")
    # The BME280's measures come before the sensor word, across a comma: not read from Device Control
    assert not arduino.describes_sensor("Access the Bosch BME280 temperature, humidity and pressure sensor")
    assert not arduino.describes_sensor("Control brushed DC motors to drive fixed distances. For L298 or TB6612")


def test_st_gesture_wording_is_not_a_measure_or_a_better_description(tmp_path, monkeypatch):
    """ST's VL53L0X/VL53L1X pages call them Time-of-Flight ranging sensors; gesture detection is a
    function of ST's library and expansion boards, so it is not a measure. ST's old wording stays
    library prose when ranked: it doesn't replace another library's description."""
    dc = "Device Control"
    sensors = _scrape(tmp_path, monkeypatch, [
        {"name": "STM32duino VL53L0X", "category": dc,
         "sentence": "Allows controlling the VL53L0X (Time-of-Flight and gesture detection sensor)"},
        {"name": "STM32duino VL53L1X", "category": dc,
         "sentence": "Allows controlling the VL53L1X (Time-of-Flight and gesture detection sensor)"},
        {"name": "VL53L1X", "sentence": "Arduino library for the VL53L1X time-of-flight distance sensor (ToF)."},
        {"name": "STM32duino VL53L3CX", "category": dc, "sentence":
         "Allows controlling the VL53L3CX (Time-of-Flight ranging sensor with multi target detection)",
         "paragraph": "This library provides simple measure distance in mm, single swipe gesture detection."},
    ])
    for sid in ("vl53l0x", "vl53l1x", "vl53l3cx"):
        assert "gesture" not in sensors[sid]["measures"]
    assert sensors["vl53l1x"]["description"] == "VL53L1X time-of-flight distance sensor (ToF)."
    assert sensors["vl53l3cx"]["measures"] == ["distance", "tof"]


def test_known_model_without_digits(tmp_path, monkeypatch):
    """"Driver for Honeywell MPR / MPRLS I2C pressure sensors" names the MPRLS, which CircuitPython
    lists; three-letter words are mostly acronyms ("DHT and BMP sensors")."""
    sensors = _scrape(tmp_path, monkeypatch, [
        {"name": "UUtzinger_MPR", "sentence":
         "Driver for Honeywell MPR / MPRLS I2C pressure sensors with EOC interrupt, reset and recovery."},
        {"name": "Adafruit MPRLS Library", "sentence": "Arduino library for MPRLS series pressure sensors"},
        {"name": "RohitCore-Sensor", "sentence": "Unified sensor interface for DHT and BMP temperature sensors"},
        {"name": "Unknown Board", "sentence": "Library for the ACME temperature sensor"},
    ], known={"mprls", "dht"})
    assert set(sensors) == {"mprls"}
    assert sensors["mprls"]["measures"] == ["pressure"]
    assert sensors["mprls"]["popularity"] == 2


def test_paragraph_names_the_one_known_model_it_supports(tmp_path, monkeypatch):
    """ErdiLRF 0.1.8 moved its models into the paragraph (SPD1200 was about to drop, 2026-12). A
    paragraph naming several models, or one by way of example, or an unknown one, doesn't count."""
    sensors = _scrape(tmp_path, monkeypatch, [
        {"name": "ErdiLRF", "sentence": "Driver for ERDI 905 nm laser rangefinder modules over UART.",
         "paragraph": "Supports both published ERDI protocol families: the 8-byte 55 AA command/response "
                      "protocol (LR/LRF-A1/SPD1200 series) and the free-running 5C data-frame protocol "
                      "(LRF-H and LRF-VB series)."},
        {"name": "AirGradient Air Quality Sensor", "sentence":
         "ESP32-C3 / ESP8266 library for air quality monitor measuring PM, CO2, Temperature, TVOC and NOx",
         "paragraph": "Supports the Plantower PMS5003(T) particle sensors, the Senseair S8 and SGP41."},
        {"name": "CampCooler", "sentence": "Food-safety alarm logic for a camping cooler thermometer",
         "paragraph": "Feed it temperature readings (for example from a DS18B20 probe)."},
        {"name": "Mystery", "sentence": "Library for distance sensors", "paragraph": "Supports the XYZ9000."},
    ], known={"spd1200", "pms5003", "ds18b20"})
    assert set(sensors) == {"spd1200"}
    assert sensors["spd1200"]["measures"] == ["distance"]


def test_reviewed_aliases_and_curated_measures():
    aliases = json.loads((ROOT / "data" / "sensors" / "ic_aliases.json").read_text(encoding="utf-8"))
    # HC-SRO4 (a letter O) is the HC-SR04; I2C_MPRLS's title is the Honeywell MPRLS
    assert aliases["sro4"] == "hcsr04"
    assert aliases["i2cmprls"] == "mprls"
    curated = json.loads((ROOT / "data" / "sensors" / "curated.json").read_text(encoding="utf-8"))
    assert "i2cmprls" not in curated
    assert curated["mprls"]["protocols"]["value"] == ["i2c", "spi"]
    # The AQ01's CO2 and HCHO are converted from its TVOC reading (maker's module page)
    assert curated["aq01"]["measures"]["value"] == ["eco2", "gas", "voc"]
    assert curated["vcnl4020"]["measures"]["value"] == ["light", "proximity"]
