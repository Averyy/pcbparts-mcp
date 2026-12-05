"""Unit tests for scripts/parse_boards.py — normalization, slugify, BOARDS.md parser."""

import textwrap
from pathlib import Path

import pytest

# Import from scripts
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from parse_boards import (
    slugify,
    normalize_value,
    normalize_footprint,
    normalize_connector_value,
    extract_inline_specs,
    extract_tags,
    parse_boards_md,
    _clean_pin_name,
    _decode_mpn_value,
    find_schematic,
)


class TestBoardConflictAudit:
    @pytest.mark.parametrize("mpn,prefix,expected", [
        ("UMK212BBJ475KG-T", "C", {"value": "4.7uF", "voltage": "50V", "tolerance": "10%"}),
        ("CL21C751JBCNNNC", "C", {"value": "750pF", "voltage": "50V", "tolerance": "5%", "dielectric": "C0G"}),
        ("CL05C470JB5NNNC", "C", {"value": "47pF", "voltage": "50V", "tolerance": "5%", "dielectric": "C0G"}),
        ("CL32B106KMVNNWE", "C", {"value": "10uF", "voltage": "63V", "tolerance": "10%", "dielectric": "X7R"}),
        ("GRM188R71H104KA01D", "C", {"value": "100nF", "voltage": "50V", "tolerance": "10%", "dielectric": "X7R"}),
        ("GRM1555C1H1R0CA01D", "C", {"value": "1pF", "voltage": "50V", "tolerance": "0.25pF", "dielectric": "C0G"}),
        ("CC0201CRNPO9BNR50", "C", {"value": "0.5pF", "voltage": "50V", "tolerance": "0.25pF", "dielectric": "C0G"}),
        ("CC0402MRX5R5BB106", "C", {"value": "10uF", "voltage": "6.3V", "tolerance": "20%", "dielectric": "X5R"}),
        ("C2012X5R1V226M125AC", "C", {"value": "22uF", "voltage": "35V", "tolerance": "20%", "dielectric": "X5R"}),
        ("C0603C220J4GACTU", "C", {"value": "22pF", "voltage": "16V", "tolerance": "5%", "dielectric": "C0G"}),
        ("C0603X103K2RECTU", "C", {"value": "10nF", "voltage": "200V", "tolerance": "10%", "dielectric": "X7R"}),
        ("ECJ-2VB1H104K", "C", {"value": "100nF", "voltage": "50V", "tolerance": "10%", "dielectric": "X7R"}),
        ("URZ1J221MHD1TO", "C", {"value": "220uF", "voltage": "63V", "tolerance": "20%"}),
        ("RC0805FR-0747KL", "R", {"value": "47kohm", "tolerance": "1%"}),
        ("RT0603DRD073K6L", "R", {"value": "3.6kohm", "tolerance": "0.5%"}),
        ("RT0603DRE076K8L", "R", {"value": "6.8kohm", "tolerance": "0.5%"}),
        ("ERJ-2RKF2211X", "R", {"value": "2.21kohm", "tolerance": "1%"}),
        ("CRCW020110K0JNED", "R", {"value": "10kohm", "tolerance": "5%"}),
        ("CR0402-FX-4700GLF", "R", {"value": "470ohm", "tolerance": "1%"}),
        ("RMCF0402ZT0R00", "R", {"value": "0ohm"}),
        ("MCR03EZPFX1001", "R", {"value": "1kohm", "tolerance": "1%"}),
        ("ESR03EZPJ222", "R", {"value": "2.2kohm", "tolerance": "5%"}),
        ("RK73H1ETTP1001F", "R", {"value": "1kohm", "tolerance": "1%"}),
        ("MCMR06X1001FTL", "R", {"value": "1kohm", "tolerance": "1%"}),
        ("WR06X103JTL", "R", {"value": "10kohm", "tolerance": "5%"}),
        ("0603WAF4704T5E", "R", {"value": "4.7Mohm", "tolerance": "1%"}),
        ("HPC 3012BMV-220M", "L", {"value": "22uH", "tolerance": "20%"}),
        ("LQW15AN47NJ00D", "L", {"value": "47nH"}),
        ("MAKK2520H100M", "L", {"value": "10uH"}),
        ("XFL4020-222MEC", "L", {"value": "2.2uH"}),
        ("DR73-100-R", "L", {"value": "10uH"}),
        ("MLZ2012N101LT000", "L", {"value": "100uH"}),
        ("SPM12565VT-100M-D", "L", {"value": "10uH"}),
        ("SRN8040-220M", "L", {"value": "22uH"}),
    ])
    def test_fixed_maker_fields(self, mpn, prefix, expected):
        from audit_board_conflicts import decode_passive_mpn
        assert decode_passive_mpn(mpn, prefix) == expected

    @pytest.mark.parametrize("mpn,prefix", [
        ("CL05B104KO5NNNCC0603KRX7R9BB104C", "C"),
        ("unidentified104K", "C"), ("CL05C470JB5NNNC", "R"),
        ("RC0805FR-0747KL-extra", "R"), ("HPC 9999-220M", "L"),
    ])
    def test_unknown_or_malformed_codes_are_not_decoded(self, mpn, prefix):
        from audit_board_conflicts import decode_passive_mpn
        assert decode_passive_mpn(mpn, prefix) == {}

    def test_description_tolerance_is_not_a_nominal_value(self):
        from audit_board_conflicts import component_conflicts
        for description in ("NPO, +/- 0.1pF", "SMD Inductor 1nH±0.2nH"):
            assert component_conflicts({"ref": "L1", "value": "1nH", "description": description})[0] == []

    def test_same_prefix_different_functional_digits(self):
        from audit_board_conflicts import component_conflicts
        assert component_conflicts({"ref": "U6", "value": "STM32F072CB", "mpn": "STM32F100C4T6B"})[0]
        assert component_conflicts({"ref": "U6", "value": "BQ76940", "mpn": "BQ7694003DBT"})[0] == []
        assert component_conflicts({"ref": "U6", "value": "74LVC1G08", "mpn": "SN74LVC1G08DCKR"})[0] == []

    def test_description_ratings_are_compared_without_changing_the_value(self):
        from audit_board_conflicts import component_conflicts
        comp = {"ref": "C1", "value": "100nF", "mpn": "GRM188R71H104KA01D",
                "description": "100nF 16V X5R 20%"}
        hits, checked = component_conflicts(comp)
        assert checked
        assert {h["spec"] for h in hits} == {"voltage", "dielectric", "tolerance"}
        assert comp["value"] == "100nF"


# ---------------------------------------------------------------------------
# slugify
# ---------------------------------------------------------------------------

class TestSlugify:
    def test_simple(self):
        assert slugify("SparkFun BME280") == "sparkfun-bme280"

    def test_hyphens_preserved(self):
        assert slugify("Bus Pirate 5 REV10A") == "bus-pirate-5-rev10a"

    def test_special_chars(self):
        assert slugify("Adafruit 2.4\" TFT FeatherWing V2") == "adafruit-2-4-tft-featherwing-v2"

    def test_multiple_spaces(self):
        assert slugify("  some   board  ") == "some-board"

    def test_already_slug(self):
        assert slugify("my-board") == "my-board"

    def test_underscores(self):
        assert slugify("Adafruit_SCD-41") == "adafruit-scd-41"


# ---------------------------------------------------------------------------
# parse_boards_md
# ---------------------------------------------------------------------------

class TestParseBoardsMd:
    SAMPLE_MD = textwrap.dedent("""\
        # Reference Boards Registry

        ## All Parseable Boards (3 boards)

        | Board | Org | Repo | Format | Schematic Path | Key Coverage |
        |-------|-----|------|--------|---------------|-------------|
        | SparkFun BME280 | SparkFun | `sparkfun/SparkFun_BME280_Breakout_Board` | eagle | `Hardware/SparkFun_BME280_Breakout.sch` | BME280 I2C/SPI |
        | iCEBreaker | 1BitSquared | `icebreaker-fpga/icebreaker` | kicad7 | `hardware/v1.1a/icebreaker.kicad_sch` | iCE40UP5K FPGA |
        | Adafruit SCD-41 CO2 Sensor | Adafruit | `adafruit/Adafruit-SCD-4x-PCB` | eagle | `Adafruit SCD-41.sch` (407 KB) | NDIR CO2 sensor |
    """)

    def test_parse_count(self, tmp_path):
        md_file = tmp_path / "BOARDS.md"
        md_file.write_text(self.SAMPLE_MD)
        boards = parse_boards_md(md_file)
        assert len(boards) == 3

    def test_parse_eagle_board(self, tmp_path):
        md_file = tmp_path / "BOARDS.md"
        md_file.write_text(self.SAMPLE_MD)
        boards = parse_boards_md(md_file)
        bme = boards["sparkfun-bme280"]
        assert bme["name"] == "SparkFun BME280"
        assert bme["org"] == "SparkFun"
        assert bme["repo"] == "sparkfun/SparkFun_BME280_Breakout_Board"
        assert bme["format"] == "eagle"
        assert bme["schematic_path"] == "Hardware/SparkFun_BME280_Breakout.sch"

    def test_strips_size_annotations(self, tmp_path):
        md_file = tmp_path / "BOARDS.md"
        md_file.write_text(self.SAMPLE_MD)
        boards = parse_boards_md(md_file)
        scd = boards["adafruit-scd-41-co2-sensor"]
        assert scd["schematic_path"] == "Adafruit SCD-41.sch"
        assert "(407 KB)" not in scd["schematic_path"]

    def test_kicad_format(self, tmp_path):
        md_file = tmp_path / "BOARDS.md"
        md_file.write_text(self.SAMPLE_MD)
        boards = parse_boards_md(md_file)
        assert boards["icebreaker"]["format"] == "kicad7"

    def test_explicit_pcb_annotation(self, tmp_path):
        md_file = tmp_path / "BOARDS.md"
        md_file.write_text(self.SAMPLE_MD.replace(
            "`hardware/v1.1a/icebreaker.kicad_sch`",
            "`hardware/v1.1a/icebreaker.kicad_sch` (1 sheet; PCB: `PCB/main board.kicad_pcb`)",
        ))
        board = parse_boards_md(md_file)["icebreaker"]
        assert board["schematic_path"] == "hardware/v1.1a/icebreaker.kicad_sch"
        assert board["pcb_path"] == "PCB/main board.kicad_pcb"


# ---------------------------------------------------------------------------
# Subsystem tags: boundaries, explicit stems and semantic exclusions
# ---------------------------------------------------------------------------

class TestExtractTags:
    @pytest.mark.parametrize("coverage, tag", [
        ("Grove I2C", "robotics"),
        ("ESP32-WROVER", "robotics"),
        ("microvolt signal acquisition", "robotics"),
        ("GNSS RTK rover controller", "robotics"),
        ("DFRobot SEN0609", "robotics"),
        ("DDR3L SDRAM", "rf-sdr"),
        ("SiPM photodetector", "sbc"),
        ("contactless smartcard", "rtc"),
        ("SimonK firmware compatible, GPL-3.0", "bluetooth"),
        ("827mA/389mA configurable, NTC foldback", "bluetooth"),
        ("VESC variant", "drone-uav"),
        ("TLV3201 comparator", "audio"),
        ("MAX9934 current sense amplifiers", "audio"),
        ("LM324 error amplifier", "audio"),
        ("MCP4725 DAC setpoint", "audio"),
        ("ADS1115 ADC/DAC frontend", "audio"),
        ("VCOM calibration", "eurorack"),
        ("stallGuard sensorless homing", "sensors"),
        ("nano quadcopter", "adc-dac"),
        ("StealthChop/SpreadCycle", "adc-dac"),
        ("MPPT buck converter with gate drivers", "inverter"),
        ("UCC21520 gate driver, LLC DC-DC converter", "inverter"),
        ("Li-ion battery management (BQ76940)", "battery-charging"),
        ("SAW filter", "cellular"),
    ])
    def test_false_positives(self, coverage, tag):
        assert tag not in extract_tags(coverage)

    @pytest.mark.parametrize("coverage, tag", [
        ("TMC2209 stepper", "motor-control"),
        ("TMC2660", "motor-control"),
        ("WS2812B", "led-driver"),
        ("SK6812MINI-E", "led-driver"),
        ("IS31FL3741A", "led-driver"),
        ("TPS65150", "power-supply"),
        ("TPS651851", "power-supply"),
        ("TPS65186", "power-supply"),
        ("74LVC245", "level-shifting"),
        ("SN65HVD230", "can-bus"),
        ("FT2232H", "usb"),
        ("CC1352P", "zigbee-thread"),
        ("level shifting", "level-shifting"),
        ("level shifters", "level-shifting"),
        ("level-shifting I/O", "level-shifting"),
        ("energy harvesting", "energy-harvesting"),
        ("LoRaWAN", "lora"),
        ("built-in FLASH datalogging", "data-logging"),
        ("SD logging", "data-logging"),
        ("two relays", "relay"),
        ("dual LDOs", "power-supply"),
        ("optoisolated inputs", "isolation"),
        ("LESD5Z5.0CT1G TVS protection", "esd-protection"),
        ("CNC/robotics", "robotics"),
        ("ROVs and thrusters", "robotics"),
        ("BLE 5 sensor board", "bluetooth"),
        ("WiFi/BLE", "bluetooth"),
        ("WiFi+BLE", "bluetooth"),
        ("Thread/BLE coordinator", "bluetooth"),
        ("BLE, USB", "bluetooth"),
        ("BLE5", "bluetooth"),
        ("audio DAC (TLV320DAC3100)", "audio"),
        ("TLV320AIC3206", "audio"),
        ("Eurorack digital macro oscillator", "audio"),
        ("VCO, VCF, VCA, envelope", "eurorack"),
        ("DRV8316CR motor driver", "inverter"),
        ("3-phase BLDC", "inverter"),
    ])
    def test_deliberate_stems_and_bounded_words(self, coverage, tag):
        assert tag in extract_tags(coverage)

    def test_matching_is_case_insensitive_sorted_and_unique(self):
        assert extract_tags("bLe, BLUETOOTH, ws2812b") == ["bluetooth", "led-driver"]

    def test_explicit_stems_still_require_a_left_boundary(self):
        assert "motor-control" not in extract_tags("NOTMC2209")
        assert "led-driver" not in extract_tags("XWS2812B")

    def test_semantic_overrides(self):
        from board_overrides import TAG_OVERRIDES
        assert TAG_OVERRIDES["axiom-motor-controller"] == ["inverter", "motor-control"]
        # HEEV's phase bridge is a separate board (J111 "Trinamic-Bridge"): no inverter on this one
        assert "inverter" not in TAG_OVERRIDES["heev-motor-controller-2018"]
        assert TAG_OVERRIDES["daq-4ch-16-bit-100ksps"] == ["adc-dac"]
        assert TAG_OVERRIDES["mte-usb-hub"] == ["usb"]


# ---------------------------------------------------------------------------
# normalize_value — resistors
# ---------------------------------------------------------------------------

class TestNormalizeValueResistors:
    def test_plain_number(self):
        assert normalize_value("100", "R1") == "100ohm"

    def test_k_suffix(self):
        assert normalize_value("4.7K", "R3") == "4.7kohm"

    def test_k_lowercase(self):
        assert normalize_value("10k", "R5") == "10kohm"

    def test_mega(self):
        assert normalize_value("1M", "R2") == "1Mohm"

    @pytest.mark.parametrize("value, expected", [
        ("1MEG", "1Mohm"), ("10MEG", "10Mohm"),
        ("1meg", "1Mohm"), ("1Meg", "1Mohm"),
    ])
    def test_spice_mega_suffix(self, value, expected):
        assert normalize_value(value, "R1") == expected

    @pytest.mark.parametrize("ref", ["C1", "L1"])
    @pytest.mark.parametrize("value", ["1MEG", "1meg", "1Meg", "1M"])
    def test_mega_suffix_is_resistor_only(self, ref, value):
        assert normalize_value(value, ref) == value

    def test_embedded_r(self):
        assert normalize_value("4R7", "R1") == "4.7ohm"

    def test_embedded_k(self):
        assert normalize_value("4k7", "R1") == "4.7kohm"

    def test_milliohm(self):
        assert normalize_value("100m", "R1") == "100mohm"

    def test_with_unit_suffix(self):
        assert normalize_value("100ohm", "R1") == "100ohm"

    def test_ferrite_bead(self):
        assert normalize_value("600", "FB1") == "600ohm"


# ---------------------------------------------------------------------------
# normalize_value — capacitors
# ---------------------------------------------------------------------------

class TestNormalizeValueCapacitors:
    def test_100n(self):
        assert normalize_value("100n", "C1") == "100nF"

    def test_0_1u(self):
        assert normalize_value("0.1u", "C2") == "100nF"

    def test_10u(self):
        assert normalize_value("10u", "C3") == "10uF"

    def test_22p(self):
        assert normalize_value("22p", "C4") == "22pF"

    def test_1u(self):
        assert normalize_value("1u", "C5") == "1uF"

    def test_2u2(self):
        assert normalize_value("2u2", "C1") == "2.2uF"


# ---------------------------------------------------------------------------
# normalize_value — inductors
# ---------------------------------------------------------------------------

class TestNormalizeValueInductors:
    def test_10u(self):
        assert normalize_value("10u", "L1") == "10uH"

    def test_2u2(self):
        assert normalize_value("2u2", "L1") == "2.2uH"

    def test_100n(self):
        assert normalize_value("100n", "L1") == "100nH"


# ---------------------------------------------------------------------------
# normalize_value — passthrough
# ---------------------------------------------------------------------------

class TestNormalizeValuePassthrough:
    def test_ic_value(self):
        assert normalize_value("BME280", "U1") == "BME280"

    def test_led(self):
        assert normalize_value("RED", "D1") == "red LED"

    def test_connector(self):
        assert normalize_value("CONN_01X04", "J1") == "CONN_01X04"

    def test_empty_passive_is_dnp(self):
        assert normalize_value("", "R1") == "DNP"

    def test_empty_cap_is_dnp(self):
        assert normalize_value("", "C5") == "DNP"

    def test_empty_ic_stays_empty(self):
        assert normalize_value("", "U1") == ""

    def test_empty_jumper_is_solder_jumper(self):
        assert normalize_value("", "JP3") == "solder jumper"

    def test_unparseable_passive(self):
        assert normalize_value("DNP", "R1") == "DNP"


# ---------------------------------------------------------------------------
# normalize_footprint — KiCad style
# ---------------------------------------------------------------------------

class TestNormalizeFootprintKicad:
    def test_resistor_0402(self):
        assert normalize_footprint("R_0402_1005Metric", "R1") == "0402"

    def test_capacitor_0805(self):
        assert normalize_footprint("C_0805_2012Metric", "C1") == "0805"

    def test_inductor_1206(self):
        assert normalize_footprint("L_1206_3216Metric", "L1") == "1206"

    def test_soic8(self):
        assert normalize_footprint("SOIC-8_3.9x4.9mm_P1.27mm", "U1") == "SOIC-8"

    def test_qfn48(self):
        assert normalize_footprint("QFN-48_7x7mm_P0.5mm", "U1") == "QFN-48"

    def test_sot23(self):
        assert normalize_footprint("SOT-23", "Q1") == "SOT-23"


# ---------------------------------------------------------------------------
# normalize_footprint — Eagle style
# ---------------------------------------------------------------------------

class TestNormalizeFootprintEagle:
    def test_0603_cap(self):
        assert normalize_footprint("0603-CAP", "C1") == "0603"

    def test_0603_res(self):
        assert normalize_footprint("0603-RES", "R1") == "0603"

    def test_0402_cap(self):
        assert normalize_footprint("0402-CAP", "C1") == "0402"

    def test_1206_res(self):
        assert normalize_footprint("1206-RES", "R1") == "1206"

    def test_jumper_pad_3(self):
        assert normalize_footprint("PAD-JUMPER-3-3OF3_NC_BY_TRACE_YES_SILK_FULL_BOX") == "SJ-3"

    def test_jumper_pad_2(self):
        assert normalize_footprint("PAD-JUMPER-2-NC_BY_TRACE_YES_SILK") == "SJ-2"


# ---------------------------------------------------------------------------
# normalize_footprint — edge cases
# ---------------------------------------------------------------------------

class TestNormalizeFootprintEdgeCases:
    def test_empty(self):
        assert normalize_footprint("", "R1") == ""

    def test_already_short(self):
        assert normalize_footprint("BME280", "U1") == "BME280"

    def test_ic_package_no_dimensions(self):
        assert normalize_footprint("BME280_LGA") == "BME280_LGA"


# ---------------------------------------------------------------------------
# Junk part filtering
# ---------------------------------------------------------------------------

