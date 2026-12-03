"""Board-specific overrides for known source-data errors.

Component value/description fixes, metadata overrides (key_ics, description),
tag replacements, and net pin corrections.
"""

from __future__ import annotations


# ---------------------------------------------------------------------------
# Component overrides: (slug, ref) → {field: new_value}; None drops an attribute.
# ---------------------------------------------------------------------------

BOARD_OVERRIDES: dict[tuple[str, str], dict[str, str | None]] = {
    # The new MPN1 alias exposes stale 100nF / 1.5kohm primary identities.
    # MPN2 + Vendor2 + Seeed Description agree with BOTH placed value and
    # footprint (including C12's 0603), so select that documented source option.
    ("beagleconnect-freedom", "C2"): {'mpn': 'CC0402KRX7R9BB102', 'manufacturer': 'YAGEO', 'description': 'SMD CAP Ceramic 1nF-50V-10%-X7R;0402'},
    ("beagleconnect-freedom", "C6"): {'mpn': 'CC0402MRX5R5BB106', 'manufacturer': 'YAGEO', 'description': 'SMD CAP Ceramic 10uF-6.3V-20%-X5R;0402'},
    ("beagleconnect-freedom", "C10"): {'mpn': 'CC0402MRX5R5BB106', 'manufacturer': 'YAGEO', 'description': 'SMD CAP Ceramic 10uF-6.3V-20%-X5R;0402'},
    ("beagleconnect-freedom", "C11"): {'mpn': 'CC0402MRX5R5BB106', 'manufacturer': 'YAGEO', 'description': 'SMD CAP Ceramic 10uF-6.3V-20%-X5R;0402'},
    ("beagleconnect-freedom", "C12"): {'mpn': 'CC0603KRX5R6BB106', 'manufacturer': 'YAGEO', 'description': 'SMD CAP Ceramic 10uF-10V-10%-X5R;0603'},
    ("beagleconnect-freedom", "C17"): {'mpn': 'CC0402KRX5R6BB105', 'manufacturer': 'YAGEO', 'description': 'SMD CAP Ceramic 1uF-10V-10%-X5R;0402'},
    ("beagleconnect-freedom", "L1"): {'mpn': 'BLM15PD121SN1D', 'manufacturer': 'Murata', 'description': 'SMD Ferrite Bead 120R-1.3A;0402'},
    ("beagleconnect-freedom", "L3"): {'mpn': 'BLM15PD121SN1D', 'manufacturer': 'Murata', 'description': 'SMD Ferrite Bead 120R-1.3A;0402'},
    # Both source options say 2.2pF, against L5's placed 2.0pF. Keep the value
    # and its agreeing primary description, remove unsupported ordering codes.
    ("beagleconnect-freedom", "L5"): {"mpn": None, "prod_id": None},
    # OD501 C25 is placed 10nF; CL05B104KO5NNNC / C1525 identify 100nF.
    ("moco-od501-foc-controller", "C25"): {"mpn": None, "lcsc": None},

    # Wio LR1121 3_03 Power IN & MCU GPIOs: copied library identities disagree
    # with the placed values (6.8pF, 1nF, 100k, 200R, and 3.3nH respectively).
    # Preserve the designer's values; internal PN also identifies the wrong part.
    **{("seeed-wio-lr1121", ref): {"mpn": None, "prod_id": None, "description": None}
       for ref in ("C1", "C2", "C24", "C27", "C41", "C43", "C34",
                   "R2", "R3", "R4", "R8", "R9", "L13")},
    # L1's LQW15AN47NJ00D agrees with 47nH and L0402; its copied 3.3nH/0201
    # description and internal PN belong to L13's library part. L13's PCB also
    # has an L0201 footprint and an empty value, with no cached BOM to resolve it.
    ("seeed-wio-lr1121", "L1"): {"description": None, "prod_id": None},
    # EEZ consolidated r5B13a.sch: the placed full part numbers disagree with
    # the Panasonic FK technology (even its copied instance attributes). Preserve
    # the placed identity and decoded capacitance; drop unsupported FK ratings.
    # The BOM.ods/.pdf blobs are absent from the offline cache.
    ("eez-h24005", "C3"): {"mpn": "50SVPF18M", "voltage": None, "tolerance": None},
    ("eez-h24005", "C86"): {"mpn": "50SVPF18M", "voltage": None, "tolerance": None},
    ("eez-h24005", "C96"): {"mpn": "50SVPF18M", "voltage": None, "tolerance": None},
    ("eez-h24005", "C13"): {"mpn": "EEEFK1H470P", "voltage": None, "tolerance": None},
    ("eez-h24005", "C89"): {"mpn": "UWT1H220MCL", "voltage": None, "tolerance": None},
    ("eez-h24005", "C94"): {"mpn": "UWT1H220MCL", "voltage": None, "tolerance": None},
    # Value MOC3062 contradicts technology 33 / instance MPN MOC3033S-M.
    # The inherited description cites the MOC3043 datasheet, not the placed part.
    ("eez-h24005", "OK2"): {"mpn": None, "manufacturer": None, "description": None},
    # hackeeg-shield.sch IC5 says 24AA256UID, not technology LC256's 24LC256-I/SN.
    # Keep the source identity without inventing a package/ordering suffix.
    ("hackeeg-ads1299-shield", "IC5"): {"mpn": "24AA256UID"},
    # RX_20x20/v2.0 rx_1280.sch: placed value and deviceset both say 330R;
    # technology VALUE=1K / MPN=RC0805JR-071KL belongs to a different resistor.
    # No v2 BOM is cached; do not borrow the v1/other receivers' ordering codes.
    ("expresslrs-rx-20x20-v2", "R3"): {"mpn": None},
    ("expresslrs-rx-20x20-v2", "R4"): {"mpn": None},
    ("expresslrs-rx-20x20-v2", "R5"): {"mpn": None},
    # SimpleFMCWRadar README.md explicitly calls HMC476 a "MMIC gain block"
    # and HMC431 a "VCO". It supplies no HMC474 or MCP1700 description:
    # remove the reused ERA-2SM+, HMC385 (2.25-2.5GHz), and MCP1703 (16V) text.
    ("simplefmcwradar-gainblock", "IC1"): {"description": "HMC476 MMIC gain block"},
    ("simplefmcwradar-rf-board", "IC3"): {"description": "HMC476 MMIC gain block"},
    ("simplefmcwradar-rf-board", "IC2"): {"description": "HMC431 VCO"},
    ("simplefmcwradar-rf-board", "IC5"): {"description": None},
    ("simplefmcwradar-rf-board", "IC6"): {"description": None},
    # Retain the schematic's complete placed regulator identity after normalization.
    ("simplefmcwradar-rf-board", "IC1"): {
        "value": "MCP1700T-3302E", "mpn": "MCP1700T-3302E", "description": None,
    },
    # LibreSolar_BMS48V.sch and its cached CSV repeat copied instance identities:
    # 0805YC475 (4.7uF) on 1uF/2.2uF; 08055C104/0603B104 (100nF) on
    # 1uF/4.7nF; GRM188R71H104 (100nF) on C47/C48 (placed 4.3pF;
    # the older CSV even says 12.5pF). Keep the placed values, drop their MPNs
    # and manufacturer claims rather than inventing replacement ordering codes.
    **{("bms-15s80-sc", ref): {"mpn": None, "manufacturer": None} for ref in (
        "C1", "C2", "C3", "C10", "C13", "C15", "C17", "C47", "C48", "C50",
    )},
    # MCMR06X1001FTL is shared with the 1k resistors, RC0603FR-0710KL
    # with R17 (10k), ERJ3EKF1002V with R53-R69 (10k), and
    # CR0805-FX-1001ELF encodes 1k, not R68's placed 56k.
    **{("bms-15s80-sc", ref): {"mpn": None, "manufacturer": None} for ref in (
        "R6", "R7", "R11", "R12", "R13", "R15", "R68", "R70", "R71", "R72",
        "R73", "R74", "R77", "R78", "R79", "R80",
    )},
    # D5/D27/D28/D30 are placed 3.3V, not the library's 5.6V BZX384-C5V6.
    **{("bms-15s80-sc", ref): {"mpn": None, "manufacturer": None, "prod_id": None}
       for ref in ("D5", "D27", "D28", "D30")},
    # The named placed semiconductors also disagree with copied instance MPNs.
    ("bms-15s80-sc", "D1"): {"mpn": "NUP2105L", "manufacturer": None},
    ("bms-15s80-sc", "Q4"): {"mpn": "BSS123", "manufacturer": None},
    # Espressif DevKits (PADS layout + BOM): parts on the layout but not in the BOM are the schematic's
    # "(NC)" footprints; their values come from the schematic
    ("espressif-esp32-s3-devkitc-1", "C13"): {"value": "100nF", "description": "Not fitted ((NC) on Espressif's schematic): 0.1uF on GPIO0"},
    ("espressif-esp32-s3-devkitc-1", "C14"): {"value": "100nF", "description": "Not fitted ((NC) on Espressif's schematic): 0.1uF on CHIP_PU"},
    ("espressif-esp32-s3-devkitc-1", "C15"): {"value": "10uF", "description": "Not fitted ((NC) on Espressif's schematic)"},
    ("espressif-esp32-s3-devkitc-1", "R14"): {"value": "10kohm", "description": "Not fitted ((NC) on Espressif's schematic)"},
    ("espressif-esp32-s3-devkitm-1", "C13"): {"value": "100nF", "description": "Not fitted ((NC) on Espressif's schematic): 0.1uF on GPIO0"},
    ("espressif-esp32-s3-devkitm-1", "C14"): {"value": "100nF", "description": "Not fitted ((NC) on Espressif's schematic): 0.1uF on CHIP_PU"},
    ("espressif-esp32-s3-devkitm-1", "C15"): {"value": "10uF", "description": "Not fitted ((NC) on Espressif's schematic)"},
    ("espressif-esp32-s3-devkitm-1", "R14"): {"value": "10kohm", "description": "Not fitted ((NC) on Espressif's schematic)"},
    ("espressif-esp32-s3-devkitm-1", "R6"): {"value": "10kohm", "description": "Not fitted ((NC) on Espressif's schematic)"},
    ("espressif-esp32-devkitc-v4", "C15"): {"value": "100nF", "description": "Not fitted ((NC) on Espressif's schematic): 0.1uF on IO0"},
    ("espressif-esp32-devkitc-v4", "R23"): {"value": "10kohm", "description": "Not fitted ((NC) on Espressif's schematic)"},
    ("espressif-esp32-devkitc-v4", "U3"): {"value": "ESP32-WROVER", "description": "Not fitted ((NC) on Espressif's schematic): alternative ESP32-WROVER footprint under the WROOM module"},
    # The module is D2 on this board; its BOM value is the old "ESP-WROOM-32" name
    ("espressif-esp32-devkitc-v4", "D2"): {"value": "ESP32-WROOM-32D", "mpn": "ESP32-WROOM-32D"},
    ("espressif-esp32-devkitc-v4", "J1"): {"value": "Micro USB", "description": "Micro USB Type B receptacle, 5 pins, through-hole legs"},
    # Adafruit RFM LoRa breakout: shared schematic defaults to RFM69HCW,
    # but the board is sold/documented as RFM95W LoRa
    ("adafruit-rfm95w-lora-breakout", "U1"): {
        "value": "RFM95W",
        "description": "SX1276 LoRa Radio Transceiver",
    },
    # Adafruit ESP32-S3 Feather: Eagle library has S2 MPN on S3 package
    ("adafruit-esp32-s3-feather", "U1"): {
        "mpn": "ESP32-S3-MINI-1",
    },
    # Adafruit QT Py ESP32-S3: same Eagle library, S2 MPN on the ESP32-S3 chip
    ("adafruit-qt-py-esp32-s3", "X2"): {
        "mpn": "ESP32-S3",
    },
    # HackRF One: crystals have value "2x2 header" from shared footprint
    ("hackrf-one", "X1"): {"value": "25MHz"},
    ("hackrf-one", "X2"): {"value": "12MHz"},
    # Adafruit ADS1115 ADC: U1 value/description missing
    ("adafruit-ads1115-adc", "U1"): {
        "value": "ADS1115IDGST",
        "description": "16-bit 4-channel I2C ADC",
        "mpn": None,  # the shared Eagle part's ADS1015IDGST names the 12-bit sibling
    },
    # Adafruit ESP32-C6 Feather: X2 is actually a fuel gauge
    ("adafruit-esp32-c6-feather", "X2"): {
        "value": "MAX17048",
        "description": "LiPo fuel gauge",
    },
    # Adafruit PowerBoost 1000C: U2 needs description
    ("adafruit-powerboost-1000c", "U2"): {
        "description": "USB/solar charger with LiPo power management",
    },
    # ExpressLRS RX: U1 needs description
    ("expresslrs-rx-20x20-v2", "U1"): {
        "description": "2.4GHz LoRa transceiver",
    },
    # iCEBreaker v1.0e: Value=600 and Key=ferrite-0402-600 specify impedance;
    # the source does not specify a test frequency.
    ("icebreaker", "L1"): {"value": "600ohm"},
    ("icebreaker", "L2"): {"value": "600ohm"},
    # iCEBreaker v1.0e: the MFN field holds the maker's part number, not the maker: U5 MFN=W25Q128JVSIM
    # (value W25Q128JV-DTR, datasheet link winbond.com W25Q128JV DTR), U1 MFN=93C46B (Key eeprom-sot23-6-93c46b).
    ("icebreaker", "U5"): {"manufacturer": "Winbond", "mpn": "W25Q128JVSIM"},
    ("icebreaker", "U1"): {"manufacturer": None, "mpn": "93C46B"},
    # iCEBreaker v1.0e D2 (+3V3 to the FPGA's VPP_2V5): placed value "~~800mVf" (its forward drop);
    # Key=diode-schottky-sod523.
    ("icebreaker", "D2"): {"value": "Schottky diode"},
    # iCEBreaker v1.0e: these carry a DNP field "YES" with (dnp no); the parser reads a DNP field only when
    # it holds a do-not-fit word. D11 (RGB LED), Q1/R7/R27-R29 (expansion-header drivers) and J28 (CRESET header).
    **{("icebreaker", ref): {"value": "DNP"} for ref in ("D11", "J28", "Q1", "R7", "R27", "R28", "R29")},
    # SparkFun LSM6DSO: placed Value and technology VALUE both say 30Ω.
    ("sparkfun-lsm6dso", "L1"): {"value": "30ohm"},
    # Blues Notecarrier-A: L1 is 2.2uH
    ("blues-notecarrier-a", "L1"): {"value": "2.2uH"},
    # SparkFun UM980: Value=30Ohm, library=30Ohm_0603_1.8A, Frequency=100MHz.
    ("sparkfun-um980-triband", "L2"): {"value": "30R@100MHz"},
    # SparkFun GPS RTK2: FB1 value "120N" is nanohenries, not nanoohms
    ("sparkfun-gps-rtk2", "FB1"): {"value": "ferrite bead"},
    # Soldered GNSS L86: Q1 is a generic NPN transistor
    ("soldered-gnss-l86-m33", "Q1"): {"value": "NPN transistor"},
    # Darth Vadar FMCW radar: empty IC values
    ("darth-vadar-2-4-ghz-fmcw-radar", "IC1"): {
        "value": "PD2425J5050S2HF", "description": "Wilkinson power divider",
    },
    ("darth-vadar-2-4-ghz-fmcw-radar", "IC2"): {
        "value": "BGS12PN10", "description": "SPDT RF switch",
    },
    ("darth-vadar-2-4-ghz-fmcw-radar", "IC3"): {
        "value": "BGS12PN10", "description": "SPDT RF switch",
    },
    ("darth-vadar-2-4-ghz-fmcw-radar", "U1"): {
        "value": "MAX2750", "description": "2.4GHz ISM-band VCO",
    },
    # SparkFun LSM6DSO: value has zero instead of letter O
    ("sparkfun-lsm6dso", "U1"): {"value": "LSM6DSO"},
    # SparkFun IoT BLDC Motor: ESP32 module name has stutter
    ("sparkfun-iot-bldc-motor", "U3"): {"value": "ESP32-WROOM-32D"},
    # SparkFun Audio Codec WM8960: U4 description has typo
    ("sparkfun-audio-codec-wm8960", "U4"): {
        "description": "Cirrus Logic WM8960 stereo codec with Class D amplifier",
    },
    # NFC Copy Cat: U1 full ordering code
    ("nfc-copy-cat", "U1"): {"value": "AP2112K-3.3"},
    # OpenSiPM TIA: U1 has MPN as footprint, fix value
    ("opensipm-tia-v3", "U1"): {"value": "OPA847"},
    # The source Value fields are MPNs; retain them alongside decoded capacitance.
    ("soldered-mppt-cn3791", "C3"): {"mpn": "VKMD1451H221MV"},
    ("soldered-mppt-cn3791", "C7"): {"mpn": "VKMD1451H221MV"},
    # Power.kicad_sch gives the bead's part number, not its impedance.
    ("internal-usb-hub", "FB1"): {"mpn": "7427934"},
    ("internal-usb-hub", "FB2"): {"mpn": "7427934"},
    ("internal-usb-hub", "FB3"): {"mpn": "7427934"},
    # Boards added 2026-12-02, each checked against its source:
    # D3/D4 are valued SMCJ36A (8 cells x 4.2 V = 33.6 V); their PartNumber SMCJ24A was copied from a
    # 24 V design (kicad/power_part.sch, D3 lines 540/544, D4 604/607).
    ("libresolar-bms-8s50-ic", "D3"): {"mpn": None, "manufacturer": None},
    ("libresolar-bms-8s50-ic", "D4"): {"mpn": None, "manufacturer": None},
    # The value has the maker typed in front ("TI BQ25628E").
    ("lorapowerbox", "U2"): {"value": "BQ25628E"},
    # wiring.kicad_sch: value "ESP32-C3-MINI-1*2"; symbol, footprint and description are ESP32-C3-MINI-1.
    ("ebus-adapter-esp32-c3", "U3"): {"value": "ESP32-C3-MINI-1"},
    # IC4's Mouser and Arrow numbers, description (automotive) and 1.45 mm height are the
    # TPS22810TDBVRQ1 (SOT-23-5), placed as TPS22810DRVT on a WSON-6; IC5-7's Mouser and Arrow numbers
    # are the MT41K512M16HA (8 Gbit) against the placed MT41K256M16HA (4 Gbit). The BOM (Mfg
    # Prototype/AMSAT_SDR_BOM.xlsx, board review r2, 2026-12-02) gives the MPNs.
    ("amsat-sdr-gen2", "IC4"): {"mpn": "TPS22810DRVT", "mouser": None, "arrow": None, "description": None, "height": None},
    **{("amsat-sdr-gen2", ref): {"mpn": "MT41K256M16TW-107:P", "manufacturer": "Micron Technology", "mouser": None, "arrow": None}
       for ref in ("IC5", "IC6", "IC7")},
    # Value SIP32402ADNP; MPN1 and the DigiKey link name SIP32409DNP-T1-GE4.
    ("golioth-elixir-nrf9160", "U13"): {"mpn": None},
    # Placed value BQ24195L (boron-v1.00.sch line 14055); the description is the BQ24298RTWR library
    # device's and describes another part.
    ("particle-boron", "U14"): {"description": None},
    # MPN fields that hold package names (FCBGA548, HVQFN56, FBGA396, TBGA100, SLP2510P8).
    ("i-mx-8m-plus-som", "U1"): {"mpn": None},
    ("i-mx-8m-plus-som", "U2"): {"mpn": None},
    **{("diy-laptop-a64-main", ref): {"mpn": None} for ref in ("U1", "U4", "U5", "U7", "U8", "U10", "U15")},
    # Value, description and datasheet say 8 Gbit (ZDSD08GLGEAG); MPN ZDSD04GLGEAG and LCSC C2875854
    # are the 4 Gbit part. Keep the value, drop the ordering codes.
    ("trellis-core", "U5"): {"mpn": None, "lcsc": None},
    # The MPN field holds the maker ("TI"); value, description and DGN8 footprint are TPA6211A1DGNR.
    ("home-assistant-voice-pe", "U9"): {"mpn": "TPA6211A1DGNR"},
    # smu_ctrl.sch line 69 values it lowercase "ad7177"; bom/smu_A1.ods row 77 buys AD7177-2BRUZ.
    ("j-smu-source-measure-unit", "U32"): {"value": "AD7177", "mpn": "AD7177-2BRUZ"},
    # I2C pull-ups whose MPN RC0603FR-0722KL and description say 22 kohm 1%; stale Altium fields
    # (RESISTANCE "2.9 Ohm", CURRENT 290mA, TOLERANCE 10%) gave the parsed values (Mojo.kicad_sch).
    ("blues-mojo", "R2"): {"value": "22kohm", "tolerance": "1%", "current": None, "height": None},
    ("blues-mojo", "R3"): {"value": "22kohm", "tolerance": "1%", "current": None, "height": None},
    # Value "ESD Diode"; the device is _DT1042-04SO-7 (SOT-23-6, prod_id IC-13538).
    ("sparkfun-thing-plus-rp2350", "U10"): {"value": "DT1042-04SO"},
    # Value is the library deviceset MUX-74HC4067; the symbol and the product are the CD74HC4067.
    ("sparkfun-analog-digital-mux", "U1"): {"value": "CD74HC4067"},
    # The RP2350 itself is valued "DNP" in both the .sch and the .brd, which dropped the board's MCU
    # and 35 of its 64 nets.
    ("adafruit-feather-rp2350", "X2"): {"value": "RP2350A"},
    # Value audit of the boards added 2026-12-02 (audit_board_conflicts.py), each checked in the source:
    # Avaja C1/C2/C4: placed 470nF (schematic and PCB); the description is the
    # 100nF library text copied from the other caps.
    **{("avaja", ref): {"description": None} for ref in ("C1", "C2", "C4")},
    # Hexberry-V L1: placed "33Ohm 4A"; the description is another part's 2.2uH inductor.
    ("hexberry-v", "L1"): {"description": None},
    # Voice PE R12: description and RC0402JR MPN (J) both say 5%; the 1% came from
    # the schematic's "Power Rating" field, which the parser read as tolerance.
    ("home-assistant-voice-pe", "R12"): {"tolerance": "5%"},
    # Ikoka C1/C2 are placed 47uF 0805; CL31A107MQHNNNE / C15008 are a 100uF 1206 part.
    **{("ikoka-nano-meshtastic", ref): {"mpn": None, "lcsc": None} for ref in ("C1", "C2")},
    # Ikoka R1-R3 are placed 300k/39k/300k; the MPNs say 15k/1.87k and the LCSC
    # codes (12k, 1.5k) agree with neither, so drop the codes and keep the values.
    **{("ikoka-nano-meshtastic", ref): {"mpn": None, "lcsc": None} for ref in ("R1", "R2", "R3")},
    # LibreSolar library-default PartNumber (a 1k part) copied onto the 4.7R R72.
    ("libresolar-bms-8s50-ic", "R72"): {"mpn": None, "manufacturer": None},
    # PSLab C5/C23 are placed 10nF but carry the 100nF row's Kemet MPN and description.
    **{("pslab-v6-pocket-science-lab", ref): {"mpn": None, "description": None} for ref in ("C5", "C23")},
    # Silkscreen D4-D6: placed B5819W and LCSC C8598 (B5819W SL) agree; the
    # Diodes 1N5819HW-7-F MPN names a different maker's part.
    **{("silkscreen-e-reader", ref): {"mpn": None, "manufacturer": None} for ref in ("D4", "D5", "D6")},
    # Soleil caps: a generic "0603 ... 10V, low ESR" template text on 0402 parts
    # whose MPN/LCSC identify the real value, voltage and tolerance.
    **{("soleil", ref): {"description": None} for ref in (
        "C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C9", "C10", "C11",
        "C16", "C17", "C18", "C19", "C20", "C21", "C23", "C24",
    )},
    # Speak to Me: the placed values (100k/30k/27R/10k) carry the 1k RT0603FRE071KL,
    # LCSC C375503 and DigiKey YAG2323TR-ND copied from the 1k resistors.
    **{("speak-to-me-eurorack-amp", ref): {"mpn": None, "lcsc": None, "digikey": None}
       for ref in ("R1", "R2", "R3", "R4", "R5", "R6", "R12")},
    # upsy-desky R1/R2: value and LCSC C25905 are 5.1k; the MPN decodes 5.1 ohm.
    ("upsy-desky-desk-controller", "R1"): {"mpn": None},
    ("upsy-desky-desk-controller", "R2"): {"mpn": None},
    # R22 is placed 940; RMCF0402FT953R is 953R and LCSC C11702 is 1k.
    ("upsy-desky-desk-controller", "R22"): {"mpn": None, "lcsc": None},
    # zynqPCB R100 (CLK33.33 series resistor) is placed 24.9 ohm; the MPN and DigiKey
    # number are the 24.9k part.
    ("zynqpcb-dftboard", "R100"): {"mpn": None, "digikey": None},
    # Soleil's resistors and LEDs carry the same "generic 0603" template text on 0402 parts; their
    # RC0402/AC0402 MPNs give the real size and tolerance (R13 and R18 are 5%).
    **{("soleil", ref): {"description": None} for ref in (
        "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R13", "R16",
        "R18", "R19", "R20", "R21", "D2", "D5",
    )},
}


