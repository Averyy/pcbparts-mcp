"""Subcategory aliases and name resolution utilities.

This module provides:
- SUBCATEGORY_ALIASES: Maps common shorthand to actual subcategory names
- resolve_subcategory_name(): Resolves names/aliases to IDs with fuzzy matching

IMPORTANT: All alias targets must match actual subcategory names in the database.
Run validation script before committing changes to ensure all mappings are valid.
"""

from collections import Counter
import re
import difflib
from typing import Any


# Words that make a "can" beside a shield word the CAN bus ("arduino shield CAN bus", "shield CAN MCU"):
# there the shield aliases (-> "fields", shield cans) and the shield-can reading of "can" stand aside.
# Not "module": "shield can for 2.4GHz module" is a shield can.
CAN_BUS_CONTEXT = re.compile(
    r"\b(?:interfaces?|bus|canbus|transceivers?|controllers?|mcus?|arduino|fd)\b", re.IGNORECASE)
_CAN_WORD = re.compile(r"\bcan\b", re.IGNORECASE)


def can_bus_query(query: str) -> bool:
    """Whether a query's "can" is the CAN bus by the words around it, judged on the whole query."""
    return bool(_CAN_WORD.search(query) and CAN_BUS_CONTEXT.search(query))

# Power module wording, shared by the aliases, the groups and the smart parser's value mapping
_DCDC_MODULE_WORDS = (
    "dc-dc module", "dc-dc modules", "dc dc module", "dc/dc module", "dc-dc power module", "dc-dc power modules",
    "buck module", "boost module", "step-down module", "step down module", "step-up module", "step up module",
    "buck converter module", "boost converter module",
)
# Isolated power that can be a module (B0505S) or an isolated converter IC (UCC12050)
_ISOLATED_POWER_WORDS = (
    "isolated dc-dc", "isolated dc dc", "isolated dc/dc", "isolated dcdc", "isolated dc-dc converter",
    "isolated dc-dc converters", "isolated dc dc converter", "isolated dc/dc converter", "isolated converter",
    "isolated converters", "isolated power supply", "isolated power", "isolated psu",
)
# Said as a module: modules only
_ISOLATED_MODULE_WORDS = (
    "isolated module", "isolated modules", "isolated power module", "isolated power modules",
    "isolated dc-dc module", "isolated dc dc module", "isolated dc/dc module",
)
POWER_MODULE_WORDS = (*_DCDC_MODULE_WORDS, *_ISOLATED_POWER_WORDS, *_ISOLATED_MODULE_WORDS, "power module",
                      "power modules", "ac-dc module", "ac-dc power module")

BATTERY_HOLDER_SUBCATEGORIES = (
    "battery connector", "batter holder", "button and strip battery connector", "battery holder base",
)
_BATTERY_HOLDER_WORDS = tuple(
    f"{kind} holder{plural}" for kind in ("battery", "cell", "coin cell", "button cell") for plural in ("", "s")
)

# "isolated" picks a sibling part type, but only next to the part word through an alias above.
# "isolated 5V to 12V DC-DC converter" or "CAN transceiver, isolated" switch through this map
# (the part type a keyword resolved to -> the isolated keyword).
ISOLATED_SIBLINGS: dict[str, str] = {
    "dc-dc converters": "isolated dc-dc",
    "dc-dc power modules": "isolated power module",
    "rs-485 / rs-422 ics": "isolated rs-485",
    "can transceivers": "isolated can",
    "gate drivers": "isolated gate driver",
    "analog to digital converters (adc)": "isolated adc",
    "comparators": "isolated comparator",
    "operational amplifier": "isolation amplifier",
}


# "power mux" found signal multiplexers; LCSC files power muxes (TPS2121, LM66100) as ORing controllers
_POWER_MUX_WORDS = ("power mux", "power muxes", "power multiplexer", "power multiplexers", "power-path mux",
                    "power path mux", "power path switch", "power-path switch", "power selector",
                    "power source selector", "supply selector", "power supply selector")