class TestJunkFiltering:
    """Test _is_junk_part via import from eagle parser."""

    @pytest.fixture(autouse=True)
    def setup(self):

        from parsers.eagle import _is_junk_part
        self._is_junk = _is_junk_part

    def test_sparkfun_aesthetics_is_junk(self):
        assert self._is_junk("LOGO1", "SparkFun-Aesthetics")

    def test_frame_ref_is_junk(self):
        assert self._is_junk("FRAME1", "some-library")

    def test_fiducial_ref_is_junk(self):
        assert self._is_junk("FID2", "some-library")

    def test_standoff_ref_is_junk(self):
        assert self._is_junk("STANDOFF4", "some-library")

    def test_logo_ref_is_junk(self):
        assert self._is_junk("LOGO3", "some-library")

    def test_bom_exclude_is_junk(self):
        assert self._is_junk("MH1", "microbuilder", bom_attr="EXCLUDE")

    def test_real_part_not_junk(self):
        assert not self._is_junk("U1", "SparkFun-ICs")

    def test_resistor_not_junk(self):
        assert not self._is_junk("R1", "SparkFun-Resistors")

    def test_connector_not_junk(self):
        assert not self._is_junk("JP1", "SparkFun-Connectors")

    def test_logo_deviceset_is_junk(self):
        assert self._is_junk("U$2", "some-library", "LOGO-SFE")

    def test_passer_deviceset_is_junk(self):
        assert self._is_junk("X1", "some-library", "PASSER-04")

    def test_pad_deviceset_is_junk(self):
        assert self._is_junk("U$3", "some-library", "PAD")

    def test_pad_with_size_is_junk(self):
        assert self._is_junk("REF1", "some-library", "PAD-0.6-1.1")

    def test_pad_jumper_not_junk(self):
        assert not self._is_junk("SJ1", "some-library", "PAD-JUMPER-3-3OF3")

    def test_dollar_ref_prefix(self):
        """U$2 style refs should strip $ properly."""
        assert self._is_junk("LOGO$1", "some-library")


# ---------------------------------------------------------------------------
# normalize_value — leading dot
# ---------------------------------------------------------------------------

class TestNormalizeValueLeadingDot:
    def test_dot_1u_cap(self):
        assert normalize_value(".1u", "C1") == "100nF"

    def test_dot_22u_cap(self):
        assert normalize_value(".22u", "C1") == "220nF"

    def test_dot_11_resistor(self):
        assert normalize_value(".11", "R1") == "110mohm"

    def test_dot_01u_cap(self):
        assert normalize_value(".01u", "C1") == "10nF"


# ---------------------------------------------------------------------------
# extract_inline_specs
# ---------------------------------------------------------------------------

class TestExtractInlineSpecs:
    @pytest.mark.parametrize("magnitude, expected", [
        ("1000", "1nF"), ("3900", "3.9nF"), ("2200", "2.2nF"), ("4700", "4.7nF"),
        ("1206", "1.206nF"),
    ])
    def test_four_digit_capacitance(self, magnitude, expected):
        value, specs = extract_inline_specs(f"{magnitude} pF 50V 0402")
        assert value == f"{magnitude} pF"
        assert specs == {"voltage": "50V"}
        assert normalize_value(value, "C1") == expected

    @pytest.mark.parametrize("package", ["01005", "0201", "0402", "0603", "0805", "1206", "1210"])
    @pytest.mark.parametrize("template", ["100nF {}", "{} 100nF"])
    def test_embedded_package(self, package, template):
        assert extract_inline_specs(template.format(package)) == ("100nF", {})

    def test_voltage_space(self):
        val, specs = extract_inline_specs("1uF 60V")
        assert val == "1uF"
        assert specs == {"voltage": "60V"}

    def test_voltage_slash(self):
        val, specs = extract_inline_specs("100n/50V")
        assert val == "100n"
        assert specs == {"voltage": "50V"}

    def test_tolerance(self):
        val, specs = extract_inline_specs("75K 1%")
        assert val == "75K"
        assert specs == {"tolerance": "1%"}

    def test_european_voltage(self):
        val, specs = extract_inline_specs("100n/6V3")
        assert val == "100n"
        assert specs == {"voltage": "6.3V"}

    def test_no_specs(self):
        val, specs = extract_inline_specs("100n")
        assert val == "100n"
        assert specs == {}

    def test_voltage_and_tolerance(self):
        val, specs = extract_inline_specs("100n 25V 5%")
        assert val == "100n"
        assert specs == {"voltage": "25V", "tolerance": "5%"}

    def test_empty(self):
        val, specs = extract_inline_specs("")
        assert val == ""
        assert specs == {}


# ---------------------------------------------------------------------------
# normalize_connector_value
# ---------------------------------------------------------------------------

class TestNormalizeConnectorValue:
    def test_m06(self):
        assert normalize_connector_value("M06", "1X06", "JP1") == "1x6 header"

    def test_m04(self):
        assert normalize_connector_value("M04", "1X04", "JP2") == "1x4 header"

    def test_ma08(self):
        assert normalize_connector_value("MA08-1", "MA08-1", "JP1") == "1x8 header"

    def test_from_footprint(self):
        """I2C_STANDARD gets pin count from footprint."""
        assert normalize_connector_value("I2C_STANDARD", "1X04_NO_SILK", "JP1") == "1x4 header"

    def test_conn_pattern(self):
        assert normalize_connector_value("CONN_01X04", "CONN_01X04", "J1") == "1x4 header"

    def test_2x_header(self):
        assert normalize_connector_value("PINHD-2X3", "2X03", "JP1") == "2x3 header"

    def test_usb_preserved(self):
        assert normalize_connector_value("USB-MICRO-B", "USB-MICRO-B", "J1") == "USB-MICRO-B"

    def test_barrel_jack_preserved(self):
        assert normalize_connector_value("BARREL_JACK", "BARREL_JACK", "J1") == "BARREL_JACK"

    def test_non_connector_ref(self):
        """Non-connector refs should pass through."""
        assert normalize_connector_value("BME280", "BME280_LGA", "U1") == "BME280"

    def test_solder_jumper_not_connector(self):
        assert normalize_connector_value("EN I2C PULL", "SJ-3", "SJ1") == "EN I2C PULL"


# ---------------------------------------------------------------------------
# normalize_footprint — Adafruit/Electrolama/Watterott patterns
# ---------------------------------------------------------------------------

class TestNormalizeFootprintNewPatterns:
    def test_adafruit_no_suffix(self):
        assert normalize_footprint("0603-NO", "C1") == "0603"

    def test_adafruit_no_suffix_0805(self):
        assert normalize_footprint("0805-NO", "R1") == "0805"

    def test_adafruit_underscore_prefix(self):
        assert normalize_footprint("_0805MP", "C1") == "0805"

    def test_electrolama_pkg(self):
        assert normalize_footprint("_PKG_C_0402", "C1") == "0402"

    def test_electrolama_pkg_no_underscore(self):
        assert normalize_footprint("PKG_R_0603", "R1") == "0603"

    def test_watterott_c_prefix(self):
        assert normalize_footprint("C0402", "C1") == "0402"

    def test_watterott_r_prefix(self):
        assert normalize_footprint("R0603", "R1") == "0603"

    def test_watterott_m_prefix(self):
        assert normalize_footprint("M0805", "R1") == "0805"

    def test_generalized_suffix(self):
        """0402-ARD and similar suffixed patterns."""
        assert normalize_footprint("0402-ARD", "C1") == "0402"


# ---------------------------------------------------------------------------
# KiCad Pin Names (P1)
# ---------------------------------------------------------------------------

class TestKicadPinNames:
    """Test pinfunction-based net pin naming in KiCad parser."""

    @pytest.fixture(autouse=True)
    def setup(self):

        from parsers.kicad import _parse_sexpr, _extract_nets, _find_all
        self._parse_sexpr = _parse_sexpr
        self._extract_nets = _extract_nets

    def _make_pcb(self, footprint_bodies: str) -> list:
        text = f'(kicad_pcb (net 1 "VCC") (net 2 "GND") {footprint_bodies})'
        tree = self._parse_sexpr(text)
        return tree[0]

    def test_pinfunction_used(self):
        """Pads with pinfunction should use it instead of pad number."""
        pcb = self._make_pcb('''
            (footprint "Package_SO:SOIC-8"
                (property "Reference" "U1")
                (pad "1" smd rect (net 1 "VCC") (pinfunction "VCC"))
                (pad "4" smd rect (net 2 "GND") (pinfunction "GND"))
            )
            (footprint "Resistor_SMD:R_0402"
                (property "Reference" "R1")
                (pad "1" smd rect (net 1 "VCC"))
                (pad "2" smd rect (net 2 "GND"))
            )
        ''')
        nets = self._extract_nets(pcb, {"U1", "R1"})
        all_pins = {pin for n in nets for pin in n.pins}
        assert "U1.VCC" in all_pins
        assert "U1.GND" in all_pins
        assert "U1.1" not in all_pins

    def test_fallback_to_pad_number(self):
        """Pads without pinfunction should use pad number."""
        pcb = self._make_pcb('''
            (footprint "Resistor_SMD:R_0402"
                (property "Reference" "R1")
                (pad "1" smd rect (net 1 "VCC"))
                (pad "2" smd rect (net 2 "GND"))
            )
            (footprint "Resistor_SMD:R_0402"
                (property "Reference" "R2")
                (pad "1" smd rect (net 1 "VCC"))
                (pad "2" smd rect (net 2 "GND"))
            )
        ''')
        nets = self._extract_nets(pcb, {"R1", "R2"})
        all_pins = {pin for n in nets for pin in n.pins}
        assert "R1.1" in all_pins
        assert "R1.2" in all_pins

    def test_duplicate_pinfunction_disambiguated(self):
        """Duplicate pinfunction labels get @pad_num suffix."""
        pcb = self._make_pcb('''
            (footprint "Package_SO:SOIC-8"
                (property "Reference" "U1")
                (pad "1" smd rect (net 1 "VCC") (pinfunction "VCC"))
                (pad "8" smd rect (net 1 "VCC") (pinfunction "VCC"))
                (pad "4" smd rect (net 2 "GND") (pinfunction "GND"))
            )
            (footprint "Resistor_SMD:R_0402"
                (property "Reference" "R1")
                (pad "1" smd rect (net 1 "VCC"))
                (pad "2" smd rect (net 2 "GND"))
            )
        ''')
        nets = self._extract_nets(pcb, {"U1", "R1"})
        all_pins = {pin for n in nets for pin in n.pins}
        assert "U1.VCC@1" in all_pins
        assert "U1.VCC@8" in all_pins
        assert "U1.GND" in all_pins


# ---------------------------------------------------------------------------
# Eagle Multi-Gate (P2/P3)
# ---------------------------------------------------------------------------

class TestEagleMultiGate:
    """Test gate-qualified pin names for multi-gate Eagle parts."""

    def _make_nets_xml(self, pinrefs: list[tuple[str, str, str, str]]) -> str:
        """Build minimal Eagle XML with nets containing pinrefs.

        pinrefs: list of (net_name, part, gate, pin) tuples.
        """
        import xml.etree.ElementTree as ET
        root = ET.Element("eagle")
        drawing = ET.SubElement(root, "drawing")
        schematic = ET.SubElement(drawing, "schematic")
        sheets = ET.SubElement(schematic, "sheets")
        sheet = ET.SubElement(sheets, "sheet")
        nets_elem = ET.SubElement(sheet, "nets")

        # Group pinrefs by net name
        net_groups: dict[str, list] = {}
        for net_name, part, gate, pin in pinrefs:
            net_groups.setdefault(net_name, []).append((part, gate, pin))

        for net_name, pins in net_groups.items():
            net = ET.SubElement(nets_elem, "net", name=net_name)
            segment = ET.SubElement(net, "segment")
            for part, gate, pin in pins:
                ET.SubElement(segment, "pinref", part=part, gate=gate, pin=pin)

        return ET.tostring(root, encoding="unicode")

    def test_multi_gate_qualified(self):
        """Multi-gate parts should have gate-qualified pin names."""
        import xml.etree.ElementTree as ET

        xml_str = self._make_nets_xml([
            ("NET1", "R15", "G$1", "1"),
            ("NET2", "R15", "G$2", "1"),
        ])
        root = ET.fromstring(xml_str)
        part_names = {"R15"}

        # Replicate the two-pass logic from eagle.py
        part_gates: dict[str, set[str]] = {}
        for net_elem in root.iter("net"):
            for pinref in net_elem.iter("pinref"):
                part = pinref.get("part", "")
                gate = pinref.get("gate", "")
                if part in part_names and gate:
                    part_gates.setdefault(part, set()).add(gate)

        multi_gate_parts = {p for p, gates in part_gates.items() if len(gates) > 1}
        assert "R15" in multi_gate_parts

        merged_pins: dict[str, set[str]] = {}
        for net_elem in root.iter("net"):
            net_name = net_elem.get("name", "")
            for pinref in net_elem.iter("pinref"):
                part = pinref.get("part", "")
                pin = pinref.get("pin", "")
                gate = pinref.get("gate", "")
                if part in part_names:
                    if part in multi_gate_parts and gate:
                        pin_str = f"{part}.{gate}.{pin}"
                    else:
                        pin_str = f"{part}.{pin}"
                    merged_pins.setdefault(net_name, set()).add(pin_str)

        assert "R15.G$1.1" in merged_pins["NET1"]
        assert "R15.G$2.1" in merged_pins["NET2"]

    def test_single_gate_unqualified(self):
        """Single-gate parts should NOT have gate-qualified pin names."""
        import xml.etree.ElementTree as ET

        xml_str = self._make_nets_xml([
            ("NET1", "R1", "G$1", "1"),
            ("NET2", "R1", "G$1", "2"),
        ])
        root = ET.fromstring(xml_str)
        part_names = {"R1"}

        part_gates: dict[str, set[str]] = {}
        for net_elem in root.iter("net"):
            for pinref in net_elem.iter("pinref"):
                part = pinref.get("part", "")
                gate = pinref.get("gate", "")
                if part in part_names and gate:
                    part_gates.setdefault(part, set()).add(gate)

        multi_gate_parts = {p for p, gates in part_gates.items() if len(gates) > 1}
        assert "R1" not in multi_gate_parts

        merged_pins: dict[str, set[str]] = {}
        for net_elem in root.iter("net"):
            net_name = net_elem.get("name", "")
            for pinref in net_elem.iter("pinref"):
                part = pinref.get("part", "")
                pin = pinref.get("pin", "")
                gate = pinref.get("gate", "")
                if part in part_names:
                    if part in multi_gate_parts and gate:
                        pin_str = f"{part}.{gate}.{pin}"
                    else:
                        pin_str = f"{part}.{pin}"
                    merged_pins.setdefault(net_name, set()).add(pin_str)

        assert "R1.1" in merged_pins["NET1"]
        assert "R1.2" in merged_pins["NET2"]


# ---------------------------------------------------------------------------
# Decoupling Proximity (P5)
# ---------------------------------------------------------------------------

class TestDecouplingProximity:
    """Test position-based decoupling cap annotation."""

    @pytest.fixture(autouse=True)
    def setup(self):

        from parse_boards import (
            annotate_circuit_roles, Component, Net, Position,
        )
        self.annotate = annotate_circuit_roles
        self.Component = Component
        self.Net = Net
        self.Position = Position

    def test_nearby_ic_included(self):
        """IC within 10mm should appear in decouples annotation."""
        cap = self.Component(ref="C1", value="100nF", footprint="0402")
        ic_near = self.Component(ref="U1", value="STM32", footprint="QFN-48")
        ic_far = self.Component(ref="U2", value="ESP32", footprint="QFN-48")

        nets = [
            self.Net(name="3.3V", pins=["C1.1", "U1.VCC", "U2.VCC"]),
            self.Net(name="GND", pins=["C1.2", "U1.GND", "U2.GND"]),
        ]
        positions = [
            self.Position(ref="C1", x=10.0, y=10.0),
            self.Position(ref="U1", x=12.0, y=10.0),   # 2mm away
            self.Position(ref="U2", x=100.0, y=100.0),  # ~127mm away
        ]

        self.annotate([cap, ic_near, ic_far], nets, positions)
        assert cap.attributes.get("decouples") == "U1"

    def test_far_ic_excluded(self):
        """IC >15mm away should NOT appear in decouples annotation."""
        cap = self.Component(ref="C1", value="100nF", footprint="0402")
        ic_far = self.Component(ref="U1", value="STM32", footprint="QFN-48")

        nets = [
            self.Net(name="3.3V", pins=["C1.1", "U1.VCC"]),
            self.Net(name="GND", pins=["C1.2", "U1.GND"]),
        ]
        positions = [
            self.Position(ref="C1", x=10.0, y=10.0),
            self.Position(ref="U1", x=100.0, y=100.0),
        ]

        self.annotate([cap, ic_far], nets, positions)
        # IC is ~127mm away — beyond 15mm threshold, no annotation
        assert "decouples" not in cap.attributes

    def test_no_positions_single_ic(self):
        """Without position data and single IC, decouples should annotate it."""
        cap = self.Component(ref="C1", value="100nF", footprint="0402")
        ic = self.Component(ref="U1", value="IC1", footprint="QFN")

        nets = [
            self.Net(name="3.3V", pins=["C1.1", "U1.VCC"]),
            self.Net(name="GND", pins=["C1.2", "U1.GND"]),
        ]

        self.annotate([cap, ic], nets)
        assert cap.attributes.get("decouples") == "U1"

    def test_no_positions_multi_ic_skipped(self):
        """Without position data and multiple ICs, no annotation (ambiguous)."""
        cap = self.Component(ref="C1", value="100nF", footprint="0402")
        ics = [self.Component(ref=f"U{i}", value=f"IC{i}", footprint="QFN")
               for i in range(1, 6)]

        nets = [
            self.Net(name="3.3V", pins=["C1.1"] + [f"U{i}.VCC" for i in range(1, 6)]),
            self.Net(name="GND", pins=["C1.2"] + [f"U{i}.GND" for i in range(1, 6)]),
        ]

        self.annotate([cap] + ics, nets)
        assert "decouples" not in cap.attributes


# ---------------------------------------------------------------------------
# _decode_mpn_value — new MPN patterns (P6)
# ---------------------------------------------------------------------------

class TestDecodeMpnValue:
    @pytest.fixture(autouse=True)
    def setup(self):

        from parse_boards import _decode_mpn_value
        self.decode = _decode_mpn_value

    def test_vkmd_polymer(self):
        """VKMD1451H221MV → 220uF."""
        assert self.decode("VKMD1451H221MV", "C") == "220uF"

    def test_eeefk_electrolytic(self):
        """EEEFK1H470P → 47uF."""
        assert self.decode("EEEFK1H470P", "C") == "47uF"

    def test_50svpf_polymer(self):
        """50SVPF18M → 18uF."""
        assert self.decode("50SVPF18M", "C") == "18uF"

    def test_dr73_inductor(self):
        """DR73-100-R → 10uH."""
        assert self.decode("DR73-100-R", "L") == "10uH"

    def test_makk2520h_inductor(self):
        assert self.decode("MAKK2520H100M", "L") == "10uH"
        assert normalize_value("MAKK2520H100M", "L1") == "10uH"
        assert self.decode("MAKK2520H100M", "C") is None
        assert self.decode("MAKK9999H100M", "L") is None
        assert self.decode("MAKK2520H100M-extra", "L") is None

    def test_1206l_fuse(self):
        """1206L012THR → 120mA PTC."""
        assert self.decode("1206L012THR", "F") == "120mA PTC"

    def test_current_sense_r003(self):
        """KRL3216T4-M-R003-F-T1 → 3mohm."""
        assert self.decode("KRL3216T4-M-R003-F-T1", "R") == "3mohm"

    def test_current_sense_r004(self):
        """KRL3216T4-M-R004-F-T1 → 4mohm."""
        assert self.decode("KRL3216T4-M-R004-F-T1", "R") == "4mohm"


# ---------------------------------------------------------------------------
# Value Cleanup (P7)
# ---------------------------------------------------------------------------

class TestDimensionAttributes:
    @pytest.mark.parametrize("unit", ["mm", "cm", "m", "mil", "in", "inch", "um", "µm"])
    def test_unit_only_height_is_dropped(self, unit):
        from parsers.common import build_attributes
        assert build_attributes({"HEIGHT": f" {unit} ", "MPN": "SJ-3524-SMT-TR"}) == {
            "mpn": "SJ-3524-SMT-TR",
        }

    @pytest.mark.parametrize("height", ["1mm", "0.5mm", "1.20 mm", "2.5"])
    def test_numeric_height_is_preserved(self, height):
        from parsers.common import build_attributes
        assert build_attributes({"HEIGHT": height}) == {"height": height}

    def test_lcsc_number_in_mpn_field_is_an_lcsc_number(self):
        # The Daikin S21 adapter's MPN fields hold LCSC numbers (C5137770, C25744)
        from parsers.common import build_attributes
        assert build_attributes({"MPN": "C5137770"}) == {"lcsc": "C5137770"}
        assert build_attributes({"MPN": "CL10A225KP8NNNC"}) == {"mpn": "CL10A225KP8NNNC"}