# ---------------------------------------------------------------------------
# Board metadata overrides: slug → {key_ics: [...], description: "..."}
# ---------------------------------------------------------------------------

BOARD_META_OVERRIDES: dict[str, dict] = {
    "dangerous-prototypes-buspirate-5-rev10a": {
        "key_ics": ["RP2040", "AiP74LVC1T45GC363.TR", "AIP74HC595TA", "SK6812", "LMV321"],
        "description": "RP2040 bus tool: eight level shifters, TFT LCD, SK6812 LEDs, shift-register I/O, programmable PSU and current sense",
    },
    # Espressif's DevKits: the USB-UART bridge and LDO are what agents compare against
    "espressif-esp32-s3-devkitc-1": {"key_ics": ["ESP32-S3-WROOM-1", "CP2102N", "SGM2212"]},
    "espressif-esp32-s3-devkitm-1": {"key_ics": ["ESP32-S3-MINI-1", "CP2102N", "SGM2212"]},
    "espressif-esp32-devkitc-v4": {"key_ics": ["ESP32-WROOM-32D", "CP2102N", "AMS1117"]},
    # Guitar pedals: discrete stages, so the transistors and JFETs are the parts to compare
    "guitarml-classic-boost": {"key_ics": ["2N5088"]},
    "guitarml-ts-rat-combo": {"key_ics": ["TL072", "LM301", "2N5458", "2SC1815"]},
    "1590a-boost-effect": {"key_ics": ["MMBF5103", "DMMT5551"]},
    "1590a-buffered-base": {"key_ics": ["LT3462A", "AP2202", "DMC3071LVT"]},
    "1590a-compressor-effect": {"key_ics": ["LS844", "MMBF5103", "NMB2227A"]},
    "1590a-daisy-seed-base": {"key_ics": ["Daisy Seed", "LS844", "PMV250"]},
    "1590a-fuzz-effect": {"key_ics": ["MMBFJ201", "BAT41Z"]},
    "1590a-octaver-effect": {"key_ics": ["MMBF5103", "DMMT5551"]},
    "adafruit-esp32-s3-feather": {
        "key_ics": ["ESP32-S3-MINI-1", "LC709203F", "MCP73831"],
    },
    "adafruit-powerboost-1000c": {
        "key_ics": ["MCP73871", "TPS61090"],
    },
    "eez-h24005": {
        "key_ics": ["DAC8552", "ADS1120"],
        "description": "DAC8552 setpoint, ADS1120 sense, bench power supply module",
    },
    "adsbee-rf-board": {
        "key_ics": ["BGA2818"],
    },
    "glasgow-interface-explorer": {
        "key_ics": ["CY7C68013A", "ICE40HX8K"],
        "description": "iCE40HX8K FPGA, USB 2.0 FX2LP (CY7C68013A) debug tool",
    },
    "blues-notecarrier-f": {
        "key_ics": ["BQ24210", "TPS63020", "MAX17225", "TPS62748", "TXS0102"],
    },
    "antmicro-cm4-baseboard": {
        "key_ics": ["FT4233H", "PN7160", "MCP23017", "TPS2372", "DS1338"],
    },
    "expresslrs-rx-20x20-v2": {
        "key_ics": ["SX1280", "ESP8285"],
    },
    "t41-qsd2-receiver": {
        "key_ics": ["AD8226", "GALI-39+", "SN74CBT3253"],
    },
    "gshps-gnss-tracker": {
        "key_ics": ["RP2040", "PA1616S", "W25Q128JVS"],
    },
    "antmicro-usb-c-pd-adapter": {
        "key_ics": ["STUSB4500", "SIC477", "AP62301"],
    },
    "sparkfun-um980-triband": {
        "key_ics": ["UM980", "CH340C"],
    },
    "darth-vadar-2-4-ghz-fmcw-radar": {
        "key_ics": ["MAX2750", "MDB-73H+", "GVA-60+", "BGA622"],
    },
    "blueesc": {
        "key_ics": ["ATMEGA168", "ACS711"],
    },
    "twisted-fields-driver-module": {
        "key_ics": ["INA240A1D", "EG3113"],
    },
    "px4-optical-flow": {
        "key_ics": ["STM32F407", "MT9V034", "L3GD20"],
    },
    "bioamp-exg-pill": {
        "key_ics": ["TL074"],
    },
    "adafruit-2-4-tft-featherwing-v2": {
        "key_ics": ["ILI9341", "TSC2007"],
    },
    "blues-notecarrier-b": {
        "key_ics": ["MCP73831", "MAX17225", "TPS62748"],
    },
    "prntrboardv2": {
        "key_ics": ["STM32F407VETx"],
    },
    "sparkfun-iot-bldc-motor": {
        "key_ics": ["ESP32-WROOM-32D", "TMC6300"],
    },
    "sparkfun-lsm6dso": {
        "key_ics": ["LSM6DSO"],
    },
    # Metadata the YAML carried before the current description/key-IC extraction (unchanged
    # registry text, values shipped in 0.8.24). Kept here so re-parsing a board reproduces them
    # instead of replacing curated part numbers with extraction noise ("DShot", "PM2.5").
    "6-ghz-fmcw-radar": {"key_ics": ["MCP4017", "HMC431", "HMC219", "SKY65404"]},
    "absmach-s0": {"key_ics": ["ESP32-C6-MINI-1/U", "SIM7080G", "TXB0108RGY", "RC-S2LP-868", "AMS1117-3.3"]},
    "adumx165-usb-isolator": {"description": "Isolated USB 2.0 High-Speed 480 Mbps (ADUM3165, 3.75kV)"},
    "anavi-thermometer": {"description": "ESP8266, headers for external DHT22/DS18B20 sensors", "key_ics": ["ESP8266"]},
    "aqeye-air-quality-sensor": {"key_ics": ["SGP40"]},
    "asac-fc-rev-b": {"key_ics": ["RP2040", "BMI270"]},
    "atmosfc": {"key_ics": ["STM32G473", "MAX7456", "ICM-42688-P"]},
    "beagleconnect-freedom": {"description": "CC1352P dual-band wireless MCU, MSP430F5503"},
    "bgeigiescint": {"key_ics": ["ESP32-C3_SUPERMINI_TH", "XC6209F332MR-G", "LT3014BHVES5#TRMPBF", "TLV7031DBVR", "TLR341G"]},
    "chameleonmini-revg": {"description": "NFC emulator: contactless smartcard emulation (ISO 14443A/B, ISO 15693)"},
    "corevus-g-v0-6": {"description": "High-performance 3D printer mainboard: STM32F407ZETx, TMC2160/TMC2209 stepper drivers"},
    # DCDC v9-4r0 (kicad/DCDCv9-4.kicad_sch, production/PCBA/full_bom.csv): U11 gate driver is now
    # 2EDR8259XXUMA1, Q10/Q11 IMBG120R026M2HXTMA1, U1 RP-1215S; RP-1515S and UCC21520DW are gone.
    "dcdc-llc-500w-isolated": {"key_ics": ["UCC25600", "2EDR8259XXUMA1", "IMBG120R026M2HXTMA1", "NCP4305DMTTWG", "RP-1215S"]},
    "duet3-6hc-v1-02": {"description": "Professional-grade mainboard: ATSAME70Q20B (Cortex-M7, 300MHz)"},
    "eez-dib-mio168": {"description": "Isolated mixed I/O module (SI8641BB isolator, SN6505B transformer driver)"},
    "ennoid-bms": {"description": "High-voltage modular BMS (48-400V, 500A): STM32F303", "key_ics": ["STM32F303", "LM5165"]},
    "esp32-uwb-dw3000": {"key_ics": ["ESP32-WROVER"]},
    "esphome-indoor-multi-sensor": {"description": "Comprehensive multi-sensor: ESP32-S3-WROOM-2, headers for external radar modules (HLK-LD2410B, HLK-LD2410S, HLK-LD2420, HLK-LD2450, DFRobot SEN0609), BMP581, SHT45, SCD41, SGP41, I2S speaker+mic", "key_ics": ["ESP32-S3-WROOM-2", "BMP581", "SCD41", "SHT45", "SGP41", "ADS1115"]},
    "hadesfcs": {"key_ics": ["STM32H753", "STM32F405", "INA219", "BMI088", "MPRLS0025", "PCA9685"]},
    "healthypi-5": {"key_ics": ["ESP32-C3", "RP2040", "MAX30001", "MAX30205", "MAX17048", "MCP73831", "AFE4400"]},
    "hv-flyback-converter": {"key_ics": ["LT3957AEUHE#PBF"]},
    "isousbrs422": {"description": "Galvanic isolation: FT230X USB-UART + ADM2682E isolated RS-422/485, integrated isolated DC-DC power", "key_ics": ["FT230X", "SN74LVC2T45", "ADM2682E"]},
    "led-matrix-input-module": {"description": "Framework Laptop 16 LED matrix module, 297-LED array driven by IS31FL3741A (39×9 PWM, I2C), RP2040 controller"},
    "moco-oi401-foc-controller": {"key_ics": ["STM32G431CBUx", "RT9013-33", "DRV8316CR", "LM4040A50", "AS5047x"]},
    "moco-rd501-foc-controller": {"key_ics": ["STM32G431CBT6", "DRV8301"]},
    "odri-micro-driver-v2": {"description": "Dual BLDC motor driver (51x50mm, 13g)"},
    "olimex-esp32-evb": {"key_ics": ["ESP32-WROOM-32E", "LAN8710A", "SIT1050T", "VS1838B", "CH340X"]},
    "olimex-esp32-s2-devkit-lipo": {"key_ics": ["ESP32-S2", "BL4054B"]},
    "olimex-lora-stm32wl": {"description": "STM32L052K8U3 MCU, magnetometer (IIS2MDCTR), BME280/AHT20 sensors", "key_ics": ["STM32L052K8U3", "IIS2MDCTR"]},
    "olimex-mipi-hdmi": {"key_ics": ["ME2188C50M5G", "LT8912B", "RCLAMP0524P"]},
    "opensipm-bias-control": {"key_ics": ["ATSAMD21E18A-AF", "LT8361EMSE/LT8362EMSE", "MCP47FEB22A2-E_ST", "MIC5317-3.3", "RT9072B"]},
    "px4-fmuv2-pixhawk": {"description": "STM32F427 + STM32F100 I/O co-proc, triple-redundant IMU (MPU6000, LSM303D, L3GD20H), MS5611 baro, industry-standard autopilot"},
    "rpi-cm4-io-board": {"description": "CM4 reference design: dual HDMI 2.0, PCIe Gen 2 x1, Gigabit Ethernet + PoE", "source": "rpi-cm4io", "org": "raspberrypi", "key_ics": ["TPD4EUSB30", "EMC2301", "RT9742"]},
    "rpi-cm5-io-board-rev2": {"description": "CM5 reference design: dual HDMI 2.1, M.2 PCIe Gen 3 x4, USB 3.0, USB-C PD input", "source": "rpi-cm5io", "org": "raspberrypi", "key_ics": ["TPD4EUSB30", "RT9742"]},
    "s3xy-bms-tesla-retrofit": {"key_ics": ["RP2354B", "INA228"]},
    "soldered-bq27441-fuel-gauge": {"description": "Coulomb-counting fuel gauge (BQ27441DRZR)"},
    "weather-station": {"description": "LoRaWAN weather station: humidity (HIH6020), temperature (TMP36), light (BH1750)"},
    # ZIP boards: identity as published since they were added, consistent with the other Seeed
    # and Raspberry Pi boards (the registry's org text alone gives "seeed" and "raspberry-pi").
    "seeed-xiao-esp32-s3-sense": {"source": "seeed-xiao-esp32s3", "org": "Seeed-Studio", "org_display": "Seeed Studio"},
    # Boards whose registry text names no IC the extractor recognizes: without these the parts-list
    # fallback lists LDOs and diodes (CH32V203 Pro Micro) or nothing (ANAVI, ZED-F9R).
    "anavi-fume-extractor": {"key_ics": ["ESP8266"]},
    "anavi-light-controller": {"key_ics": ["ESP8266"]},
    "ch32v203-pro-micro": {"key_ics": ["CH32V203C8T6"]},
    "sparkfun-gps-rtk-dead-reckoning-zed-f9r": {"key_ics": ["ZED-F9R"]},
    # Its key coverage names the support parts too (MCP6004, AP7361C, MCP2562); the FOC chip and MCU are key
    "heev-motor-controller-2018": {"key_ics": ["TMC4671", "STM32F303"]},
    # Boards added 2026-12-02 whose key parts the extractor can't read (lowercase, "Si", a leading digit
    # or a short prefix: Si4460, mosaic-X5, 74HC165D, BP2G1+, GN-801)
    "maiana-ais-transponder-12-0-1": {"key_ics": ["Si4460", "AFT05MS004NT1", "SKY13330", "PSA4-5043", "L76L", "STM32L412K8U6"]},
    "septentrio-mosaichat": {"key_ics": ["mosaic-X5", "LD1117AS33TR", "SN74AVC4T245PW", "ECMF02-2AMX6"]},
    "sparkx-gnss-antenna-splitter": {"key_ics": ["BP2G1+"]},
    "septentrio-mowi": {"key_ics": ["mosaic X5/Sx/T/H", "ESP32-WROVER-IE", "KSZ8041NLI", "USB2512B", "CP2102N"]},
    "eleph": {"key_ics": ["RFM9X", "GN-801", "STM32F103C8T6", "TP4056"]},
    "sparkfun-shift-in-breakout": {"key_ics": ["74HC165D"]},
    "sparkfun-rtk-facet-mosaic": {"key_ics": ["mosaic-X5", "ESP32-WROVER-E", "USB251xB", "MCP73833", "MAX17048"]},
    # Board accuracy review, 2026-12-02 (r1):
    "antmicro-poe-to-usb-c-pd-adapter": {"key_ics": ["TPS2372-3", "TPS65987D", "IEA48003A280V", "INA230", "FT4232H", "LV14540"]},
    # The MCU (STM32) is on the plug-in adapter, not this board; keep it out of key_ics.
    "soldered-inkplate-6-motion": {"key_ics": ["TPS651851", "ESP32-C3-WROOM-02", "PCAL6416A", "SN74LVC16244A", "AS5600", "LSM6DSO32", "APDS-9960", "SHTC3"]},
    # The OCXO is a key part and U1 is an ESP32-WROVER-IE.
    "sparkfun-gnssdo-plus": {"key_ics": ["mosaic-T", "STP3593LF", "ESP32-WROVER-IE", "KSZ8041NL", "LTC4418", "DP5305"]},
    # The extractor drops ESP32-C5-WROOM-1 as a second "ESP32" stem.
    "sparkfun-iot-redboard-esp32-p4": {"key_ics": ["ESP32-P4", "ESP32-C5-WROOM-1", "LM66200", "MCP73831", "MAX17048"]},
    # Board accuracy review, 2026-12-02 (r2):
    "lorapowerbox": {"key_ics": ["BQ25628E", "TPS631000", "HT-CT62", "APX803L05"]},
    "soleil": {"key_ics": ["BQ25185", "MP3423", "LM66200", "XC6192", "BQ27427", "MCP7940N"]},
    # README: "based on Silicon Labs Si4362" (the Si446x symbol is the family).
    "daisy-ais-receiver-boosterpack": {"key_ics": ["Si4362"]},
    "aevia-v2-mini-lap-timer": {"key_ics": ["UM980", "ESP32-S31-WROOM-3", "SCH16T-K01-1", "BQ25622E", "MAX17048", "TPS63802"]},
    "open-10base-t1l-field-switch": {"key_ics": ["ADIN1100", "SJA1105Q", "LTC4296-1", "KSZ9131RNX", "RP2040"]},
    "amsat-sdr-gen2": {"key_ics": ["AD9361BBCZ", "XC7Z020", "MT41K256M16", "SKY13588-460", "FT230X", "LT7200S"]},
    "zrad-z-wave-reference-design": {"key_ics": ["EFR32ZG23", "CP2102N"]},
    "golioth-elixir-nrf9160": {"key_ics": ["NRF9160-SICA-R7", "ESP32-C3-MINI-1", "BQ25170", "MAX17262", "BME280", "LIS2DH12"]},
    # Board accuracy review, 2026-12-02 (r3):
    "adafruit-metro-esp32-p4-hydra": {"key_ics": ["ESP32-P4NRW32X", "ESP32-C6-MINI-1", "GD25Q128ESIG", "TPS563201",
                                                  "TLV62569", "MCP73831", "TPS61023", "AP22653W6-7"]},
    "sparkfun-qwiic-gas-sensor-gm-702b": {"key_ics": ["GM-702B", "ADC101C021", "RT9080N-08"]},
    "particle-boron": {"key_ics": ["SARA-R4", "nRF52840", "BQ24195L", "MAX1704X", "XC9258", "SKY13351-378", "FSA2567MPX"]},
    "absmach-a0": {"key_ics": ["ESP32-C6-MINI-1", "XL1509-5.0", "MCP73831-2-OT"]},
    # Board accuracy review, 2026-12-02 (r4):
    "royalblue54l-feather": {"key_ics": ["BM15x", "nRF54L15", "nPM1300", "nRF52833"]},
    # Key ICs on the board only: HealthyPi Move's nRF5340 is on the main board it connects to; the beehive
    # monitor's BME280 is an off-board sensor on the J4 socket. The Key Coverage text still names both.
    "healthypi-move-sensor-board": {"key_ics": ["MAX30001", "MAX86141"]},
    "beehive-monitor": {"key_ics": ["HX711", "ADXL362", "ESP32-S3"]},
    # Board accuracy review, 2026-12-02 (r5):
    "opendeck-r3-1-2-midi-controller": {"key_ics": ["RP2040", "74HC4067", "74HC165", "MAX7219", "74HC138", "TLP2362", "W25Q128JVS"]},
    "splitflap-chainlink-driver": {"key_ics": ["TPL7407L", "74HC595", "74HC165"]},
    "irrigation-controller": {"description": "Raspberry Pi irrigation HAT: five 12 V solenoid valve outputs, STDN-3A24-ADJ 5V buck module"},
    # Board accuracy review, 2026-12-02 (r6):
    "homething-c6-remote": {"key_ics": ["XIAO-ESP32-C6", "PCF8575DBR", "TSOP6136", "DMM-4026-B-I2S-R"]},
    "lora-gateway-cubesat-payload": {"key_ics": ["SX1302", "SX1250", "SX1261", "CMX90A004", "QPL9095", "MCP2518FD"]},
    "usb-armory-mk-ii": {
        "key_ics": ["MCIMX6Y2DVM09AB", "PF1510", "DP83825I", "KTA1136", "SE050"],
        "description": "USB armory Mk II LAN: i.MX6ULL SoC with Ethernet PHY (DP83825I) and PoE (KTA1136)",
    },
}