# Common subcategory aliases for frequently searched terms
# Maps common shorthand to the actual subcategory name (case-insensitive matching)
# These must match actual subcategory names in the database!
SUBCATEGORY_ALIASES: dict[str, str] = {
    # ==========================================================================
    # CAPACITORS
    # ==========================================================================
    "capacitor": "multilayer ceramic capacitors mlcc - smd/smt",
    "capacitors": "multilayer ceramic capacitors mlcc - smd/smt",
    "cap": "multilayer ceramic capacitors mlcc - smd/smt",
    "mlcc": "multilayer ceramic capacitors mlcc - smd/smt",
    "smd capacitor": "multilayer ceramic capacitors mlcc - smd/smt",
    "ceramic capacitor": "multilayer ceramic capacitors mlcc - smd/smt",
    "multilayer ceramic capacitor": "multilayer ceramic capacitors mlcc - smd/smt",
    "smd ceramic capacitor": "multilayer ceramic capacitors mlcc - smd/smt",
    **dict.fromkeys(("safety capacitor", "safety capacitors"), "safety capacitors"),
    "electrolytic": "aluminum electrolytic capacitors - smd",
    "electrolytic capacitor": "aluminum electrolytic capacitors - smd",
    "smd electrolytic": "aluminum electrolytic capacitors - smd",
    # Through-hole electrolytic capacitors
    "radial electrolytic": "aluminum electrolytic capacitors - leaded",
    "radial electrolytic capacitor": "aluminum electrolytic capacitors - leaded",
    "radial capacitor": "aluminum electrolytic capacitors - leaded",
    "through hole electrolytic": "aluminum electrolytic capacitors - leaded",
    "pth electrolytic": "aluminum electrolytic capacitors - leaded",
    "leaded electrolytic": "aluminum electrolytic capacitors - leaded",
    "tantalum": "tantalum capacitors",
    "tantalum capacitor": "tantalum capacitors",
    "film capacitor": "film capacitors",
    # Note: supercapacitors not available as a JLCPCB subcategory
    # ==========================================================================
    # RESISTORS
    # ==========================================================================
    "resistor": "chip resistor - surface mount",
    "resistors": "chip resistor - surface mount",
    "smd resistor": "chip resistor - surface mount",
    "chip resistor": "chip resistor - surface mount",
    "through hole resistor": "through hole resistors",
    "tht resistor": "through hole resistors",
    "current sense resistor": "current sense resistors / shunt resistors",
    "shunt resistor": "current sense resistors / shunt resistors",
    "resistor array": "resistor networks, arrays",
    "resistor network": "resistor networks, arrays",
    "resistor pack": "resistor networks, arrays",
    "respack": "resistor networks, arrays",
    # Potentiometers / Trimmers / Variable Resistors
    "potentiometer": "potentiometers, variable resistors",
    "potentiometers": "potentiometers, variable resistors",
    "pot": "potentiometers, variable resistors",
    "trimmer": "potentiometers, variable resistors",
    "trimpot": "potentiometers, variable resistors",
    "trim pot": "potentiometers, variable resistors",
    "variable resistor": "potentiometers, variable resistors",
    "adjustable resistor": "potentiometers, variable resistors",
    "digital potentiometer": "digital potentiometers",
    "digital potentiometers": "digital potentiometers",
    "digital pot": "digital potentiometers",
    "digipot": "digital potentiometers",
    # ==========================================================================
    # INDUCTORS
    # ==========================================================================
    "inductor": "inductors (smd)",
    "inductors": "inductors (smd)",
    "smd inductor": "inductors (smd)",
    "power inductor": "power inductors",
    "power inductors": "power inductors",
    "coil": "inductors (smd)",
    "ferrite bead": "ferrite beads",
    "ferrite": "ferrite beads",
    # ==========================================================================
    # DIODES
    # ==========================================================================
    "diode": "switching diodes",
    "diodes": "switching diodes",
    "schottky": "schottky diodes",
    "schottky diode": "schottky diodes",
    "zener": "zener diodes",
    "zener diode": "zener diodes",
    "tvs": "esd and surge protection (tvs/esd)",
    "tvs diode": "esd and surge protection (tvs/esd)",
    "esd diode": "esd and surge protection (tvs/esd)",
    "esd protection": "esd and surge protection (tvs/esd)",
    "surge protection": "esd and surge protection (tvs/esd)",
    "esd": "esd and surge protection (tvs/esd)",
    "rectifier": "bridge rectifiers",
    "rectifier diode": "diodes - general purpose",
    "fast recovery diode": "fast recovery / high efficiency diodes",
    "fast diode": "fast recovery / high efficiency diodes",
    "frd": "fast recovery / high efficiency diodes",
    "sic diode": "sic diodes",
    "silicon carbide diode": "sic diodes",
    # ==========================================================================
    # TRANSISTORS - MOSFETs
    # ==========================================================================
    "mosfet": "mosfets",
    "mosfets": "mosfets",
    "n-channel": "mosfets",
    "p-channel": "mosfets",
    "n-channel mosfet": "mosfets",
    "p-channel mosfet": "mosfets",
    "nmos": "mosfets",
    "pmos": "mosfets",
    "power mosfet": "mosfets",
    "gan mosfet": "gan transistors(gan hemt)",
    "gan transistor": "gan transistors(gan hemt)",
    "gan hemt": "gan transistors(gan hemt)",
    "gallium nitride": "gan transistors(gan hemt)",
    "sic mosfet": "silicon carbide field effect transistor (mosfet)",
    "sic transistor": "silicon carbide field effect transistor (mosfet)",
    "silicon carbide mosfet": "silicon carbide field effect transistor (mosfet)",
    # ==========================================================================
    # TRANSISTORS - BJT (actual DB name: "Bipolar (BJT)")
    # ==========================================================================
    "bjt": "bipolar (bjt)",
    "transistor": "bipolar (bjt)",
    "npn": "bipolar (bjt)",
    "pnp": "bipolar (bjt)",
    "npn transistor": "bipolar (bjt)",
    "pnp transistor": "bipolar (bjt)",
    # ==========================================================================
    # TRANSISTORS - Other types
    # ==========================================================================
    "phototransistor": "phototransistors",
    "photo transistor": "phototransistors",
    "darlington": "darlington transistors",
    "darlington transistor": "darlington transistors",
    "jfet": "jfets",
    "igbt": "igbt transistors / modules",
    # ==========================================================================
    # CRYSTALS / OSCILLATORS
    # ==========================================================================
    "crystal": "crystals",
    "crystals": "crystals",
    "xtal": "crystals",
    "oscillator": "crystal oscillators",
    "tcxo": "temperature compensated crystal oscillators (tcxo)",
    # ==========================================================================
    # FILTERS (their parts list Frequency - Center; bare "SAW" is also a resonator or an oscillator)
    # ==========================================================================
    **dict.fromkeys(("saw filter", "saw filters"), "saw filters"),
    **dict.fromkeys(("ceramic filter", "ceramic filters"), "ceramic filters"),
    **dict.fromkeys(("crystal filter", "crystal filters"), "crystal filters"),
    # ==========================================================================
    # CONNECTORS
    # ==========================================================================
    "usb connector": "usb connectors",
    "usb-c": "usb connectors",
    "usb c": "usb connectors",
    "usbc": "usb connectors",
    "usb-a": "usb connectors",
    "usb a": "usb connectors",
    "usb-b": "usb connectors",
    "micro usb": "usb connectors",
    "micro-usb": "usb connectors",
    "mini usb": "usb connectors",
    "mini-usb": "usb connectors",
    "usb type-c": "usb connectors",
    "type-c": "usb connectors",
    "type c": "usb connectors",
    "typec": "usb connectors",
    "type-c connector": "usb connectors",
    # Pin headers (DB: "Pin Headers", "Female Headers")
    "pin header": "pin headers",
    "header": "pin headers",
    "male header": "pin headers",
    "header pin": "pin headers",
    "straight header": "pin headers",
    "right angle header": "pin headers",
    "single row header": "pin headers",
    "dual row header": "pin headers",
    "double row header": "pin headers",
    # Female headers (note: "socket" alone is too generic - could be IC socket)
    "female header": "female headers",
    "socket header": "female headers",
    "receptacle header": "female headers",
    "female socket": "female headers",
    # IC/Transistor sockets (DB: "IC / Transistor Socket")
    "ic socket": "ic / transistor socket",
    "dip socket": "ic / transistor socket",
    "transistor socket": "ic / transistor socket",
    "plcc socket": "ic / transistor socket",
    "chip socket": "ic / transistor socket",
    # Wire-to-board connectors (JST, etc.)
    "jst": "wire to board connector",
    "jst connector": "wire to board connector",
    "jst sh": "wire to board connector",
    "jst ph": "wire to board connector",
    "jst xh": "wire to board connector",
    "jst zh": "wire to board connector",
    "wire to board": "wire to board connector",
    # Qwiic/STEMMA QT are JST SH 1.0mm 4-pin connectors (maker ecosystem)
    "qwiic": "wire to board connector",
    "qwiic connector": "wire to board connector",
    "stemma qt": "wire to board connector",
    "stemma": "wire to board connector",
    "easyc": "wire to board connector",
    # Terminal blocks (DB: "Screw Terminal Blocks", "Pluggable System Terminal Block", "Barrier Terminal Blocks")
    # Note: "terminal" alone could mean crimp terminals, but in PCB context it usually means terminal blocks
    "terminal": "screw terminal blocks",
    "terminal block": "screw terminal blocks",
    "screw terminal": "screw terminal blocks",
    "screw terminal block": "screw terminal blocks",
    "pluggable terminal": "pluggable system terminal block",
    "pluggable terminal block": "pluggable system terminal block",
    "barrier terminal": "barrier terminal blocks",
    "barrier terminal block": "barrier terminal blocks",
    "spring terminal": "spring clamp system terminal block",
    "spring clamp terminal": "spring clamp system terminal block",
    # IDC connectors (DB: "IDC Connectors")
    "idc": "idc connectors",
    "idc connector": "idc connectors",
    "ribbon connector": "idc connectors",
    # FFC/FPC connectors (DB: "FFC, FPC (Flat Flexible) Connector Assemblies")
    "ffc": "ffc, fpc (flat flexible) connector assemblies",
    "fpc": "ffc, fpc (flat flexible) connector assemblies",
    "ffc connector": "ffc, fpc (flat flexible) connector assemblies",
    "fpc connector": "ffc, fpc (flat flexible) connector assemblies",
    "flat flex": "ffc, fpc (flat flexible) connector assemblies",
    "flat flexible": "ffc, fpc (flat flexible) connector assemblies",
    "zif connector": "ffc, fpc (flat flexible) connector assemblies",
    # Board-to-board (DB: "Board-to-Board and Backplane Connector")
    "board to board": "board-to-board and backplane connector",
    "btb connector": "board-to-board and backplane connector",
    "mezzanine connector": "board-to-board and backplane connector",
    # Coaxial/RF connectors (DB: "Coaxial Connectors (RF)")
    "sma": "coaxial connectors (rf)",
    "sma connector": "coaxial connectors (rf)",
    "coax": "coaxial connectors (rf)",
    "coaxial": "coaxial connectors (rf)",
    "rf connector": "coaxial connectors (rf)",
    "u.fl": "coaxial connectors (rf)",
    "ipex": "coaxial connectors (rf)",
    "ipx": "coaxial connectors (rf)",
    "mhf": "coaxial connectors (rf)",
    # RF cables and pigtails (DB: "RF Cables"); the parser also reads "IPEX to SMA cable" as one
    "rf cable": "rf cables",
    "rf cables": "rf cables",
    "coax cable": "rf cables",
    "coaxial cable": "rf cables",
    "pigtail": "rf cables",
    "rf pigtail": "rf cables",
    "antenna cable": "rf cables",
    # Audio connectors (DB: "Audio Connectors")
    "audio jack": "audio connectors",
    "headphone jack": "audio connectors",
    "3.5mm jack": "audio connectors",
    "phone jack": "audio connectors",
    **dict.fromkeys(("2.5mm jack", "4.4mm jack", "6.35mm jack", "6.3mm jack", "2.5mm plug", "3.5mm plug",
                     "6.35mm plug", "6.3mm plug", "headphone plug", "audio plug", "audio connector",
                     "audio connectors"), "audio connectors"),
    # DC power connectors (DB: "DC Power Connectors")
    "dc jack": "dc power connectors",
    "barrel jack": "dc power connectors",
    "dc power jack": "dc power connectors",
    "power connector": "dc power connectors",
    # Ethernet/RJ45 (DB: "Ethernet Connectors / Modular Connectors (RJ45 RJ11)")
    "rj45": "ethernet connectors / modular connectors (rj45 rj11)",
    "rj11": "ethernet connectors / modular connectors (rj45 rj11)",
    "ethernet connector": "ethernet connectors / modular connectors (rj45 rj11)",
    "ethernet jack": "ethernet connectors / modular connectors (rj45 rj11)",
    "modular jack": "ethernet connectors / modular connectors (rj45 rj11)",
    # SD card connectors (DB: "SD Card / Memory Card Connector")
    "sd card": "sd card / memory card connector",
    "sd card connector": "sd card / memory card connector",
    "microsd": "sd card / memory card connector",
    "micro sd": "sd card / memory card connector",
    "tf card": "sd card / memory card connector",
    "memory card connector": "sd card / memory card connector",
    # SIM card connectors (DB: "SIM Card Connectors")
    "sim card": "sim card connectors",
    "sim connector": "sim card connectors",
    "nano sim": "sim card connectors",
    "micro sim": "sim card connectors",
    # HDMI connectors (DB: "HDMI Connectors")
    "hdmi": "hdmi connectors",
    "hdmi connector": "hdmi connectors",
    "mini hdmi": "hdmi connectors",
    "micro hdmi": "hdmi connectors",
    # D-Sub/VGA (DB: "D-Sub / VGA Connectors")
    "d-sub": "d-sub / vga connectors",
    "dsub": "d-sub / vga connectors",
    "vga": "d-sub / vga connectors",
    "vga connector": "d-sub / vga connectors",
    "db9": "d-sub / vga connectors",
    "db15": "d-sub / vga connectors",
    "db25": "d-sub / vga connectors",
    # Banana/alligator clips (DB: "Banana Connectors / Alligator Clips")
    "banana plug": "banana connectors / alligator clips",
    "banana connector": "banana connectors / alligator clips",
    "alligator clip": "banana connectors / alligator clips",
    "crocodile clip": "banana connectors / alligator clips",
    # Pogo pins (DB: "Pogo Pin Spring Probe Connector")
    "pogo pin": "pogo pin spring probe connector",
    "spring probe": "pogo pin spring probe connector",
    "test probe": "pogo pin spring probe connector",
    # ==========================================================================
    # ICs - VOLTAGE REGULATORS
    # ==========================================================================
    "ldo": "voltage regulators - linear, low drop out (ldo) regulators",
    "regulator": "voltage regulators - linear, low drop out (ldo) regulators",
    "linear regulator": "voltage regulators - linear, low drop out (ldo) regulators",
    "voltage regulator": "voltage regulators - linear, low drop out (ldo) regulators",
    # ==========================================================================
    # ICs - DC-DC CONVERTERS
    # ==========================================================================
    "dc-dc": "dc-dc converters",
    "dc dc": "dc-dc converters",
    "dc dc converter": "dc-dc converters",
    "dc-dc converter": "dc-dc converters",
    "buck": "dc-dc converters",
    "buck converter": "dc-dc converters",
    "boost": "dc-dc converters",
    "boost converter": "dc-dc converters",
    "buck-boost converter": "dc-dc converters",
    "buck boost converter": "dc-dc converters",
    "buck boost": "dc-dc converters",
    "buck-boost": "dc-dc converters",
    # A "DC-DC module" (K7805) is a module, not a converter IC; "power module" is all three kinds
    **dict.fromkeys(_DCDC_MODULE_WORDS, "dc-dc power modules"),
    **dict.fromkeys(("ac-dc module", "ac-dc modules", "ac dc module", "ac/dc module", "ac-dc power module",
                     "ac-dc power modules"), "ac-dc power modules"),
    **dict.fromkeys(("power module", "power modules"), "dc-dc power modules"),
    # An isolated DC-DC is a module (B0505S) or an isolated converter IC (UCC12050), not a buck IC
    **dict.fromkeys((*_ISOLATED_POWER_WORDS, *_ISOLATED_MODULE_WORDS), "isolated power modules"),
    # ==========================================================================
    # ICs - OP AMPS
    # ==========================================================================
    "op amp": "operational amplifier",
    "opamp": "operational amplifier",
    "op-amp": "operational amplifier",
    "operational amplifier": "operational amplifier",
    **dict.fromkeys(("comparator", "comparators", "voltage comparator"), "comparators"),
    # ==========================================================================
    # ICs - DATA CONVERTERS (actual DB names have singular ADC/DAC)
    # ==========================================================================
    "adc": "analog to digital converters (adc)",
    "dac": "digital to analog converters (dac)",
    # ==========================================================================
    # ICs - MICROCONTROLLERS (actual DB name: "Microcontrollers (MCU/MPU/SOC)")
    # ==========================================================================
    "mcu": "microcontrollers (mcu/mpu/soc)",
    "microcontroller": "microcontrollers (mcu/mpu/soc)",
    # ==========================================================================
    # LEDs
    # ==========================================================================
    "led": "led indication - discrete",
    "leds": "led indication - discrete",
    "smd led": "led indication - discrete",
    "indicator led": "led indication - discrete",
    "rgb led": "rgb leds",
    "addressable led": "rgb leds(built-in ic)",
    "ws2812": "rgb leds(built-in ic)",
    "neopixel": "rgb leds(built-in ic)",
    "ir led": "infrared led emitters",
    "infrared led": "infrared led emitters",
    # TSOP-style remote receivers list their carrier as Frequency - Center ("38kHz")
    **dict.fromkeys(("ir receiver", "ir receivers", "infrared receiver", "infrared receivers", "ir remote receiver",
                     "ir remote receivers"), "infrared remote receiver (irm)"),
    "uv led": "ultraviolet leds (uvled)",
    "led driver": "led drivers",
    "led drivers": "led drivers",
    # ==========================================================================
    # SUPERVISORS (JLCPCB: "Supervisor and Reset ICs"; bare "reset" is a button)
    # ==========================================================================
    **dict.fromkeys(("charger", "chargers", "charger ic", "charge controller"), "battery management"),
    **dict.fromkeys(("multiplexer", "multiplexers", "mux", "analog switch", "analog multiplexer", "i2c multiplexer",
                     "i2c mux"), "analog switches, multiplexers"),
    **dict.fromkeys(("lora", "lora transceiver", "lora chip"), "lora modules"),
    **dict.fromkeys(("supervisor", "voltage supervisor", "supervisor ic", "reset ic", "reset supervisor",
                     "voltage detector", "voltage monitor"), "supervisor and reset ics"),
    # ==========================================================================
    # COMMON MODE CHOKES
    # ==========================================================================
    **dict.fromkeys(("common mode choke", "common mode chokes", "common mode filter", "common mode filters",
                     "cmc"), "common mode filters"),
    # ==========================================================================
    # STANDOFFS AND SMT NUTS (hardware; subcategory names aren't in part text)
    # ==========================================================================
    **dict.fromkeys(("standoff", "standoffs", "spacer", "spacers", "pcb standoff"), "female-female hex standoff"),
    **dict.fromkeys(("smt nut", "smd nut", "smt standoff", "smd standoff"), "patch round nut"),
    # Board-level shields: JLCPCB's "Fields" (Hardware Fasteners) holds the shield cans and frames
    # (MY-PBZ-01, ZJLQ-PBZ-202032), most with no description; their clips are "Shielding clip"
    **dict.fromkeys((
        *(f"{word} {kind}" for word in ("shield", "shielding") for kind in (
            "can", "cans", "cover", "covers", "case", "cases", "frame", "frames")),
        "shielded can", "shielded cans", "rf shield", "rf shields", "emi shield", "emi shields", "board level shield",
        "board-level shield",
    ), "fields"),
    # ==========================================================================
    # SWITCHES
    # ==========================================================================
    "tactile switch": "tactile switches",
    "tact switch": "tactile switches",
    "push button": "tactile switches",
    "pushbutton": "tactile switches",
    "button": "tactile switches",
    "pushbutton switch": "pushbutton switches",  # Panel-mount push buttons (distinct from PCB tactile)
    "panel button": "pushbutton switches",
    "dip switch": "dip switches",
    "toggle switch": "toggle switches",
    "slide switch": "slide switches",
    "rocker switch": "rocker switches",
    # ==========================================================================
    # SENSORS
    # ==========================================================================
    # Temperature and humidity sensors - handle multiple word orders
    # These must come before standalone "temperature sensor" to match first (longest-first sorting)
    "temperature and humidity sensor": "temperature and humidity sensor",
    "humidity and temperature sensor": "temperature and humidity sensor",
    "temperature humidity sensor": "temperature and humidity sensor",
    "humidity temperature sensor": "temperature and humidity sensor",
    "temp and humidity sensor": "temperature and humidity sensor",
    "humidity and temp sensor": "temperature and humidity sensor",
    "temp humidity sensor": "temperature and humidity sensor",
    "humidity temp sensor": "temperature and humidity sensor",
    # Popular sensor families (with "sensor" keyword)
    "dht sensor": "temperature and humidity sensor",  # DHT11/DHT22 family
    "sht sensor": "temperature and humidity sensor",  # SHT3x family (Sensirion)
    "bme sensor": "temperature and humidity sensor",  # BME280/BME680 family
    "aht sensor": "temperature and humidity sensor",  # AHT10/AHT20 family
    # Standalone temperature sensors (must come after combined sensors)
    "temperature sensor": "temperature sensors",
    "temp sensor": "temperature sensors",
    "thermistor": "ntc thermistors",
    "ntc": "ntc thermistors",
    "ptc thermistor": "ptc thermistors",
    # Other sensors
    "accelerometer": "accelerometers",
    "gyroscope": "accelerometers",  # Often combined as IMU
    "imu": "accelerometers",
    "hall sensor": "linear hall sensors",
    "hall effect": "linear hall sensors",
    "hall effect sensor": "linear hall sensors",
    "hall switch": "hall switches",
    "hall effect switch": "hall switches",
    "current sensor": "current sensors",
    "magnetic sensor": "magnetic angle sensors",
    "light sensor": "ambient light sensors",
    "ambient light": "ambient light sensors",
    **dict.fromkeys(("photodiode", "photodiodes", "photo diode", "photo diodes", "photo-diode", "photo-diodes"),
                    "photodiodes"),
    "photoresistor": "photoresistors",
    "ldr": "photoresistors",
    "pressure sensor": "pressure sensors",
    "gas sensor": "gas sensors",
    "proximity sensor": "proximity sensors",
    "ultrasonic sensor": "ultrasonic receivers, transmitters",
    "encoder": "rotary encoders",
    "rotary encoder": "rotary encoders",
    # ==========================================================================
    # ANTENNAS (actual DB names: "Antennas", "Antenna spring")
    # ==========================================================================
    "antenna": "antennas",
    "antennas": "antennas",
    "ceramic antenna": "antennas",
    "chip antenna": "antennas",
    "pcb antenna": "antennas",
    "external antenna": "antennas",
    "2.4ghz antenna": "antennas",  # Common WiFi/BLE frequency
    "wifi antenna": "antennas",
    "bluetooth antenna": "antennas",
    "ble antenna": "antennas",
    "gps antenna": "antennas",
    "lte antenna": "antennas",
    "5g antenna": "antennas",
    # ==========================================================================
    # MODULES
    # ==========================================================================
    "wifi module": "wifi modules",
    # Cellular modems: "4G module" found ESP32 WiFi modules, "cellular module" and "Cat-M1 module"
    # nothing, and "LTE Cat-M" Cat.1 modules (the parser adds the network: Communication System)
    **dict.fromkeys((
        "cellular module", "cellular modules", "cellular modem", "cellular modems", "lte module", "lte modules",
        "lte modem", "4g module", "4g modules", "4g lte module", "3g module", "2g module", "5g module",
        "gsm module", "gsm modules", "gprs module", "gsm/gprs module", "nb-iot module", "nb-iot modules",
        "nbiot module", "nb iot module", "cat-m module", "cat-m1 module", "cat m1 module", "lte-m module",
        "lte cat-m", "lte cat-m1", "lte cat m1", "lte-m", "cat-m1", "cat.1 module", "cat 1 module", "cat1 module",
        "lte cat 1", "lte cat.1", "lte cat-m module", "lte cat-m1 module", "lte cat m1 module", "lte cat 1 module",
        "lte cat.1 module",
    ), "2g/3g/4g/5g modules"),
    "bluetooth module": "bluetooth modules",
    "ble module": "bluetooth modules",
    "lora module": "lora modules",
    "gps module": "gnss modules",
    "rf module": "rf modules",
    "rf switch": "rf switches",
    "rf switches": "rf switches",
    "lna": "low noise amplifiers (lna) - rf",
    "low noise amplifier": "low noise amplifiers (lna) - rf",
    "balun": "balun",
    **dict.fromkeys(("varistor", "varistors", "metal oxide varistor", "mov"), "varistors"),
    **dict.fromkeys(("gas discharge tube", "gas discharge tubes", "gdt"), "gas discharge tube arresters (gdt)"),
    **dict.fromkeys(("heat sink", "heat sinks", "heatsink", "heatsinks"), "heat sink / cooling fin"),
    **dict.fromkeys(("vcxo", "vcxos"), "voltage-controlled crystal oscillators (vcxos)"),
    **dict.fromkeys(("magnetometer", "magnetometers"), "3d magnetic sensors"),
    **dict.fromkeys(("voltage reference", "voltage references"), "voltage reference"),
    **dict.fromkeys(("battery protection", "battery protection ic"), "battery management"),
    "baluns": "balun",
    # ==========================================================================
    # BATTERY MANAGEMENT
    # ==========================================================================
    **dict.fromkeys(_BATTERY_HOLDER_WORDS, BATTERY_HOLDER_SUBCATEGORIES[0]),
    "battery charger": "battery management",
    "battery management": "battery management",
    "lithium charger": "battery management",
    "li-ion charger": "battery management",
    "lipo charger": "battery management",
    "charge controller": "battery management",
    "bms": "battery management",
    # ==========================================================================
    # POWER MANAGEMENT
    # ==========================================================================
    "power switch": "power distribution switches",
    "load switch": "power distribution switches",
    # OVP load switches (WS3222D, AW32901) are filed here; "OVP" becomes a Features filter (parser)
    **dict.fromkeys(("ovp switch", "ovp switches", "ovp load switch", "overvoltage switch", "over-voltage switch",
                     "overvoltage protection switch", "over-voltage protection switch",
                     "over voltage protection switch"), "power distribution switches"),
    "hot swap": "power distribution switches",
    # Ideal diode controllers drive a MOSFET as a low-loss diode; longer than "diode", so it wins
    "ideal diode": "oring controllers",
    "ideal diodes": "oring controllers",
    **dict.fromkeys(_POWER_MUX_WORDS, "oring controllers"),
    "oring controller": "oring controllers",
    # ==========================================================================
    # FUSES
    # ==========================================================================
    **dict.fromkeys(("fuse holder", "fuse holders", "fuseholder", "fuseholders", "fuse clip", "fuse clips",
                     "fuse socket", "fuse sockets"), "fuseholders"),
    "fuse": "disposable fuses",
    "fuses": "disposable fuses",
    "resettable fuse": "resettable fuses",
    "ptc fuse": "resettable fuses",
    "polyfuse": "resettable fuses",
    "pptc": "resettable fuses",
    "polyswitch": "resettable fuses",
    # ==========================================================================
    # OPTOCOUPLERS (actual DB: "Transistor, Photovoltaic Output Optoisolators")
    # ==========================================================================
    "optocoupler": "transistor, photovoltaic output optoisolators",
    "optoisolator": "transistor, photovoltaic output optoisolators",
    "opto": "transistor, photovoltaic output optoisolators",
    # ==========================================================================
    # MOTOR DRIVERS
    # ==========================================================================
    "dc motor driver h-bridge": "brushed dc motor drivers",
    "dc motor driver": "brushed dc motor drivers",
    "brushed dc motor driver": "brushed dc motor drivers",
    "bldc driver": "brushless dc (bldc) motor driver",
    "esc": "brushless dc (bldc) motor driver",
    "motor driver": "motor driver ics",
    "h-bridge": "brushed dc motor drivers",
    "stepper driver": "stepper motor driver",
    # ==========================================================================
    # RELAYS
    # ==========================================================================
    "relay": "signal relays",
    "relays": "signal relays",
    "solid state relay": "solid state relays",
    "ssr": "solid state relays",
    # ==========================================================================
    # TIMING (actual DB: "555 Timers / Counters", "Real Time Clocks")
    # ==========================================================================
    "555 timer": "555 timers / counters",
    "timer": "555 timers / counters",
    "rtc": "real time clocks",
    "real time clock": "real time clocks",
    # ==========================================================================
    # MEMORY
    # ==========================================================================
    "eeprom": "eeprom",
    "flash": "nor flash",
    "nor flash": "nor flash",
    "nand": "nand flash",  # "quad NAND schmitt", "74HC00 NAND": Logic Gates (smart_parser/types.py)
    "nand flash": "nand flash",
    "sram": "sram",
    "fram": "fram",
    # ==========================================================================
    # LOGIC
    # ==========================================================================
    "logic gate": "logic gates",
    "logic gates": "logic gates",
    # ==========================================================================
    # AUDIO (actual DB: "Audio Amplifiers", "Audio Interface ICs")
    # ==========================================================================
    "audio amplifier": "audio amplifiers",
    "class d": "audio amplifiers",
    "class d amplifier": "audio amplifiers",
    "codec": "audio interface ics",
    "audio codec": "audio interface ics",
    "buzzer": "buzzers",
    "speaker": "speakers",
    "usb-pd": "usb pd",
    "usb pd": "usb pd",
    "efuse": "surge protection devices (spds)",
    "fuel gauge": "battery management",
    "mems microphones": "mems microphones",
    "mems microphone": "mems microphones",
    "polymer capacitors": "polymer aluminum capacitors",
    "polymer capacitor": "polymer aluminum capacitors",
    "microphone": "microphones",
    # ==========================================================================
    # DISPLAYS (actual DB: "LED Segment Displays", "LCD Screen", "OLED Display")
    # ==========================================================================
    "7 segment": "led segment displays",
    "seven segment": "led segment displays",
    "segment display": "led segment displays",
    "lcd": "lcd screen",
    "lcd display": "lcd screen",
    "oled": "oled display",
    "oled display": "oled display",
    "tft": "lcd screen",
    "tft lcd": "lcd screen",
    # ==========================================================================
    # INTERFACE ICs (actual DB: "Translators, Level Shifters", "UART")
    # ==========================================================================
    "level shifter": "translators, level shifters",
    "rs485 transceiver": "rs-485 / rs-422 ics",
    "rs-485 transceiver": "rs-485 / rs-422 ics",
    "rs485 ic": "rs-485 / rs-422 ics",
    "rs-485 ic": "rs-485 / rs-422 ics",
    "can transceiver": "can transceivers",
    "can bus transceiver": "can transceivers",
    "can-bus transceiver": "can transceivers",
    "canbus transceiver": "can transceivers",
    # Isolated interface ICs are separate categories: an "isolated RS485 transceiver" isn't an RS-485 IC
    **dict.fromkeys(("digital isolator", "digital isolators"), "digital isolators"),
    **dict.fromkeys(("isolated rs485", "isolated rs-485", "isolated rs422", "isolated rs-422", "isolated rs485 transceiver",
                     "isolated rs-485 transceiver", "isolated rs485 transceivers", "isolated rs-485 transceivers"),
                    "isolated rs-485/422 transceivers"),
    **dict.fromkeys(("isolated can", "isolated can transceiver", "isolated can transceivers", "isolated can bus",
                     "isolated can bus transceiver"), "isolated can transceivers"),
    **dict.fromkeys(("i2c isolator", "i2c isolators", "isolated i2c"), "i2c isolators"),
    **dict.fromkeys(("spi isolator", "spi isolators", "isolated spi"), "spi isolators"),
    **dict.fromkeys(("usb isolator", "usb isolators", "isolated usb"), "isolated usb ics"),
    **dict.fromkeys(("isolated adc", "isolated adcs"), "isolated adcs"),
    **dict.fromkeys(("isolated rs232", "isolated rs-232", "isolated rs232 transceiver", "isolated rs-232 transceiver"),
                    "isolated rs-232 transceivers"),
    **dict.fromkeys(("isolated comparator", "isolated comparators"), "isolated comparators"),
    **dict.fromkeys(("isolation amplifier", "isolation amplifiers", "isolated amplifier", "isolated op amp",
                     "isolated opamp"), "isolation amplifiers"),
    **dict.fromkeys(("isolated gate driver", "isolated gate drivers", "isolated mosfet driver", "isolated igbt driver"),
                    "isolators - gate drivers"),
    **dict.fromkeys(("transformer driver", "transformer drivers", "isolated transformer driver"), "transformer drivers"),
    "mosfet driver": "gate drivers",
    "mosfet gate driver": "gate drivers",
    "gate driver": "gate drivers",
    "igbt driver": "gate drivers",
    "high side switch": "power distribution switches",
    "high-side switch": "power distribution switches",
    "voltage translator": "translators, level shifters",
    "uart": "uart",
    # USB-to-UART converters (CH340, CP2102, FT232) are in "USB Converters", not "UART"
    "usb uart": "usb converters",
    "uart to usb": "usb converters",
    "usb to uart": "usb converters",
    "usb serial": "usb converters",
    "usb to serial": "usb converters",
    "serial to usb": "usb converters",
    "usb converter": "usb converters",
    # ==========================================================================
    # CURRENT SENSE AMPLIFIERS (actual DB: "Current Sense Amplifiers")
    # INA219, INA226, etc. are current sense amplifiers, not sensors
    # ==========================================================================
    "current sense amplifier": "current sense amplifiers",
    "current sense amp": "current sense amplifiers",
    "current monitor": "current sense amplifiers",
    "power monitor": "current sense amplifiers",
}