class TestKicadStringEscapes:
    """KiCad writes a line break in a quoted field as \\r or \\n: CANberry's DigiKey numbers ended
    in the two characters "\\r", and CM5 Minima's RJ45 description held "\\n" and indents."""

    def test_escapes_are_read_as_characters(self):
        from parsers.kicad import _parse_sexpr
        tree = _parse_sexpr(r'(property "DigiKey" "1276-1000-1-ND\r" "a\"b\\c\td")')
        assert tree == [["property", "DigiKey", "1276-1000-1-ND\r", 'a"b\\c\td']]

    def test_fields_become_one_line(self):
        from parsers.common import build_attributes
        attrs = build_attributes({
            "DigiKey": "1276-1000-1-ND\r",
            "Description": "\n      \n  1 Port RJ45\n   AutoMDIX\n   \n",
        })
        assert attrs["digikey"] == "1276-1000-1-ND"
        assert attrs["description"] == "1 Port RJ45 AutoMDIX"

    def test_reused_sheet_keeps_every_copy(self, tmp_path):
        """A sheet placed twice repeats its symbols' uuids, each copy with its own reference: keyed
        by uuid alone only the first copy's parts were kept (OpenESC kept 1 of its 4 MCUs)."""
        from parsers.kicad import parse_schematic
        sheets = "".join(
            f'(sheet (at 0 0) (uuid "s{n}") (property "Sheetname" "ch{n}") (property "Sheetfile" "ch.kicad_sch"))'
            for n in (1, 2))
        (tmp_path / "root.kicad_sch").write_text(
            f'(kicad_sch (version 20231120) (uuid "root") (lib_symbols) {sheets})', encoding="utf-8")
        (tmp_path / "ch.kicad_sch").write_text(
            '(kicad_sch (version 20231120) (uuid "ch") (lib_symbols)'
            ' (symbol (lib_id "Device:R") (uuid "r") (property "Reference" "R?") (property "Value" "10k")'
            ' (property "Footprint" "Resistor_SMD:R_0603_1608Metric")'
            ' (instances (project "p" (path "/root/s1" (reference "R1") (unit 1))'
            ' (path "/root/s2" (reference "R2") (unit 1))))))', encoding="utf-8")
        parts, _ = parse_schematic(tmp_path / "root.kicad_sch")
        assert sorted(c.ref for c in parts) == ["R1", "R2"]

    def test_kicad6_reused_sheet_takes_references_from_symbol_instances(self, tmp_path):
        """KiCad 6 keeps each copy's reference in the root's symbol_instances, not in the symbol: the
        10BASE-T1L switch's PHY sheet, placed 7 times, kept 321 of its 777 parts."""
        from parsers.kicad import parse_schematic
        sheets = "".join(
            f'(sheet (at 0 0) (uuid "s{n}") (property "Sheet name" "ch{n}") (property "Sheet file" "ch.kicad_sch"))'
            for n in (1, 2))
        (tmp_path / "root.kicad_sch").write_text(
            f'(kicad_sch (version 20211123) (uuid "root") (lib_symbols) {sheets}'
            ' (symbol_instances (path "/s1/r" (reference "R1") (unit 1))'
            ' (path "/s2/r" (reference "R2") (unit 1))))', encoding="utf-8")
        (tmp_path / "ch.kicad_sch").write_text(
            '(kicad_sch (version 20211123) (uuid "ch") (lib_symbols)'
            ' (symbol (lib_id "Device:R") (uuid "r") (property "Reference" "R1") (property "Value" "10k")'
            ' (property "Footprint" "Resistor_SMD:R_0603_1608Metric")))', encoding="utf-8")
        parts, _ = parse_schematic(tmp_path / "root.kicad_sch")
        assert sorted(c.ref for c in parts) == ["R1", "R2"]

    def test_library_only_footprint_is_no_footprint(self, tmp_path):
        """EasyEDA Pro exports give frame and shield symbols "ProPrj_x-easyedapro:" and no footprint
        name: Keycard's nine "Sort_Symbol" frames and the Wio LR1121's "RF Shielding" aren't parts."""
        from parsers.kicad import parse_schematic
        symbols = "".join(
            f'(symbol (lib_id "L:{ref}") (uuid "{ref}") (property "Reference" "{ref}")'
            f' (property "Value" "{value}") (property "Footprint" "{fp}"))'
            for ref, value, fp in [("U1", "Sort_Symbol", "ProPrj_Seg-easyedapro:"),
                                   ("U2", "STM32H573VIT6", "ProPrj_Seg-easyedapro:LQFP-100")])
        (tmp_path / "root.kicad_sch").write_text(
            f'(kicad_sch (version 20231120) (uuid "root") (lib_symbols) {symbols})', encoding="utf-8")
        parts, _ = parse_schematic(tmp_path / "root.kicad_sch")
        assert [c.ref for c in parts] == ["U2"]

    def test_registered_boards_hold_no_escapes(self):
        import yaml
        boards = Path(__file__).resolve().parent.parent / "data" / "boards"
        for slug in ("canberry", "covg-daq-v2", "cm5-minima-rev2", "open-echo-sonar"):
            path = boards / f"{slug}.yaml"
            if path.exists():
                text = path.read_text(encoding="utf-8")
                assert "\\r" not in text and "\\n" not in text, slug
                yaml.safe_load(text)


class TestValueCleanup:
    def test_backslash_n(self):
        """Literal backslash-n should be removed."""
        assert normalize_value("100\\n", "R1") == "100ohm"

    def test_package_suffix(self):
        """Trailing package suffix should be stripped."""
        assert normalize_value("10k R0402", "R1") == "10kohm"

    def test_parenthetical_package(self):
        """Parenthetical package should be stripped."""
        # DW01+G(SOT23-6) is an IC — passes through unchanged
        assert normalize_value("DW01+G(SOT23-6)", "U1") == "DW01+G"

    def test_kicad_naming_convention_cap(self):
        """C_100n_0402 → 100nF."""
        assert normalize_value("C_100n_0402", "C1") == "100nF"

    def test_kicad_naming_convention_res(self):
        """R_10k_0603 → 10kohm."""
        assert normalize_value("R_10k_0603", "R1") == "10kohm"

    def test_kicad_naming_convention_inductor(self):
        """L_1u_5.5A_Bourns-SRP3212A → 1uH."""
        assert normalize_value("L_1u_5.5A_Bourns-SRP3212A", "L1") == "1uH"

    def test_kicad_naming_convention_zero_ohm(self):
        """R_0R_1206 → 0ohm."""
        assert normalize_value("R_0R_1206", "R1") == "0ohm"

    def test_solder_jumper_nc(self):
        """Eagle JUMPER-SMT_2_NC_TRACE → solder jumper (NC)."""
        assert normalize_value("JUMPER-SMT_2_NC_TRACE", "SJ1") == "solder jumper (NC)"

    def test_solder_jumper_no(self):
        """Eagle JUMPER-SMT_2_NO → solder jumper (NO)."""
        assert normalize_value("JUMPER-SMT_2_NO", "SJ1") == "solder jumper (NO)"

    def test_solderjumper_bare(self):
        """SOLDERJUMPER → solder jumper."""
        assert normalize_value("SOLDERJUMPER", "SJ1") == "solder jumper"

    def test_diode_symbol_schottky(self):
        """D_Schottky → schottky."""
        assert normalize_value("D_Schottky", "D1") == "schottky"

    def test_filter_symbol(self):
        """Filter_EMI_CommonMode → common mode filter."""
        assert normalize_value("Filter_EMI_CommonMode", "FL1") == "common mode filter"

    def test_power_rating_extraction(self):
        """Power rating should be extracted from inline specs."""
        val, specs = extract_inline_specs("100 2W")
        assert val == "100"
        assert specs.get("power") == "2W"

    def test_fractional_power(self):
        val, specs = extract_inline_specs("10k 1/4W")
        assert val == "10k"
        assert specs.get("power") == "1/4W"

    def test_testpoint_symbol(self):
        """TESTPOINT → test point."""
        assert normalize_value("TESTPOINT", "TP1") == "test point"

    def test_tp_symbol(self):
        """TP → test point."""
        assert normalize_value("TP", "D+1") == "test point"

    def test_sw_push_symbol(self):
        """SW_Push → tactile switch."""
        assert normalize_value("SW_Push", "SW1") == "tactile switch"

    def test_mounting_hole_variants(self):
        """MountingHole and HOLE_ variants → mounting hole."""
        assert normalize_value("MountingHole", "H1") == "mounting hole"
        assert normalize_value("MountingHole_Pad", "H1") == "mounting hole"
        assert normalize_value("HOLE_3.2mm", "H1") == "mounting hole"

    def test_european_notation(self):
        """100E → 100ohm, 330E → 330ohm, 4E7 → 4.7ohm."""
        assert normalize_value("100E", "R1") == "100ohm"
        assert normalize_value("330E", "R1") == "330ohm"
        assert normalize_value("4E7", "R1") == "4.7ohm"

    def test_u1_cap_notation(self):
        """u1 → 100nF (shorthand for 0.1uF)."""
        assert normalize_value("u1", "C1") == "100nF"

    def test_led_color_footprint(self):
        """BLUE-0603 → blue LED."""
        assert normalize_value("BLUE-0603", "D1") == "blue LED"

    def test_ic_package_suffix(self):
        """IC value with _UQFN suffix should be stripped."""
        assert normalize_value("TXB0104_UQFN", "U1") == "TXB0104"
        assert normalize_value("MCP23017T-E_QFN", "U1") == "MCP23017T-E"
        assert normalize_value("AP62301_TSOT", "U1") == "AP62301"

    def test_pkl_jumper(self):
        """pkl_jumper → solder jumper."""
        assert normalize_value("pkl_jumper", "SJ1") == "solder jumper"

    def test_oscillator_value(self):
        """25MHz for U ref → 25MHz oscillator."""
        assert normalize_value("25MHz", "U1") == "25MHz oscillator"

    def test_crystal_24m(self):
        """24M for Y ref → 24MHz."""
        assert normalize_value("24M", "Y1") == "24MHz"

    def test_trailing_comma(self):
        """600R, → 600ohm (trailing comma stripped)."""
        assert normalize_value("600R,", "R1") == "600ohm"

    def test_stemma_i2c(self):
        """STEMMA_I2C → STEMMA QT."""
        assert normalize_value("STEMMA_I2C", "CONN1") == "STEMMA QT"

    def test_qwiic(self):
        """QWIIC_RIGHT_ANGLE → Qwiic connector."""
        assert normalize_value("QWIIC_RIGHT_ANGLE", "J1") == "Qwiic connector"

    def test_reflowable_battery(self):
        """RELOWABLE_BATTERY → reflowable battery."""
        assert normalize_value("RELOWABLE_BATTERY", "BT1") == "reflowable battery"

    def test_ldo_voltage(self):
        """LDO_2V5 → 2.5V LDO."""
        assert normalize_value("LDO_2V5", "U1") == "2.5V LDO"

    def test_type_c_mpn(self):
        """TYPE-C-31-M-12 → USB-C."""
        assert normalize_value("TYPE-C-31-M-12", "J1") == "USB-C"

    def test_ferritebead_camelcase(self):
        """FerriteBead → ferrite bead."""
        assert normalize_value("FerriteBead", "FB1") == "ferrite bead"

    def test_fuse_symbol(self):
        """Fuse → fuse."""
        assert normalize_value("Fuse", "F1") == "fuse"

    def test_fuse_with_rating(self):
        """F_7A_1206 → 7A fuse."""
        assert normalize_value("F_7A_1206", "F1") == "7A fuse"

    def test_test_hyphen_point(self):
        """TEST-POINT → test point."""
        assert normalize_value("TEST-POINT", "TP1") == "test point"

    def test_rf_shield(self):
        """RF_SHIELD_FRAME → RF shield."""
        assert normalize_value("RF_SHIELD_FRAME", "SH1") == "RF shield"

    def test_mh_mounting_hole(self):
        """MH → mounting hole."""
        assert normalize_value("MH", "H1") == "mounting hole"

    def test_switch_bare(self):
        """SWITCH → switch."""
        assert normalize_value("SWITCH", "SW1") == "switch"

    def test_tilde_solder_jumper(self):
        """~ for SJ ref → solder jumper."""
        assert normalize_value("~", "SJ1") == "solder jumper"

    def test_tilde_mounting_hole(self):
        """~ for H ref → mounting hole."""
        assert normalize_value("~", "H1") == "mounting hole"

    def test_tilde_test_point(self):
        """~ for TP ref → test point."""
        assert normalize_value("~", "TP1") == "test point"

    def test_tilde_other_ref(self):
        """~ for generic ref → empty string."""
        assert normalize_value("~", "U1") == ""

    def test_nc_normalized(self):
        """nc → NC (case-normalized)."""
        assert normalize_value("nc", "R1") == "NC"
        assert normalize_value("NC", "C1") == "NC"

    def test_tp_short_open(self):
        """TP_SHORT / TP_OPEN → test point."""
        assert normalize_value("TP_SHORT", "TP1") == "test point"
        assert normalize_value("TP_OPEN", "TP2") == "test point"

    def test_na_parts_are_not_assembled(self):
        """Olimex's NA(...) is "not assembled" with the value the part would have; it was read as a
        fitted part (NA(47uF C0805) became a 47uF cap). It is a do-not-fit marker like DNP."""
        from parse_boards import is_junk_value
        for raw, ref in [("NA(47uF C0805)", "C1"), ("NA(10k R0402)", "R1"), ("NA(RCLAMP0524P(SLP2510P8))", "U1"),
                         ("NA(600R UPZ2012E-601-2R0TF)", "L5"), ("NA(47uF/6.3V/20%/X5R/C0805)", "C9")]:
            assert normalize_value(raw, ref) == "NA"
            assert is_junk_value(normalize_value(raw, ref))
        assert normalize_value("NAU7802", "U1") == "NAU7802"

    def test_active_low_in_value(self):
        """~{RESET} in value → nRESET."""
        assert normalize_value("~{RESET}", "U1") == "nRESET"

    def test_bare_color_led(self):
        """Bare color names on D/LED refs → 'color LED'."""
        assert normalize_value("RED", "D1") == "red LED"
        assert normalize_value("GREEN", "LED1") == "green LED"
        assert normalize_value("BLUE", "D3") == "blue LED"

    def test_color_abbreviation_led(self):
        """Color abbreviations on D/LED refs → 'color LED'."""
        assert normalize_value("GRN", "D1") == "green LED"
        assert normalize_value("BLU", "D2") == "blue LED"
        assert normalize_value("WHT", "D3") == "white LED"

    def test_sparkfun_logo_junk(self):
        """SparkFun_Logo → logo (junk component)."""
        assert normalize_value("SparkFun_Logo", "G1") == "logo"

    def test_ic_rget_suffix(self):
        """BQ24295_RGET → BQ24295 (strip TI package code)."""
        # _RGET is handled by IC package suffix pattern
        assert normalize_value("BQ24295_RGET", "U1") == "BQ24295"


# ---------------------------------------------------------------------------
# Sanity Bounds (P4)
# ---------------------------------------------------------------------------

class TestSanityBounds:
    def test_reject_cap_over_10f(self):
        """Cap > 10F should return raw value."""
        # A very large number that would exceed 10F
        result = normalize_value("100", "C1")  # 100F would be insane
        # 100 as bare number for C → 100pF (tiny), that's fine
        # Let's test with explicit huge value
        assert normalize_value("20000000u", "C1") == "20000000u"  # 20F > 10F

    def test_reject_inductor_over_100h(self):
        """Inductor > 100H should return raw value."""
        assert normalize_value("200000000u", "L1") == "200000000u"  # 200H > 100H

    def test_reject_resistor_over_1g(self):
        """Resistor > 1Gohm should return raw value."""
        assert normalize_value("2G", "R1") == "2G"  # 2Gohm > 1Gohm

    def test_normal_values_pass(self):
        """Normal values should still work."""
        assert normalize_value("100n", "C1") == "100nF"
        assert normalize_value("10u", "L1") == "10uH"
        assert normalize_value("10k", "R1") == "10kohm"


# ---------------------------------------------------------------------------
# Clean Pin Name (active-low / LaTeX)
# ---------------------------------------------------------------------------

class TestCleanPinName:
    def test_latex_subscript(self):
        """V_{CC} → VCC."""
        assert _clean_pin_name("V_{CC}") == "VCC"

    def test_active_low(self):
        """~{RESET} → nRESET."""
        assert _clean_pin_name("~{RESET}") == "nRESET"

    def test_active_low_in_pin(self):
        """U3.~{INT} → U3.nINT."""
        assert _clean_pin_name("U3.~{INT}") == "U3.nINT"

    def test_net_with_active_low(self):
        """Net-(U3-~{SD_MODE}) → Net-(U3-nSD_MODE)."""
        assert _clean_pin_name("Net-(U3-~{SD_MODE})") == "Net-(U3-nSD_MODE)"

    def test_hierarchical_active_low(self):
        """/~{USB_BOOT_2} → /nUSB_BOOT_2."""
        assert _clean_pin_name("/~{USB_BOOT_2}") == "/nUSB_BOOT_2"

    def test_plain_passthrough(self):
        """Plain pin name passes through."""
        assert _clean_pin_name("U1.SDA") == "U1.SDA"

    def test_slash_escape(self):
        """A5{slash}CC1 → A5/CC1."""
        assert _clean_pin_name("USB1.A5{slash}CC1") == "USB1.A5/CC1"


# ---------------------------------------------------------------------------
# Junk Ref Placeholders
# ---------------------------------------------------------------------------

class TestJunkRefPlaceholders:
    @pytest.fixture(autouse=True)
    def setup(self):

        from parsers.common import is_junk_ref
        self.is_junk = is_junk_ref

    def test_question_mark(self):
        assert self.is_junk("?")

    def test_asterisk(self):
        assert self.is_junk("*")

    def test_empty(self):
        assert self.is_junk("")

    def test_u_question(self):
        assert self.is_junk("U?")

    def test_r_question(self):
        assert self.is_junk("R?")

    def test_normal_ref_not_junk(self):
        assert not self.is_junk("U1")
        assert not self.is_junk("R10")


def test_main_tags_are_what_the_name_or_opening_phrase_names():
    """A board's main job (board_search ranks it first on that tag): S3XY's name says BMS; a Feather's
    opening phrase is its MCU, so its fuel gauge doesn't make it a battery-management board."""
    from parse_boards import extract_main_tags
    assert extract_main_tags("S3XY BMS Tesla Retrofit", "Battery management system (BQ79616), isoSPI, CAN",
                             ["battery-management", "can-bus", "isolation"]) == ["battery-management"]
    assert extract_main_tags("Adafruit ESP32-C6 Feather", "ESP32-C6 module, LiPo charger (MCP73831), fuel gauge (MAX17048)",
                             ["battery-charging", "battery-management", "wifi"]) == []
    assert extract_main_tags("Soldered BQ24295 charger", "PMIC charger + boost output (BQ24295), load switch",
                             ["battery-charging", "power-supply"]) == ["battery-charging", "power-supply"]


class TestKeyIcsFromCoverage:
    def test_nordic_names_in_nordic_case(self):
        # The parenthesized-name rule needs a capital first letter: "(nPM1300)" and the nRF53/54/91
        # names were dropped from ZSWatch's and RoyalBlue54L's key ICs.
        from parse_boards import extract_key_ics
        ics = extract_key_ics("nRF5340 module with PMIC (nPM1300), nRF54L15 SoC, nRF9160 modem, nRF52840 debugger")
        assert {"nRF5340", "nPM1300", "nRF54L15", "nRF9160", "nRF52840"} <= set(ics)
        assert "LVDS" not in extract_key_ics("FPGA I/O (LVDS) to the DAQ board")  # COVG DAQ v2: a standard, no IC


# ---------------------------------------------------------------------------
# Key ICs from Components (Step 6)
# ---------------------------------------------------------------------------

class TestKeyIcsFromComponents:
    @pytest.fixture(autouse=True)
    def setup(self):

        from parse_boards import _extract_key_ics_from_components, Component
        self.extract = _extract_key_ics_from_components
        self.Component = Component

    def test_basic_extraction(self):
        comps = [
            self.Component(ref="U1", value="STM32F103", footprint="QFN-48"),
            self.Component(ref="U2", value="BME280", footprint="LGA-8"),
            self.Component(ref="R1", value="10kohm", footprint="0402"),
        ]
        result = self.extract(comps)
        assert "STM32F103" in result
        assert "BME280" in result
        assert len(result) == 2  # R1 not included

    def test_skip_dnp(self):
        comps = [
            self.Component(ref="U1", value="DNP", footprint="QFN-48"),
        ]
        assert self.extract(comps) == []

    def test_dedup_by_family(self):
        comps = [
            self.Component(ref="U1", value="STM32F103C8T6", footprint="QFN"),
            self.Component(ref="U2", value="STM32F103RBT6", footprint="QFN"),
        ]
        result = self.extract(comps)
        assert len(result) == 1  # same STM32F103 family

    def test_cap_at_five(self):
        comps = [
            self.Component(ref=f"U{i}", value=f"IC{i}000", footprint="QFN")
            for i in range(1, 8)
        ]
        result = self.extract(comps)
        assert len(result) <= 5