# ---------------------------------------------------------------------------
# Tag overrides: slug → [tags] (REPLACEMENT, not additive)
# ---------------------------------------------------------------------------

TAG_OVERRIDES: dict[str, list[str]] = {
    # 2SP0115T2A IGBT gate-drive interfaces for a 650V VESC traction inverter, not a drone ESC.
    "axiom-motor-controller": ["inverter", "motor-control"],
    # TMC4671 FOC logic board: the IRFP3306 phase bridge is a separate design (MotorControllerPowerBoardRev2)
    # reached through J111 "Trinamic-Bridge"; this board has no gate drivers or FETs, so no inverter tag.
    "heev-motor-controller-2018": ["can-bus", "motor-control", "power-supply", "signal-conditioning"],
    # POWER_REF uses a ferrite bead and common ground, not a galvanic isolation barrier.
    "daq-4ch-16-bit-100ksps": ["adc-dac"],
    # Automotive-qualified ISO7741 parts on a general lab power-electronics control board.
    "lea-control-board": ["isolation", "power-supply"],
    # HD3SS3220 handles Type-C CC/orientation and current advertisement, not USB PD.
    "mte-usb-hub": ["usb"],
    # The reference IO boards expose USB ports even though coverage doesn't call them hubs.
    "rpi-cm4-io-board": ["ethernet", "rtc", "usb", "video"],
    "rpi-cm5-io-board-rev2": ["ethernet", "usb", "usb-pd", "video"],
    # KP254 pressure sensor U4 is present but not named in Key Coverage.
    "weather-station": ["lora", "pressure-sensor", "sensors"],
    # A guitar "boost" is a gain stage, not a boost converter
    "guitarml-classic-boost": ["audio"],
    "1590a-boost-effect": ["audio"],
    "darth-vadar-2-4-ghz-fmcw-radar": ["rf-sdr", "radar-fmcw"],
    "adf4158-10-ghz-fmcw-lo": ["rf-sdr", "radar-fmcw"],
    "simplefmcwradar-rf-board": ["rf-sdr", "radar-fmcw"],
    # Its VCO is an RF radar oscillator, not a Eurorack synth voice.
    "6-ghz-fmcw-radar": ["radar-fmcw", "rf-sdr", "signal-conditioning"],
    "simplefmcwradar-gainblock": ["rf-sdr"],
    "silentstepstick-tmc2209": ["stepper-driver", "motor-control"],
    "ehm-energy-harvester": ["energy-harvesting", "adc-dac"],
    "eez-h24005": ["power-supply", "adc-dac"],
    "adsbee-rf-board": ["rf-sdr"],
    "soldered-tca9548a-i2c-mux": ["i2c-mux"],
    "usb-armory-mk-ii": ["security", "embedded", "ethernet"],
    # Mk II rev. δ: SE050 and TR01 secure elements, ANNA-B112 BLE; extraction gives only bluetooth
    "usb-armory-mk-ii-rev-delta": ["security", "embedded", "bluetooth"],
    "rp2040-radar-presence": ["radar-presence", "microcontroller"],
    "blueesc": ["motor-control", "underwater"],
    "bioamp-exg-pill": ["biomedical", "analog"],
    "opensipm-tia-v3": ["photonics", "analog"],
    # Iridium satellite tracker: its "global coverage beyond cellular" isn't a cellular modem
    "artemis-global-tracker": ["gps-gnss"],
    # Boards added 2026-12-02: word matches that aren't what the boards do
    # RJ45 jacks carry the pack's CAN link, not Ethernet
    "libresolar-bms-8s50-ic": ["battery-management", "can-bus", "current-sensing", "power-supply"],
    # "power board" (the separate power stage) read as power distribution
    "libresolar-bms-5s50-sc": ["battery-management", "can-bus", "power-supply"],
    # "SiP"/"eSIM" wording read as a single-board computer
    "golioth-elixir-nrf9160": ["battery-charging", "battery-management", "bluetooth", "cellular", "gps-gnss",
                               "power-supply", "rtc", "sensors", "usb", "wifi"],
    # "u-blox" names their cellular/BLE modules here; neither board has GNSS. The NFC antenna connector is on the board.
    "particle-boron": ["battery-charging", "battery-management", "bluetooth", "cellular", "nfc-rfid", "power-supply"],
    "zswatch-devkit": ["bluetooth", "haptic", "rtc", "sensors"],
    # RJ45 desk-control port, not Ethernet
    "upsy-desky-desk-controller": ["level-shifting", "power-supply", "usb"],
    # RTC6705 is a video transmitter, not a real-time clock
    "openaio-whoop": ["drone-uav", "motor-control", "power-supply", "sensors"],
    # Split-flap display stepper driver, not a 3D printer
    "splitflap-chainlink-driver": ["motor-control", "sensors"],
    # A 74LVC125 buffer, not level shifting
    "whistler-mic-array": ["audio", "power-supply"],
    # A pick-and-place machine's motion board; its TMC2226 drivers read as a 3D printer
    "lumenpnp-motion-mainboard": ["motor-control", "power-supply", "rs485"],
    # A 162 MHz AIS receiver and a 435 MHz satellite radio: their key coverage names no band word
    "daisy-ais-receiver-boosterpack": ["sub-ghz"],
    "sts1-rf-module": ["sub-ghz"],
    # Board accuracy review, 2026-12-02 (r2):
    "maiana-ais-transponder-12-0-1": ["gps-gnss", "power-supply", "sub-ghz"],
    # Board accuracy review, 2026-12-02 (r3):
    # "internal 3.3V regulator" is the CP2105's own; no regulator part on the board
    "adafruit-cp2105-friend": ["usb"],
    # Board accuracy review, 2026-12-02 (r5):
    "doorman-intercom-gateway": ["power-supply", "relay"],
    "stillpoint-60-ghz-presence-sensor": ["level-shifting", "power-supply", "radar-fmcw", "rf-sdr", "sensors", "usb", "zigbee-thread"],
    # Board accuracy review, 2026-12-02 (r6):
    "micronova-eurorack-power": ["eurorack", "power-supply"],
    "moteus-c1": ["can-bus", "inverter", "motor-control", "power-supply", "robotics"],
    "sparkfun-soft-power-switch": ["power-supply"],
}


# ---------------------------------------------------------------------------
# Net pin fixes: (slug, bad_pin) → correct_pin
# ---------------------------------------------------------------------------

NET_PIN_FIXES: dict[tuple[str, str], str] = {
    # Eagle names the two ground pins AGND@2 and (misspelled) ANGD@1
    ("adafruit-max31865-rtd", "U1.ANGD@1"): "U1.AGND@1",
}


# Unlabelled importer fields have different meanings in different boards (even
# different symbols). Rename only schemas verified in the cached source survey;
# an explicit, named property still wins. "*" applies to all refs in that board.
BOARD_PROPERTY_ALIASES = {
    'crazyflie': {'*': {'Field4': 'Manufacturer', 'Field5': 'PART_OR_SPECS'}},
    # CellKeeper rev 1.1: Field5/Field6 hold ratings ("1A", "PTC 440V 56Ω", "16V X7R") or the inductor's part
    # number; the symbols carry their own Description.
    's3xy-bms-tesla-retrofit': {'*': {'Field5': 'Rating', 'Field6': 'Rating'}},
    'ubertooth-one': {'*': {'Field1': 'Manufacturer', 'Field2': 'MPN', 'Field3': 'Description'}},
    'anavi-miracle-controller': {'L1': {'Field4': 'Description', 'Field7': 'Manufacturer', 'Field8': 'MPN'}},
    'corevus-g-v0-6': {'*': {'Field4': 'LCSC'}},
    'esp32-f9p-io-board': {'*': {'Field4': 'Manufacturer'}},
    'pipad-cm4-logic-board': {'*': {'Field4': 'Supplier', 'Field5': 'Supplier Part', 'Field6': 'MPN', 'Field7': 'Manufacturer'}},
    'covg-daq-v2': {'*': {'Field4': 'PROD_ID'}},
    'ldo-leviathan-v1-3': {'*': {'Field4': 'LCSC', 'Field5': 'MPN'}},
    'nfc-copy-cat': {'*': {'Campo4': 'Manufacturer', 'Campo8': 'Description'}},
    'mystat-potentiostat': {'J2': {'Field4': 'Description', 'Field8': 'MPN', 'Field12': 'DigiKey', 'Field14': 'Manufacturer'}},
    'cheap-focer-2': {'U6': {'Field4': 'Manufacturer', 'Field8': 'MPN'}},
    'prusa-buddy-board-mini': {'U2': {'Pole6': 'MPN', 'Pole8': 'Manufacturer'}},
    'hadesfcs': {
        'U1': {'Field4': 'Description', 'Field5': 'Manufacturer', 'Field8': 'MPN'},
        'BAT1': {'Field5': 'MPN', 'Field7': 'Manufacturer'},
        'U5': {'Field6': 'Manufacturer', 'Field7': 'Description'},
        'U7': {'Field5': 'Description', 'Field7': 'Manufacturer'},
        'U10': {'Field5': 'Description', 'Field7': 'MPN'},
        'ANT1': {'Field4': 'Manufacturer', 'Field5': 'Description', 'Field6': 'MPN'},
    },
    **{slug: {'*': {'Field4': 'Supplier', 'Field5': 'Supplier Part',
                    'Field6': 'MPN', 'Field7': 'Manufacturer', 'Field8': 'PROD_ID'}}
       for slug in ('rpi-cm4-io-board', 'rpi-cm5-io-board-rev2', 'cm5-minima-rev2')},
    # Board accuracy review, 2026-12-02 (r4):
    # PSLab Mini names its ordering fields "Mfr Number" / "Part Number (LCSC)" (153 each, unmapped).
    'pslab-mini': {'*': {'Mfr Number': 'MPN', 'Mfr No.': 'MPN', 'Part Number (LCSC)': 'LCSC'}},
    # Yote's MPN field is "Mfg Part #" (66 instances, unmapped).
    'yote': {'*': {'Mfg Part #': 'MPN'}},
}