_LDO = "voltage regulators - linear, low drop out (ldo) regulators"
_PLD = "programmable logic device (cplds/fpgas)"
# Names for subcategory_name only, not query keywords as SUBCATEGORY_ALIASES' keys are (smart_parser):
# as keywords "fpga" turned "fpga config prom" into an FPGA search (0.10.15 review)
NAME_ONLY_ALIASES: dict[str, str] = {
    "resistor chip": "chip resistor - surface mount",
    "resistors chip": "chip resistor - surface mount",
    **dict.fromkeys(("linear voltage regulator", "linear voltage regulator (ldo)", "linear voltage regulators (ldo)",
                     "ldo regulator", "ldo voltage regulator", "low dropout regulator", "low drop out regulator"), _LDO),
    "adcs": "analog to digital converters (adc)",  # "ADCs/DACs - Special Purpose" starts with "adcs"
    # "CPLD/FPGA" is listed with no parts in stock
    **dict.fromkeys(("fpga", "fpgas", "cpld", "cplds"), _PLD),
}


def resolve_subcategory_name(
    name: str,
    name_to_id: dict[str, int],
    aliases: dict[str, str] | None = None,
) -> int | None:
    """Resolve subcategory name to ID. Case-insensitive, supports aliases and partial match.

    Matching priority:
    1. Common alias (e.g., "MLCC" -> "Multilayer Ceramic Capacitors MLCC - SMD/SMT")
    2. Exact match (e.g., "crystals" -> "crystals")
    3. A plural's singular alias ("ceramic capacitors"), unless a name starts with the plural
       ("Timers") or the singular names a family of subcategories ("motor drivers")
    4. Shortest containing match (e.g., "crystal" -> "crystals" not "crystal oscillators")
    5. The same words as exactly one name, in another order ("Connectors Wire To Board")

    Args:
        name: Subcategory name or alias to resolve
        name_to_id: Dict mapping lowercase subcategory names to IDs
        aliases: Optional alias dict (defaults to SUBCATEGORY_ALIASES)

    Returns:
        Subcategory ID if found, None otherwise.
    """
    if not name:
        return None

    if aliases is None:
        aliases = {**SUBCATEGORY_ALIASES, **NAME_ONLY_ALIASES}

    name_lower = name.lower()

    # Check aliases first (handles common abbreviations like MLCC, LDO, etc.)
    if name_lower in aliases:
        alias_target = aliases[name_lower]
        if alias_target in name_to_id:
            return name_to_id[alias_target]

    # Exact match
    if name_lower in name_to_id:
        return name_to_id[name_lower]

    # A plural of an alias: "ceramic capacitors" is "ceramic capacitor" (SMD MLCCs), not the shortest name
    # containing it ("through hole ceramic capacitors"). Not when a catalog name starts with the plural and
    # the alias points elsewhere: the shortest containing name is taken, as before ("Timers" is "Timers /
    # Counters", though "timer" means 555 timers); a plural that needs its singular's target gets its own
    # alias ("adcs")
    # A singular that names a family of subcategories ("motor driver": four) isn't followed either: its
    # alias is one member, here the smallest (10 parts), where "Motor Drivers" found brushed DC ones
    singular = name_lower[:-1]
    if len(name_lower) > 3 and name_lower.endswith("s") and singular not in SUBCATEGORY_GROUPS:
        alias_target = aliases.get(singular)
        if alias_target in name_to_id and (alias_target.startswith(name_lower) or not any(
                subcat.startswith(name_lower) for subcat in name_to_id)):
            return name_to_id[alias_target]

    # Collect all partial matches (query contained in subcategory name)
    matches: list[tuple[str, int]] = []
    for subcat_name_lower, subcat_id in name_to_id.items():
        if name_lower in subcat_name_lower:
            matches.append((subcat_name_lower, subcat_id))

    if not matches:
        # The same words as exactly one subcategory's name, in another order ("Connectors Wire To Board"):
        # not merely contained in one, where the shortest such name was often another part type ("MOSFET
        # Transistors" was only silicon carbide FETs, "Board to Board Connectors" wire-to-board ones)
        wanted = _any_order_words(name_lower)
        if sum(wanted.values()) >= 2:
            same = {subcat_id for subcat_name_lower, subcat_id in name_to_id.items()
                    if _any_order_words(subcat_name_lower) == wanted}
            if len(same) == 1:
                return same.pop()
    if not matches:
        return None

    # Return shortest match (most specific)
    # e.g., "crystal" matches both "crystals" and "crystal oscillators"
    # "crystals" (8 chars) is shorter, so it wins
    matches.sort(key=lambda x: len(x[0]))
    return matches[0][1]