class TestInductorValuesAreNotInvented:
    """Values checked against the boards' source files and the makers' part tables."""

    @pytest.mark.parametrize("raw", ["10", "0", "2.5"])
    def test_a_bare_number_has_no_unit_to_assume(self, raw):
        assert normalize_value(raw, "L1") == raw

    @pytest.mark.parametrize("raw", ["2.0pF", "0.5pF", "1uF"])
    def test_a_capacitance_on_an_l_ref_stays_a_capacitance(self, raw):
        assert normalize_value(raw, "L3") == raw

    @pytest.mark.parametrize("raw,expected", [("0 ohm", "0ohm"), ("0ohm", "0ohm"), ("600 OHM", "600ohm")])
    def test_ohms_on_an_l_ref_with_or_without_a_space(self, raw, expected):
        assert normalize_value(raw, "L2") == expected

    @pytest.mark.parametrize("raw", ["100 ohm, 4 A", "220 ohm, 3 A"])  # Duet 3 6HC L2/L4/L13, Duet 2 WiFi L3
    def test_a_bead_keeps_its_current_rating(self, raw):
        assert normalize_value(raw, "L13") == raw

    @pytest.mark.parametrize("raw,expected", [
        ("XFL4020-222MEC", "2.2uH"), ("XEL4030-102MEC", "1uH"), ("MSS1210-153ME", "15uH"), ("MSS1210-104KE", "100uH"),
    ])
    def test_coilcraft_codes_are_in_nanohenries(self, raw, expected):
        assert normalize_value(raw, "L1") == expected

    def test_bourns_code_keeps_the_microhenry_scale(self):
        assert normalize_value("SDR0503-103JL", "L1") == "10mH"

    @pytest.mark.parametrize("raw,expected", [("10uH", "10uH"), ("4.7u", "4.7uH"), ("100nH", "100nH"), ("0nH", "0H")])
    def test_values_with_a_unit_still_normalize(self, raw, expected):
        assert normalize_value(raw, "L1") == expected


class TestAuditedBoardValues:
    @pytest.mark.parametrize("raw,ref,expected", [
        ("DR73-100-R", "L1", "10uH"),  # EHM: suffix must reach the MPN decoder
        ("DR73-220-R", "L2", "22uH"),
        (r"1\nF", "C16", "1nF"),  # SimpleFMCWRadar: literal backslash + n
        (r"1\nF", "C24", "1nF"),
        ("LQP15MN1N2B02D", "L1", "1.2nH"),
        ("LQW15AN6N8G00D", "L2", "6.8nH"),
        ("LQW15AN47NJ00D", "L9", "47nH"),
        ("LQW15AN3N0B00", "L8", "3nH"),  # no packaging suffix
        ("BLM18PG221SN1D", "FB1", "220ohm"),
        ("BLM15PD121SN1D", "FB1", "120ohm"),
        ("BLM18HE152SN1", "L1", "1.5kohm"),
        ("UWT1H220MCL", "C89", "22uF"),
        ("UWT1C100MCL1GB", "C1", "10uF"),
        ("0.1", "C1", "0.1"),  # ANAVI Gardening / Infrared, 0603
        ("4.7", "C2", "4.7"),
    ])
    def test_exact_source_values(self, raw, ref, expected):
        assert normalize_value(raw, ref) == expected

    @pytest.mark.parametrize("raw,ref,expected", [
        ("1F", "C5", "1000000uF"),  # Artemis supercap, explicit farads
        ("0 ohms", "C112", "0ohm"),  # AMSAT's 0-ohm links in capacitor positions
        ("${ERC_ERROR TODO}TODO", "R8", "TODO"),  # trellis-core: KiCad ERC text variable, value undecided
        ("4.3nH", "C42", "4.3nH"),  # Voice PE's inductor with a C reference
        ("1000000uF", "C6", "1000000uF"),
        ("0.1u", "C1", "100nF"),
        ("4.7uF", "C2", "4.7uF"),
        ("10kR", "R1", "10kohm"),
        ("600R", "L1", "600ohm"),
        ("NA(600R UPZ2012E-601-2R0TF)", "L5", "NA"),  # not assembled
        ("4u7-TMK212AB7475KG-T", "C1", "4.7uF"),
        (r"100n\nF", "C1", "100nF"),
        (r"10k\n", "R1", "10kohm"),
        ("LQW15AN6N8G00D", "U1", "LQW15AN6N8G00D"),
    ])
    def test_controls(self, raw, ref, expected):
        assert normalize_value(raw, ref) == expected

    @pytest.mark.parametrize("raw,prefix", [
        ("LQW15AN", "L"), ("LQP15MNXYZB02D", "L"),
        ("LQW15AN6N8G00D-extra", "L"), ("LQW15AN6N8G00D", "C"),
        ("BLM18PGXYZSN1D", "FB"), ("BLM18PG221SN1D-extra", "L"),
        ("BLM18PG221SN1D", "R"), ("UWT1Z220MCL", "C"),
        ("UWT1HXYZMCL", "C"), ("UWT1H220MCL", "L"),
    ])
    def test_unknown_or_wrong_family_codes_pass_through(self, raw, prefix):
        assert _decode_mpn_value(raw, prefix) is None
        assert normalize_value(raw, f"{prefix}1") == raw

    def test_artemis_source_supercaps_keep_explicit_farads(self):
        raw, specs = extract_inline_specs("1F 2.7V")
        assert specs == {"voltage": "2.7V"}
        assert normalize_value(raw, "C5") == "1000000uF"


class TestFindSchematicRoot:
    def test_explicit_root_wins_over_subsheets(self, tmp_path):
        parent = tmp_path / "hardware/mark-two-lan"
        parent.mkdir(parents=True)
        (parent / "pmic.kicad_sch").touch()
        root = parent / "armory.kicad_sch"
        root.touch()
        info = {"format": "kicad7", "schematic_path": "hardware/mark-two-lan/armory.kicad_sch"}
        assert find_schematic(tmp_path, info) == root

    def test_registry_records_usb_armory_root(self):
        assert parse_boards_md()["usb-armory-mk-ii"]["schematic_path"] == "hardware/mark-two-lan/armory.kicad_sch"

    def test_wildcard_fallback_still_finds_schematic(self, tmp_path):
        root = tmp_path / "board.kicad_sch"
        root.touch()
        assert find_schematic(tmp_path, {"format": "kicad7", "schematic_path": "*.kicad_sch"}) == root

    def test_missing_registered_file_fails_even_with_one_candidate(self, tmp_path):
        """The lone file left may be a subsheet (power.kicad_sch), not a renamed root."""
        (tmp_path / "power.kicad_sch").touch()
        with pytest.raises(FileNotFoundError, match="candidates: power.kicad_sch. Register the intended root"):
            find_schematic(tmp_path, {"format": "kicad7", "schematic_path": "main.kicad_sch"})

    @pytest.mark.parametrize("registered", ["missing.kicad_sch", "*.kicad_sch"])
    def test_missing_root_does_not_pick_an_arbitrary_subsheet(self, tmp_path, registered):
        (tmp_path / "IO-expand.kicad_sch").touch()
        (tmp_path / "REV10a.kicad_sch").touch()
        with pytest.raises(FileNotFoundError, match="candidates: .*Register the intended root"):
            find_schematic(tmp_path, {"format": "kicad7", "schematic_path": registered})

    def test_no_schematic_fails_loudly(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="Schematic not found"):
            find_schematic(tmp_path, {"format": "kicad7", "schematic_path": "missing.kicad_sch"})


class TestExplicitLayout:
    @pytest.mark.parametrize("fmt", ["kicad9", "kicad_legacy"])
    def test_associated_layout_supplies_only_own_connectivity_and_pins(self, tmp_path, monkeypatch, fmt):
        import parse_boards as parser
        import yaml
        from parsers import kicad, kicad_legacy

        repo = tmp_path / "org--repo"
        (repo / "SCH").mkdir(parents=True)
        (repo / "PCB").mkdir()
        schematic = repo / "SCH/child.kicad_sch"
        schematic.touch()
        # A sibling is deliberately present: an explicit association must take priority.
        schematic.with_suffix(".kicad_pcb").write_text("(kicad_pcb)")
        layout = repo / "PCB/parent.kicad_pcb"
        layout.write_text('''(kicad_pcb
          (gr_rect (start 0 0) (end 100 100) (layer "Edge.Cuts"))
          (footprint "SOIC-8" (property "Reference" "U1") (property "MPN" "wrong-parent-part")
            (at 10 10)
            (pad "1" smd (pinfunction "OUT") (pintype "output") (net 1 "SIGNAL"))
            (pad "2" smd (pinfunction "NC") (pintype "no_connect"))
            (pad "3" smd (pinfunction "PARENT") (pintype "input") (net 2 "PARENT_ONLY")))
          (footprint "R_0603" (property "Reference" "R1") (at 20 20)
            (pad "1" smd (pintype "passive") (net 1 "SIGNAL"))
            (pad "2" smd (pintype "passive") (net 3 "SINGLE")))
          (footprint "SOIC-8" (property "Reference" "U99") (at 30 30)
            (pad "1" smd (net 1 "SIGNAL")) (pad "2" smd (net 2 "PARENT_ONLY"))))''')
        monkeypatch.setattr(parser, "clone_repo", lambda *a, **kw: repo)
        monkeypatch.setattr(parser, "CACHE_DIR", tmp_path)
        monkeypatch.setattr(parser, "OUTPUT_DIR", tmp_path / "output")
        source_parser = kicad_legacy if fmt == "kicad_legacy" else kicad
        monkeypatch.setattr(source_parser, "parse_schematic", lambda *a, **kw: ([
            parser.Component("U1", "LMV321", "SOIC-8"),
            parser.Component("R1", "10kohm", "0603"),
        ], []))
        info = {"name": "Child", "org": "org", "repo": "org/repo", "format": fmt,
                "schematic_path": "SCH/child.kicad_sch", "pcb_path": "PCB/parent.kicad_pcb"}
        board = parser.process_board("child", info)
        assert {c.ref for c in board.components} == {"U1", "R1"}
        assert [(n.name, n.pins) for n in board.nets] == [("SIGNAL", ["R1.1", "U1.OUT"])]
        assert not board.positions and board.outline is None and not board.copper_pours
        assert "mpn" not in board.components[0].attributes
        assert board.components[0].pin_count == 3
        assert board.components[0].nc_pins == {"NC": "2"}  # PARENT is wired, though its net is filtered
        output = tmp_path / "output/child.yaml"
        before = yaml.safe_load(output.read_text(encoding="utf-8"))
        for component in before["components"]:
            component.pop("pin_count", None)
            component.pop("nc_pins", None)
        output.write_text(yaml.safe_dump(before, sort_keys=False))
        assert parser.merge_pin_info("child", info) == (2, [])
        restored = yaml.safe_load(output.read_text(encoding="utf-8"))["components"]
        assert next(c for c in restored if c["ref"] == "U1")["nc_pins"] == {"NC": "2"}

    def test_missing_explicit_layout_does_not_fall_back(self, tmp_path):
        from parse_boards import find_pcb

        schematic = tmp_path / "board.kicad_sch"
        schematic.with_suffix(".kicad_pcb").touch()
        with pytest.raises(FileNotFoundError, match="Registered PCB not found"):
            find_pcb(tmp_path, {"pcb_path": "missing.kicad_pcb"}, schematic)


class TestReferenceBoardMetadataAndFerrites:
    @pytest.mark.parametrize("raw,ref,expected", [
        ("7427934", "FB1", "7427934"),  # Internal USB Hub: source Value and footprint
        (" 7427934 ", "FB2", "7427934"),
        ("600", "FB1", "600ohm"),
        ("600R", "FB1", "600ohm"),
        ("BLM18PG221SN1D", "FB1", "220ohm"),
        ("7427934", "R1", "7.42793Mohm"),
        # Known decoder hazards are deliberately outside this fix.
        ("SRP05203R3K", "L1", "5.2033mH"),
        ("XAL6030-182MEC", "L1", "1.8uH"),  # Coilcraft codes are nH (was pinned at 1.8mH)
        ("BDCD002520121R0MS1", "L1", "2520.12mH"),
        ("ECS-MPI4040R2-100-R", "L1", "4.0402mH"),
    ])
    def test_ferrite_mpn_and_unchanged_controls(self, raw, ref, expected):
        assert normalize_value(raw, ref) == expected

    @pytest.mark.parametrize("slug", ["adsbee-rf-board", "prntrboardv2", "usb-armory-mk-ii"])
    def test_key_ic_overrides_agree_with_published_boards(self, slug):
        import yaml
        from board_overrides import BOARD_META_OVERRIDES

        board_path = Path(__file__).resolve().parent.parent / "data" / "boards" / f"{slug}.yaml"
        board = yaml.safe_load(board_path.read_text(encoding="utf-8"))
        assert BOARD_META_OVERRIDES[slug]["key_ics"] == board["key_ics"]


class TestEagleTechnologyAttributes:
    def _parse(self, tmp_path, technology='', attributes='', value='PLACED-PART', ref='IC1'):
        from parsers.eagle import parse_schematic

        sch = tmp_path / 'technology.sch'
        sch.write_text(f'''<eagle><drawing><schematic><libraries>
          <library name="test"><devicesets><deviceset name="IC-50V-5%">
            <description>Deviceset default description</description>
            <devices><device name="S" package="SO08"><technologies>
              <technology name=""><attribute name="MPN" value="DEFAULT-PART"/></technology>
              <technology name="SELECTED">
                <attribute name="MPN" value="SELECTED-PART"/>
                <attribute name="VOLTAGERATING" value="25V"/>
                <attribute name="TOLERANCE" value="10%"/>
                <attribute name="DESCRIPTION" value="Selected technology description"/>
              </technology>
              <technology name="OTHER">
                <attribute name="MPN" value="OTHER-PART"/>
                <attribute name="VOLTAGERATING" value="100V"/>
                <attribute name="TOLERANCE" value="20%"/>
                <attribute name="DESCRIPTION" value="Other technology description"/>
                <attribute name="MANUFACTURER" value="Other manufacturer"/>
              </technology>
            </technologies></device></devices>
          </deviceset></devicesets></library></libraries><parts>
          <part name="{ref}" library="test" deviceset="IC-50V-5%" device="S"
                {technology} value="{value}">{attributes}</part>
          </parts></schematic></drawing></eagle>''')
        return parse_schematic(sch)[0][0]

    def test_only_selected_technology_is_inherited(self, tmp_path):
        part = self._parse(tmp_path, 'technology="SELECTED"')
        assert part.value == 'PLACED-PART'
        assert part.attributes == {
            'mpn': 'SELECTED-PART', 'voltage': '25V', 'tolerance': '10%',
            'description': 'Selected technology description',
        }

    @pytest.mark.parametrize('technology', ['', 'technology=""'])
    def test_unnamed_technology_is_selected_by_default(self, tmp_path, technology):
        part = self._parse(tmp_path, technology)
        assert part.attributes == {
            'mpn': 'DEFAULT-PART', 'voltage': '50V', 'tolerance': '5%',
            'description': 'Deviceset default description',
        }

    def test_missing_technology_does_not_inherit_another(self, tmp_path):
        part = self._parse(tmp_path, 'technology="MISSING"')
        assert part.attributes == {
            'voltage': '50V', 'tolerance': '5%',
            'description': 'Deviceset default description',
        }

    def test_placed_inline_specs_override_library_defaults(self, tmp_path):
        part = self._parse(tmp_path, 'technology="SELECTED"', value='1uF 60V', ref='C1')
        assert part.value == '1uF'
        assert part.attributes['voltage'] == '60V'
        assert part.attributes['tolerance'] == '10%'

    def test_instance_attribute_overrides_placed_inline_spec(self, tmp_path):
        part = self._parse(tmp_path, 'technology="SELECTED"',
                           '<attribute name="VOLTAGE" value="16V"/>',
                           value='1uF 60V', ref='C1')
        assert part.value == '1uF'
        assert part.attributes['voltage'] == '16V'

    def test_instance_attributes_override_selected_technology_and_aliases(self, tmp_path):
        part = self._parse(tmp_path, 'technology="SELECTED"', '''
            <attribute name="MANUFACTURER_PART_NUMBER" value="INSTANCE-PART"/>
            <attribute name="VOLTAGE" value="16V"/>
            <attribute name="TOLERANCE" value="1%"/>
            <attribute name="DESCRIPTION" value="Instance description"/>
            <attribute name="VALUE" value="OTHER-LIBRARY-VALUE"/>
        ''')
        assert part.value == 'PLACED-PART'
        assert part.attributes == {
            'mpn': 'INSTANCE-PART', 'voltage': '16V', 'tolerance': '1%',
            'description': 'Instance description',
        }


def test_board_override_can_remove_a_conflicting_inherited_attribute(monkeypatch):
    import parse_boards as parser

    component = parser.Component(ref='IC1', value='PLACED-PART', footprint='SOIC-8',
                                 attributes={'mpn': 'WRONG-PART', 'voltage': '16V'})
    monkeypatch.setattr(parser, '_BOARD_OVERRIDES', {
        ('fixture', 'IC1'): {'mpn': None, 'voltage': None},
    })
    parser._apply_overrides('fixture', [component])
    assert component.value == 'PLACED-PART'
    assert component.attributes == {}


class TestSourceAttributeAliases:
    @pytest.mark.parametrize('destination,aliases', __import__('parsers.common', fromlist=['_ATTRIBUTE_ALIASES'])._ATTRIBUTE_ALIASES.items())
    def test_surveyed_aliases(self, destination, aliases):
        from parsers.common import build_attributes
        for alias in aliases:
            assert build_attributes({alias: 'SOURCE-PART-123'}) == {destination: 'SOURCE-PART-123'}, alias
            assert build_attributes({alias.lower(): 'SOURCE-PART-123'}) == {destination: 'SOURCE-PART-123'}, alias

    @pytest.mark.parametrize('explicit', ['MPN', 'MANUFACTURER_PART_NUMBER', 'Manufacturer Part Number', 'MANF#', 'MFG#'])
    @pytest.mark.parametrize('reverse', [False, True])
    def test_explicit_mpn_beats_generic_pn(self, explicit, reverse):
        from parsers.common import build_attributes
        pairs = [('PN', 'INTERNAL-123'), (explicit, 'MAKER-456')]
        assert build_attributes(dict(reversed(pairs) if reverse else pairs))['mpn'] == 'MAKER-456'

    @pytest.mark.parametrize('reverse', [False, True])
    def test_seeed_internal_code_is_not_an_mpn(self, reverse):
        from parsers.common import build_attributes
        pairs = [('PN', '302010271'), ('Manufacturer Part Number', 'CC0201KRX5R6BB104')]
        assert build_attributes(dict(reversed(pairs) if reverse else pairs)) == {
            'mpn': 'CC0201KRX5R6BB104', 'prod_id': '302010271',
        }

    def test_maker_and_part_conventions_are_distinct(self):
        from parsers.common import build_attributes
        assert build_attributes({'MANF#': 'C1005X6S1E104M050BB', 'MANF': 'TDK Corporation',
                                 'DIGIKEY#': '445-7361-1-ND'}) == {
            'mpn': 'C1005X6S1E104M050BB', 'manufacturer': 'TDK Corporation', 'digikey': '445-7361-1-ND',
        }
        assert build_attributes({'MFR': 'Yageo', 'MFG': 'RC0603FR-07100KL'}) == {
            'manufacturer': 'Yageo', 'mpn': 'RC0603FR-07100KL',
        }
        assert build_attributes({'Mfg': 'Yageo'}) == {'manufacturer': 'Yageo'}
        assert build_attributes({'Supplier': 'Mouser'}) == {}

    @pytest.mark.parametrize('key,supplier_key,supplier,destination', [
        ('Supplier P/N', 'Supplier', 'LCSC', 'lcsc'),
        ('Supplier Part', 'Supplier', 'Mouser', 'mouser'),
        ('Supplier PN', 'Supplier', 'Digi-Key', 'digikey'),
        ('Design Order Code', 'Design Supplier', 'TME', 'tme'),
        ('DIST_ID', 'DIST', 'DIGIKEY', 'digikey'),
    ])
    def test_supplier_numbers_need_supplier_context(self, key, supplier_key, supplier, destination):
        from parsers.common import build_attributes
        assert build_attributes({key: 'ORDER-123', supplier_key: supplier})[destination] == 'ORDER-123'

    @pytest.mark.parametrize('placeholder', ['N/A', 'unknown', 'None', '~', 'template_mpn', '${MPN}'])
    def test_placeholder_does_not_mask_real_alias(self, placeholder):
        from parsers.common import build_attributes
        assert build_attributes({'MPN': placeholder, 'MANF#': 'REAL-123'}) == {'mpn': 'REAL-123'}