# Run 7: placed values versus copied ordering identities and passive ratings.
# Evidence: cached schematic/PCB properties and maker coding schemes; no inferred
# substitutions. Source-supported options remain untouched.
BOARD_OVERRIDES.update({
    # 0104-usb-hub: Cached 0104-USB-HUB_BOM.csv labels PartNumber as the JLC supplier code and
    # Comment as the actual identity; schematic and PCB agree. Move C-number to lcsc and retain the
    # documented placed MPN.
    **{('0104-usb-hub', ref): {'lcsc': 'C136167', 'mpn': 'LESD5Z5.0CT1G'} for ref in (
        'D1', 'D10', 'D11', 'D12', 'D13', 'D14', 'D15', 'D2', 'D3', 'D7', 'D8', 'D9',
    )},
    # 0104-usb-hub: Cached 0104-USB-HUB_BOM.csv labels PartNumber as the JLC supplier code and
    # Comment as the actual identity; schematic and PCB agree. Move C-number to lcsc and retain the
    # documented placed MPN.
    ('0104-usb-hub', 'U1'): {'lcsc': 'C192893', 'mpn': 'SL2.1A'},
    # aqeye-air-quality-sensor: Schematic and PCB both give LM66100DCKR, SC-70-6; same-symbol
    # datasheet is lm66100.pdf and Description specifies the single-channel part. Replace copied
    # LM66200DRLR.
    ('aqeye-air-quality-sensor', 'U3'): {'mpn': 'LM66100DCKR'},
    # atmosfc: Keep the placed schematic value; the cached source has a conflicting ordering
    # identity and no documented substitution resolving it. Drop linked ordering fields.
    **{('atmosfc', ref): {'manufacturer': None, 'mpn': None} for ref in (
        'R11', 'R12', 'R17', 'R2', 'R20', 'R21', 'R27', 'R28', 'R29', 'R3', 'R30', 'R31', 'R32',
        'R33', 'R34', 'R35', 'R36', 'R37', 'R38', 'R8', 'R9',
    )},
    # axiom-motor-controller: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    # conditioning.sch is placed three times: R4/R34/R50 and R5/R35/R51 are 5.6k (MPN 8.87k),
    # R17/R41/R55 and R19/R43/R57 are 8.87k (MPN 10k).
    **{('axiom-motor-controller', ref): {'digikey': None, 'manufacturer': None, 'mpn': None} for ref in (
        'C44', 'R50', 'R51', 'R55', 'R57',
        'R4', 'R5', 'R34', 'R35', 'R17', 'R19', 'R41', 'R43',
    )},
    # beagleconnect-freedom: Keep the placed value; drop the copied description that specifies
    # another value. Both MPN1/MPN2 identify other values. PCB has an older value on some refs;
    # retain the current schematic value.
    **{('beagleconnect-freedom', ref): {'description': None, 'manufacturer': None, 'mpn': None, 'prod_id': None} for ref in (
        'C3', 'C4',
    )},
    # beagleconnect-freedom: MPN1/MPN2 CC0201CRNPO9BNR50 and Seeed Description agree with 0.5pF;
    # replace stale primary 1pF description with that same-symbol description.
    ('beagleconnect-freedom', 'C31'): {'description': 'SMD CAP Ceramic;0.5pF-50V-0.25pF-NPO;0201'},
    # beagleconnect-freedom: Keep the placed value; drop the copied description that specifies
    # another value. Both MPN1/MPN2 identify other values. PCB has an older value on some refs;
    # retain the current schematic value. Source Value and PCB both say 0R: this is a zero-ohm link
    # on a capacitor reference, not 0F.
    ('beagleconnect-freedom', 'C34'): {'description': None, 'manufacturer': None, 'mpn': None, 'prod_id': None, 'value': '0ohm'},
    # beagleconnect-freedom: Same-symbol MPN2 and PCB match the placed PMEG6020ER,115. Both copied
    # descriptions/vendor2 ST describe other parts; retain existing Nexperia manufacturer, drop
    # copied description/internal PN.
    ('beagleconnect-freedom', 'D9'): {'description': None, 'mpn': 'PMEG6020ER,115', 'prod_id': None},
    # beagleconnect-freedom: Keep the placed value; drop the copied description that specifies
    # another value. Both MPN1/MPN2 identify other values. PCB has an older value on some refs;
    # retain the current schematic value.
    **{('beagleconnect-freedom', ref): {'description': None, 'mpn': None, 'prod_id': None} for ref in (
        'R10', 'R15',
    )},
    # beagleconnect-freedom: Same-symbol MPN2/Vendor2/Seeed Description agree with placed 1.2k and
    # 0402; select the documented option.
    ('beagleconnect-freedom', 'R31'): {'description': 'SMD RES 1.2K-1%-1/16W;0402', 'manufacturer': 'YAGEO', 'mpn': 'RC0402FR-071K2L'},
    # beagleconnect-freedom: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    # Both MPN1/MPN2 identify other values. PCB has an older value on some refs; retain the current
    # schematic value.
    **{('beagleconnect-freedom', ref): {'description': None, 'manufacturer': None, 'mpn': None, 'prod_id': None} for ref in (
        'R56', 'R57', 'R60', 'R61',
    )},
    # beagleconnect-freedom: Same-symbol MPN2 and Link1 both explicitly give TPS62821DLCR; footprint
    # and primary 1A buck description match. Replace resistor MPN1.
    ('beagleconnect-freedom', 'U3'): {'mpn': 'TPS62821DLCR'},
    # beagleconnect-freedom: Same-symbol MPN2/Vendor2/Seeed Description and PCB agree with placed
    # 16Mbit GD25Q16CEIGR; replace the 8Mbit Macronix ordering fields.
    ('beagleconnect-freedom', 'U6'): {'description': 'SMD IC NOR Flash;16Mbit-SPI;USON-8;2*3mm', 'manufacturer': 'Gigadevice', 'mpn': 'GD25Q16CEIGR'},
    # bgeigiescint: Keep the placed schematic value; the cached source has a conflicting ordering
    # identity and no documented substitution resolving it. Drop linked ordering fields.
    ('bgeigiescint', 'R14'): {'lcsc': None, 'manufacturer': None, 'mpn': None},
    # bms-15s80-sc: Keep the placed schematic value; the cached source has a conflicting ordering
    # identity and no documented substitution resolving it. Drop linked ordering fields.
    ('bms-15s80-sc', 'U6'): {'manufacturer': None, 'mpn': None},
    # catsniffer: Keep the placed schematic value; the cached source has a conflicting ordering
    # identity and no documented substitution resolving it. Drop linked ordering fields.
    ('catsniffer', 'U1'): {'mouser': None, 'mpn': None},
    # chrono-vfd-driver: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    **{('chrono-vfd-driver', ref): {'digikey': None, 'manufacturer': None, 'mpn': None} for ref in (
        'C5', 'C6', 'R1', 'R14',
    )},
    # cm5-minima-rev2: Keep the placed schematic value; the cached source has a conflicting ordering
    # identity and no documented substitution resolving it. Drop linked ordering fields.
    ('cm5-minima-rev2', 'R707'): {'manufacturer': None, 'mpn': None, 'prod_id': None},
    # covg-daq-v2: Keep the placed schematic value; the cached source has a conflicting ordering
    # identity and no documented substitution resolving it. Drop linked ordering fields.
    # The tolerance "0.1" (10% or 0.1%) was resolved from that MPN (1%): dropped with it.
    ('covg-daq-v2', 'R284'): {'mpn': None, 'tolerance': None},
    ('covg-daq-v2', 'R33'): {'mpn': None, 'tolerance': None},  # R284's copy in a sheet placed twice (read from 0.10.18)
    # dcdc-llc-500w-isolated: Same-symbol placed Value=2uF and matching MKP1848520704K2 footprint
    # identify the lost micro prefix in Description; correct 2F to 2uF.
    ('dcdc-llc-500w-isolated', 'C1'): {'description': '2uF Film Capacitor 700V Polypropylene (PP), Metallized Radial'},
    # duet3-6hc-v1-02: The maker MPN coding scheme resolves the rating for the same nominal value;
    # preserve the placed value and use the decoded rating.
    **{('duet3-6hc-v1-02', ref): {'voltage': '6.3V'} for ref in (
        'C169', 'C184', 'C200', 'C51', 'C55', 'C63', 'C65',
    )},
    # duet3-6hc-v1-02: The maker MPN coding scheme resolves the rating for the same nominal value;
    # preserve the placed value and use the decoded rating.
    **{('duet3-6hc-v1-02', ref): {'voltage': '16V'} for ref in (
        'C191', 'C194',
    )},
    # ennoid-bms: The maker MPN coding scheme resolves the rating for the same nominal value;
    # preserve the placed value and use the decoded rating.
    ('ennoid-bms', 'C91'): {'voltage': '50V'},
    # ennoid-bms: Keep the placed schematic value; the cached source has a conflicting ordering
    # identity and no documented substitution resolving it. Drop linked ordering fields.
    **{('ennoid-bms', ref): {'mpn': None} for ref in (
        'D14', 'D15', 'D17', 'D18', 'R166', 'R167', 'R42', 'R46', 'R50',
    )},
    # faultycat: Keep the placed schematic value; the cached source has a conflicting ordering
    # identity and no documented substitution resolving it. Drop linked ordering fields.
    **{('faultycat', ref): {'lcsc': None, 'mpn': None} for ref in (
        'D1', 'D10', 'D2', 'D3', 'D4', 'U1',
    )},
    # greatfet-azalea: Keep the placed schematic value; the cached source has a conflicting ordering
    # identity and no documented substitution resolving it. Drop linked ordering fields.
    ('greatfet-azalea', 'U2'): {'manufacturer': None, 'mpn': None},
    # hackrf-one: Keep the placed value; drop the copied description that specifies another value.
    **{('hackrf-one', ref): {'description': None, 'manufacturer': None, 'mpn': None} for ref in (
        'R25', 'R26',
    )},
    # hubbish: Keep the placed schematic value; the cached source has a conflicting ordering
    # identity and no documented substitution resolving it. Drop linked ordering fields.
    **{('hubbish', ref): {'lcsc': None, 'mpn': None} for ref in (
        'U10', 'U11', 'U12', 'U13', 'U14', 'U15', 'U16', 'U17', 'U2', 'U4', 'U5', 'U6', 'U7',
        'U8', 'U9',
    )},
    # ldo-leviathan-v1-3: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    **{('ldo-leviathan-v1-3', ref): {'lcsc': None, 'mpn': None} for ref in (
        'R22', 'R23', 'R26', 'R27',
    )},
    # libresolar-mppt-2420-lc: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    ('libresolar-mppt-2420-lc', 'U6'): {'manufacturer': None, 'mpn': None},
    # lora-gateway-cubesat-payload: Keep the placed schematic value; the cached source has a
    # conflicting ordering identity and no documented substitution resolving it. Drop linked
    # ordering fields.
    **{('lora-gateway-cubesat-payload', ref): {'mpn': None} for ref in (
        'R401', 'R402', 'R403', 'R407', 'R408', 'R409',
    )},
    # moco-od501-foc-controller: Keep the placed schematic value; the cached source has a
    # conflicting ordering identity and no documented substitution resolving it. Drop linked
    # ordering fields.
    **{('moco-od501-foc-controller', ref): {'lcsc': None, 'mpn': None} for ref in (
        'R4', 'R5', 'R6',
    )},
    # moco-oi401-foc-controller: The maker MPN coding scheme resolves the rating for the same
    # nominal value; preserve the placed value and use the decoded rating.
    **{('moco-oi401-foc-controller', ref): {'voltage': '50V'} for ref in (
        'C14', 'C15', 'C18',
    )},
    # moco-oi401-foc-controller: The maker MPN coding scheme resolves the rating for the same
    # nominal value; preserve the placed value and use the decoded rating.
    ('moco-oi401-foc-controller', 'C19'): {'voltage': '25V'},
    # moco-oi401-foc-controller: Keep the placed schematic value; the cached source has a
    # conflicting ordering identity and no documented substitution resolving it. Drop linked
    # ordering fields.
    **{('moco-oi401-foc-controller', ref): {'lcsc': None, 'mpn': None} for ref in (
        'R1', 'R3',
    )},
    # openmd-gan-motor-driver: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    ('openmd-gan-motor-driver', 'L1'): {'mpn': None},
    # openmd-gan-motor-driver: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    # The copied description/rating is not independently established for the placed device.
    # Q1 and Q2 are Q3's copies in the phase sheet placed three times (read from 0.10.18).
    **{('openmd-gan-motor-driver', ref): {'description': None, 'mpn': None} for ref in ('Q1', 'Q2', 'Q3')},
    # openmd-gan-motor-driver: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    # The copied description/rating is not independently established for the placed device.
    # U1 and U3 are U2's copies in the phase sheet placed three times (read from 0.10.18).
    **{('openmd-gan-motor-driver', ref): {'mpn': None, 'voltage': None} for ref in ('U1', 'U2', 'U3')},
    # opensipm-bias-control: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    # The 4A/60V description belongs to LT8364, not either placed LT8361/LT8362 option.
    ('opensipm-bias-control', 'IC1'): {'description': None, 'manufacturer': None, 'mouser': None, 'mpn': None},
    # prusa-buddy-board-mini: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    ('prusa-buddy-board-mini', 'U2'): {'manufacturer': None, 'mpn': None},
    # rpi-cm4-io-board: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    **{('rpi-cm4-io-board', ref): {'manufacturer': None, 'mpn': None, 'prod_id': None} for ref in (
        'U1', 'U2', 'U4',
    )},
    # rpi-cm5-io-board-rev2: Keep the placed schematic value; the cached source has a conflicting
    # ordering identity and no documented substitution resolving it. Drop linked ordering fields.
    **{('rpi-cm5-io-board-rev2', ref): {'manufacturer': None, 'mpn': None, 'prod_id': None} for ref in (
        'U1', 'U2',
    )},
    # s3xy-bms-tesla-retrofit (CellKeeper rev 1.1): C78 is placed 100nF with LCSC C14663
    # (CC0603KRX7R9BB104, 100nF); its description "CL10C101JB8NNNC - 100pF 50V C0G" was copied from a 100pF part.
    ('s3xy-bms-tesla-retrofit', 'C78'): {'description': None},
    # s3xy-bms-tesla-retrofit: U20's description "2Mbit internal flash" contradicts the RP2354B's 2 MB
    # (the same part as U14, described "2MB internal flash").
    ('s3xy-bms-tesla-retrofit', 'U20'): {'description': None},
    # seeed-recamera-s4-gc2053: The maker MPN coding scheme resolves the rating for the same nominal
    # value; preserve the placed value and use the decoded rating.
    **{('seeed-recamera-s4-gc2053', ref): {'tolerance': '5%'} for ref in (
        'R11', 'R6',
    )},
    # twisted-fields-rp2040-base: Keep the placed schematic value; the cached source has a
    # conflicting ordering identity and no documented substitution resolving it. Drop linked
    # ordering fields.
    **{('twisted-fields-rp2040-base', ref): {'digikey': None, 'lcsc': None, 'mpn': None} for ref in (
        'U23', 'U25', 'U6',
    )},
    # uberamp1-8-channel-dsp-amp: The maker MPN coding scheme resolves the rating for the same
    # nominal value; preserve the placed value and use the decoded rating.
    **{('uberamp1-8-channel-dsp-amp', ref): {'voltage': '50V'} for ref in (
        'C111', 'C112',
        # the same parts in the channels a reused sheet hid until 0.10.18
        'C84', 'C85', 'C87', 'C89', 'C117', 'C118',
    )},
    # uberamp1-8-channel-dsp-amp: The maker MPN coding scheme resolves the rating for the same
    # nominal value; preserve the placed value and use the decoded rating.
    **{('uberamp1-8-channel-dsp-amp', ref): {'voltage': '63V'} for ref in (
        'C127', 'C128', 'C132', 'C162', 'C23', 'C24', 'C25', 'C26',
        'C53', 'C56', 'C59', 'C60',
    )},
    # uberamp1-8-channel-dsp-amp: The maker MPN coding scheme resolves the rating for the same
    # nominal value; preserve the placed value and use the decoded rating.
    **{('uberamp1-8-channel-dsp-amp', ref): {'voltage': '200V'} for ref in (
        'C31', 'C32', 'C33', 'C34',
        'C65', 'C66', 'C67', 'C68',
    )},
    # uberamp1-8-channel-dsp-amp: Keep the placed schematic value; the cached source has a
    # conflicting ordering identity and no documented substitution resolving it. Drop linked
    # ordering fields.
    **{('uberamp1-8-channel-dsp-amp', ref): {'mpn': None} for ref in (
        'R165', 'R166', 'R167', 'R168', 'R53', 'R55', 'R58', 'R59', 'U13', 'U16', 'U20', 'U26',
        'R1', 'R3', 'R4', 'R65', 'R67', 'R70', 'R76', 'R77', 'R86', 'R88', 'R91', 'R94',
        'R108', 'R111', 'R116', 'R117', 'R126', 'R127', 'R128', 'R129', 'R177', 'R178', 'R179', 'R180',
        'U10', 'U11', 'U12', 'U17',
    )},
    # ulx3s: Keep the placed schematic value; the cached source has a conflicting ordering identity
    # and no documented substitution resolving it. Drop linked ordering fields.
    ('ulx3s', 'C56'): {'digikey': None, 'lcsc': None, 'mouser': None, 'mpn': None},
    # usb-armory-mk-ii: The maker MPN coding scheme resolves the rating for the same nominal value;
    # preserve the placed value and use the decoded rating.
    ('usb-armory-mk-ii', 'C6'): {'description': None, 'tolerance': '20%', 'voltage': '10V'},
    # usb-armory-mk-ii: The maker MPN coding scheme resolves the rating for the same nominal value;
    # preserve the placed value and use the decoded rating.
    **{('usb-armory-mk-ii', ref): {'tolerance': '5%'} for ref in (
        'R1', 'R10', 'R11', 'R12', 'R13', 'R14', 'R15', 'R16', 'R17', 'R18', 'R2', 'R22', 'R26',
        'R27', 'R28', 'R29', 'R3', 'R31', 'R32', 'R33', 'R4', 'R47', 'R48', 'R50', 'R57', 'R6',
        'R7', 'R8', 'R9',
    )},
    # yardstick-one: the Value field is stale. Upstream commit 25badce93e (2022-08-11, "YS1
    # Hardware: Update value of new decoupling caps") changed these caps' Part Number from
    # CL05C101JB5NNNC (100 pF) to CL05C470JB5NNNC and the Description to 47 pF without updating
    # Value; C33-C35 from the same change already read 47pF.
    **{('yardstick-one', ref): {
        'value': '47pF', 'mpn': 'CL05C470JB5NNNC', 'manufacturer': 'Samsung Electro-Mechanics',
        'description': 'CAP CER 47PF 50V C0G/NP0 0402',
    } for ref in ('C27', 'C28', 'C32')},
    # prntrboardv2: Preserve placed 100nF/50V and the independently supplied LCSC code; drop
    # malformed concatenated MPN.
    ('prntrboardv2', 'C24'): {'mpn': None},
})