_NAME_WORD = re.compile(r"[a-z0-9]+")
_NAME_FILLER = frozenset({"a", "and", "for", "of", "or", "the", "with"})


def _any_order_words(name_lower: str) -> Counter:
    """A lowercase name's words, counted, for the any-order match: no filler words, a plural's "s"
    dropped ("regulators" = "regulator"; "bus" and "gas" stay)."""
    return Counter(w[:-1] if len(w) > 3 and w.endswith("s") else w
                   for w in _NAME_WORD.findall(name_lower) if w not in _NAME_FILLER)


# The same hint on every unknown name, in jlc_search, jlc_stock_check and jlc_search_help
SUBCATEGORY_NOT_FOUND_HINT = ("similar_subcategories lists the closest names; jlc_search_help(category=...) lists a "
                              "category's subcategories")
CATEGORY_NOT_FOUND_HINT = "similar_categories lists the closest names; jlc_search_help() lists every category"
# An unknown ID has no closest names: where the IDs are listed
SUBCATEGORY_ID_NOT_FOUND_HINT = "jlc_search_help(category=...) lists a category's subcategories and their IDs"
CATEGORY_ID_NOT_FOUND_HINT = "jlc_search_help() lists every category and its ID"


def _name_words(text: str) -> set[str]:
    """Words of 3+ letters, singular and plural alike ("resistors" is "resistor")."""
    words = set()
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if len(word) >= 3:
            words.add(word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word)
    return words