class TestElectricalValueProperties:
    @pytest.mark.parametrize('ref,mpn,key,electrical,expected', [
        ('C1', 'CC0402KRX5R7BB104', 'id', '0.1uF', '100nF'),
        ('C15', 'CC0402KRX5R7BB105', 'id', '1uF', '1uF'),
        ('R1', 'RC0402JR-0710KL', 'id', '10K', '10kohm'),
        ('R30', 'RL1206JR-070R51L', 'id', '510m', '510mohm'),
        ('L2', 'FCUL0624-H-R22M=P3', 'id', '220nH', '220nH'),
        ('R2', 'RC0402FR-074K7L', 'Val', '4k7', '4.7kohm'),
        ('R4', 'RC0402FR-0710KL', 'Resistance', '10K', '10kohm'),
        ('L1', 'SRN3015-100M', 'Inductance', '10uH', '10uH'),
        ('C2', 'CAP-123', 'Capacitance', '100nF', '100nF'),
        ('R3', 'RES-123', 'RValue', '3mΩ', '3mohm'),
        ('C3', 'CAP-456', 'CatV', '370nF', '370nF'),
    ])
    def test_kicad_uses_electrical_property_and_retains_mpn(self, tmp_path, ref, mpn, key, electrical, expected):
        from parsers.kicad import parse_schematic
        sch = tmp_path / 'source.kicad_sch'
        sch.write_text(f'''(kicad_sch (uuid "root")
          (symbol (lib_id "Device:Part") (uuid "part")
            (property "Reference" "{ref}") (property "Value" "{mpn}")
            (property "Footprint" "Device:0402") (property "{key}" "{electrical}"))))''', encoding="utf-8")
        parts, _ = parse_schematic(sch)
        assert parts[0].value == expected
        assert parts[0].attributes['mpn'] == mpn

    @pytest.mark.parametrize('value,ref,properties', [
        ('100nF', 'C1', {'id': '1uF'}),
        ('RC0402JR-0710KL', 'R1', {'id': 'inventory-123'}),
        ('TPS563207SDRLR', 'U1', {'id': '5V'}),
        ('R_Small', 'R1', {'id': '10K'}),
        ('RC0402JR-0710KL', 'R1', {'VALUE': '100K'}),
    ])
    def test_generic_ids_and_placed_values_are_preserved(self, value, ref, properties):
        from parsers.common import value_from_properties
        attrs = {}
        assert value_from_properties(value, ref, properties, attrs) == value
        assert attrs == {}

    def test_explicit_mpn_has_priority_over_value_field(self):
        from parsers.common import value_from_properties
        attrs = {'mpn': 'EXPLICIT-123'}
        assert value_from_properties('RC0402JR-0710KL', 'R1', {'id': '10K'}, attrs) == '10K'
        assert attrs['mpn'] == 'EXPLICIT-123'

    @pytest.mark.parametrize('ref', ['R?', 'U?', '?'])
    def test_unannotated_refs_are_excluded_and_reported(self, tmp_path, caplog, ref):
        from parsers.common import is_junk_ref
        from parsers.kicad import parse_schematic
        assert is_junk_ref(ref)
        sch = tmp_path / 'unannotated.kicad_sch'
        sch.write_text(f'''(kicad_sch (uuid "root")
          (symbol (uuid "part") (property "Reference" "{ref}")
            (property "Value" "LM317DCYR") (property "Footprint" "Device:SOT-223"))))''', encoding="utf-8")
        assert parse_schematic(sch)[0] == []
        assert f'Excluding unannotated reference {ref}' in caplog.text

    @pytest.mark.parametrize('ref', ['R?1', 'R?2', 'U?1'])
    def test_a_number_after_the_question_mark_is_an_annotation(self, tmp_path, ref):
        """MTE USB Hub's LM317 U?1 and its divider R?1/R?2 are on the layout under these references
        (they were excluded as unannotated, and this test pinned that, until 2026-12)."""
        from parsers.common import is_junk_ref
        from parsers.kicad import parse_schematic
        assert not is_junk_ref(ref)
        sch = tmp_path / 'annotated.kicad_sch'
        sch.write_text(f'''(kicad_sch (uuid "root")
          (symbol (uuid "part") (property "Reference" "{ref}")
            (property "Value" "LM317DCYR") (property "Footprint" "Device:SOT-223"))))''', encoding="utf-8")
        assert [c.ref for c in parse_schematic(sch)[0]] == [ref]


@pytest.mark.parametrize('raw,expected', [
    ({'Rating': '6.3V/20%'}, {'voltage': '6.3V', 'tolerance': '20%'}),
    # Unit-labelled current and power are kept too (Duet L2's Rating "2A" was dropped)
    ({'Rating': '1.7A/20%/128mOhm'}, {'tolerance': '20%', 'current': '1.7A'}),
    ({'Power Rating': '5%'}, {'tolerance': '5%'}),
    ({'Rating': '100mW'}, {'power': '100mW'}),
    ({'Rating': '50V', 'Voltage': '16V'}, {'voltage': '16V'}),
    ({'Voltage Rating': '10V,X5R'}, {'voltage': '10V'}),
])
def test_mixed_rating_properties_only_supply_labelled_specs(raw, expected):
    from parsers.common import build_attributes
    assert build_attributes(raw) == expected


def test_uppercase_eagle_supplier_is_a_maker_and_numbered_supplier_is_separate():
    from parsers.common import build_attributes
    assert build_attributes({'SUPPLIER': 'Texas Instruments', 'MPN': 'TPS1234'}) == {
        'manufacturer': 'Texas Instruments', 'mpn': 'TPS1234',
    }
    assert build_attributes({'Supplier PN': '490-10410-2-ND'}) == {'digikey': '490-10410-2-ND'}
    assert build_attributes({'Supplier Part': 'C12345'}) == {'lcsc': 'C12345'}
    assert build_attributes({'Supplier Part': 'ORDER-123'}) == {'partno': 'ORDER-123'}


@pytest.mark.parametrize('slug,schema', __import__('board_overrides').BOARD_PROPERTY_ALIASES.items())
def test_source_specific_importer_fields(slug, schema):
    from parsers.common import build_attributes
    for ref, aliases in schema.items():
        for source, target in aliases.items():
            if target == 'PART_OR_SPECS':
                assert build_attributes({source: 'BAT54JFILM'}, schema, ref)['mpn'] == 'BAT54JFILM'
                assert build_attributes({source: '50V X7R'}, schema, ref)['description'] == '50V X7R'
            elif target == 'Rating':
                assert build_attributes({source: '16V X5R'}, schema, ref)['voltage'] == '16V'
            elif target != 'Supplier':
                expected = {'MPN': 'mpn', 'Manufacturer': 'manufacturer', 'Description': 'description',
                            'PROD_ID': 'prod_id', 'LCSC': 'lcsc', 'DigiKey': 'digikey',
                            'Supplier Part': 'partno'}[target]
                assert build_attributes({source: 'SOURCE-123'}, schema, ref)[expected] == 'SOURCE-123'


def test_source_specific_fields_never_override_named_properties():
    from parsers.common import build_attributes
    from board_overrides import BOARD_PROPERTY_ALIASES
    assert build_attributes({'Field2': 'OLD-123', 'MPN': 'EXPLICIT-456'},
                            BOARD_PROPERTY_ALIASES['ubertooth-one'], 'R1')['mpn'] == 'EXPLICIT-456'
    assert build_attributes({'Field4': 'nf'}, BOARD_PROPERTY_ALIASES['rpi-cm4-io-board'], 'R1') == {}
    assert build_attributes({'Field1': 'Unknown'}) == {}


class TestRun8Connectivity:
    @pytest.mark.parametrize('fmt', ['kicad_legacy', 'kicad9'])
    def test_clone_fetches_legacy_libraries_layouts_and_project_tables(self, tmp_path, monkeypatch, fmt):
        import subprocess
        import parse_boards
        commands = []

        def run(command, **kwargs):
            commands.append(command)
            return subprocess.CompletedProcess(command, 0, stdout='', stderr='')

        monkeypatch.setattr(parse_boards.subprocess, 'run', run)
        parse_boards.clone_repo('org/legacy', fmt, tmp_path)
        sparse = next(c for c in commands if c[:3] == ['git', 'sparse-checkout', 'set'])
        assert set(sparse[4:]) == {
            '*.kicad_sch', '*.kicad_pcb', '*.kicad_pro', '*.sch', '*.lib', '*.dcm',
            '*.net', '*.brd', '*.pro', 'sym-lib-table', 'fp-lib-table',
        }

    def test_legacy_layout_uses_schematic_paths_and_counts_excluded_neighbors(self, tmp_path):
        from parsers.kicad_legacy import read_layout
        from parse_boards import find_pcb
        pcb = tmp_path / 'board.brd'
        pcb.write_text('''PCBNEW-BOARD Version 1
$MODULE X
AR /AAAA
T0 0 0 0 0 0 0 N V 21 N"OLD"
$PAD
Sh "1" R 0 0 0 0 0
Ne 1 "SIGNAL"
$EndPAD
$PAD
Sh "2" R 0 0 0 0 0
Ne 2 "EXCLUDED"
$EndPAD
$PAD
Sh "3" R 0 0 0 0 0
Ne 0 ""
$EndPAD
$PAD
Sh "" R 0 0 0 0 0
Ne 0 ""
$EndPAD
$EndMODULE
$MODULE X
T0 0 0 0 0 0 0 N V 21 N"R1"
$PAD
Sh "1" R 0 0 0 0 0
Ne 1 "SIGNAL"
$EndPAD
$EndMODULE
$MODULE X
T0 0 0 0 0 0 0 N V 21 N"TP1"
$PAD
Sh "1" R 0 0 0 0 0
Ne 2 "EXCLUDED"
$EndPAD
$EndMODULE
''')
        nets, pins, wired = read_layout(pcb, {'U1', 'R1'}, {'/AAAA': 'U1'})
        assert [(n.name, n.pins) for n in nets] == [('SIGNAL', ['R1.1', 'U1.1'])]
        assert pins['U1'] == {'1': '1', '2': '2', '3': '3'}
        assert wired['U1'] == {'1', '2'}
        assert find_pcb(tmp_path, {'format': 'kicad_legacy'}, pcb.with_suffix('.sch')) == pcb
        pcb.with_suffix('.kicad_pcb').touch()
        assert find_pcb(tmp_path, {'format': 'kicad_legacy'}, pcb.with_suffix('.sch')) == pcb.with_suffix('.kicad_pcb')

    def test_eagle_schematic_without_layout_merges_sheets_and_uses_library_urn(self, tmp_path):
        from parsers.eagle import parse_schematic, extract_part_pins
        sch = tmp_path / 'example.sch'
        sch.write_text('''<eagle><drawing><schematic><libraries>
          <library name="same" urn="urn:first"><symbols><symbol name="S">
            <pin name="A"/><pin name="B"/></symbol></symbols><devicesets>
            <deviceset name="IC"><gates><gate name="G" symbol="S"/></gates><devices>
              <device name="" package="SO08"><connects>
                <connect gate="G" pin="A" pad="1"/><connect gate="G" pin="B" pad="2"/>
              </connects></device></devices></deviceset></devicesets></library>
          <library name="same" urn="urn:second"><devicesets>
            <deviceset name="VIRTUAL"><devices><device name=""/></devices></deviceset>
          </devicesets></library></libraries><parts>
            <part name="U1" library="same" library_urn="urn:first" deviceset="IC" device=""/>
            <part name="U2" library="same" library_urn="urn:first" deviceset="IC" device=""/>
            <part name="P1" library="same" library_urn="urn:second" deviceset="VIRTUAL" device=""/>
          </parts><sheets><sheet><nets><net name="BUS[0]" class="0"><segment>
            <pinref part="U1" gate="G" pin="A"/><pinref part="P1" gate="G" pin="1"/>
          </segment></net></nets></sheet><sheet><nets><net name="BUS[0]" class="0"><segment>
            <pinref part="U2" gate="G" pin="B"/>
          </segment></net></nets></sheet></sheets></schematic></drawing></eagle>''')
        components, nets = parse_schematic(sch)
        assert {c.ref for c in components} == {'U1', 'U2'}
        assert [(n.name, n.pins) for n in nets] == [('BUS[0]', ['U1.A', 'U2.B'])]
        pins, wired = extract_part_pins(sch, {'U1', 'U2'})
        assert pins == {'U1': {'A': '1', 'B': '2'}, 'U2': {'A': '1', 'B': '2'}}
        assert wired == {'U1': {'A'}, 'U2': {'B'}}
        assert not sch.with_suffix('.brd').exists()

    def test_native_xml_keeps_duplicate_pin_names_and_excluded_neighbors(self, tmp_path):
        from parsers.kicad_netlist import read_netlist
        netlist = tmp_path / 'fixture.xml'
        netlist.write_text('''<export><components>
          <comp ref="U1"><libsource lib="test" part="IC"/></comp>
          </components><libparts><libpart lib="test" part="IC"><pins>
            <pin num="1" name="GND"/><pin num="2" name="GND"/><pin num="3" name="OUT"/>
          </pins></libpart></libparts><nets>
            <net name="GND"><node ref="U1" pin="1"/><node ref="U1" pin="2"/></net>
            <net name="OUT"><node ref="U1" pin="3"/><node ref="TP1" pin="1"/></net>
            <net name="unconnected"><node ref="U1" pin="3"/></net>
          </nets></export>''')
        nets, pins, connected = read_netlist(netlist, {'U1'})
        assert [(n.name, n.pins) for n in nets] == [('GND', ['U1.GND@1', 'U1.GND@2'])]
        assert pins == {'U1': {'GND@1': '1', 'GND@2': '2', 'OUT': '3'}}
        assert connected == {'U1': {'GND@1', 'GND@2', 'OUT'}}
        with pytest.raises(ValueError, match='missing components'):
            read_netlist(netlist, {'U1', 'U2'})

    def test_legacy_native_export_preserves_mirrors_and_hierarchy_without_editing_sources(self, tmp_path):
        import shutil
        from parsers.kicad_netlist import export_schematic
        if not shutil.which('kicad-cli'):
            pytest.skip('Optional offline schematic exporter is not installed')
        cache = tmp_path / 'root-cache.lib'
        cache.write_text('''EESchema-LIBRARY Version 2.4
DEF Device_R R 0 0 N Y 1 F N
X ~ 1 0 150 0 D 50 50 1 1 P
X ~ 2 0 -150 0 U 50 50 1 1 P
ENDDEF
DEF Device_R3 R 0 0 N Y 1 F N
X ~ 1 0 150 0 D 50 50 1 1 P
X ~ 2 0 -150 0 U 50 50 1 1 P
X ~ 3 0 0 0 U 50 50 1 1 P
ENDDEF
''')
        root = tmp_path / 'root.sch'
        root.write_text('''EESchema Schematic File Version 4
$Comp
L Device:R R1
U 1 1 AAAA
P 1000 1000
F 0 "R1" H 0 0 50 0000 C CNN
F 1 "10k" H 0 0 50 0000 C CNN
F 2 "R_0603" H 0 0 50 0000 C CNN
 1 1000 1000
 0 1 1 0
$EndComp
Wire Wire Line
 1150 1000 2000 1000
NoConn ~ 850 1000
$Sheet
S 2000 500 1000 1000
U BBBB
F0 "Child" 50
F1 "child.sch" 50
F2 "SIGNAL" B L 2000 1000 50
$EndSheet
$EndSCHEMATC
''')
        child = tmp_path / 'child.sch'
        child.write_text('''EESchema Schematic File Version 4
$Comp
L Device:R3 R2
U 1 1 CCCC
P 1000 1000
F 0 "R2" H 0 0 50 0000 C CNN
F 1 "10k" H 0 0 50 0000 C CNN
F 2 "R_0603" H 0 0 50 0000 C CNN
 1 1000 1000
 0 -1 -1 0
$EndComp
Text HLabel 850 1000 0    50   BiDi ~ 0
SIGNAL
NoConn ~ 1150 1000
NoConn ~ 1000 1000
$EndSCHEMATC
''')
        sources = {p: p.read_bytes() for p in (root, child, cache)}
        nets, pins, wired = export_schematic(root, {'R1', 'R2'})
        assert [(n.name, n.pins) for n in nets] == [('/Child/SIGNAL', ['R1.1', 'R2.1'])]
        assert pins == {'R1': {'1': '1', '2': '2'}, 'R2': {'1': '1', '2': '2', '3': '3'}}
        assert wired == {'R1': {'1'}, 'R2': {'1'}}
        assert all(p.read_bytes() == before for p, before in sources.items())
        cache.write_text(cache.read_text(encoding="utf-8").replace('DEF Device_R', 'DEF Missing'))
        with pytest.raises(ValueError, match='no definition for Device:R'):
            export_schematic(root, {'R1', 'R2'})

    def test_native_export_connects_rotated_symbol_and_omits_no_connects(self, tmp_path):
        import shutil
        from parsers.kicad_netlist import export_schematic
        if not shutil.which('kicad-cli'):
            pytest.skip('Optional offline schematic exporter is not installed')
        sch = tmp_path / 'fixture.kicad_sch'
        sch.write_text('''(kicad_sch (version 20230121) (generator eeschema)
          (uuid 00000000-0000-0000-0000-000000000001) (paper "A4")
          (lib_symbols (symbol "Test:R" (pin_names (offset 0)) (in_bom yes) (on_board yes)
            (property "Reference" "R" (at 0 0 0)) (property "Value" "R" (at 0 0 0))
            (symbol "R_1_1"
              (pin passive line (at 0 2.54 270) (length 2.54)
                (name "~" (effects (font (size 1.27 1.27))))
                (number "1" (effects (font (size 1.27 1.27)))))
              (pin passive line (at 0 -2.54 90) (length 2.54)
                (name "~" (effects (font (size 1.27 1.27))))
                (number "2" (effects (font (size 1.27 1.27)))))) ))
          (wire (pts (xy 20 17.46) (xy 27.46 20)) (stroke (width 0) (type default))
            (uuid 00000000-0000-0000-0000-000000000002))
          (label "SIGNAL" (at 20 17.46 0) (effects (font (size 1.27 1.27)))
            (uuid 00000000-0000-0000-0000-000000000003))
          (no_connect (at 20 22.54) (uuid 00000000-0000-0000-0000-000000000004))
          (no_connect (at 32.54 20) (uuid 00000000-0000-0000-0000-000000000005))
          (symbol (lib_id "Test:R") (at 20 20 0) (unit 1) (in_bom yes) (on_board yes)
            (uuid 00000000-0000-0000-0000-000000000006)
            (property "Reference" "R1" (at 20 20 0)) (property "Value" "1k" (at 20 20 0)))
          (symbol (lib_id "Test:R") (at 30 20 90) (unit 1) (in_bom yes) (on_board yes)
            (uuid 00000000-0000-0000-0000-000000000007)
            (property "Reference" "R2" (at 30 20 0)) (property "Value" "1k" (at 30 20 0)))
        )''')
        nets, pins, connected = export_schematic(sch, {'R1', 'R2'})
        assert [(n.name, n.pins) for n in nets] == [('/SIGNAL', ['R1.1', 'R2.1'])]
        assert pins == {'R1': {'1': '1', '2': '2'}, 'R2': {'1': '1', '2': '2'}}
        assert connected == {'R1': {'1'}, 'R2': {'1'}}

    @pytest.mark.parametrize("version,expected", [
        ("20260206", ["U1.GPIO9", "U1.2"]),      # KiCad 10 appends the pad number ("~_2": unnamed)
        ("20241229", ["U1.GPIO9_1", "U1.~_2"]),  # KiCad 9 and older: the name is the pin's own
    ])
    def test_kicad10_pin_names_lose_the_appended_pad_number(self, tmp_path, version, expected):
        from parsers.kicad import parse_pcb
        pcb = tmp_path / 'b.kicad_pcb'
        pcb.write_text(f'(kicad_pcb (version {version}) (net 1 "SIG") (net 2 "OTHER")'
                       ' (footprint "X" (property "Reference" "U1") (at 0 0)'
                       ' (pad "1" smd rect (net 1 "SIG") (pinfunction "GPIO9_1"))'
                       ' (pad "2" smd rect (net 2 "OTHER") (pinfunction "~_2")))'
                       ' (footprint "X" (property "Reference" "R1") (at 1 0)'
                       ' (pad "1" smd rect (net 1 "SIG")) (pad "2" smd rect (net 2 "OTHER"))))',
                       encoding="utf-8")
        _, _, _, nets, _ = parse_pcb(pcb, {"U1", "R1"})
        assert sorted(p for n in nets for p in n.pins if p.startswith("U1.")) == sorted(expected)

    def test_kicad10_pin_names_without_pad_numbers_stay(self, tmp_path):
        # Not every KiCad 10 layout appends pad numbers: ZSWatch's connector pins are plain "Pin_1"
        from parsers.kicad import parse_pcb
        pcb = tmp_path / 'b.kicad_pcb'
        pcb.write_text('(kicad_pcb (version 20260206) (net 1 "SIG")'
                       ' (footprint "X" (property "Reference" "J1") (at 0 0)'
                       ' (pad "1" smd rect (net 1 "SIG") (pinfunction "Pin_1"))'
                       ' (pad "2" smd rect (net 1 "SIG") (pinfunction "Pin_3")))'
                       ' (footprint "X" (property "Reference" "R1") (at 1 0) (pad "1" smd rect (net 1 "SIG"))))',
                       encoding="utf-8")
        _, _, _, nets, _ = parse_pcb(pcb, {"J1", "R1"})
        assert sorted(p for n in nets for p in n.pins if p.startswith("J1.")) == ["J1.Pin_1", "J1.Pin_3"]

    def test_pin_named_like_another_pad_is_labelled_with_its_pad(self, tmp_path):
        """An Artix-7's mode pin M1 is ball U10 while ball M1 is an unused I/O: "U1.M1" read as ball M1."""
        from parsers.kicad import parse_pcb
        pcb = tmp_path / 'b.kicad_pcb'
        pcb.write_text('(kicad_pcb (version 20240108) (net 1 "GND")'
                       ' (footprint "BGA" (property "Reference" "U1") (at 0 0)'
                       ' (pad "U10" smd circle (net 1 "GND") (pinfunction "M1"))'
                       ' (pad "M1" smd circle (pinfunction "IO_L15P")) (pad "A1" smd circle (net 1 "GND") (pinfunction "GND")))'
                       ' (footprint "X" (property "Reference" "R1") (at 1 0) (pad "1" smd rect (net 1 "GND"))))',
                       encoding="utf-8")
        _, _, _, nets, _ = parse_pcb(pcb, {"U1", "R1"})
        assert sorted(p for n in nets for p in n.pins if p.startswith("U1.")) == ["U1.GND", "U1.M1@U10"]

    def test_freely_named_copper_layers_count(self, tmp_path):
        # KiCad 5 and imports name copper freely; PocketBeagle and the 16-layer PLC77 Glitcher read as 2
        from parsers.kicad import parse_pcb
        pcb = tmp_path / 'b.kicad_pcb'
        pcb.write_text('(kicad_pcb (version 20171130) (layers (0 Top signal) (1 GND power) (2 Route2 signal)'
                       ' (31 Bottom signal) (44 Edge.Cuts user)))', encoding="utf-8")
        _, _, rules, _, _ = parse_pcb(pcb, set())
        assert rules.layers == 4

    def test_user_signal_layers_are_not_copper(self, tmp_path):
        """KiCad 9 types its User.1-User.9 drawing layers "signal": a 4-layer charger read as 13."""
        from parsers.kicad import parse_pcb
        user = "".join(f'({49 + n} "User.{n}" signal)' for n in range(1, 10))
        pcb = tmp_path / 'b.kicad_pcb'
        pcb.write_text('(kicad_pcb (version 20240108) (layers (0 "F.Cu" signal) (1 "In1.Cu" signal) '
                       f'(2 "In2.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user) {user}))',
                       encoding="utf-8")
        _, _, rules, _, _ = parse_pcb(pcb, set())
        assert rules.layers == 4

    def test_legacy_stable_paths_disambiguate_duplicate_pcb_references(self, tmp_path):
        from parsers.kicad import parse_pcb
        from parsers.kicad_legacy import reference_paths
        sch = tmp_path / 'root.sch'
        sch.write_text('''$Comp
L Connector:X J1
U 1 1 AAAA
F 0 "J1" H 0 0 50 0000 C CNN
$EndComp
$Comp
L Connector:X J2
U 1 1 BBBB
F 0 "J2" H 0 0 50 0000 C CNN
$EndComp
''')
        pcb = tmp_path / 'root.kicad_pcb'
        pcb.write_text('''(kicad_pcb (version 20171130)
          (module X (path /AAAA) (at 0 0) (fp_text reference J)
            (pad 1 thru_hole circle (net 1 "SIGNAL")))
          (module X (path /BBBB) (at 1 0) (fp_text reference J)
            (pad 1 thru_hole circle (net 1 "SIGNAL"))))''')
        positions, _, _, nets, _ = parse_pcb(pcb, {'J1', 'J2'}, reference_paths=reference_paths(sch))
        assert {p.ref for p in positions} == {'J1', 'J2'}
        assert [(n.name, n.pins) for n in nets] == [('SIGNAL', ['J1.1', 'J2.1'])]