# Run 7: description ratings independently checked against the same-value MPN.
BOARD_OVERRIDES.update({
    # beagleconnect-freedom: retain nominal value/MPN, drop copied voltage/tolerance/dielectric text.
    **{('beagleconnect-freedom', ref): {"description": None} for ref in ('C28', 'C36', 'C46', 'C55')},
    # rpi-cm4-io-board: retain nominal value/MPN, drop copied voltage/tolerance/dielectric text.
    **{('rpi-cm4-io-board', ref): {"description": None} for ref in ('C60', 'C64')},
    # seeed-wio-lr1121: retain nominal value/MPN, drop copied voltage/tolerance/dielectric text.
    **{('seeed-wio-lr1121', ref): {"description": None} for ref in ('C25', 'C26')},
})

# Run 9: final-audit source review. Full evidence and queue decisions are in
# .codex-dobby/scratch/run9/; all inputs are cached sources/components.db.
BOARD_OVERRIDES.update({
    # tigard: tigard.sch F4 P/N=93LC56BT-I/OT and F5 LCSC=C190271; components.db C190271
    # independently identifies Microchip 93LC56BT-I/OT. F1 Value is stale.
    ('tigard', 'U4'): {'value': '93LC56BT-I/OT'},
    # lea-control-board: Debugger.kicad_sch Description=Ferrite Bead, 0603, 600Ohm, 300mA and
    # manf#=FCB-0603-601A agree with library Ferrite_0603_600R_300mA; replace package-only Value.
    **{('lea-control-board', ref): {'value': '600ohm'} for ref in (
        'L201', 'L202',
    )},
    # powerfeather-powerups: bq25622e.kicad_sch placed Value, library and Description all specify
    # BQ25622E; MPN=595-BQ25622RYKR names BQ25622 without E. No corroborating source option:
    # preserve placed identity, drop conflicting ordering code.
    ('powerfeather-powerups', 'U6'): {'mpn': None},
    # rpi-cm4-io-board: Cached schematic Footprint=CM4IO:TRJG0926HENL and ordering
    # Field6=TRJG0926HENL independently agree. MagJack-A70-112-331N126 is the stale library/Value
    # identity, not a generic Ethernet connector label.
    ('rpi-cm4-io-board', 'U3'): {'value': 'TRJG0926HENL'},
    # rpi-cm5-io-board-rev2: Cached schematic Footprint=CM4IO:TRJG0926HENL and ordering
    # Field6=TRJG0926HENL independently agree. MagJack-A70-112-331N126 is the stale library/Value
    # identity, not a generic Ethernet connector label.
    ('rpi-cm5-io-board-rev2', 'U3'): {'value': 'TRJG0926HENL'},
    # esp32-uwb-dw3000: Eagle deviceset AP2112 text on placed ME6217C33M5G is a different regulator
    # identity.
    ('esp32-uwb-dw3000', 'U2'): {'description': None},
    # eez-h24005: Eagle VARISTOR deviceset names EPCOS B72220S0251K101 and 250VAC; placed
    # ERZE14A431/ERZE11A431 are Panasonic identities.
    **{('eez-h24005', ref): {'description': None} for ref in (
        'VAR1', 'VAR2', 'VAR3', 'VAR4',
    )},
    # eez-h24005: P6SMB68A library DO-214AA text is copied onto SMAJ51A and an unfitted option; do
    # not publish a competing package claim.
    **{('eez-h24005', ref): {'description': None} for ref in (
        'ZD1',
    )},
    # eez-h24005: PSMAXX library text specifies P4SMA, not the placed SMAJ18A ordering family.
    **{('eez-h24005', ref): {'description': None} for ref in (
        'ZD11', 'ZD12', 'ZD14', 'ZD6', 'ZD8', 'ZD9',
    )},
    # healthypi-5: Eagle deviceset description lists multiple switch packages (6x6mm, KMR2
    # 4.6x2.8mm, EVQ 4.5x4.5mm); flattening/truncation makes the menu look like one part
    # specification.
    **{('healthypi-5', ref): {'description': None} for ref in (
        'SW1', 'SW2', 'SW4', 'SW5',
    )},
    # adafruit-esp32-s3-feather: Eagle deviceset description lists multiple switch packages (6x6mm,
    # KMR2 4.6x2.8mm, EVQ 4.5x4.5mm); flattening/truncation makes the menu look like one part
    # specification.
    **{('adafruit-esp32-s3-feather', ref): {'description': None} for ref in (
        'SW1', 'SW2',
    )},
    # adafruit-qt-py-esp32-s3: Eagle deviceset description lists multiple switch packages (6x6mm,
    # KMR2 4.6x2.8mm, EVQ 4.5x4.5mm); flattening/truncation makes the menu look like one part
    # specification.
    **{('adafruit-qt-py-esp32-s3', ref): {'description': None} for ref in (
        'Q1', 'Q2',
    )},
    # protocentral-openox: Eagle deviceset description lists multiple switch packages (6x6mm, KMR2
    # 4.6x2.8mm, EVQ 4.5x4.5mm); flattening/truncation makes the menu look like one part
    # specification.
    ('protocentral-openox', 'SW2'): {'description': None},
    # internal-usb-hub: Placed TMP61 is a PTC family (components.db TMP6131ELPGMQ1); inherited
    # Thermistor_NTC description claims the opposite coefficient.
    ('internal-usb-hub', 'TH1'): {'description': None},
    # hackeeg-ads1299-shield: Placed TPS72325 is a negative 200mA regulator (components.db
    # TPS72325DBVR); copied TPS732XX description claims NMOS 250mA.
    ('hackeeg-ads1299-shield', 'IC2'): {'description': None},
    # pipad-cm4-logic-board: Placed 15-position connector and SFW15R footprint conflict with copied
    # 22-position FH12 ordering fields; preserve placed value and drop copied identity.
    ('pipad-cm4-logic-board', 'J4'): {'description': None, 'manufacturer': None, 'mouser': None, 'mpn': None},
    # sparkfun-thing-plus-esp32-s3: RT9080 source VMax=5.5V and components.db RT9080 agree;
    # inherited description says 6V maximum.
    **{('sparkfun-thing-plus-esp32-s3', ref): {'description': None} for ref in (
        'U1', 'U6',
    )},
    # cm5-minima-rev2: Placed Value and P/N identify SN74LVC1G14 (inverting Schmitt trigger);
    # inherited 74LVC1G07 text claims non-inverting open-drain buffer.
    ('cm5-minima-rev2', 'U602'): {'description': None},
    # canitcam-ov5640: Placed XC6206P182MR/P282MR and SOT-23 footprint conflict with inherited
    # LT1085-3.6 text (3A, 3.6V, TO-220/263).
    **{('canitcam-ov5640', ref): {'description': None} for ref in (
        'U2', 'U3',
    )},
    # particle-tracker-eval: Eagle LP5910/TLV70433 devicesets carry a description explicitly sourced
    # from tps54531 (5A switching converter), not the placed LDOs.
    **{('particle-tracker-eval', ref): {'description': None} for ref in (
        'U5', 'U6',
    )},
    # px4-optical-flow: Placed RB751V40T1G uses SOD-323; MSS1P4-M3/89A uses MicroSMP (source
    # footprint/partno and components.db agree). Eagle deviceset text specifies DO214AC/SS14, a
    # different package.
    ('px4-optical-flow', 'D1'): {'description': None},
    # px4-fmuv2-pixhawk: Placed RB751V40T1G uses SOD-323; MSS1P4-M3/89A uses MicroSMP (source
    # footprint/partno and components.db agree). Eagle deviceset text specifies DO214AC/SS14, a
    # different package.
    **{('px4-fmuv2-pixhawk', ref): {'description': None} for ref in (
        'D602', 'D904',
    )},
    # beagleconnect-freedom: RF.kicad_sch MPN2, Vendor2 and Seeed Description all agree with placed
    # 6.8uH; primary 742792097 and Description name a 1.5kohm ferrite. Select the documented source
    # option.
    ('beagleconnect-freedom', 'L4'): {'description': 'SMD FIXED Inductor 6.8UH-20%-550MA;0805', 'manufacturer': 'TDK', 'mpn': 'MLZ2012N6R8LT000'},
    # hadesfcs: NAVCPeripherals.sch places u-blox MAX-8Q; copied library/Field7 identify MAX-7Q-0, a
    # different GPS generation. Preserve placed value and drop conflicting ordering code.
    ('hadesfcs', 'U10'): {'mpn': None},
    # opensipm-tia-v3: tiav3.kicad_sch places 1500nH; MLF1005GR56JTD25 encodes R56=0.56uH and even
    # specifies 1005 rather than placed 1608 footprint. No corroboration for changing the placed
    # value.
    ('opensipm-tia-v3', 'L2'): {'mpn': None},
    # powerfeather-powerups: powerups.kicad_sch places a zero-ohm link; copied
    # MPN=504-MFSA0603R0100FSM explicitly encodes 0.0100ohm and is shared with the placed 10mohm
    # R12. Preserve zero, drop copied ordering identity.
    ('powerfeather-powerups', 'R13'): {'mpn': None},
    # seeed-recamera-b4-can: B4_v0.2 schematic places 0R; copied MPZ2012S101AT000 and Description
    # specify a 100ohm ferrite. No second independent source resolving zero-ohm link versus bead;
    # preserve placed value and drop copied ordering fields.
    **{('seeed-recamera-b4-can', ref): {'description': None, 'manufacturer': None, 'mpn': None, 'prod_id': None} for ref in (
        'FB2', 'FB3', 'FB4', 'FB5',
    )},
    # openmd-gan-motor-driver: Cached source places 10uF; exact components.db FS32X475K101EGG
    # specifies 4.7e-06 SI capacitance_f. Keep placed value; remove conflicting MPN.
    **{('openmd-gan-motor-driver', ref): {'mpn': None} for ref in (
        'C1', 'C100', 'C101', 'C102', 'C103', 'C104', 'C105', 'C106', 'C107', 'C108', 'C12',
        'C15', 'C18', 'C19', 'C2', 'C21', 'C23', 'C24', 'C26', 'C27', 'C3', 'C6', 'C7', 'C78',
        'C79', 'C8', 'C80', 'C81', 'C82', 'C86', 'C87', 'C88', 'C89', 'C9', 'C91', 'C93', 'C94',
        'C98', 'C99',
    )},
    # openmd-gan-motor-driver: Cached source places 72kohm; exact components.db FRC0603J1R0 TS
    # specifies 1.0 SI resistance_ohms. Keep placed value; remove conflicting MPN.
    ('openmd-gan-motor-driver', 'R10'): {'mpn': None},
    # openmd-gan-motor-driver: Cached source places 27kohm; exact components.db FRC0603J1R0 TS
    # specifies 1.0 SI resistance_ohms. Keep placed value; remove conflicting MPN.
    ('openmd-gan-motor-driver', 'R15'): {'mpn': None},
    # openmd-gan-motor-driver: Cached source places 240kohm; exact components.db RTT03304JTP
    # specifies 300000.0 SI resistance_ohms. Keep placed value; remove conflicting MPN.
    **{('openmd-gan-motor-driver', ref): {'mpn': None} for ref in (
        'R16', 'R18', 'R20', 'R32',
    )},
    # openmd-gan-motor-driver: Cached source places 240kohm; exact components.db FRC0603J1R0 TS
    # specifies 1.0 SI resistance_ohms. Keep placed value; remove conflicting MPN.
    ('openmd-gan-motor-driver', 'R5'): {'mpn': None},
    # epdiy-v7: Cached source places 52.3kohm; LCSC C23196 identifies 0603WAF5102T5E (51000.0 SI
    # resistance_ohms) in components.db. No independent corroboration to replace placed value;
    # remove conflicting LCSC code.
    ('epdiy-v7', 'R20'): {'lcsc': None},
    # epdiy-v7: Cached source places 47.5kohm; LCSC C25819 identifies 0603WAF4702T5E (47000.0 SI
    # resistance_ohms) in components.db. No independent corroboration to replace placed value;
    # remove conflicting LCSC code.
    ('epdiy-v7', 'R24'): {'lcsc': None},
    # internal-usb-hub (2026-04 production files): source places 22uF on 1206 pads with a 40V voltage
    # field; LCSC C309062 identifies CL32B226KAJNNNE (22uF 25V, 1210) in components.db. No independent
    # corroboration to replace the placed part; remove the conflicting LCSC code.
    **{('internal-usb-hub', ref): {'lcsc': None} for ref in (
        'C114', 'C117', 'C38',
    )},
    # internal-usb-hub: source places 220nF; LCSC C307445 identifies CL05C221JB5NNNC (220pF) in
    # components.db. No independent corroboration to replace placed value; remove conflicting LCSC code.
    **{('internal-usb-hub', ref): {'lcsc': None} for ref in (
        'C41', 'C43', 'C46',
    )},
    # internal-usb-hub: Cached source places 1.5kohm; LCSC C327253 identifies RC0402FR-071R5L (1.5
    # SI resistance_ohms) in components.db. No independent corroboration to replace placed value;
    # remove conflicting LCSC code.
    **{('internal-usb-hub', ref): {'lcsc': None} for ref in (
        'R19', 'R64', 'R65', 'R85',
    )},
    # internal-usb-hub: Cached source places 290kohm; LCSC C5126158 identifies FRC0402F2873TS
    # (287000.0 SI resistance_ohms) in components.db. No independent corroboration to replace placed
    # value; remove conflicting LCSC code.
    ('internal-usb-hub', 'R76'): {'lcsc': None},
    # ulx3s: power.sch placed 100pF agrees with LCSC C14665 (catalog CC0603JRNPO9BN101, 100pF) and
    # Mouser 581-06035A101JAT4A; primary CS0603KRX7R9BB471 is 470pF. Select the independently
    # confirmed 100pF ordering identity; drop unverified supplier codes.
    ('ulx3s', 'C2'): {'digikey': None, 'mpn': 'CC0603JRNPO9BN101', 'newark': None},
    # ldo-leviathan-v1-3: Cached source places 10ohm; LCSC C226359 identifies AC0402FR-0722RL (22.0
    # SI resistance_ohms) in components.db. No independent corroboration to replace placed value;
    # remove conflicting LCSC code.
    **{('ldo-leviathan-v1-3', ref): {'lcsc': None} for ref in (
        'R35', 'R36', 'R40', 'R41',
    )},
    # twisted-fields-rp2040-base: Cached source places 47uF; LCSC C59461 identifies CL10A226MQ8NRNC
    # (2.2e-05 SI capacitance_f) in components.db. No independent corroboration to replace placed
    # value; remove conflicting LCSC code.
    ('twisted-fields-rp2040-base', 'C95'): {'lcsc': None},
    # twisted-fields-rp2040-base: Cached source places 47kohm; LCSC C328360 identifies
    # AECR0603F470KK9 (470000.0 SI resistance_ohms) in components.db. No independent corroboration
    # to replace placed value; remove conflicting LCSC code.
    **{('twisted-fields-rp2040-base', ref): {'lcsc': None} for ref in (
        'R20', 'R21',
    )},
    # 0104-usb-hub: Cached source supplier convention identifies C13585 as an LCSC/JLC ordering
    # code, not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C13585', 'CL31A106KBHNNNE',
    # '10uF 50V X5R ±10% 1206 Multilayer Ceramic Capacitors MLCC - SMD/SMT ROHS')]. Preserve placed
    # value.
    ('0104-usb-hub', 'C1'): {'lcsc': 'C13585', 'mpn': None},
    # 0104-usb-hub: Cached source supplier convention identifies C15525 as an LCSC/JLC ordering
    # code, not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C15525', 'CL05A106MQ5NUNC',
    # '10uF 6.3V X5R ±20% 0402 Multilayer Ceramic Capacitors MLCC - SMD/SMT ROHS')]. Preserve placed
    # value.
    **{('0104-usb-hub', ref): {'lcsc': 'C15525', 'mpn': None} for ref in (
        'C2', 'C3',
    )},
    # 0104-usb-hub: Cached source supplier convention identifies C15008 as an LCSC/JLC ordering
    # code, not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C15008', 'CL31A107MQHNNNE',
    # '100uF 6.3V X5R ±20% 1206 Multilayer Ceramic Capacitors MLCC - SMD/SMT ROHS')]. Preserve
    # placed value.
    **{('0104-usb-hub', ref): {'lcsc': 'C15008', 'mpn': None} for ref in (
        'C4', 'C5', 'C6',
    )},
    # 0104-usb-hub: Cached source supplier convention identifies C72041 as an LCSC/JLC ordering
    # code, not an MPN; move/retain it in lcsc. Exact catalog lookup: not in the offline stock
    # catalog. Preserve placed value.
    **{('0104-usb-hub', ref): {'lcsc': 'C72041', 'mpn': None} for ref in (
        'D4', 'D5', 'D6',
    )},
    # 0104-usb-hub: Cached source supplier convention identifies C883133 as an LCSC/JLC ordering
    # code, not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C883133',
    # 'BSMD1206-150-16V', '-40℃~+85℃ 1.5A 1.6mm 1.9mm 130mΩ 16V 1W 25mΩ 3.6mm 300ms 3A 40A 1206
    # Resettable Fuses ROHS')]. Preserve placed value.
    **{('0104-usb-hub', ref): {'lcsc': 'C883133', 'mpn': None} for ref in (
        'F1', 'F2', 'F3',
    )},
    # 0104-usb-hub: Cached source supplier convention identifies C165948 as an LCSC/JLC ordering
    # code, not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C165948', 'TYPE-C-31-M-12',
    # '-30℃~+80℃ 1 10,000 cycles 16P 20V 5A 7.35mm Female Surface Mount, Right Angle Type-C SMD USB
    # Connectors ROHS')]. Preserve placed value.
    ('0104-usb-hub', 'J1'): {'lcsc': 'C165948', 'mpn': None},
    # 0104-usb-hub: Cached source supplier convention identifies C386739 as an LCSC/JLC ordering
    # code, not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C386739',
    # 'U-USBAN04P-F005', '0℃~+50℃ 1 1.5A 14mm 30V 4P Female Type-A USB 2.0 Vertical, Flag 插件 USB
    # Connectors ROHS')]. Preserve placed value.
    **{('0104-usb-hub', ref): {'lcsc': 'C386739', 'mpn': None} for ref in (
        'J2', 'J3', 'J4',
    )},
    # 0104-usb-hub: Cached source supplier convention identifies C25905 as an LCSC/JLC ordering
    # code, not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C25905', '0402WGF5101TCE',
    # '-55℃~+155℃ 5.1kΩ 50V 62.5mW Thick Film Resistor ±1% ±100ppm/℃ 0402 Chip Resistor - Surface
    # Mount ROHS')]. Preserve placed value.
    **{('0104-usb-hub', ref): {'lcsc': 'C25905', 'mpn': None} for ref in (
        'R1', 'R2',
    )},
    # 0104-usb-hub: Cached source supplier convention identifies C4109 as an LCSC/JLC ordering code,
    # not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C4109', '0402WGF2001TCE',
    # '-55℃~+155℃ 2kΩ 50V 62.5mW Thick Film Resistor ±1% ±100ppm/℃ 0402 Chip Resistor - Surface
    # Mount ROHS')]. Preserve placed value.
    **{('0104-usb-hub', ref): {'lcsc': 'C4109', 'mpn': None} for ref in (
        'R3', 'R4', 'R5',
    )},
    # 0104-usb-hub: Cached source supplier convention identifies C194405 as an LCSC/JLC ordering
    # code, not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C194405', 'PB22E09071',
    # '-10℃~+60℃ 100mA 30V 3N Latching PC Pin Rectangular Button Through Hole White 插件 Pushbutton
    # Switches ROHS')]. Preserve placed value.
    **{('0104-usb-hub', ref): {'lcsc': 'C194405', 'mpn': None} for ref in (
        'SW1', 'SW2', 'SW3',
    )},
    # 0104-usb-hub: Cached source supplier convention identifies C9002 as an LCSC/JLC ordering code,
    # not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C9002', 'X322512MSB4SI',
    # '-40℃~+85℃ 12MHz 20pF 80Ω Crystal Oscillator ±10ppm ±20ppm SMD3225-4P Crystals ROHS')].
    # Preserve placed value.
    ('0104-usb-hub', 'Y1'): {'lcsc': 'C9002', 'mpn': None},
    # radar-speed-sign-hb100-amplifier: Cached source supplier convention identifies C49661 as an
    # LCSC/JLC ordering code, not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C49661',
    # '2.54-1*2PFemale', '-40℃~+105℃ 1 1x2P 2.54mm 2P 3.3mm 3A Brass Square Hole Through Hole Top
    # 插件,P=2.54mm Female Headers ROHS')]. Preserve placed value.
    **{('radar-speed-sign-hb100-amplifier', ref): {'mpn': None} for ref in (
        'J1', 'J2', 'J3', 'J4',
    )},
    # cynthion: Cached source supplier convention identifies C42411 as an LCSC/JLC ordering code,
    # not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C42411', '912-121A1027D10200',
    # '-55℃~+85℃ 1 1.5A 10.6mm 1500 Cycles 30V 4P Black Female Right Angle Type-A USB 2.0 插件 USB
    # Connectors ROHS')]. Preserve placed value.
    ('cynthion', 'J3'): {'lcsc': 'C42411', 'mpn': None},
    # orangecrab: J3's primary source is GCT USB4105-GF-A (Mfg/PN); its alternate (Mfg_1/PN_1) is
    # Jing Extension with LCSC code C167321 (918-418K2023S40001, a 16P Type-C receptacle). Keep the
    # primary part and record the alternate's ordering code in lcsc. Preserve placed value.
    ('orangecrab', 'J3'): {'lcsc': 'C167321'},
    # ldo-leviathan-v1-3: Cached source supplier convention identifies C83054 as an LCSC/JLC
    # ordering code, not an MPN; move/retain it in lcsc. Exact catalog lookup: [('C83054',
    # '0603B104K250CT', '100nF 25V X7R ±10% 0603 Multilayer Ceramic Capacitors MLCC - SMD/SMT
    # ROHS')]. Preserve placed value.
    **{('ldo-leviathan-v1-3', ref): {'mpn': None} for ref in (
        'C103', 'C134', 'C140', 'C146', 'C147', 'C148', 'C150', 'C151', 'C152', 'C154', 'C156',
        'C158', 'C159', 'C160', 'C161', 'C162', 'C163', 'C87', 'C98', 'C99',
    )},
    # bus-pirate-6-rev2b: Placed source literal CBW201209U300T uses the bounded maker-family value
    # code; decode to 30ohm and retain original ordering identity. See decoder tests and source
    # record.
    ('bus-pirate-6-rev2b', 'L201'): {'mpn': 'CBW201209U300T'},
    # eez-h24005: Placed source literal EECS5R5H105 uses the bounded maker-family value code; decode
    # to 1F and retain original ordering identity. See decoder tests and source record.
    ('eez-h24005', 'C112'): {'mpn': 'EECS5R5H105'},
    # soldered-capacitive-soil: Placed source literal tc33x-2-103e uses the bounded maker-family
    # value code; decode to 10kohm and retain original ordering identity. See decoder tests and
    # source record.
    ('soldered-capacitive-soil', 'R8'): {'mpn': 'tc33x-2-103e'},
    # seeed-wio-terminal: Placed source literal CBC3225T100MR uses the bounded maker-family value
    # code; decode to 10uH and retain original ordering identity. See decoder tests and source
    # record.
    ('seeed-wio-terminal', 'L6'): {'mpn': 'CBC3225T100MR'},
    # soldered-drv8825-stepper: Placed source literal 12101C335K4T2A uses the bounded maker-family
    # value code; decode to 3.3uF and retain original ordering identity. See decoder tests and
    # source record.
    ('soldered-drv8825-stepper', 'C1'): {'mpn': '12101C335K4T2A'},
    # soldered-drv8825-stepper: Placed source literal 08051C103KAT2A uses the bounded maker-family
    # value code; decode to 10nF and retain original ordering identity. See decoder tests and source
    # record.
    ('soldered-drv8825-stepper', 'C5'): {'mpn': '08051C103KAT2A'},
    # soldered-drv8825-stepper: Placed source literal tc33x-2-104e uses the bounded maker-family
    # value code; decode to 100kohm and retain original ordering identity. See decoder tests and
    # source record.
    ('soldered-drv8825-stepper', 'R4'): {'mpn': 'tc33x-2-104e'},
    # particle-tracker-eval: Placed source literal GZ1608D300TF uses the bounded maker-family value
    # code; decode to 30ohm and retain original ordering identity. See decoder tests and source
    # record.
    ('particle-tracker-eval', 'L10'): {'mpn': 'GZ1608D300TF'},
    # 4-channel-rf-front-end: Placed source literal CSR1206-0R002F1 uses the bounded maker-family
    # value code; decode to 2mohm and retain original ordering identity. See decoder tests and
    # source record.
    ('4-channel-rf-front-end', 'R5'): {'mpn': 'CSR1206-0R002F1'},
})