_SIMILAR_NAME_CHARS = 120


def _ranked_names(name: str, names: dict[str, int], info: dict[int, dict[str, Any]], limit: int,
                  category_key: str | None) -> list[dict[str, Any]]:
    """The names matching most of name's words (then the closest spellings), at most limit, one per id.
    A word matches a name's word (singular or plural), a close spelling of one ("resistorz"), or part
    of the name ("conv" in "DC-DC Converters", as before 0.10.6)."""
    name = name[:_SIMILAR_NAME_CHARS]  # catalog names are under 70 characters; bounds the matching work
    lowered = name.lower()
    words = {candidate: _name_words(candidate) for candidate in names}
    vocabulary = set().union(*words.values()) if words else set()
    forms = {word: {word, *difflib.get_close_matches(word, vocabulary, n=2, cutoff=0.8)} if word not in vocabulary
             else {word} for word in _name_words(name)}
    scored: dict[int, tuple[int, float, str]] = {}
    for candidate, item_id in names.items():
        shared = sum(1 for word, spellings in forms.items() if spellings & words[candidate] or word in candidate)
        if not shared:
            continue
        score = (shared, difflib.SequenceMatcher(None, lowered, candidate).ratio(), candidate)
        if item_id not in scored or score[:2] > scored[item_id][:2]:
            scored[item_id] = score
    if not scored:  # no word in common: the whole name may still be a close spelling
        for candidate in difflib.get_close_matches(lowered, list(names), n=limit, cutoff=0.75):
            item_id = names[candidate]
            scored.setdefault(item_id, (0, difflib.SequenceMatcher(None, lowered, candidate).ratio(), candidate))
    best = sorted(scored.items(), key=lambda pair: (-pair[1][0], -pair[1][1], pair[1][2]))[:limit]
    result = []
    for item_id, (_, _, candidate) in best:
        item = info.get(item_id, {})
        entry = {"id": item_id, "name": item.get("name", candidate)}
        if category_key:
            entry["category"] = item.get(category_key, "")
        result.append(entry)
    return result