def test_legacy_reference_paths_use_each_reused_sheet_annotation(tmp_path):
    from parsers.kicad_legacy import reference_paths
    root = tmp_path / 'root.sch'
    root.write_text('''$Sheet
U AAAA
F1 "child.sch" 50
$EndSheet
$Sheet
U BBBB
F1 "child.sch" 50
$EndSheet
''')
    (tmp_path / 'child.sch').write_text('''$Comp
L Device:R R2
U 1 1 CCCC
AR Path="/AAAA/CCCC" Ref="R1" Part="1"
AR Path="/BBBB/CCCC" Ref="R2" Part="1"
F 0 "R2" H 0 0 50 0000 C CNN
$EndComp
''')
    assert reference_paths(root) == {'/AAAA/CCCC': 'R1', '/BBBB/CCCC': 'R2'}


@pytest.mark.parametrize("raw,ref,expected", [
    ("12101C335K4T2A", "C1", "3.3uF"),
    ("08051C103KAT2A", "C5", "10nF"),
    ("EECS5R5H105", "C112", "1F"),
    ("tc33x-2-103e", "R8", "10kohm"),
    ("tc33x-2-104e", "R4", "100kohm"),
    ("CSR1206-0R002F1", "R5", "2mohm"),
    ("CBC3225T100MR", "L6", "10uH"),
    ("CBW201209U300T", "L201", "30ohm"),
    ("GZ1608D300TF", "L10", "30ohm"),
    # Other part families/references and incomplete identities stay literal.
    ("CBW201209U300T", "C1", "CBW201209U300T"),
    ("08051C103KAT2A", "U1", "08051C103KAT2A"),
    ("GZ1608", "FB1", "GZ1608"),
    ("CBC3225T100MR-extra", "L1", "CBC3225T100MR-extra"),
    ("0.1", "C1", "0.1"),
    ("60R@100MHz", "FB1", "60R@100MHz"),
    ("SN74AHCT125D", "L1", "SN74AHCT125D"),
])
def test_run9_bounded_passive_mpn_values(raw, ref, expected):
    assert normalize_value(raw, ref) == expected


def test_board_meta_overrides_have_no_duplicate_keys():
    """A repeated slug in the dict literal silently replaces the earlier entry."""
    import ast
    from collections import Counter
    src = (Path(__file__).parent.parent / "scripts" / "board_overrides.py").read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") in (
                "BOARD_META_OVERRIDES", "TAG_OVERRIDES", "BOARD_PROPERTY_ALIASES"):
            keys = [k.value for k in node.value.keys if isinstance(k, ast.Constant)]
            assert not [k for k, n in Counter(keys).items() if n > 1], node.target.id


# ---------------------------------------------------------------------------
# Reference-board audit (15 boards compared with their sources): parts, pins and specs the parser lost
# ---------------------------------------------------------------------------

def _kicad_sheet(tmp_path, symbols: str, lib_symbols: str = ""):
    sch = tmp_path / "board.kicad_sch"
    sch.write_text(f'''(kicad_sch (version 20230121) (generator eeschema)
      (uuid 00000000-0000-0000-0000-0000000000aa) (paper "A4")
      (lib_symbols {lib_symbols})
      {symbols})''', encoding="utf-8")
    return sch


def _kicad_symbol(ref, value, lib_id, footprint, uuid, extra=""):
    return f'''(symbol (lib_id "{lib_id}") (at 0 0 0) (unit 1) (in_bom yes) (on_board yes) (dnp no)
        (uuid {uuid})
        (property "Reference" "{ref}" (at 0 0 0)) (property "Value" "{value}" (at 0 0 0))
        (property "Footprint" "{footprint}" (at 0 0 0)) {extra})'''


def test_unvalued_fitted_parts_are_named_by_their_symbol(tmp_path):
    """PocketPD's BOOT button SW5 and OpenAirScope's RF-match caps C53/C54 have Value "~" and were
    dropped with their nets; a test-point footprint with no value stays a test point."""
    from parsers.kicad import parse_schematic
    sch = _kicad_sheet(tmp_path, "\n".join([
        _kicad_symbol("SW5", "~", "Centy_Miscellaneous:Button_Side_TS24CA",
                      "Centy_Miscellaneous:Button-SMD_TS24CA", "00000000-0000-0000-0000-000000000001",
                      '(property "LCSC" "C692458" (at 0 0 0))'),
        _kicad_symbol("C53", "~", "Device:C", "Capacitor_SMD:C_0402_1005Metric",
                      "00000000-0000-0000-0000-000000000002"),
        _kicad_symbol("In1", "~", "Connector:Conn_01x01", "TestPoint:TestPoint_THTPad_D2.0mm_Drill1.0mm",
                      "00000000-0000-0000-0000-000000000003"),
    ]))
    parts = {c.ref: c for c in parse_schematic(sch)[0]}
    assert parts["SW5"].value == "Button_Side_TS24CA" and parts["SW5"].attributes["lcsc"] == "C692458"
    # The bare symbol name "C" reads as the kind of part (was pinned as "C")
    assert parts["C53"].value == "capacitor" and parts["C53"].footprint == "0402"
    assert parts["In1"].value == "test point"


def test_board_output_never_silently_drops_an_unvalued_part():
    from parse_boards import BoardData, Component, Net, board_to_dict
    board = BoardData(name="b", slug="b", source="o/r", format="kicad9", components=[
        Component(ref="U1", value="", footprint="QFN-32", attributes={"mpn": "XYZ1234"}),
        Component(ref="SW1", value="", footprint="Button-SMD_TS24CA"),
        Component(ref="R1", value="10kohm", footprint="0402"),
    ], nets=[Net(name="BOOT", pins=["R1.1", "SW1.4"])])
    out = board_to_dict(board)
    assert {c["ref"]: c["value"] for c in out["components"]} == {
        "R1": "10kohm", "SW1": "Button-SMD_TS24CA", "U1": "XYZ1234"}
    assert out["nets"] == [{"name": "BOOT", "pins": ["R1.1", "SW1.4"]}]


def test_eagle_empty_value_reads_as_the_deviceset():
    """Reflow Master's SAMD21 (value="") and SparkFun's named solder jumpers were dropped."""
    from parsers.common import value_or_symbol
    assert value_or_symbol("", "ATSAMD21G") == "ATSAMD21G"
    assert normalize_value(value_or_symbol("", "JUMPER-SMT_2_NC_TRACE"), "MEAS") == "solder jumper (NC)"
    assert normalize_value(value_or_symbol("", "JUMPER-SMT_2_NO"), "VE") == "solder jumper (NO)"
    assert normalize_value("R-EU_0204_7", "R6") == "R"  # a fitted resistor whose source gives no value


@pytest.mark.parametrize("package,footprint", [
    ("PinHeader_2x07_P1.27mm_Vertical", "2X7_P1.27mm"),
    ("PinHeader_1x03_P2.54mm_Vertical", "1X3_P2.54mm"),
    ("PinHeader_2x06_P2.54mm_Horizontal", "2X6_P2.54mm_Horizontal"),
    ("PinHeader_2x05_P1.27mm_Vertical_SMD", "2X5_P1.27mm_SMD"),
    ("PinSocket_1x05_P2.54mm_Vertical", "1X5_P2.54mm"),
    ("Pin_Header_Straight_1x08_Pitch2.54mm", "1X8_P2.54mm"),
    ("Pin_Header_Straight_1x04", "1X4"),  # no pitch in the name: none invented
    ("1X04_1MM_RA", "1X04_P1.00mm_RA"),  # BNO080's Qwiic JST-SH read as a 2.54 mm "1X04"
    ("1X04_NO_SILK", "1X04"),
    ("3.5MM_2X1", "2X1_P3.50mm"),  # Duet's heater terminals
])
def test_connector_footprints_keep_their_pitch(package, footprint):
    assert normalize_footprint(package, "J1") == footprint


@pytest.mark.parametrize("value,package,ref,expected", [
    ("2x7 header", "PinHeader_2x07_P1.27mm_Vertical", "J3", "2x7 1.27mm header"),
    ("1x4 header", "JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal", "J1", "JST SH 4-pin"),
    ("1x3 header", "JST_XH_B3B-XH-A_1x03_P2.50mm_Vertical", "J2", "JST XH 3-pin"),
    ("CONN_02", "TERMBLOCK_1X2-3.5MM", "J1", "1x2 3.50mm screw terminal"),
    ("1x2 screw terminal", "TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal", "J2",
     "1x2 5.08mm screw terminal"),
    ("E0 HEAT", "3.5MM_2X1", "J11", "2x1 3.50mm header"),
    ("PWR IN", "PhoenixContact_SPT_2.5_2-H-5.0_1x02_P5.0mm_Horizontal", "J1", "1x2 5.00mm screw terminal"),
    ("1x2 header", "SolderWire-2.5sqmm_1x02_P8.8mm_D2.4mm_OD4.4mm", "J4", "1x2 8.80mm solder wire pads"),
    # A body size is no pin layout: a crystal and a microSD socket became "2x1"/"1x14 header"
    ("DNP", "X2-SMD-3.2X1.5X0.55MM", "X3", "DNP"),
    ("ST-TF-003J", "MICRO-SD9+4P-SMD-16.1X14.5X1.85MM", "J1", "ST-TF-003J"),
    ("M06", "1X06", "JP1", "1x6 header"),  # no pitch named, none added
])
def test_connector_values_keep_pitch_and_series(value, package, ref, expected):
    assert normalize_connector_value(value, package, ref) == expected


def test_sparkfun_i2c_standard_on_a_1mm_package_is_qwiic(tmp_path):
    from parsers.eagle import parse_schematic
    sch = tmp_path / "board.sch"
    sch.write_text('''<?xml version="1.0"?><eagle><drawing><schematic><libraries>
      <library name="SparkX"><packages><package name="1X04_1MM_RA"><smd name="1"/></package>
        <package name="1X04"><pad name="1"/></package></packages>
      <devicesets><deviceset name="I2C_STANDARD"><devices>
        <device name="JS-1MM" package="1X04_1MM_RA"/><device name="SILK" package="1X04"/>
      </devices></deviceset></devicesets></library></libraries>
      <parts><part name="J2" library="SparkX" deviceset="I2C_STANDARD" device="JS-1MM" value="SMD"/>
        <part name="J3" library="SparkX" deviceset="I2C_STANDARD" device="SILK" value="PTH"/></parts>
      <sheets/></schematic></drawing></eagle>''', encoding="utf-8")
    parts = {c.ref: c for c in parse_schematic(sch)[0]}
    assert (parts["J2"].value, parts["J2"].footprint) == ("Qwiic connector", "1X04_P1.00mm_RA")
    assert (parts["J3"].value, parts["J3"].footprint) == ("1x4 header", "1X04")


def test_unrecognised_spec_fields_are_kept():
    """Duet: X2 is CRYSTAL_4PIN with Frequency=12MHz; L2's Rating is 2A, L3's its part number."""
    from parsers.common import build_attributes, value_from_properties
    assert build_attributes({"Rating": "2A"}) == {"current": "2A"}
    assert build_attributes({"Rating": "MPZ2012S221A"}) == {"mpn": "MPZ2012S221A"}
    assert build_attributes({"Rating": "MPZ2012S221A", "MPN": "BLM18"}) == {"mpn": "BLM18"}
    assert build_attributes({"Power": "0.1W", "Temperature": "-55°..+125°", "CLoad": "10pF"}) == {
        "power": "0.1W", "temp_range": "-55°..+125°", "load_capacitance": "10pF"}
    assert build_attributes({"min. Power Rating": "250 mW"}) == {"power": "250mW"}
    attrs: dict = {}
    raw = {"Frequency": "12MHz"}
    assert value_from_properties("CRYSTAL_4PIN", "X2", raw, attrs, symbol="CRYSTAL_4PIN") == "12MHz"
    assert attrs == {}  # a symbol name is no part number
    assert value_from_properties("100MHz", "L2", raw, {}) == "100MHz"  # Frequency is no inductance
    attrs = {}
    assert value_from_properties("74405042022", "L3", {"Inductance": "2.2uH"}, attrs) == "2.2uH"
    assert attrs == {"mpn": "74405042022"}


@pytest.mark.parametrize("package,footprint", [
    ("SOT50P160X60-6N", "SOT50P160X60-6N"),  # SOT-563 (TPS61023DRLT), not "SOT-6"
    ("SOT95P280X145-6N", "SOT95P280X145-6N"),  # SOT-23-6
    ("QFN50P700X700X100-49N", "QFN50P700X700X100-49N"),
    ("SOIC127P600X175-8N", "SOIC127P600X175-8N"),  # 6.00 is the lead span, not a body size
    ("TO229P990X239-3N", "TO229P990X239-3N"),  # a DPAK, not a "TO-3"
])
def test_ipc_footprints_keep_pitch_and_size(package, footprint):
    assert normalize_footprint(package, "U3") == footprint


def test_pins_of_dotted_and_plus_refs_stay_on_their_nets():
    """Olimex's +3.3V1/+5V1/+1V1 parts and the LLC converter's J5.1/T1.1 lost every pin. (Those Olimex
    parts are TESTPAD test pads, junk since 2026-12; a 1-pin connector keeps the plus-ref case.)"""
    from parse_boards import BoardData, Component, Net, _apply_net_pin_fixes, board_to_dict, split_pin
    assert split_pin("J5.1.1", {"J5.1"}) == ("J5.1", "1")
    assert split_pin("U1.A.1", {"U1"}) == ("U1", "A.1")  # an Eagle gate pin
    assert split_pin("U1.P0.13", {"U1"}) == ("U1", "P0.13")  # an nRF pin name
    assert split_pin("R1.2") == ("R1", "2")
    nets = [Net(name="+3.3V", pins=["+3.3V1.1", "C1.2"]), Net(name="VIN", pins=["J5.1.1", "F1.1.2"])]
    _apply_net_pin_fixes("test", nets)
    board = BoardData(name="b", slug="b", source="o/r", format="kicad7", nets=nets, components=[
        Component(ref="+3.3V1", value="Conn_01x01", footprint="1X01"),
        Component(ref="C1", value="100nF", footprint="0402"),
        Component(ref="J5.1", value="XT60", footprint="XT60"),
        Component(ref="F1.1", value="Fuse_clips", footprint="~"),
    ])
    assert {n["name"]: n["pins"] for n in board_to_dict(board)["nets"]} == {
        "+3.3V": ["+3.3V1.1", "C1.2"], "VIN": ["F1.1.2", "J5.1.1"]}


def test_power_symbols_are_dropped_by_their_power_flag(tmp_path):
    from parsers.kicad import parse_schematic
    lib = '(symbol "OLIMEX_Power:+3.3V" (power) (pin_names (offset 0)) (in_bom yes) (on_board yes))'
    sch = _kicad_sheet(tmp_path, "\n".join([
        _kicad_symbol("+3.3V1", "TESTPAD", "OLIMEX_OTHER:TESTPAD", "OLIMEX_Other-FP:TEST_PAD40x70_SQUARE",
                      "00000000-0000-0000-0000-000000000011"),
        _kicad_symbol("PWR1", "+3.3V", "OLIMEX_Power:+3.3V", "Fake:Footprint",
                      "00000000-0000-0000-0000-000000000012"),
    ]), lib_symbols=lib)
    assert [c.ref for c in parse_schematic(sch)[0]] == ["+3.3V1"]


def test_board_texts_name_only_what_the_boards_have():
    """Checked against each board's source (2026-11-10): GainBlock.sch has one HMC476 (IC1); the
    Duet 2 WiFi v1.04 sheets have no Ethernet part (the WiFi module is an ESP-07/12); HEEV's phase
    bridge is a separate board reached through J111 "Trinamic-Bridge"."""
    from board_overrides import TAG_OVERRIDES
    registry = parse_boards_md()
    gain = registry["simplefmcwradar-gainblock"]["key_coverage"]
    assert "x3" not in gain and "chain" not in gain and "single amplifier stage" in gain
    duet = registry["duet-2-wifi-v1-04"]["key_coverage"]
    assert "Ethernet" not in duet and "ethernet" not in extract_tags(duet)
    heev = registry["heev-motor-controller-2018"]["key_coverage"]
    assert "FET gate drivers" not in heev and "separate board" in heev and "60V->5V" not in heev
    assert "inverter" not in TAG_OVERRIDES["heev-motor-controller-2018"]


@pytest.mark.parametrize("raw,value,ref,expected", [
    ("2920L110/60MR", "1.1A PTC", "F1", {"mpn": "2920L110/60MR", "voltage": "60V"}),
    ("9A 22uH 37mOhm TMPC1265HP-220MG-D", "22uH", "L1", {"mpn": "TMPC1265HP-220MG-D"}),
    ("FSMD035-1206", "350mA PTC", "FUSE1", {"mpn": "FSMD035-1206"}),
    ("Q12MHz/20pF/10ppm/4P/3.2x2.5mm", "12MHz 20pF", "Q1", {"tolerance": "10ppm"}),
    ("Q12MHz/18pF/30ppm/4P/3.2x2.5mm(ABM8-12.000MHZ-D2Y-T)", "12MHz 18pF", "Q2",
     {"tolerance": "30ppm", "mpn": "ABM8-12.000MHZ-D2Y-T"}),
    ("M95256-WMN6P", "M95256", "U6", {"mpn": "M95256-WMN6P"}),
    ("SGM40567-4.2XG/TR", "SGM40567-4.2", "U4", {"mpn": "SGM40567-4.2XG/TR"}),
    ("4u7-TMK212AB7475KG-T", "4.7uF", "C1", {"mpn": "TMK212AB7475KG-T"}),
    # Nothing an ordering code: a package in parentheses, a part with its package, a symbol name
    ("RP2040(QFN-56_7x7mm_P0.4mm)", "RP2040", "U2", {}),
    ("1N4148W/SOD123", "1N4148W", "D1", {}),
    ("Conn_01x04", "1x4 2.54mm header", "J1", {}),
    ("PINHD-1X9", "1x9 header", "JP1", {}),
    ("10uF-16V", "10uF", "C1", {}),
])
def test_decoded_values_keep_their_part_number_and_ratings(raw, value, ref, expected):
    from parsers.common import keep_source_specs
    attrs: dict = {}
    keep_source_specs(raw, value, ref, attrs)
    assert attrs == expected
    attrs = {"mpn": "GIVEN"}
    keep_source_specs(raw, value, ref, attrs)
    assert attrs.get("mpn") == "GIVEN"  # the source's own MPN field wins