# Board accuracy review, 2026-12-02: each entry checked against the board's cached source.
BOARD_OVERRIDES.update({
    # Board accuracy review, 2026-12-02 (r1):
    # Notecarrier-XS/XI BOM-3000-794-001.xlsx line 21: Blues part 2007-460 = Amphenol MDT420E03001; the
    # MANUFACTURER PART NUMBER is MDT420E03001 while value and description repeat MDT420E01001.
    **{(slug, ref): {"value": "MDT420E03001", "description": None} for slug, ref in (
        ("blues-notecarrier-xs", "J4"), ("blues-notecarrier-xs", "J6"),
        ("blues-notecarrier-xi", "J4"), ("blues-notecarrier-xi", "J6"))},
    # BQ25628ERYKR is the 18-pin WQFN (footprint ...-18N); the copied description says 16-QFN.
    **{(slug, ref): {"description": None} for slug, ref in (
        ("blues-notecarrier-xs", "U2"), ("blues-notecarrier-xi", "U3"))},
    # Notecarrier-XI R29/R30: MANUFACTURER PART NUMBER is the placeholder "-".
    ("blues-notecarrier-xi", "R29"): {"mpn": None},
    ("blues-notecarrier-xi", "R30"): {"mpn": None},
    # Cygnet v1.2 BOM.xlsx: C17, C18, C22, C23 are one GRM188R61A106KE69D line (10 uF 10 V 0603);
    # C23's "22u/ 10V-X5R" value is stale (Cygnet_Power.kicad_sch 12062).
    ("blues-cygnet", "C23"): {"value": "10uF 10V-X5R"},
    # Scoop J1/J2: Value and Description name JST S2B-PH-SM4-TB(LF)(SN), MANUFACTURER JST; 20404 is 4UCON's number.
    ("blues-scoop", "J1"): {"mpn": "S2B-PH-SM4-TB(LF)(SN)"},
    ("blues-scoop", "J2"): {"mpn": "S2B-PH-SM4-TB(LF)(SN)"},
    # Mojo C3: Altium TOLERANCE "0.1" is a fraction; description and MPN C0805C474K5RACTU (K) say 10%.
    ("blues-mojo", "C3"): {"tolerance": "10%"},
    # Notecarrier-Pi v2.0 J5/J6: 1.00 mm JST SH (BM04B-SRSS-TBT) under the sheet text "Qwiic Connectors";
    # the description is the 2 mm Grove connector's.
    ("blues-notecarrier-pi-v2-0", "J5"): {"description": None},
    ("blues-notecarrier-pi-v2-0", "J6"): {"description": None},
    # blue beetle R3: value "?"; absent from the JLCPCB BOM; the README has the user solder a 1206
    # resistor to set Vout.
    ("blue-beetle-tps631000-buck-boost", "R3"): {
        "value": "user-fitted",
        "description": "Not assembled: 1206 FB-to-GND resistor the user fits to set Vout (README: 4.02 kohm for 5.0 V, "
                       "6.19 kohm for 3.0 V; open gives 0.6 V)"},
    # Soldered rotary encoder U1: value is the symbol name ROTARY_ENCODER; its datasheet is the Alps EC11E1534408.
    ("soldered-rotary-encoder-qwiic", "U1"): {
        "value": "rotary encoder",
        "description": "Incremental rotary encoder with push switch (symbol datasheet: Alps EC11E1534408)"},
    # Thing Plus RP2350: J1 is deviceset THING_PLUS_LOGICAL (the 28 edge header pins); U5 is deviceset
    # W25QXX, device 128MBIT-6X5-SKINNY_CENTER (PROD_ID IC-15107).
    ("sparkfun-thing-plus-rp2350", "J1"): {"value": "Thing Plus 28-pin edge header"},
    ("sparkfun-thing-plus-rp2350", "U5"): {"value": "W25Q128", "description": "128 Mbit (16 MB) QSPI flash, WSON-8 6x5"},
    # GateMate U1: value "CCGM1A1(FBGA-324)" (GateMateA1-EVB_Rev_C.kicad_sch 30941); the package became the MPN.
    ("olimex-gatematea1-evb", "U1"): {"mpn": None},
    # GNSSDO Plus D7/D13/D14: the MPN field holds the rating "3.3VWM/12VC"; the value is DF5A5.6LFU.
    **{("sparkfun-gnssdo-plus", ref): {"mpn": None} for ref in ("D7", "D13", "D14")},
    # RTK Facet mosaic J1: value and footprint U.FL; the description is the SMA edge connector's.
    ("sparkfun-rtk-facet-mosaic", "J1"): {"description": None},
    # R13 (BQ24074 ITERM) is valued with the symbol name "R_US" in schematic and PCB; the source has no value.
    ("protocentral-healthypi-6", "R13"): {
        "value": "unspecified",
        "description": "BQ24074 ITERM (termination current) resistor; the source gives no value (symbol name R_US)"},
    # U3 W25Q512JVE is 512 Mbit; the description is the W25Q128 symbol's "128Mbit / 16MiB".
    ("protocentral-healthypi-6", "U3"): {"description": None},
    ("protocentral-healthypi-6", "L10"): {"mpn": "DFE252012F-1R0M"},
    # Notecarrier-CX LD2 manufacturer typo in the source.
    ("blues-notecarrier-cx", "LD2"): {"manufacturer": "ROHM Semiconductor"},
    # fallback until the parser fix lands (parser item P3): ESP32-P4-PC's source value "USBB1-FRWH-4A(USB-Ax2)"
    # is a stacked dual USB-A host receptacle.
    ("olimex-esp32-p4-pc", "USB_HOST1-2"): {"value": "dual USB-A"},
    ("olimex-esp32-p4-pc", "USB_HOST3-4"): {"value": "dual USB-A"},
    # fallback until the parser fix lands (parser item P2): HealthyPi 6 L4-L7 LPS3010-103MLB is 10 uH
    # (Coilcraft codes are in nH), decoded as 10mH.
    **{("protocentral-healthypi-6", ref): {"value": "10uH"} for ref in ("L4", "L5", "L6", "L7")},

    # Board accuracy review, 2026-12-02 (r2):
    # LoRaPowerBox: R3/R4 (SDA/SCL pull-ups) and D1 are valued "R"/"D" in LoraPowerBox.kicad_sch; no BOM.
    ("lorapowerbox", "R3"): {"value": "pull-up resistor"},
    ("lorapowerbox", "R4"): {"value": "pull-up resistor"},
    ("lorapowerbox", "D1"): {"value": "diode"},
    # BMS-8S50-IC C15: 1210 footprint, but GRM31CR71H475MA12L is the 1206 part copied from C21 (power_supply.sch line 197).
    ("libresolar-bms-8s50-ic", "C15"): {"mpn": None, "manufacturer": None},
    # mjpower-ss P1-P6: symbol Conn_01x02_Pin read as "1x2 header"; MPN XT30UPB-F.
    **{("mjbots-power-dist-mjpower-ss-r2", ref): {"value": "XT30UPB-F"} for ref in ("P1", "P2", "P3", "P4", "P5", "P6")},
    # MacroFab house numbers (MF-RES-0603-1K, MF-CAP-0603-0.01uF) are not maker part numbers.
    **{("mjbots-power-dist-mjpower-ss-r2", ref): {"mpn": None} for ref in ("C2", "R1", "R2", "R9")},
    # The KiCad CAT24C256 description ("256 kb") on the 512 kb CAT24C512.
    ("100w-usb-c-pd-charger", "U3"): {"description": None},
    # Soleil C12-C15: "22uF 0804 ceramic" template text on 0805 parts.
    **{("soleil", ref): {"description": None} for ref in ("C12", "C13", "C14", "C15")},
    # Value "L"; only the footprint L-TYA4020 and the datasheet link (Laird TYA4020) identify it; no inductance in the repo.
    ("solar-esp32-lifepo4-charger", "L1"): {"value": "TYA4020 power inductor"},
    # The description field holds the maker name.
    ("sparkfun-buck-regulator-ap63203", "U1"): {"description": None, "manufacturer": "Diodes Incorporated"},
    # BMS-5S50-SC Y1: value typo "8kHz" (mcu.sch 879); CSTCE8M00G15C99-R0 is 8 MHz.
    ("libresolar-bms-5s50-sc", "Y1"): {"value": "8MHz"},
    # USB-PD Breakout R1-R3: 0603 footprint, but RC0805FR-074K7L / 311-4.70KCRCT-ND are 0805 parts.
    **{("usb-pd-breakout", ref): {"mpn": None} for ref in ("R1", "R2", "R3")},
    # Duet 1HCL: F1/F2 are mini-blade fuse holders ("Fit with 5A Fuse" is a note); NT1 is a net tie
    # with mpn "virtual component - DNP".
    **{("duet-3-expansion-1hcl", ref): {"value": "mini blade fuse holder (5A fuse)", "mpn": None} for ref in ("F1", "F2")},
    ("duet-3-expansion-1hcl", "NT1"): {"mpn": None},
    # Duet 1HCL LEDs are valued with their silkscreen labels (12V+, V_FUSED, 5V+, STATUS, ACT, 3.3V+); colours from the BOM.
    ("duet-3-expansion-1hcl", "D9"): {"value": "amber LED", "mpn": "150060AS75000"},
    ("duet-3-expansion-1hcl", "D11"): {"value": "blue LED", "mpn": "150060BS75000"},
    **{("duet-3-expansion-1hcl", ref): {"value": "red LED", "mpn": "150060RS75000"} for ref in ("D12", "D13")},
    **{("duet-3-expansion-1hcl", ref): {"value": "green LED", "mpn": "150060VS75000"} for ref in ("D14", "D17")},
    # The MP1584EN module carries the MPN of the 1x4 header it plugs into.
    ("esp32-fan-controller", "M1"): {"mpn": None, "manufacturer": None},
    # Value text includes the MPN.
    **{("bq25713-4s-charger-b171", ref): {"value": "10mohm"} for ref in ("R34", "R37")},
    # README: dAISy is "based on Silicon Labs Si4362"; project library si4362BP.lib; symbol Si446x is the family.
    ("daisy-ais-receiver-boosterpack", "U1"): {"value": "Si4362"},
    # mosaicHAT C7 "un-assembled" (not in BOM/mosaicHAT_BOM.xlsx); R1-R5 "R330" are ERJ-3EKF3300V (330 ohm) in the BOM.
    ("septentrio-mosaichat", "C7"): {"value": "DNP"},
    **{("septentrio-mosaichat", ref): {"value": "330ohm", "mpn": "ERJ-3EKF3300V", "manufacturer": "Panasonic"}
       for ref in ("R1", "R2", "R3", "R4", "R5")},
    ("septentrio-mosaichat", "D9"): {"mpn": "SESD0402X1BN-0010-098"},
    # Frugal IoT: the MPN field repeats the value (BOM.csv "MPN" column too).
    **{("frugal-iot-lora-sensor-board-v0-3", ref): {"mpn": None} for ref in (
        "C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C9", "C10", "C12", "C13", "C14", "C15", "C16",
        "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12", "R13", "R14", "R15", "R16",
        "R18", "R19", "R20", "R21", "R22", "R23", "JP1", "JP2", "JP3", "JP4", "JP5")},
    # ZRAD U1 is the symbol name; hardware/ZRADBOM.xlsx FULLBOM row 1: EFR32ZG23B020F512GM48.
    ("zrad-z-wave-reference-design", "U1"): {"value": "EFR32ZG23B020F512GM48", "mpn": "EFR32ZG23B020F512GM48",
                                             "manufacturer": "Silicon Labs"},
    # fallback until the parser fix lands (parser item P2): LibreSolar's KiBoM DNF field ("X", Config
    # "+test") is ignored; R59 and D6 are not in the repo BOM.
    ("libresolar-bms-8s50-ic", "R59"): {"value": "DNP"},
    ("libresolar-mppt-1210-hus", "D6"): {"value": "DNP"},
    # fallback until the parser fix lands (parser item P9): symbol names kept as values (R_Shunt_US, bare "L").
    # mjpower-ss R3's MPN WSLF2512L5000FEA is 0.5 mOhm; BLM18AG601SN1D is a 600 ohm (100 MHz) ferrite bead.
    ("mjbots-power-dist-mjpower-ss-r2", "R3"): {"value": "0.5mohm"},
    ("libresolar-bms-5s50-sc", "L3"): {"value": "600ohm"},
    # fallback until the parser fix lands (parser item P4): RT1's "200mA" (interfaces.sch 606, I_hold
    # 0.2 A) was read as 200 milliohm.
    ("libresolar-bms-5s50-sc", "RT1"): {"value": "200mA", "description": "Resettable fuse, I_hold 0.2 A, I_trip 0.4 A"},
    # fallback until the parser fix lands (parser item P7): the Duet 1HCL BOM "Part Number" column lists
    # alternatives and notes; keep the first part number.
    ("duet-3-expansion-1hcl", "C16"): {"mpn": "HMK107B7104MA-T"},
    ("duet-3-expansion-1hcl", "C34"): {"mpn": "HMK107B7104MA-T"},
    ("duet-3-expansion-1hcl", "C33"): {"mpn": "EEE-2AA220UP"},
    **{("duet-3-expansion-1hcl", ref): {"mpn": "SS1FH10-M3/H"} for ref in ("D7", "D8", "D10")},
    ("duet-3-expansion-1hcl", "D15"): {"mpn": "824032815"},
    ("duet-3-expansion-1hcl", "L2"): {"mpn": "MBKK2012T4R7M"},
    **{("duet-3-expansion-1hcl", ref): {"mpn": "7427927311"} for ref in ("L3", "L5")},
    ("duet-3-expansion-1hcl", "L6"): {"mpn": "742792662"},
    **{("duet-3-expansion-1hcl", ref): {"mpn": "742792025"} for ref in ("L7", "L9")},
    ("duet-3-expansion-1hcl", "L8"): {"mpn": "74404054100"},
    **{("duet-3-expansion-1hcl", ref): {"mpn": "PE1206FRE470R05L"} for ref in ("R16", "R17")},
    **{("duet-3-expansion-1hcl", ref): {"mpn": "615006143421", "manufacturer": "Würth Elektronik"} for ref in ("J13", "J14")},
    # fallback until the parser fix lands (parser item P1): do-not-stuff parts whose value carries "DNS"/"DNP"
    # (mowi fabrication/boms/mowi_bom_kicad.csv; AMSAT "Do Not Populate" rows of Mfg Prototype/AMSAT_SDR_BOM.xlsx).
    **{("septentrio-mowi", ref): {"value": "DNP"} for ref in (
        "C40", "C41", "J4", "J6", "J8", "J10", "R14", "R16", "R40", "R41", "R42", "R43", "R53", "R56", "R68")},
    **{("amsat-sdr-gen2", ref): {"value": "DNP"} for ref in ("C135", "J2", "J2a1", "J2b1", "J3", "J6", "J11", "Jx1", "R33")},
    # fallback until the parser fix lands (parser item P5): mowi FB1's value field is the MPN; Impedance
    # field "390R @ 100MHz" (mowi.sch 1164-1169); the MPN decoder read 1.60839kohm.
    ("septentrio-mowi", "FB1"): {"value": "390ohm", "mpn": "MPZ1608R391AT"},
    # fallback until the parser fix lands (parser item P6): source value "USB_B_Mini" on a USB_Mini-B footprint.
    ("io-link-master-converter", "J2"): {"value": "USB Mini-B"},
    # fallback until the parser fix lands (parser item P9): PoE chassis symbol names as values, no BOM in
    # the repo; generic names from symbol + footprint.
    **{("poe-chassis", ref): {"value": "diode"} for ref in ("D1", "D2")},
    **{("poe-chassis", ref): {"value": "bridge rectifier"} for ref in ("D4", "D5")},
    **{("poe-chassis", ref): {"value": "ferrite bead"} for ref in ("FB1", "FB2", "L3")},
    ("poe-chassis", "T1"): {"value": "PoE flyback transformer"},
    ("poe-chassis", "T2"): {"value": "gate drive transformer"},

    # Board accuracy review, 2026-12-02 (r3):
    # SPE sink: solder links carry library template text in the part fields.
    **{("spe-marine-node-sink", ref): {"mpn": None, "manufacturer": None}
       for ref in ("SL2", "SL3", "SL4", "SL5", "SL6", "SL7")},
    # Boron U10: "Features" is the first heading of the nRF52840 library HTML. L1 has no value
    # (deviceset INDUCTOR-SPARKFUN); its device is VLS3012ET-4R7M (boron-v1.00.sch line 14014).
    ("particle-boron", "U10"): {"description": None},
    ("particle-boron", "L1"): {"value": "4.7uH", "mpn": "VLS3012ET-4R7M"},
    # nRF9160 Feather: unvalued parts read as wolff-den deviceset names; each MPN field names the part.
    ("nrf9160-feather", "U1"): {"value": "NRF9160-SICA-R"},
    ("nrf9160-feather", "U2"): {"value": "CP2102N-A02-GQFN20R"},
    ("nrf9160-feather", "U3"): {"value": "TPS62840DLCR"},
    ("nrf9160-feather", "U4"): {"value": "SIP32409DNP-T1-GE4"},
    ("nrf9160-feather", "U5"): {"value": "BQ25170JDSGR"},
    ("nrf9160-feather", "U6"): {"value": "W25Q32JVZPIQ"},
    ("nrf9160-feather", "U8"): {"value": "PCF85063ATL/1"},
    ("nrf9160-feather", "U10"): {"value": "LIS2DH12TR"},
    ("nrf9160-feather", "Y1"): {"value": "32.768kHz"},
    ("nrf9160-feather", "D1"): {"value": "SS13MHRSG"},
    ("nrf9160-feather", "Q1"): {"value": "RE1C002UNTCL"},
    ("nrf9160-feather", "Q2"): {"value": "NX1029X"},
    ("nrf9160-feather", "Q3"): {"value": "TSM500P02CX"},
    ("nrf9160-feather", "Q4"): {"value": "RE1C002UNTCL"},
    # FB1 placed "FERRITE-120-100MHZ-0402" (BLM15AX121SN1D, 120 ohm) was decoded as EIA "100" = 10uH.
    ("nrf9160-feather", "FB1"): {"value": "120ohm"},
    # Connector values are deviceset names.
    ("nrf9160-feather", "J4"): {"value": "1909763-1"},
    ("nrf9160-feather", "J7"): {"value": "1909763-1"},
    ("nrf9160-feather", "J5"): {"value": "104224-0820"},
    ("nrf9160-feather", "J8"): {"value": "DX07S016JA1R1500"},
    ("nrf9160-feather", "J9"): {"value": "TC2030-MCP-NL"},
    # STS1 RF module (replaces the earlier block): PCB footprints are the truth; MPNs and template
    # descriptions name other sizes (PartNumber/Description fields vs rf_module.kicad_pcb).
    **{("sts1-rf-module", ref): {"mpn": None, "description": None}
       for ref in ("R3", "R5", "R7", "R8", "R12", "R13", "R14", "R15", "C13")},
    # Value agrees; MPN is an 0402 part on an 0603 pad (L16's MHQ1005P68N is 68 nH, placed 4 nH).
    **{("sts1-rf-module", ref): {"mpn": None} for ref in ("R9", "R10", "C39", "C41", "L16")},
    # MPN agrees with the footprint; the template description names another size.
    **{("sts1-rf-module", ref): {"description": None}
       for ref in ("C35", "C36", "C38", "C42", "C43", "L7", "L15", "L17")},
    ("sts1-rf-module", "FB1"): {"value": "BLM18KG331SN1D"},  # value is the symbol name Ferrite_Bead
    # KNX_BCU.sch raw texts: "T491D 6,8U 35" (KEMET T491 case D), "68/1W" on a 2512, "S 1M".
    ("knx-bus-coupling-unit", "C4"): {"value": "6.8uF", "voltage": "35V"},
    ("knx-bus-coupling-unit", "R1"): {"value": "68ohm", "power": "1W"},
    ("knx-bus-coupling-unit", "D3"): {"value": "S1M"},
    # Ikoka L1: placed FXL0420-2R2-M on an FXL0420 footprint; SMMS0650-220M/C167860 is a 22 uH 6.5 mm part.
    ("ikoka-nano-meshtastic", "L1"): {"mpn": "FXL0420-2R2-M", "lcsc": None},
    ("ikoka-nano-meshtastic", "U3"): {"lcsc": None},  # C2932326 is the MT3608L, placed MT3608B
    # PocketSDR L1 "5.6nF" on an inductor; v2.2 parts list: 5.6nH LQW18AN5N6D00D.
    ("pocketsdr-fe-2ch-v2-3", "L1"): {"value": "5.6nH"},
    # Daikin D4 value "D"; BOM_final.xlsx: C28642302 = TECH PUBLIC TPNSR05F40NXT5G.
    ("cptmeme-esp-matter-daikin-s21", "D4"): {"value": "TPNSR05F40NXT5G"},
    # Absmach a0 (BOM-a0.csv): C5 4.7uF but C6119904 is a 47 uF part; 0603 texts on 0805 pads; C8's
    # text is an electrolytic, its C15850 an MLCC; D5 BZV55C27 (MiniMELF) on D_SMA with C688905 = 1SMA5935A.
    ("absmach-a0", "C5"): {"lcsc": None, "description": None},
    **{("absmach-a0", ref): {"description": None} for ref in ("C6", "C7", "C8")},
    ("absmach-a0", "D5"): {"value": "1SMA5935A", "description": None},
    ("adafruit-ina237-power-monitor", "R1"): {"value": "15mohm", "power": "2W", "tolerance": "1%"},
    ("adafruit-tps65131-split-supply", "U1"): {"description": None},  # literal "None"
    ("watterott-usb-isolator", "J2"): {"manufacturer": None, "mpn": "AU-Y1006-R"},
    # RockBLOCK: "3.3VWM/12VC" is a rating; J9 is a U.FL described as an SMA edge connector.
    **{("sparkfun-rockblock-9604-shield", ref): {"mpn": None} for ref in ("D10", "D13", "D14", "D15")},
    ("sparkfun-rockblock-9604-shield", "J9"): {"description": None},
    # Q404's own Datasheet field is assets.nexperia.com (Mouser 771-PMZB320UPEYL); "ROHM" is wrong.
    ("zswatch-devkit", "Q404"): {"manufacturer": "Nexperia"},
    # Schematic Value "Conn_01x06" on a 4-pin symbol and 1x04 footprint.
    ("sparkfun-qwiic-formaldehyde-sensor-sfa40", "J3"): {"value": "1x4 2.54mm header"},
    # fallback until the parser fix lands (parser item P1): cost placeholders on the padless PLACEHOLDER
    # package (nrf91-feather.sch lines 6417, 6532, 6549); a junk value drops the part when the YAML is written.
    **{("nrf9160-feather", ref): {"value": "DNP"} for ref in ("ASSEMBLY1", "PCB1", "SOLDER1")},
    # fallback until the parser fix lands (parser item P2): R19/R20 are valued "N/A" (BOM: do not assemble).
    **{("pecanpico9-aprs-tracker", ref): {"value": "DNP"} for ref in ("R19", "R20")},

    # Board accuracy review, 2026-12-02 (r4):
    # pico2-ice: U3's value is the symbol name RP2350_80QFN (MPN RP2350B); bridged solder jumpers
    # (SolderJumper-2 Bridged footprints, value SHORT) carry the placeholder MPN "DNP".
    ("pico2-ice", "U3"): {"value": "RP2350B"},
    **{("pico2-ice", r): {"mpn": None} for r in ("R30", "R31", "SJ1", "SJ2", "SJ3", "SJ4", "SJ5", "SJ6")},
    # RoyalBlue54L U4 W25Q16JVUXIQ (LCSC C2843335) carries the W25Q32's "32Mbit / 4MiB" description;
    # J6 is the 5-pin 0.5mm FPC (LCSC C5213747) on the NFC pins, normalized to "1x5 header".
    ("royalblue54l-feather", "U4"): {"description": None},
    ("royalblue54l-feather", "J6"): {"value": "HC-FPC-05-09-5RLTAG"},
    # PSLab Mini antenna match valued "TBD": Mfr Number/LCSC GJM1555C1H1R0WB01D/C72134 (1pF) and
    # LQG15HS2N7S02D/C77108 (2.7nH). F1 is 1206L100/33NR (1A hold), not "Hold 250mA, Trip 500mA".
    ("pslab-mini", "C52"): {"value": "1pF"},
    ("pslab-mini", "C53"): {"value": "1pF"},
    ("pslab-mini", "L6"): {"value": "2.7nH"},
    ("pslab-mini", "F1"): {"description": None},
    # U11 is the bare ESP32-C3 QFN32 (LCSC C2838500), not an "RF Module"; "1/16W 5%" on RC0603FR (1%) parts.
    ("pslab-mini", "U11"): {"description": None},
    **{("pslab-mini", r): {"description": None} for r in ("R30", "R31", "R32", "R35", "R36", "R37", "R42", "R43", "R45")},
    # Yote: symbol names as values; Mfg Part # TP5001P3, NCU15XH103F6SRC (10k NTC), 2450AT18B100E.
    ("yote", "Q1"): {"value": "TP5001P3"},
    ("yote", "TH1"): {"value": "10k NTC"},
    ("yote", "E1"): {"value": "2450AT18B100E"},
    # Keycard X1 is a 24-pin FPC (HC-FPC-05-09-24RLTAG) with J2's 12-pin FFC description.
    ("keycard-shell-dev-board-v2", "X1"): {"description": None},
    # H616: symbol name CP2102N-Axx-xQFN28; comma decimals "1,5uH".
    ("allwinner-h616-devboard", "U4"): {"value": "CP2102N"},
    **{("allwinner-h616-devboard", r): {"value": "1.5uH"} for r in ("L1", "L3", "L4", "L5")},
    # FroggySwadge U3: value XC6206PxxxMR (symbol name). LCSC C5446 is the 3.3V part but the output
    # net is labelled +2V2; the source doesn't settle the voltage, so name only the family.
    ("ch584-froggyswadge", "U3"): {"value": "XC6206"},
    # CH32V307 board: placeholder values; LCSC C3011523 = SSP7615-33DFR, C2128 = 1N4148WS, C122863 = SK34WA.
    **{("ch32v307-gigabit-phy", r): {"value": "SSP7615-33DFR"} for r in ("U3", "U5")},
    **{("ch32v307-gigabit-phy", r): {"value": "1N4148WS"} for r in ("D2", "D5")},
    **{("ch32v307-gigabit-phy", r): {"value": "SK34WA"} for r in ("D6", "D7")},
    # trellis_core U3: MPN T113M4020DC0 (LCSC C41411351), footprint T113-S4 and the README
    # ("Allwinner T113-S4 ... 256MB of RAM in-package") against the T113-S3 symbol's value and "128MB" description.
    ("trellis-core", "U3"): {"value": "T113-S4", "description": None},
    # Olimex value strings with the inductor's whole spec; MPN WPN252012ER47MT stays.
    **{("i-mx-8m-plus-som", r): {"value": "0.47uH"} for r in ("L1", "L2", "L3", "L4", "L5", "L6")},
    ("stmp1-olinuxino", "U4"): {"value": "KSZ9031RNXCC"},  # was "KSZ9031RNXCC(QFN48_1DRILL(PADPITCH-0.5MM))"
    # Avaja: U2 symbol name CH32V30xRxTx, LCSC C2988083 = CH32V307RCT6 (LQFP-64). R2-R8 are placed
    # 2.2k (schematic and PCB) with a 1k LCSC/description. D2-D7 carry the red KT-0603R (C2286)
    # while their descriptions and LCSC_ext fields are green/white/blue/yellow/orange/violet parts.
    ("avaja", "U2"): {"value": "CH32V307RCT6"},
    **{("avaja", r): {"lcsc": None, "description": None} for r in ("R2", "R3", "R4", "R5", "R6", "R7", "R8")},
    **{("avaja", r): {"lcsc": None} for r in ("D2", "D3", "D4", "D5", "D6", "D7")},
    # zynqPCB: "DNS" (do not stuff) in the manufacturer field and "-" as MPN/DigiKey number.
    **{("zynqpcb-dftboard", r): {"manufacturer": None, "mpn": None, "digikey": None} for r in ("GT1", "U17", "XA1")},
    ("zynqpcb-dftboard", "CON1"): {"manufacturer": None},
    # TROPIC01: symbol name TROPIC01_chip (lib TROPIC01_chip_pub); "100n/603" normalized to "100n 603".
    ("tropic01-usb-devkit", "IC1"): {"value": "TROPIC01"},
    **{("tropic01-usb-devkit", r): {"value": "100nF"} for r in ("C1", "C2", "C3")},
    # ButterStick: the KiCad-escaped comma in "2N7002PW\,115" (IO-LEDS.kicad_sch).
    **{("butterstick", r): {"mpn": "2N7002PW,115"} for r in ("Q1", "Q2", "Q3")},

    # Board accuracy review, 2026-12-02 (r5):
    # Voice PE C42/C97: the source "Temperature" field has a stray quote (ESP32S3.kicad_sch:1911/14450).
    **{("home-assistant-voice-pe", ref): {"temp_range": "-55°C to 125°C"} for ref in ("C42", "C97")},
    # platform16 U1 is the symbol name RP2350_60QFN; LCSC C42411118 = RP2350A. RV1-RV16 carry a wrong LCSC.
    ("platform16-synth", "U1"): {"value": "RP2350A"},
    **{("platform16-synth", f"RV{i}"): {"lcsc": None} for i in range(1, 17)},
    **{("garden133-soil-node", ref): {"value": "DNP"} for ref in ("RL1", "RL2")},
    ("garden133-soil-node", "J2"): {"value": "2x3 card-edge connector"},
    ("thunderscope-rev-5-3", "U18"): {"value": "XC7A50T-2CSG325C"},
    ("meko-sama7d65-audio-player", "R6"): {"mpn": None, "manufacturer": None, "lcsc": None},
    ("pslab-v6-pocket-science-lab", "R22"): {"mpn": None},
    ("pslab-v6-pocket-science-lab", "F1"): {"mpn": None, "description": None},
    ("pslab-v6-pocket-science-lab", "U15"): {"value": "CP2102N"},
    **{("pslab-v6-pocket-science-lab", ref): {"description": None} for ref in (
        "C1", "C2", "C3", "C4", "C9", "C13", "C17", "C24", "C25", "C27", "C30", "C32", "C34", "C35", "C36",
        "C37", "C38", "C39", "R24", "R34", "R45")},
    ("openfc-lite-flight-controller", "U2"): {"value": "RP2354B"},
    **{("lumenpnp-motion-mainboard", f"L{i}"): {"value": "100ohm@100MHz"} for i in range(4, 28)},
    ("lumenpnp-motion-mainboard", "F1"): {"value": "5A"},
    **{("16n-faderbank-16nx", f"RV{i}"): {"mpn": "RS6011SP6003", "manufacturer": "Alps"} for i in range(1, 17)},
    # corevus G: LCSC C1525 (CL05B104KO5NNNC, 100nF) on 1uF parts; replaces the earlier C28/C29 entry.
    **{("corevus-g-v0-6", ref): {"lcsc": None} for ref in ("C18", "C19", "C23", "C24", "C28", "C29", "C33", "C34")},
    **{("covg-daq-v2", f"FB{i}"): {"value": "50ohm@100MHz"} for i in range(1, 7)},
    # cynthion: IC1 value ECP5 (MPN LFE5U-12F-6BG256C); D1/D8 value "D" (MPN U1D).
    ("cynthion", "IC1"): {"value": "LFE5U-12F-6BG256C"},
    **{("cynthion", ref): {"value": "U1D"} for ref in ("D1", "D8")},
    ("eurorack-pmod", "U1"): {"lcsc": None},
    # fallback until the parser fix lands (parser item P4): "4.7p C0G +/-0.1pF" read as "4.7p + -0.1pF".
    **{("logic-boole-16", ref): {"value": "4.7pF", "tolerance": "0.1pF"} for ref in (
        "C91", "C95", "C98", "C102", "C105", "C109", "C112", "C116", "C121", "C125", "C128", "C132",
        "C135", "C139", "C142", "C146")},
    # fallback until the parser fix lands (parser item P1): Battery_Cell became "coin cell holder"; both are
    # JST/edge battery connectors (meko BT1 MPN SM02B-GHS-TB, power.kicad_sch:16358).
    ("meko-sama7d65-audio-player", "BT1"): {"value": "SM02B-GHS-TB"},
    ("pslab-v6-pocket-science-lab", "J11"): {"value": "2-pin 2.0 mm battery connector"},

    # Board accuracy review, 2026-12-02 (r6):
    # J-SMU: bom/smu_A1.ods row 20 buys Murata BLM31AF700SN1L for FB1-FB4 (schematic value is the symbol
    # name Ferrite_Bead_Small; a 1206 part on 0805 pads); row 78 buys a 7.3728 MHz HC49 crystal for Y1.
    **{("j-smu-source-measure-unit", ref): {"value": "ferrite bead", "mpn": "BLM31AF700SN1L", "manufacturer": "Murata"}
       for ref in ("FB1", "FB2", "FB3", "FB4")},
    ("j-smu-source-measure-unit", "Y1"): {"value": "7.3728MHz"},
    # Speak to Me R7/R9 (10k) and R14/R15 (100k): LCSC "375503" is the 1k RT0603FRE071KL's C375503,
    # copied as on R1-R6/R12.
    **{("speak-to-me-eurorack-amp", ref): {"lcsc": None} for ref in ("R7", "R9", "R14", "R15")},
    # Speak to Me FB1/FB2: placed "1k @ 100MHz"; BLM18BD121SN1D / C97851 / 490-5212-1-ND are 120 ohm.
    **{("speak-to-me-eurorack-amp", ref): {"mpn": None, "lcsc": None, "digikey": None} for ref in ("FB1", "FB2")},
    # upsy-desky U1: Value and MPN are the KiCad symbol name CP2102N-Axx-xQFN28; LCSC C6568 is CP2102-GMR, a different chip.
    ("upsy-desky-desk-controller", "U1"): {"value": "CP2102N", "mpn": None, "lcsc": None},
    # Whistler motherboard U5: W25Q128JWS on +1V8 (1.8 V part); the "2.7-3.6V" description is the W25Q128JV library text.
    ("whistler-motherboard", "U5"): {"description": None},
    # Whistler motherboard FB1: value is the symbol name FerriteBead_Small; LCSC C85833 is BLM18KG601SN1D, 600 ohm @ 100 MHz.
    ("whistler-motherboard", "FB1"): {"value": "600ohm"},
    # preamp-two mdac-attenuator: README BoM C2, C3, C5 100uF (radial or SMD); schematic values "CP".
    **{("preamp-two-mdac-attenuator", ref): {"value": "100uF"}
       for ref in ("C2_SMD1", "C3_SMD1", "C5_SMD1", "C2_TH1", "C3_TH1", "C5_TH1")},
    ("preamp-two-mdac-attenuator", "U1"): {"mpn": "AD8599ARZ"},
    # preamp-two input-selector: README BoM C2-C4 100nF, C1 100uF, RLED1 1K, U2 MCP23S17-E/SO,
    # U1/U3 ULN2003V12DR; schematic values "C", "CP", "R" and the symbol name MCP23S17_SO.
    **{("preamp-two-input-selector", ref): {"value": "100nF"} for ref in ("C2", "C3", "C4")},
    **{("preamp-two-input-selector", ref): {"value": "100uF"} for ref in ("C1_SMD1", "C1_TH1")},
    ("preamp-two-input-selector", "RLED1"): {"value": "1kohm"},
    ("preamp-two-input-selector", "U2"): {"value": "MCP23S17", "mpn": "MCP23S17-E/SO"},
    **{("preamp-two-input-selector", ref): {"mpn": "ULN2003V12DR"} for ref in ("U1", "U3")},
    # Open Echo: production/bom.csv values are computed labels with a C/R prefix ("C106nF", "C21.2nF",
    # "R10") or a rating ("40V, 2µF"); each row's LCSC part (components.db) is the fitted value.
    ("open-echo-sonar", "C1"): {"value": "15nF"},     # C1596
    ("open-echo-sonar", "C2"): {"value": "100nF"},    # C14663
    ("open-echo-sonar", "C3"): {"value": "3.3nF"},    # C1613
    ("open-echo-sonar", "C4"): {"value": "20nF"},     # C1602
    ("open-echo-sonar", "C5"): {"value": "330pF"},    # C1664
    ("open-echo-sonar", "C6"): {"value": "2.2uF"},    # C50254
    ("open-echo-sonar", "C7"): {"value": "100nF"},    # C14663
    ("open-echo-sonar", "R1"): {"value": "10ohm"},    # C17903
    ("open-echo-sonar", "R2"): {"value": "200ohm"},   # C18002
    ("open-echo-sonar", "R3"): {"value": "330ohm"},   # C23138
    ("open-echo-sonar", "R4"): {"value": "1kohm"},    # C14676
    ("open-echo-sonar", "R5"): {"value": "2.2kohm"},  # C4190
    # fallback until the parser fix lands (parser item P7): Homething C6 remote's LCSC field holds lcsc.com URLs.
    **{("homething-c6-remote", ref): {"lcsc": "C5349955"} for ref in ("D2", "D3", "D4", "D5", "D6", "D7")},
    ("homething-c6-remote", "J1"): {"lcsc": "C177225"},
    ("homething-c6-remote", "J2"): {"lcsc": "C160404"},
    **{("homething-c6-remote", ref): {"lcsc": "C15127"} for ref in ("Q2", "Q3")},

    # Upstream updates, 2026-12-02:
    # T41 QSE2 v1.2: U4 is the SN74AC74PW symbol (the TSSOP-14 ordering code) placed on a Package_SO:SOIC-14 footprint.
    ("t41-qse2-transmitter", "U4"): {"value": "SN74AC74"},
    # DCDC v9-4r0 Q10/Q11: the "JLCPCB Part #" field repeats the MPN IMBG120R026M2HXTMA1 (Source "Mouser",
    # "ignore for PCBA" 1); it is no JLCPCB/LCSC code.
    **{("dcdc-llc-500w-isolated", ref): {"lcsc": None} for ref in ("Q10", "Q11")},
    # Glasgow revD1 U17: MPN SPX3819M5-L-2-5 and LCSC C23380893 (components.db: SPX3819M5-L-2-5, 2.5 V, SOT-23-5)
    # agree with the SOT-23-5 footprint and the /Power/2V5OUT rail; the value TLV77525DRL (a SOT-5X3 part) and the
    # 1.2 V description copied from the TLV75512PDBV symbol don't.
    ("glasgow-interface-explorer-revd", "U17"): {"value": "SPX3819M5-L-2-5", "description": None},
    # Glasgow revD1 U8: the copied description names the 84K-LUT BGA-381 ECP5 (LFE5U-85F), not this
    # LFE5U-25F (24K LUTs) on a BGA-256 footprint. Its value says speed grade -8, its MPN/LCSC -6: left as is.
    ("glasgow-interface-explorer-revd", "U8"): {"description": "ECP5 FPGA, 24K LUTs, BGA-256"},
    # moteus x1 D13: placed value US1B, but its MPN STPS1H100A and maker "ST" fields agree (US1B is no ST part).
    ("moteus-x1", "D13"): {"value": "STPS1H100A"},
    # USB Armory Mk II rev. δ U2: the value is the symbol name MX6UL-VM; the MPN field is MCIMX6Z0DVM09AB,
    # NXP's i.MX 6ULZ (MCIMX6Z) in the VM BGA package.
    ("usb-armory-mk-ii-rev-delta", "U2"): {"value": "MCIMX6Z0DVM09AB", "description": "i.MX6ULZ SoC"},

    # Key Coverage names checked against the parts, 2026-12-02:
    # ST25DV16 RF1 is the microbuilder ST25DVXX family symbol; the board's silkscreen (top and bottom)
    # reads "ST25DV16", ST's 16-Kbit dynamic NFC tag (ST25DV16K).
    ("adafruit-st25dv16-nfc-eeprom", "RF1"): {"value": "ST25DV16K"},
    # emonTx V4.0.5.sch U$14 is JeeParts' RFM12B symbol (pin-compatible footprint); the schematic's note
    # above it and the .brd's tNames text beside it read RFM69CW.
    ("emontx-v4", "U$14"): {"value": "RFM69CW"},
    # PX4FMUv2.4.5.sch: values are the symbol names STM32F4X7VX / STM32F10XCXT6 and the descriptions list
    # other parts (STM32F407/417, STM32F101/103); the PARTNO attributes are STM32F427VI and STM32F100C8T6B.
    ("px4-fmuv2-pixhawk", "U101"): {"value": "STM32F427VI", "description": None},
    ("px4-fmuv2-pixhawk", "U801"): {"value": "STM32F100C8T6B", "description": None},
    # Thing Plus ESP32-S3 U3: the symbol value ESP32-S3-MINI covers the MINI-1 and MINI-1U; the schematic
    # note beside it reads "ESP32-S3-MINI-1-N4R2 (4MB Flash / 2MB PSRAM)".
    ("sparkfun-thing-plus-esp32-s3", "U3"): {"value": "ESP32-S3-MINI-1", "mpn": "ESP32-S3-MINI-1-N4R2"},

    # Audit triage 2, 2026-12-02:
    # duet-3-expansion-1hcl R41/R73: "2K2 0.1% 0.2W" on 0603; RMCF0402FT2K20 is a 2.2k 1% 0402 part.
    **{("duet-3-expansion-1hcl", ref): {"mpn": None} for ref in ("R41", "R73")},
    # Glasgow revD1 C104: the source Note says "2.2uF used, 1.5 unavailable at JLC"; MPN and LCSC are 2.2uF.
    ("glasgow-interface-explorer-revd", "C104"): {"value": "2.2uF"},
    # Glasgow revD1 U2: the value is the symbol name CY7C68013A-56LTX; the MPN field, LCSC C476253 and a
    # schematic note identify the CBM9002A-56ILG fitted; the description names Cypress.
    ("glasgow-interface-explorer-revd", "U2"): {"value": "CBM9002A-56ILG", "description": None},
    # PSLab Mini C2/C8: the generic "16V 20%" description disagrees with CL10A105KB8NNNC (50V 10%) and
    # CL21A106KOQNNNE (10% tolerance).
    **{("pslab-mini", ref): {"description": None} for ref in ("C2", "C8")},
    # USB Armory Mk II rev. delta C6: MPN GRM033R61A104ME15D and DigiKey 490-10430-2-ND are the 10V 20% part;
    # the 35V/10% Desc and Rating are the 4.7uF caps' text. Same as usb-armory-mk-ii C6.
    ("usb-armory-mk-ii-rev-delta", "C6"): {"description": None, "tolerance": "20%", "voltage": "10V"},
    # USB Armory Mk II rev. delta resistors: Mfg PN (J = 5%), Desc "5%, 50mW" and the DigiKey number agree;
    # the "50mW/1%" Rating field is a symbol default. Same as usb-armory-mk-ii.
    **{("usb-armory-mk-ii-rev-delta", ref): {"tolerance": "5%"} for ref in (
        "R1", "R2", "R3", "R6", "R7", "R8", "R9", "R10", "R11", "R12", "R13", "R14", "R15", "R16", "R17",
        "R18", "R21", "R22", "R23", "R24", "R25", "R26", "R27", "R28", "R29", "R31", "R32", "R33", "R47",
        "R48", "R50", "R54", "R55", "R56", "R57", "R58",
    )},

    # IC values that are a library symbol name or a wildcard; the fitted part comes from the stated source.
    # Axiom U21 NCV78Mxx and Golioth U8 CP2102N-Axx-xQFN20: the part's own MPN field.
    ("axiom-motor-controller", "U21"): {"value": "NCV78M12BDTRKG"},
    ("golioth-elixir-nrf9160", "U8"): {"value": "CP2102N-A02-GQFN20"},
    # ESP32-ADF Rev C BOM (ESP32-ADF_Rev_C_BOM.ods): U3 "ESP32-WROVER-4MB" on Olimex's universal WROVER/WROOM symbol.
    ("olimex-esp32-adf", "U3"): {"value": "ESP32-WROVER", "description": "ESP32-WROVER module, 4 MB flash"},
    # ESP32-P4-DevKit: the BOM repeats ESP32-P4NRWxx; Olimex's product page names the ESP32-P4NRW32 (32 MB PSRAM).
    ("olimex-esp32-p4-devkit", "U1"): {"value": "ESP32-P4NRW32"},
    # ESP32-S2-DevKit-Lipo: universal WROVER/WROOM symbol (the BOM repeats it). Olimex's product page: the board
    # carries the ESP32-S2-WROOM (4 MB flash); the ESP32-S2-WROVER-DevKit-Lipo variant fits the WROVER instead.
    ("olimex-esp32-s2-devkit-lipo", "U4"): {
        "value": "ESP32-S2-WROOM",
        "description": "ESP32-S2-WROOM module, 4 MB flash (ESP32-S2-WROVER with 2 MB PSRAM on the WROVER variant)",
    },
    # PoE chassis U6 EFM32GG11B8xx on QFP-64: the firmware's Cargo.lock builds for the efm32gg11b820 crate.
    ("poe-chassis", "U6"): {"value": "EFM32GG11B820", "description": "EFM32 Giant Gecko 11 MCU, QFP-64"},
    # RoyalBlue54L: Nordic's QFN symbols nPM1300-QEXX and nRF52833-QDXX; QEAA and QDAA are the only build codes
    # Nordic sells in those packages (ZSWatch's IC401 MPN reads nPM1300-QEAA-R7).
    ("royalblue54l-feather", "U2"): {"value": "nPM1300-QEAA"},
    ("royalblue54l-feather", "U5"): {"value": "nRF52833-QDAA"},
    # ZRAD U3 CP2102N-Axx-xQFN24: hardware/ZRADBOM.xlsx lists CP2102N-A02-GQFN24R.
    ("zrad-z-wave-reference-design", "U3"): {"value": "CP2102N-A02-GQFN24", "mpn": "CP2102N-A02-GQFN24R"},
    # ZSWatch IC401 nPM1300-QEXX: its MPN field is nPM1300-QEAA-R7.
    ("zswatch-devkit", "IC401"): {"value": "nPM1300-QEAA"},
    # eurorack-pmod r3.5 C10/C16/C28: 22.0uF on 1206 with LCSC C12891 (CL31A226KAHNNNE, 22uF 25V X5R 1206); the
    # mfg# TLJA107M006R0800 is a 100uF tantalum, a leftover on the symbol.
    **{("eurorack-pmod", ref): {"mpn": None} for ref in ("C10", "C16", "C28")},
})