def find_similar_subcategories(
    name: str,
    name_to_id: dict[str, int],
    subcategory_info: dict[int, dict[str, Any]],
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Subcategories closest to an unknown name (for error suggestions): most shared words first,
    singular and plural alike, then the closest spelling. Each: id, name, category."""
    return _ranked_names(name, name_to_id, subcategory_info, limit, "category_name")


def find_similar_categories(
    name: str,
    name_to_id: dict[str, int],
    category_info: dict[int, dict[str, Any]],
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Categories closest to an unknown name, ranked like find_similar_subcategories. Each: id, name."""
    return _ranked_names(name, name_to_id, category_info, limit, None)


# Known part types with no JLCPCB catalog bucket. Keep these separate from real targets.
UNAVAILABLE_SUBCATEGORY_ALIASES: dict[str, str] = {
    "supercap": "supercapacitors",
    "supercapacitor": "supercapacitors",
    "supercapacitors": "supercapacitors",
}


# Generic words that cover several subcategories. The smart parser searches all of them; an
# explicit subcategory_name still resolves through SUBCATEGORY_ALIASES. "inductor" alone used to
# search only Inductors (SMD): 8.4k of 41k inductors ("22uH inductor 3A": 5 results, 255 in Power
# Inductors). "relay" missed the 1.3k power relays (the SRD-05VDC), "diode" the rectifiers.
LEADED_CERAMICS = ("through hole ceramic capacitors", "multilayer ceramic capacitors mlcc - leaded", "disc capacitors")
OTHER_CAPACITORS = (
    "aluminum electrolytic capacitors - smd", "aluminum electrolytic capacitors - leaded", "polymer aluminum capacitors",
    "tantalum capacitors", "hybrid aluminum electrolytic capacitors", "horn-type electrolytic capacitors",
    "aluminum electrolytic capacitors (can - screw terminals)", "film capacitors", "polypropylene film capacitors (cbb)",
    "safety capacitors", *LEADED_CERAMICS,
)
SUBCATEGORY_GROUPS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(_BATTERY_HOLDER_WORDS, (*BATTERY_HOLDER_SUBCATEGORIES, "battery accessories")),
    "motor driver": ("motor driver ics", "brushed dc motor drivers", "stepper motor driver", "brushless dc (bldc) motor driver"),
    **dict.fromkeys(("inductor", "inductors", "coil"), (
        "inductors (smd)", "power inductors", "molding power inductors",
        "color ring inductors / through hole inductors",
    )),
    **dict.fromkeys(("switch", "switches"), (
        "tactile switches", "slide switches", "dip switches", "limit switches", "pushbutton switches", "toggle switches",
        "rocker switches", "rotary switches",
    )),
    "micro switch": ("limit switches", "tactile switches"),
    "push switch": ("tactile switches", "pushbutton switches"),
    **dict.fromkeys(("relay", "relays"), (
        "signal relays", "power relays", "automotive relays", "reed relays", "magnetic latching relays",
    )),
    **dict.fromkeys(("standoff", "standoffs", "spacer", "spacers", "pcb standoff"), (
        "female-female hex standoff", "female-female round standoff", "male-female round standoff",
        "smd hex nut columns", "patch round nut", "pc board spacer",
    )),
    **dict.fromkeys(("smt nut", "smd nut", "smt standoff", "smd standoff"), ("patch round nut", "smd hex nut columns")),
    "esp32 module": ("wifi modules", "rf modules", "bluetooth modules"),
    # smart_parser.types.SCHMITT_KEYWORDS: Schmitt-input logic without a gate type or part word
    "schmitt logic": ("inverters", "logic gates", "buffers, drivers, receivers, transceivers"),
    **dict.fromkeys(("ideal diode", "ideal diodes", *_POWER_MUX_WORDS),
                    ("oring controllers", "power distribution switches")),
    **dict.fromkeys(("multiplexer", "multiplexers", "mux", "analog switch", "analog multiplexer", "i2c multiplexer",
                     "i2c mux"), ("analog switches, multiplexers", "signal switches, multiplexers, decoders")),
    **dict.fromkeys(("lora", "lora transceiver", "lora chip"), ("lora modules", "rf transceiver ics")),
    **dict.fromkeys(("power module", "power modules"), ("dc-dc power modules", "isolated power modules", "ac-dc power modules")),
    **dict.fromkeys(_ISOLATED_POWER_WORDS, ("isolated power modules", "isolated dc/dc converters")),
    # Each isolated interface comes in a plain and a "with power" (built-in isolated supply) category
    **dict.fromkeys(("digital isolator", "digital isolators"), ("digital isolators", "digital isolators (with power)")),
    **{w: ("isolated rs-485/422 transceivers", "isolated rs-485/422 transceivers with power")
       for w, target in SUBCATEGORY_ALIASES.items() if target == "isolated rs-485/422 transceivers"},
    **{w: ("isolated can transceivers", "isolated can transceivers (with power)")
       for w, target in SUBCATEGORY_ALIASES.items() if target == "isolated can transceivers"},
    **{w: ("i2c isolators", "isolated i2c (with power)")
       for w, target in SUBCATEGORY_ALIASES.items() if target == "i2c isolators"},
    **{w: ("spi isolators", "spi isolators with power")
       for w, target in SUBCATEGORY_ALIASES.items() if target == "spi isolators"},
    **{w: ("isolated usb ics", "isolated usb ics with power")
       for w, target in SUBCATEGORY_ALIASES.items() if target == "isolated usb ics"},
    **{w: ("isolated adcs", "isolated adcs with power")
       for w, target in SUBCATEGORY_ALIASES.items() if target == "isolated adcs"},
    **{w: ("isolated rs-232 transceivers", "isolated rs-232 transceivers (with power)")
       for w, target in SUBCATEGORY_ALIASES.items() if target == "isolated rs-232 transceivers"},
    **{w: ("isolation amplifiers", "isolation amplifiers with power")
       for w, target in SUBCATEGORY_ALIASES.items() if target == "isolation amplifiers"},
    **dict.fromkeys(("diode", "diodes"), (
        "switching diodes", "diodes - general purpose", "schottky diodes",
        "fast recovery / high efficiency diodes", "super barrier rectifiers (sbr)",
    )),
}