def test_olimex_crystal_keeps_its_load_capacitance():
    assert normalize_value("Q12MHz/20pF/10ppm/4P/3.2x2.5mm", "Q1") == "12MHz 20pF"
    assert normalize_value("Q25MHz/18pF/30ppm/4P/3.2x2.5mm(ABM8-25.000MHZ-D2Y-T)", "Q2") == "25MHz 18pF"


def test_eagle_ratings_in_deviceset_and_device_names():
    from parsers.eagle import _parse_deviceset_specs
    assert _parse_deviceset_specs("1.0UF50V10%(1206)") == {"voltage": "50V", "tolerance": "10%"}  # FemtoBuck C1
    assert _parse_deviceset_specs("0.1UF", "-0603-25V-(+80/-20%)") == {"voltage": "25V"}  # BNO080's caps
    assert _parse_deviceset_specs("22PF", "-0603-50V-5%") == {"voltage": "50V", "tolerance": "5%"}
    assert _parse_deviceset_specs("V_REG_3V3") == {}  # 3V3 is no 3 V rating


def test_invisible_marks_are_stripped():
    """HEEV's DigiKey numbers ended in U+200E; OrangeCrab's maker was wrapped in it."""
    from parsers.common import build_attributes
    assert build_attributes({"DigiKey": "MCP6004-I/SL-ND‎", "Mfg": "‎Yageo‎"}) == {
        "digikey": "MCP6004-I/SL-ND", "manufacturer": "Yageo"}
    assert normalize_value("EMK107ABJ475MA-T‎", "U1") == "EMK107ABJ475MA-T"


@pytest.mark.parametrize("value,junk", [
    ("FID", True), ("MOUNTING", True), ("LOGO", True), ("CE Logo", True), ("Heatsink", True),
    ("DNP 47K", True), ("DNP", True), ("dnp", True), ("DNF", True), ("NM", True), ("nf", True),
    ("NA", True), ("NA R0603", True), ("NA(C0402)", True),
    ("NA(47uF C0805)", False),  # Olimex's not-assembled-with-value form keeps its inner value
    ("10kohm", False), ("Analog", False), ("NAU8810", False), ("Logic analyzer", False),
])
def test_junk_and_do_not_fit_values_case_insensitively(value, junk):
    from parse_boards import is_junk_value
    assert is_junk_value(value) is junk


def test_led_series_resistor_is_not_a_pull():
    """PocketPD R22 was a "pulldown" on D5.K and Soldered MPPT R1 a "pullup" on D1.A."""
    from parse_boards import Component, Net, annotate_circuit_roles
    parts = [Component(ref="R22", value="1kohm", footprint="0402"),
             Component(ref="D5", value="red LED", footprint="0603"),
             Component(ref="R5", value="10kohm", footprint="0402"),
             Component(ref="U1", value="RP2040", footprint="QFN-56")]
    annotate_circuit_roles(parts, [Net(name="GND", pins=["R22.1", "R5.1"]),
                                   Net(name="Net-(D5-K)", pins=["D5.K", "R22.2"]),
                                   Net(name="Net-(U1-RUN)", pins=["R5.2", "U1.RUN"])])
    assert "pulldown" not in parts[0].attributes
    assert parts[2].attributes["pulldown"] == "U1.RUN"


def test_decoupling_tie_breaks_on_the_ref():
    """Two equidistant ICs: the pick followed set order, which changed with the hash seed."""
    from parse_boards import Component, Net, Position, annotate_circuit_roles
    cap = Component(ref="C1", value="100nF", footprint="0402")
    parts = [cap, Component(ref="U10", value="X", footprint="SOIC-8"), Component(ref="U9", value="X", footprint="SOIC-8")]
    annotate_circuit_roles(parts, [Net(name="+3V3", pins=["C1.1", "U10.VCC", "U9.VCC"]),
                                   Net(name="GND", pins=["C1.2", "U10.GND", "U9.GND"])],
                           [Position("C1", 0, 0), Position("U10", 5, 0), Position("U9", -5, 0)])
    assert cap.attributes["decouples"] == "U10"


@pytest.mark.parametrize("package,footprint", [
    ("Xtal_5x3.2", "Xtal_5x3.2"),  # Duet's X2 read "Xtal"
    ("R_Array_Convex_4x0402", "R_Array_Convex_4x0402"),
    ("RESPACK_4X0603", "RESPACK_4X0603"),
    ("Straight_2x01", "Straight_2x01"),
    ("JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical", "JST_XH_B2B-XH-A_1x02"),
    ("SOIC-8_3.9x4.9mm_P1.27mm", "SOIC-8"),  # standard KiCad packages stay compact
    ("CP_Elec_12.5x13.5", "Electrolytic-12.5x13.5"),  # dc-poe's bulk caps read "Electrolytic"
])
def test_footprint_fallback_keeps_the_size(package, footprint):
    assert normalize_footprint(package, "X1") == footprint


@pytest.mark.parametrize("value,footprint,expected", [
    ("Conn_01x02", "AMASS_XT60-F", "XT60-F"),
    ("1x2 header", "AMASS_XT60PW-M", "XT60PW-M"),
    ("XT30", "XT30_PTH", "XT30"),
    ("XT60 Female", "XT60", "XT60 Female"),
    ("Conn_01x02", "PinHeader_1x02_P2.54mm_Vertical", "1x2 2.54mm header"),
])
def test_xt_power_connectors_are_not_headers(value, footprint, expected):
    """XT60 sockets on the LLC converter, MOCO controller and Twisted Fields driver read
    "1x2 7.20mm header"."""
    from parse_boards import normalize_connector_value
    assert normalize_connector_value(value, footprint, "J1") == expected


def test_a_volt_unit_is_not_an_ordering_suffix():
    """ProtoCentral's "AP2112K-3.3V" normalized to AP2112K-3.3 and was published as an MPN."""
    from parsers.common import keep_source_specs
    attrs = {}
    keep_source_specs("AP2112K-3.3V", "AP2112K-3.3", "U1", attrs)
    assert "mpn" not in attrs
    keep_source_specs("M95256-WMN6P", "M95256", "U6", attrs)
    assert attrs["mpn"] == "M95256-WMN6P"


# ---------------------------------------------------------------------------
# Board accuracy review fixes (2026-12-02)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw,ref", [
    ("N/F", "R201"), ("N/A", "R19"), ("N.C.", "C29"), ("n.c.", "R14"), ("N.M.", "C29"), ("n.a.", "R2"),
    ("(na)100K", "R16"),
])
def test_do_not_fit_spellings_are_unfitted(raw, ref):
    """ADAU1966's "N/F", PecanPico's "N/A" (read "N F"/"N A" once the slash split specs), Feather
    nRF7002's "N.C.", EEZ's "n.c.", ChameleonMini's "N.M.", Olimex's "(na)100K"."""
    from parse_boards import is_junk_value
    value, _ = extract_inline_specs(raw)
    assert is_junk_value(normalize_value(value, ref))


@pytest.mark.parametrize("fields,unfitted", [
    ({"DNF": "X"}, True), ({"DNF": ""}, False), ({"DNP": "DNP"}, True), ({"DNI": "DNI"}, True),
    ({"POPULATE": "0"}, True), ({"POPULATE": "1"}, False),
    # Hubbish's "1" on hand-soldered USB-A connectors, Ferris's "true" on key switches: fitted
    ({"DNP": "1"}, False), ({"DNP": "true"}, False),
])
def test_do_not_fit_fields(fields, unfitted):
    from parsers.common import unfitted_by_field
    assert unfitted_by_field(fields) is unfitted


def test_kibom_dnf_field_drops_the_part_in_kicad_legacy_and_eagle(tmp_path):
    """LibreSolar's R59 and D6 carry KiBoM's DNF "X"; USB Armory's C76 a DNP field of "DNP"."""
    from parsers.kicad import parse_schematic as kicad_parse
    from parsers.kicad_legacy import parse_schematic as legacy_parse
    from parsers.eagle import parse_schematic as eagle_parse
    sch = _kicad_sheet(tmp_path, "\n".join([
        _kicad_symbol("R59", "0", "Device:R", "Resistor_SMD:R_0603_1608Metric", "00000000-0000-0000-0000-000000000001",
                      '(property "DNF" "X" (at 0 0 0))'),
        _kicad_symbol("C76", "0.1uF", "Device:C", "Capacitor_SMD:C_0402_1005Metric",
                      "00000000-0000-0000-0000-000000000002", '(property "DNP" "DNP" (at 0 0 0))'),
        _kicad_symbol("R1", "10k", "Device:R", "Resistor_SMD:R_0603_1608Metric", "00000000-0000-0000-0000-000000000003",
                      '(property "DNP" "1" (at 0 0 0))'),
    ]))
    assert [c.ref for c in kicad_parse(sch)[0]] == ["R1"]
    legacy = tmp_path / "legacy.sch"
    legacy.write_text('EESchema Schematic File Version 4\n$Comp\nL Device:D D6\nU 1 1 5C000001\nP 0 0\n'
                      'F 0 "D6" H 0 0 50  0000 C CNN\nF 1 "SS14" H 0 0 50  0000 C CNN\n'
                      'F 2 "Diode_SMD:D_SMA" H 0 0 50  0001 C CNN\nF 3 "" H 0 0 50  0001 C CNN\n'
                      'F 4 "X" H 0 0 50  0001 C CNN "DNF"\n\t1    0 0\n$EndComp\n$EndSCHEMATC\n', encoding="utf-8")
    assert legacy_parse(legacy)[0] == []
    eagle = tmp_path / "board.sch"
    eagle.write_text('''<?xml version="1.0"?><eagle><drawing><schematic><libraries>
      <library name="rcl"><packages><package name="R0603"><smd name="1"/><smd name="2"/></package></packages>
      <devicesets><deviceset name="R"><devices><device name="" package="R0603"/></devices></deviceset></devicesets>
      </library></libraries>
      <parts><part name="R1" library="rcl" deviceset="R" device="" value="10k"><attribute name="DNP" value="DNP"/></part>
        <part name="R2" library="rcl" deviceset="R" device="" value="10k"/></parts>
      <sheets/></schematic></drawing></eagle>''', encoding="utf-8")
    assert [c.ref for c in eagle_parse(eagle)[0]] == ["R2"]


@pytest.mark.parametrize("value,junk", [
    ("MNT_HOLE", True), ("MTHOLE", True), ("MNT-HOLE", True), ("TESTPAD", True), ("Testpad", True),
    ("Stand_off", True), ("SCREWHOLE", True), ("MECHANICAL", True), ("TBD", False), ("TODO", False),
    ("MTH-100", False),
])
def test_mechanical_and_test_pad_values(value, junk):
    """AmpOne's MNT_HOLE, USB-PD Breakout's MTHOLE, Olimex's TESTPAD pads and drill holes, the RedBoard
    ESP32-P4's Stand_off, LatentRed's SCREWHOLE/MECHANICAL. A TBD/TODO value stays: it is truthful."""
    from parse_boards import is_junk_value
    assert is_junk_value(value) is junk


def test_mounting_hole_and_logo_footprints_are_no_parts():
    """AmpOne's P101-P103 are "PIN" symbols on MNT_HOLE_3mm_PTH; Duet's BC1 a 2D barcode."""
    from parse_boards import BoardData, Component, board_to_dict
    board = BoardData(name="b", slug="b", source="o/r", format="kicad_legacy", components=[
        Component(ref="P101", value=normalize_value("PIN", "P101"), footprint="MNT_HOLE_3mm_PTH",
                  package="MNT_HOLE_3mm_PTH"),
        Component(ref="BC1", value="SYM_2D_Barcode", footprint="2D_Barcode", package="2D_Barcode"),
        Component(ref="D14", value=normalize_value("PIN", "D14"), footprint="SOD-323", package="SOD-323"),
        Component(ref="D1", value="LED", footprint="0603", package="LED_0603_1608Metric_Silkscreen"),
    ])
    assert [(c["ref"], c["value"]) for c in board_to_dict(board)["components"]] == [
        ("D1", "LED"), ("D14", "pin diode")]


def _eagle_sheet(tmp_path, libraries: str, parts: str):
    sch = tmp_path / "board.sch"
    sch.write_text(f'''<?xml version="1.0"?><eagle><drawing><schematic><libraries>{libraries}</libraries>
      <parts>{parts}</parts><sheets/></schematic></drawing></eagle>''', encoding="utf-8")
    return sch


def test_eagle_padless_packages_and_wirepads_are_no_parts(tmp_path):
    """nrf9160-feather's ASSEMBLY1/PCB1/SOLDER1 cost placeholders sit on a package with no lands;
    the CANdiy shield's breakout pads come from the wirepad library."""
    from parsers.eagle import parse_schematic
    sch = _eagle_sheet(tmp_path, '''
      <library name="wolff-den"><packages><package name="PLACEHOLDER"><wire x1="0" y1="0" x2="1" y2="1"/></package>
        <package name="SOT23"><smd name="1"/><smd name="2"/><smd name="3"/></package></packages>
        <devicesets><deviceset name="ASSY-COST"><devices><device name="" package="PLACEHOLDER"/></devices></deviceset>
        <deviceset name="IC-TPS62840DLCR"><devices><device name="" package="SOT23"/></devices></deviceset></devicesets></library>
      <library name="wirepad"><packages><package name="1,6/0,8"><pad name="1"/></package></packages>
        <devicesets><deviceset name="1,6/0,8"><devices><device name="" package="1,6/0,8"/></devices></deviceset>
        </devicesets></library>''', '''
      <part name="ASSEMBLY1" library="wolff-den" deviceset="ASSY-COST" device=""/>
      <part name="U3" library="wolff-den" deviceset="IC-TPS62840DLCR" device=""/>
      <part name="SDA" library="wirepad" deviceset="1,6/0,8" device=""/>''')
    assert [c.ref for c in parse_schematic(sch)[0]] == ["U3"]


def test_eagle_wildcard_device_names_and_category_prefixes(tmp_path):
    """openinverter's IC9 "74*1G00" (technology AHC, package DCK) is 74AHC1G00DCK, PX4's Q601 "MMBT3906*"
    MMBT3906LT1SMD; nrf9160-feather's valueless "IC-BQ25170JDSGR" carries its MPN BQ25170JDSGR."""
    from parsers.eagle import parse_schematic
    sch = _eagle_sheet(tmp_path, '''
      <library name="lib"><packages><package name="SOT23"><smd name="1"/></package></packages><devicesets>
        <deviceset name="74*1G00"><devices><device name="DCK" package="SOT23"><technologies>
          <technology name="AHC"/></technologies></device></devices></deviceset>
        <deviceset name="MMBT3906*"><devices><device name="SMD" package="SOT23"><technologies>
          <technology name="LT1"/></technologies></device></devices></deviceset>
        <deviceset name="IC-BQ25170JDSGR"><devices><device name="" package="SOT23"><technologies>
          <technology name=""><attribute name="MPN" value="BQ25170JDSGR"/></technology></technologies></device>
        </devices></deviceset></devicesets></library>''', '''
      <part name="IC9" library="lib" deviceset="74*1G00" device="DCK" technology="AHC"/>
      <part name="Q601" library="lib" deviceset="MMBT3906*" device="SMD" technology="LT1"/>
      <part name="U5" library="lib" deviceset="IC-BQ25170JDSGR" device=""/>''')
    values = {c.ref: c.value for c in parse_schematic(sch)[0]}
    assert values["IC9"].startswith("74AHC1G00") and values["Q601"].startswith("MMBT3906")
    assert "*" not in values["IC9"] + values["Q601"]
    assert values["U5"] == "BQ25170JDSGR"


def test_legacy_reused_sheet_and_unannotated_f0_take_their_ar_references(tmp_path):
    """tinyPEPPER's ESC sheet is placed four times and was read once; NuDAC's U2, C3, C4 have F0 "U?"
    and their reference only in the AR Path line. Escaped backslashes and quotes are one character."""
    from parsers.kicad_legacy import parse_schematic
    root = tmp_path / "root.sch"
    root.write_text('EESchema Schematic File Version 4\n'
                    + "".join(f'$Sheet\nS 0 0 10 10\nU 5F00000{n}\nF0 "esc{n}" 50\nF1 "esc.sch" 50\n$EndSheet\n'
                              for n in (1, 2))
                    + '$EndSCHEMATC\n', encoding="utf-8")
    (tmp_path / "esc.sch").write_text(
        'EESchema Schematic File Version 4\n$Comp\nL Regulator_Linear:MCP1812 U?\nU 1 1 5C000001\nP 0 0\n'
        'AR Path="/5F000001/5C000001" Ref="U2"  Part="1" \nAR Path="/5F000002/5C000001" Ref="U12"  Part="1" \n'
        'F 0 "U?" H 0 0 50  0000 C CNN\nF 1 "MCP1812" H 0 0 50  0000 C CNN\n'
        'F 2 "Package_TO_SOT_SMD:SOT-23" H 0 0 50  0001 C CNN\nF 3 "" H 0 0 50  0001 C CNN\n'
        'F 4 "1N4007\\\\SMA \\"x\\"" H 0 0 50  0001 C CNN "Note"\n\t1    0 0\n$EndComp\n$EndSCHEMATC\n',
        encoding="utf-8")
    from parsers.kicad_legacy import _parse_f_line
    assert _parse_f_line('F 1 "1N4007\\\\SMA" H 0 0 50  0000 C CNN') == (1, "1N4007\\SMA", "")
    assert sorted(c.ref for c in parse_schematic(root)[0]) == ["U12", "U2"]
    assert normalize_value("1N4007\\SMA", "D1") == "1N4007"


def _kicad_pcb(tmp_path, footprints: str, version: str = "20231120"):
    pcb = tmp_path / "board.kicad_pcb"
    pcb.write_text(f'(kicad_pcb (version {version}) (net 1 "SIG") {footprints})', encoding="utf-8")
    return pcb


def test_copper_only_symbols_excluded_from_the_bom_stay(tmp_path):
    """TMF8829's JP1 and RockBLOCK's JP1-JP9 are in_bom no solder jumpers that carry nets; an in_bom no
    resistor is still left out."""
    from parsers.kicad import parse_schematic
    jumper = _kicad_symbol("JP1", "SolderJumper_3_Bridged12", "Jumper:SolderJumper_3_Bridged12",
                           "Jumper:SolderJumper-3_P1.3mm_Bridged12_RoundedPad1.0x1.5mm",
                           "00000000-0000-0000-0000-000000000001").replace("(in_bom yes)", "(in_bom no)")
    resistor = _kicad_symbol("R9", "10k", "Device:R", "Resistor_SMD:R_0402_1005Metric",
                             "00000000-0000-0000-0000-000000000002").replace("(in_bom yes)", "(in_bom no)")
    edge = _kicad_symbol("N5", "PCIe-Mini", "N_NonPart:PCIe-Mini", "N_NonPart:PCIe-Mini",
                         "00000000-0000-0000-0000-000000000003").replace("(in_bom yes)", "(in_bom no)")
    parts = {c.ref: c.value for c in parse_schematic(_kicad_sheet(tmp_path, jumper + resistor + edge))[0]}
    assert parts == {"JP1": "solder jumper (NC)", "N5": "PCIe-Mini"}


def test_layout_gives_footprints_and_references_the_schematic_lacks(tmp_path):
    """PocketSDR's USB-C J2 has no footprint in the schematic; uSMU's "L?" is L1 on the layout, which links
    it to a symbol path no longer in the schematic; stillpoint's U1 unit A has no footprint, unit B has."""
    from parsers.kicad import layout_parts, parse_schematic
    pcb = _kicad_pcb(tmp_path, '''
      (footprint "Connector_USB:USB_C_Receptacle_GCT_USB4105" (at 0 0) (path "/00000000-0000-0000-0000-000000000001")
        (property "Reference" "J2") (property "Value" "USB_C"))
      (footprint "Inductor_SMD:L_Taiyo-Yuden_MD-3030" (at 0 0) (path "/5c5e1490-aaba-4dc0-8ebe-286c734f20bf")
        (property "Reference" "L1") (property "Value" "4.7uH"))
      (footprint "Resistor_SMD:R_0402_1005Metric" (at 0 0) (path "/00000000-0000-0000-0000-000000000004")
        (property "Reference" "R5") (property "Value" "10k"))''')
    sch = _kicad_sheet(tmp_path, "\n".join([
        _kicad_symbol("J2", "USB_C_Receptacle_USB2.0", "Connector:USB_C_Receptacle_USB2.0", "",
                      "00000000-0000-0000-0000-000000000001"),
        _kicad_symbol("L?", "4.7uH", "Device:L", "Inductor_SMD:L_Taiyo-Yuden_MD-3030",
                      "c11e7270-a356-47cf-ad0e-243bf2a2e80b"),
        _kicad_symbol("R?", "10k", "Device:R", "Resistor_SMD:R_0402_1005Metric",
                      "00000000-0000-0000-0000-000000000004"),
        _kicad_symbol("U9", "LDO", "Device:R", "", "00000000-0000-0000-0000-000000000005"),
    ]))
    parts = {c.ref: c for c in parse_schematic(sch, layout=layout_parts(pcb))[0]}
    assert sorted(parts) == ["J2", "L1", "R5"]
    assert parts["J2"].value == "USB-C" and parts["L1"].value == "4.7uH"
    assert sorted(c.ref for c in parse_schematic(sch)[0]) == []


