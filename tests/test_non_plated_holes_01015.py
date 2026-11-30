"""0.10.15: jlc_get_pinout(footprint=true) left out a footprint's non-plated holes (EasyEDA HOLE
shapes), so a track could be drawn across a locating peg (Molex C240840, TYPE-C-31-M-12 C165948).
No network: real shapes from an EasyEDA export."""

import math

import pytest

from pcbparts_mcp.pinout import parse_easyeda_footprint

# PJ-320B audio jack (C18594): two locating pegs, 6 mm apart, HOLE radius 2.5591 units (Ø1.3 mm)
PADS = [
    "PAD~RECT~4222.919~3055.721~11.811~5.9055~1~~1~0~~0~gge108~0~~Y~0~0~0.2~4222.919,3055.7205",
    "PAD~RECT~4254.415~3063.595~11.811~5.9055~1~~2~0~~0~gge123~0~~Y~0~0~0.2~4254.415,3063.5945",
    "PAD~RECT~4222.919~3083.28~11.811~5.9055~1~~3~0~~0~gge138~0~~Y~0~0~0.2~4222.919,3083.2795",
]
HOLES = ["HOLE~4238.667~3078.949~2.5591~gge90~0", "HOLE~4238.667~3055.327~2.5591~gge78~0"]


def footprint(*shapes):
    return {"dataStr": {"head": {"x": 4238.667, "y": 3069.5, "c_para": {"package": "AUDIO-SMD_PJ-320B"}},
                        "shape": list(shapes)}}


def test_pegs_listed():
    parsed = parse_easyeda_footprint(footprint(*PADS, *HOLES))
    assert parsed["non_plated_holes"] == [{"x": 0.0, "y": -3.6, "diameter": 1.3}, {"x": 0.0, "y": 2.4, "diameter": 1.3}]
    assert parsed["pad_count"] == 3 and [p["number"] for p in parsed["pads"]] == ["1", "2", "3"]  # pads unchanged


@pytest.mark.parametrize("holes, expected", [
    ([(-1.27, 2.16, 1.3)], [{"x": -1.27, "y": 2.16, "diameter": 1.3}]),
    ([(2.9, -1.206, 0.6), (-2.9, -1.206, 0.6)], [{"x": -2.9, "y": -1.206, "diameter": 0.6},
                                                 {"x": 2.9, "y": -1.206, "diameter": 0.6}]),
], ids=["C240840", "C165948"])
def test_the_reported_parts(holes, expected):
    """The report's positions and diameters (mm), as HOLE shapes; C165948's pegs are 0.3 mm radius in
    EasyEDA and drill as 0.600 mm."""
    shapes = [f"HOLE~{4238.667 + x / 0.254:.4f}~{3069.5 + y / 0.254:.4f}~{d / 2 / 0.254:.4f}~gge{n}~0"
              for n, (x, y, d) in enumerate(holes)]
    assert parse_easyeda_footprint(footprint(*PADS, *shapes))["non_plated_holes"] == expected


def test_none_is_an_answer():
    assert parse_easyeda_footprint(footprint(*PADS))["non_plated_holes"] == []


@pytest.mark.parametrize("bad", ["HOLE~", "HOLE~1~2", "HOLE~a~b~c~g~0", "HOLE~1~2~0~g~0", "HOLE~1~2~-1~g~0",
                                 "HOLE~nan~2~2.5~g~0", "HOLE~1~2~inf~g~0"],
                         ids=["empty", "short", "words", "zero", "negative", "nan", "inf"])
def test_unreadable_hole_skipped(bad):
    parsed = parse_easyeda_footprint(footprint(*PADS, bad, HOLES[0]))
    assert parsed["non_plated_holes"] == [{"x": 0.0, "y": 2.4, "diameter": 1.3}]


@pytest.mark.parametrize("field", [2, 4, 9, 11, 13], ids=["x", "width", "hole", "rotation", "slot"])
def test_pad_that_is_not_a_number_skipped(field):
    """"nan" reads as a float: NaN isn't JSON, and as a rotation it raised."""
    bad = PADS[0].split("~")
    bad[field] = "nan"
    assert parse_easyeda_footprint(footprint("~".join(bad), *PADS[1:]))["pad_count"] == 2


def test_holes_alone_are_not_a_footprint():
    assert parse_easyeda_footprint(footprint(*HOLES)) is None


def test_an_origin_that_is_not_a_number():
    data = footprint(*PADS, *HOLES)
    data["dataStr"]["head"]["x"] = "nan"
    parsed = parse_easyeda_footprint(data)
    assert all(math.isfinite(v) for p in parsed["pads"] for v in (p["x"], p["y"]))
    assert all(math.isfinite(h["x"]) for h in parsed["non_plated_holes"])


def test_huge_positions_have_a_pitch():
    """Squaring a 1e200 distance overflowed (OverflowError, not caught by jlc_get_pinout)."""
    far = [p.replace("~4222.919~", "~1e200~") for p in PADS]
    assert parse_easyeda_footprint(footprint(*far))["pad_count"] == 3


def test_sizes_past_a_floats_range_are_skipped():
    big_hole = PADS[0].split("~")
    big_hole[9] = "1e308"  # doubled for the diameter: infinity
    parsed = parse_easyeda_footprint(footprint("~".join(big_hole), *PADS[1:], HOLES[0], "HOLE~1~2~1e308~g~0"))
    assert parsed["pad_count"] == 2 and len(parsed["non_plated_holes"]) == 1
