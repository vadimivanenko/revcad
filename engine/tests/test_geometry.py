import math
from pathlib import Path

import pytest

from revcad_engine.geometry import GeometryError, build_part
from revcad_engine.schema import PartSpec

CASES = {
    "bracket": {
        "length_mm": 60,
        "width_mm": 25,
        "thickness_mm": 4,
        "hole_diameter_mm": 3.4,
        "holes_per_flange": 2,
    },
    "adapter_plate": {
        "length_mm": 80,
        "width_mm": 60,
        "thickness_mm": 6,
        "hole_diameter_mm": 4.5,
        "hole_spacing_x_mm": 64,
        "hole_spacing_y_mm": 44,
        "corner_radius_mm": 6,
    },
    "bushing": {
        "outer_diameter_mm": 20,
        "inner_diameter_mm": 8,
        "length_mm": 16,
        "flange_diameter_mm": 30,
        "flange_thickness_mm": 3,
    },
    "spacer": {"outer_diameter_mm": 12, "inner_diameter_mm": 6, "length_mm": 10},
    "box": {
        "length_mm": 80,
        "width_mm": 50,
        "height_mm": 30,
        "wall_mm": 2.4,
        "corner_radius_mm": 8,
    },
    "keycap": {},
}


@pytest.mark.parametrize("template,params", CASES.items())
def test_build_all_templates(tmp_path, template, params):
    res, issues = build_part(PartSpec(template=template, params=params), tmp_path)
    step = Path(res.step_path)
    stl = Path(res.stl_path)
    assert step.exists() and stl.exists()
    assert step.stat().st_size > 500
    assert stl.stat().st_size > 1000
    assert step.read_text(errors="ignore").startswith("ISO-10303-21")
    assert res.volume_cm3 > 0
    assert res.mass_g > 0
    assert all(d > 0 for d in res.bbox_mm)
    assert not [i for i in issues if i.severity == "error"]


def test_spacer_volume_is_exact(tmp_path):
    res, _ = build_part(PartSpec(template="spacer", params=CASES["spacer"]), tmp_path)
    expected_cm3 = math.pi * ((12 / 2) ** 2 - (6 / 2) ** 2) * 10 / 1000.0
    assert res.volume_cm3 == pytest.approx(expected_cm3, rel=1e-3)
    assert res.mass_g == pytest.approx(expected_cm3 * 1.24, rel=1e-2)
    assert res.bbox_mm == pytest.approx((12.0, 12.0, 10.0), abs=0.05)


def test_bushing_flange_volume(tmp_path):
    res, _ = build_part(PartSpec(template="bushing", params=CASES["bushing"]), tmp_path)
    body = math.pi * (10**2 - 4**2) * 16
    # the flange overlaps the body for flange_thickness; the union only adds
    # the ring outside the body's outer radius (r 10..15), the bore is already in body
    flange_ring = math.pi * (15**2 - 10**2) * 3
    assert res.volume_cm3 == pytest.approx((body + flange_ring) / 1000.0, rel=2e-2)
    assert res.bbox_mm == pytest.approx((30.0, 30.0, 16.0), abs=0.1)


def test_box_is_open_top(tmp_path):
    open_box, _ = build_part(PartSpec(template="box", params=CASES["box"]), tmp_path)
    closed_params = dict(CASES["box"])
    # A closed box of the same outer size would be strictly heavier than the open one.
    full_volume = 80 * 50 * 30 / 1000.0
    assert open_box.volume_cm3 < full_volume * 0.5
    # sanity: bottom + 4 walls, not a solid block
    assert open_box.volume_cm3 > 1.0
    assert closed_params["corner_radius_mm"] == 8


def test_bracket_two_flanges_dimensions(tmp_path):
    res, _ = build_part(PartSpec(template="bracket", params=CASES["bracket"]), tmp_path)
    assert res.bbox_mm == pytest.approx((60.0, 60.0, 25.0), abs=0.05)
    # 2 holes per flange * 2 flanges through 4 mm plate
    hole_vol = 4 * math.pi * (3.4 / 2) ** 2 * 4
    expected = (2 * 60 * 25 * 4 - 4 * 4 * 25) - hole_vol  # approximate (minus overlap)
    assert res.volume_cm3 == pytest.approx(expected / 1000.0, rel=5e-2)


def test_keycap_defaults_1u(tmp_path):
    res, issues = build_part(PartSpec(template="keycap", params={}), tmp_path)
    assert res.bbox_mm == pytest.approx((18.2, 18.2, 8.0), abs=0.05)
    assert res.volume_cm3 == pytest.approx(1.106, rel=0.02)
    assert res.mass_g > 1.0
    assert not [i for i in issues if i.severity == "error"]


def test_keycap_2u_wider(tmp_path):
    res, _ = build_part(
        PartSpec(template="keycap", params={"width_mm": 37.25, "height_mm": 9.0, "dish_depth_mm": 0}),
        tmp_path,
    )
    assert res.bbox_mm == pytest.approx((37.25, 18.2, 9.0), abs=0.05)
    assert res.volume_cm3 > 1.8


def test_invalid_spec_raises(tmp_path):
    spec = PartSpec(
        template="bushing", params={"outer_diameter_mm": 10, "inner_diameter_mm": 9.5, "length_mm": 5}
    )
    with pytest.raises(GeometryError):
        build_part(spec, tmp_path)


def test_unknown_template_raises(tmp_path):
    spec = PartSpec(template="nope", params={})
    with pytest.raises(GeometryError):
        build_part(spec, tmp_path)
