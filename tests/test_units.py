"""Unit conversion and shop formatting."""

from pcf.units import (
    bore_to_nps,
    coord_to_inch_factor,
    format_feet_inches,
    format_nps,
)


def test_coord_factors():
    assert coord_to_inch_factor("INCH") == 1.0
    assert abs(coord_to_inch_factor("MM") - 1 / 25.4) < 1e-12
    assert abs(coord_to_inch_factor("MM-HUNDREDTHS") - 0.01 / 25.4) < 1e-12
    assert abs(coord_to_inch_factor("M") - 39.3700787) < 1e-4


def test_bore_to_nps_metric_mapping():
    assert bore_to_nps(50, "MM") == 2.0
    assert bore_to_nps(150, "MM") == 6.0
    assert bore_to_nps(1.5, "INCH") == 1.5
    assert bore_to_nps(24, "INCH-SIXTEENTH") == 1.5


def test_format_nps():
    assert format_nps(2.0) == '2"'
    assert format_nps(1.5) == '1-1/2"'
    assert format_nps(0.5) == '1/2"'


def test_format_feet_inches():
    assert format_feet_inches(0.0625) == '1/16"'
    assert format_feet_inches(9.5) == '9 1/2"'
    assert format_feet_inches(14.75) == '14 3/4"'
    assert format_feet_inches(24.0) == "2'-0\""
    assert format_feet_inches(162.5625) == "13'-6 9/16\""
    # rounds to nearest 1/16
    assert format_feet_inches(10.04) == '10 1/16"'
    assert format_feet_inches(10.02) == '10"'