def test_pinless_symbols_and_test_points_are_no_parts(tmp_path):
    """SmartKnob's BOM-only Z5-Z10 (no_pin:no_pin) and uSMU's signal-named test pads; ULX3S's 433 MHz
    antenna on a test-point pad is a part."""
    from parsers.kicad import parse_schematic
    lib = ('(symbol "no_pin:no_pin" (in_bom yes) (on_board yes) (symbol "no_pin_0_1" (rectangle (start 0 0) (end 1 1))))'
           '(symbol "Device:Antenna" (in_bom yes) (on_board yes) (symbol "Antenna_1_1" (pin input line (at 0 0 0) (length 1)'
           ' (name "A") (number "1"))))')
    sch = _kicad_sheet(tmp_path, "\n".join([
        _kicad_symbol("Z6", "RotorScrew", "no_pin:no_pin", "smartknob:bom_only_no_pin", "00000000-0000-0000-0000-000000000001"),
        _kicad_symbol("AmpOut1", "Amp Out", "Connector:TestPoint", "TestPoint:TestPoint_Pad_D1.0mm",
                      "00000000-0000-0000-0000-000000000002"),
        _kicad_symbol("AE1", "433MHz", "Device:Antenna", "TestPoint:TestPoint_Pad_D1.0mm",
                      "00000000-0000-0000-0000-000000000003"),
    ]), lib_symbols=lib)
    parts = {c.ref: c.value for c in parse_schematic(sch)[0]}
    assert parts == {"AmpOut1": "test point", "AE1": "433MHz"}  # "test point" is dropped as junk


def test_pinless_symbols_naming_a_part_are_bom_lines(tmp_path):
    """PSLab's CR1225 cell, ScaleNode's CM4 module and the LLC converter's fuse clips are pinless symbols
    with part numbers; dropping them lost real BOM lines."""
    from parsers.kicad import parse_schematic
    lib = '(symbol "no_pin:no_pin" (in_bom yes) (on_board yes) (symbol "no_pin_0_1" (rectangle (start 0 0) (end 1 1))))'
    sch = _kicad_sheet(tmp_path, "\n".join([
        _kicad_symbol("Z1", "CR1225", "no_pin:no_pin", "Battery:BatteryHolder_CR1225",
                      "00000000-0000-0000-0000-000000000001", '(property "MPN" "IEC-CR1225" (at 0 0 0))'),
        _kicad_symbol("Z6", "RotorScrew", "no_pin:no_pin", "smartknob:bom_only_no_pin", "00000000-0000-0000-0000-000000000002"),
    ]), lib_symbols=lib)
    assert {c.ref for c in parse_schematic(sch)[0]} == {"Z1"}


def test_paste_only_pads_are_no_pins(tmp_path):
    """Olimex's LoRa U1 (QFN-28 plus its exposed pad) has three F.Paste-only "PAST" apertures; a KiCad 5
    layout marks no pins, and they were counted as a 30th pin."""
    from parsers.kicad import extract_part_pins
    pcb = _kicad_pcb(tmp_path, '''(footprint "QFN" (at 0 0) (fp_text reference "U1" (at 0 0) (layer F.SilkS))
        (pad 1 smd rect (at 0 0) (size 1 1) (layers F.Cu F.Paste F.Mask) (net 1 "SIG"))
        (pad 2 smd rect (at 1 0) (size 1 1) (layers F.Cu F.Paste F.Mask))
        (pad PAST smd rect (at 2 0) (size 1 1) (layers F.Paste)))''', version="20171130")
    pins, _ = extract_part_pins(pcb, {"U1"})
    assert set(pins["U1"].values()) == {"1", "2"}
    # KiCad 4 boards can rename copper: Crazyflie's pads are on Front_L1/Back_L4
    renamed = _kicad_pcb(tmp_path, '''(footprint "SOT" (at 0 0) (fp_text reference "U3" (at 0 0) (layer F.SilkS))
        (pad 1 smd rect (at 0 0) (size 1 1) (layers Front_L1 F.Paste F.Mask) (net 1 "SIG"))
        (pad 2 smd rect (at 1 0) (size 1 1) (layers Front_L1 F.Paste F.Mask)))''', version="20171130")
    assert set(extract_part_pins(renamed, {"U3"})[0]["U3"].values()) == {"1", "2"}


def test_generic_pin_names_keep_their_number_on_kicad_10(tmp_path):
    """A KiCad 10 layout whose only named pads are connector "Pin_<n>" on pad <n> can't be told from the
    number-appending format; stripping made "Pin@1"."""
    from parsers.kicad import _pads_name_with_number, _parse_sexpr
    text = '''(kicad_pcb (version 20260206) (footprint "J" (property "Reference" "J1")
        (pad "1" smd rect (pinfunction "Pin_1") (net 1 "A")) (pad "2" smd rect (pinfunction "Pin_2") (net 2 "B"))))'''
    assert not _pads_name_with_number(_parse_sexpr(text)[0])
    assert _pads_name_with_number(_parse_sexpr(text.replace('"Pin_2"', '"SDA_2"'))[0])


@pytest.mark.parametrize("footprint,expected", [
    ("CellKeeper_Local:Package_SO__SOIC-8_3.9x4.9mm_P1.27mm", "SOIC-8"),  # S3XY's flattened project library
    ("BMS_Library__TDSON-8", "TDSON-8"),
    ("WQFN-HR18__RYK", "WQFN-HR18__RYK"),  # TI's package name, no library
])
def test_flattened_library_prefixes(footprint, expected):
    assert normalize_footprint(footprint, "U1") == expected


@pytest.mark.parametrize("value,ref,expected", [
    ("R22", "R65", "220mohm"),  # Prusa Buddy's stepper sense resistors, RKM code
    ("1,000", "R1", "1kohm"), ("1,000uF", "C1", "1000uF"), ("4,7K", "R1", "4.7kohm"),  # thousands vs decimal
    ("Conn\nHeader", "J1", "Conn Header"),
])
def test_rkm_thousands_and_line_breaks(value, ref, expected):
    assert normalize_value(value, ref) == expected


def test_review_attribute_fixes():
    from parsers.common import build_attributes, is_useful_description
    # HackRF Pro's Murata "W" parts: ±0.05 pF and ±0.05 nH; Blues Mojo's unsigned "0.1" stays a fraction (10%)
    assert build_attributes({"Tolerance": "±0.05"}, None, "C51") == {"tolerance": "0.05pF"}
    assert build_attributes({"Tolerance": "±0.05"}, None, "L16") == {"tolerance": "0.05nH"}
    assert build_attributes({"Tolerance": "0.1", "MPN": "C0805C474K5RACTU"}, None, "C3")["tolerance"] == "10%"
    # Notecarrier-F's numbered supplier pairs; "*" names nothing
    assert build_attributes({"SUPPLIER 1": "Digi-Key", "SUPPLIER PART NUMBER 1": "490-3261-1-ND"}) == {
        "digikey": "490-3261-1-ND"}
    assert build_attributes({"SUPPLIER 1": "Digi-Key", "SUPPLIER PART NUMBER 1": "*"}) == {}
    assert build_attributes({"SUPPLIER 1": "Texas Instruments", "SUPPLIER PART NUMBER 1": "TPD1E1B04DPYR",
                             "MPN": "TPD1E1B04DPYR"}) == {"mpn": "TPD1E1B04DPYR"}
    assert build_attributes({"Part Number": "Virtual Component - DNP"}, None, "JP3") == {}
    # A fuse's or switch's rating, or a resistor array, is no generic text
    assert is_useful_description("Fuse Chip Very Fast Acting 3.5A 32V 0603")
    assert is_useful_description("Resistor array 100R 5% 2506")
    assert not is_useful_description("Resistor 10k ±1% 0402")
    assert not is_useful_description("Zener diode, small symbol, filled shape")
    assert not is_useful_description("Bidirectional transient-voltage-suppression diode")


def test_review_value_and_net_fixes():
    from parse_boards import _is_power_net, extract_inline_specs, infer_net_names, Net
    assert extract_inline_specs("0.1uF (50V)") == ("0.1uF", {"voltage": "50V"})  # internal-usb-hub C45
    assert _is_power_net("+5VA") and _is_power_net("+3V3D")  # ch32v305's op-amp rail
    nets = [Net(name="Net-(U1-Pad1)", pins=["U1.+3.3V", "R1.1"]), Net(name="Net-(U1-Pad2)", pins=["U1.+5V", "R2.1"])]
    infer_net_names(nets, {"U1", "R1", "R2"})
    assert [n.name for n in nets] == ["3_3V", "5V"]
    from parse_boards import _JUNK_FOOTPRINT  # "logo" inside "AnalogOut" is no logo
    assert not _JUNK_FOOTPRINT.search("Connector_AnalogOut_1x02") and _JUNK_FOOTPRINT.search("OSHW_Logo")


@pytest.mark.parametrize("ref,value,footprint,junk", [
    ("H5", "PZ254V-11-02P", "PinHeader_1x02_P2.54mm_Vertical", False),  # rp569's fitted 2-pin header
    ("H1", "MountingHole", "MountingHole:MountingHole_3.2mm_M3", True),
    ("H2", "~", "Custom:Pad", True),
    ("MH1", "M", "OneSided_MPad", True),  # PSLab's SMT nuts
    ("H3", "SLJ", "shapes3D:Sam_J", False),
])
def test_h_refs_are_holes_only_when_they_say_so(ref, value, footprint, junk):
    from parsers.common import is_junk_ref
    assert is_junk_ref(ref, value, footprint) is junk
    # Cheap FOCer 2's H3 "SLJ" is a Mechanical:MountingHole symbol
    assert is_junk_ref("H3", "SLJ", "shapes3D:Sam_J", "Mechanical:MountingHole")


@pytest.mark.parametrize("footprint,expected", [
    ("Battery:BatteryHolder_Keystone_3034_1x20mm", "coin cell holder"),
    ("Battery:BatteryHolder_Keystone_3001_1x12mm", "coin cell holder"),
    ("JST_PH_S2B-PH-SM4-TB_1x02-1MP_P2.00mm_Horizontal", "battery connector"),
    ("bat", "battery connector"),
    ("BatteryHolder_MPD_BH-18650-PC2", "battery holder"),
])
def test_battery_cell_symbol_by_footprint(footprint, expected):
    """Battery_Cell was a coin cell holder on JST connectors (Feather nRF7002, MEKO) and the IP5328P's pads."""
    assert normalize_connector_value(normalize_value("Battery_Cell", "BT1"), footprint, "BT1") == expected


@pytest.mark.parametrize("raw,ref,expected", [
    ("200mA", "RT1", "200mA"),  # BMS-5S50's PTC fuse read 200mohm
    ("MPZ1608R391AT", "FB1", "390ohm"),  # mowi FB1 read 1.60839kohm
    ("FERRITE-120-100MHZ-0402", "FB1", "120ohm"),  # nrf9160-feather FB1 read 10uH
    ("LPS3010-103MLB", "L4", "10uH"),  # HealthyPi 6 L4-L7 read 10mH
    ("USB_B_Mini", "J2", "USB Mini-B"),
    ("USBB1-FRWH-4A(USB-Ax2)", "USB_HOST1-2", "dual USB-A"),
    ("1,5uH", "L1", "1.5uH"), ("4,7K", "R2", "4.7kohm"), ("221.k", "R34", "221kohm"),
    ("4.7p +/-0.1pF", "C91", "4.7pF"),
    ("PIN", "P101", "PIN"), ("PIN", "D14", "pin diode"),
])
def test_review_value_fixes(raw, ref, expected):
    assert normalize_value(raw, ref) == expected


@pytest.mark.parametrize("raw,value,specs", [
    ("0.1uF 16V-X5R", "0.1uF", {"voltage": "16V", "dielectric": "X5R"}),
    ("10n 1kV", "10n", {"voltage": "1000V"}),
    ("0.1uF 50V(10%)", "0.1uF", {"voltage": "50V", "tolerance": "10%"}),
    ("4.7p C0G +/-0.1pF", "4.7p", {"dielectric": "C0G", "tolerance": "0.1pF"}),
    ("10u,50V", "10u", {"voltage": "50V"}),
    ("10k_1%_0.1W_0603", "10k", {"tolerance": "1%", "power": "0.1W"}),
    ("100n_X7R_1005M", "100n", {"dielectric": "X7R"}),
    ("100 ohm, 4 A", "100 ohm, 4 A", {}),  # a comma that splits off no rating stays
    ("4,7K", "4,7K", {}),
])
def test_inline_ratings_written_together(raw, value, specs):
    """Blues' "0.1uF 16V-X5R", "10n 1kV"; zigbee-rotary-dimmer's "0.1uF 50V(10%)"; logic-boole's
    "4.7p C0G +/-0.1pF"; VESC's "10u,50V"; io-link's "10k_1%_0.1W_0603"."""
    assert extract_inline_specs(raw) == (value, specs)


def test_part_number_fields_keep_the_first_alternate_and_lcsc_urls_their_number():
    from parsers.common import build_attributes
    assert build_attributes({"MPN": "HMK107B7104MA-T or similar"}) == {"mpn": "HMK107B7104MA-T"}
    assert build_attributes({"MPN": "742792662 or BK1608HS102-T, PE-0603FB102ST or similar"}) == {"mpn": "742792662"}
    assert build_attributes({"LCSC": "C6186, C35879, or others"}) == {"lcsc": "C6186"}
    assert build_attributes({"MPN": "DF2S6.2FS,L3M"}) == {"mpn": "DF2S6.2FS,L3M"}  # Toshiba's comma stays
    assert build_attributes({"LCSC": "https://www.lcsc.com/product-detail/Tactile-Switches_XKB_C720477.html"}) == {
        "lcsc": "C720477"}


def test_mfr_number_and_lcsc_part_number_fields():
    """PSLab Mini's "Mfr Number"/"Part Number (LCSC)", PSLab's "Mfr No.", Yote's "Mfg Part #"."""
    from parsers.common import build_attributes
    assert build_attributes({"Mfr Number": "CC0603KRX7R9BB104", "Part Number (LCSC)": "C14663"}) == {
        "mpn": "CC0603KRX7R9BB104", "lcsc": "C14663"}
    assert build_attributes({"Mfg Part #": "GRM033R61A104KE15D"}) == {"mpn": "GRM033R61A104KE15D"}
    assert build_attributes({"Mfr No.": "RR0816P-103-D"}) == {"mpn": "RR0816P-103-D"}


@pytest.mark.parametrize("fields,ref,expected", [
    ({"MPN": "C0805C474K5RACTU", "Tolerance": "0.1"}, "C3", {"tolerance": "10%"}),  # Blues Mojo: Altium 0.1 = 10%
    ({"MPN": "RG3216P-4703-B-T1", "Tolerance": "0.1"}, "R27", {}),  # COVG: 0.1%, not decodable: dropped
    ({"Tolerance": "X5R"}, "C1", {"dielectric": "X5R"}),  # STMBL's dielectric in the tolerance field
    ({"Tolerance": "10k"}, "R50", {}),
    ({"Tolerance": "±1%"}, "R1", {"tolerance": "±1%"}), ({"Tolerance": "0.25pF"}, "C1", {"tolerance": "0.25pF"}),
])
def test_tolerance_fields_hold_tolerances(fields, ref, expected):
    from parsers.common import build_attributes
    attrs = build_attributes(fields, ref=ref)
    assert {k: v for k, v in attrs.items() if k != "mpn"} == expected


@pytest.mark.parametrize("value,ref,mpn,expected", [
    ("Ferrite_Bead_Small", "FB1", "BLM18KG601SN1D", "600ohm"),  # Whistler: the MPN names it
    ("Ferrite_Bead_Small", "FB1", "", "ferrite bead"),
    ("R", "R16", "", "resistor"), ("CP", "C2", "", "polarized capacitor"), ("L", "L3", "", "inductor"),
    ("D_Bridge_+-AA", "D1", "", "bridge rectifier"), ("R_Shunt_US", "R1", "", "shunt resistor"),
    ("PoE_Transformer", "T1", "", "PoE transformer"), ("Crystal", "Y1", "", "crystal"),
    ("C", "J7", "AMT0440005TH0000G", "C"),  # a connector's label, not a capacitor symbol
    ("TBD", "C52", "GJM1555C1H1R0WB01D", "1pF"),  # PSLab Mini's antenna match: the MPN gives the value
    ("TBD", "L6", "LQG15HS2N7S02D", "2.7nH"),
    ("TBD", "C53", "", "TBD"),
])
def test_symbol_names_and_placeholders_take_the_part_number(value, ref, mpn, expected):
    from parse_boards import value_from_part_number
    assert value_from_part_number(value, ref, {"mpn": mpn} if mpn else {}) == expected


@pytest.mark.parametrize("text,useful", [
    ("Unpolarized capacitor, small symbol", False), ("Resistor, small symbol", False),
    ("Resistor, US symbol", False), ("Ferrite bead, small symbol", False), ("Fuses", False), ("JUMPER", False),
    ("None", False), ("Features", False),
    ("Generic connectable mounting pin connector, single row, 01x02, script generated", False),
    ("Ceramic Capacitors For new designs, use the packages preceded by an '_'", False),
    ("coaxial connector (BNC, SMA, SMB, SMC, Cinch/RCA, LEMO, ...)", False),
    ("Not for new designs. Use 8mm variant. SMA PCB Edge Mount connector", False),
    ("Schottky diode", True), ("Solder Jumper, 2-pole, closed/bridged", True),
])
def test_library_template_descriptions(text, useful):
    from parsers.common import is_useful_description
    assert is_useful_description(text) is useful


def test_placeholder_layout_has_no_footprints(tmp_path):
    """Flipper Zero DIY's empty PCB gave a schematic-only board KiCad's default "2 layers"."""
    from parse_boards import layout_has_footprints
    empty = tmp_path / "empty.kicad_pcb"
    empty.write_text('(kicad_pcb (version 20221018) (layers (0 "F.Cu" signal) (31 "B.Cu" signal)))', encoding="utf-8")
    assert not layout_has_footprints(empty) and not layout_has_footprints(tmp_path / "missing.kicad_pcb")
    assert layout_has_footprints(_kicad_pcb(tmp_path, '(footprint "R" (at 0 0) (property "Reference" "R1"))'))


def test_signed_pin_names_name_their_nets():
    """Pipad's amplifier inputs "IN+"/"IN-" both became "IN" (then IN_2...)."""
    from parse_boards import Net, infer_net_names
    nets = [Net(name="Net-(U1-Pad1)", pins=["U1.IN+", "R1.1"]), Net(name="Net-(U1-Pad2)", pins=["U1.IN-", "R2.1"]),
            Net(name="Net-(U2-Pad3)", pins=["U2.+IN", "R3.1"]), Net(name="Net-(U2-Pad4)", pins=["U2.SERCOM0+3", "R4.1"]),
            Net(name="N$5", pins=["IC5.A.-IN", "R5.1"])]
    infer_net_names(nets, {"U1", "U2", "IC5", "R1", "R2", "R3", "R4", "R5"})
    assert [n.name for n in nets] == ["INP", "INN", "INP_2", "SERCOM0_3", "A_INN"]


def test_outline_drawn_inside_a_footprint(tmp_path):
    """SparkFun's RedBoard ESP32-P4, Feather nRF7002 and OpenESC draw Edge.Cuts in a footprint; its
    graphics are relative to the footprint and unrotated."""
    from parsers.kicad import parse_pcb
    pcb = _kicad_pcb(tmp_path, '''(footprint "outline" (at 100 50 90) (property "Reference" "REF**")
        (fp_rect (start -10 -5) (end 10 5) (layer "Edge.Cuts")))''')
    _, outline, _, _, _ = parse_pcb(pcb, set())
    assert (outline.width, outline.height) == (10.0, 20.0)


@pytest.mark.parametrize("footprint,expected", [
    ("MN_0402_0603", "MN_0402_0603"),  # Blues: an 0402 or 0603 pad set (XI's R20-R23 are 0603)
    ("Capacitor_SMD:C_0201_0603Metric", "0201"),
    ("ESP32-­C3-­MINI­-1", "ESP32-C3-MINI-1"),  # Olimex: soft hyphens
])
def test_footprint_names(footprint, expected):
    assert normalize_footprint(footprint, "R1") == expected


def test_soft_hyphens_in_text_are_hyphens():
    from parsers.common import truncate
    assert truncate("802.11 b/g/n Wi­Fi module, ESP32­C3 SoC, RISC­V", 80) == (
        "802.11 b/g/n Wi-Fi module, ESP32-C3 SoC, RISC-V")
