from revcad_engine.templates import (
    TEMPLATES,
    prepare,
    question_for,
    required_names,
    templates_json,
    validate_spec,
)
from revcad_engine.schema import PartSpec


def _codes(issues):
    return {i.code for i in issues}


def test_registry_has_all_templates():
    assert set(TEMPLATES) == {
        "bracket",
        "adapter_plate",
        "bushing",
        "spacer",
        "box",
        "keycap",
    }
    data = templates_json()
    assert len(data) == 6
    for t in data:
        assert t["id"] and t["title"] and t["params"]
        for p in t["params"]:
            assert p["kind"] in {"length_mm", "count", "bool", "angle_deg"}


def test_unknown_param_is_error():
    params, issues, missing = prepare(
        "spacer",
        {"outer_diameter_mm": 12, "inner_diameter_mm": 6, "length_mm": 10, "foo_mm": 1},
    )
    assert "E_UNKNOWN_PARAM" in _codes(issues)
    assert not missing


def test_missing_required_reported():
    params, issues, missing = prepare("spacer", {"outer_diameter_mm": 12, "length_mm": 10})
    assert missing == ["inner_diameter_mm"]
    assert params == {"outer_diameter_mm": 12.0, "length_mm": 10.0}


def test_type_error_for_string():
    _, issues, _ = prepare(
        "spacer", {"outer_diameter_mm": "12", "inner_diameter_mm": 6, "length_mm": 10}
    )
    assert "E_TYPE" in _codes(issues)


def test_range_error():
    _, issues, _ = prepare(
        "spacer", {"outer_diameter_mm": 12, "inner_diameter_mm": 6, "length_mm": 0.1}
    )
    assert "E_RANGE" in _codes(issues)


def test_count_must_be_integer():
    _, issues, _ = prepare(
        "bracket",
        {
            "length_mm": 60,
            "width_mm": 25,
            "thickness_mm": 4,
            "hole_diameter_mm": 3.4,
            "holes_per_flange": 1.5,
        },
    )
    assert "E_TYPE" in _codes(issues)


def test_bushing_wall_constraint():
    _, issues, _ = prepare(
        "bushing", {"outer_diameter_mm": 10, "inner_diameter_mm": 9.5, "length_mm": 10}
    )
    assert "E_CONSTRAINT" in _codes(issues)


def test_bushing_flange_requires_both_values():
    _, issues, _ = prepare(
        "bushing",
        {
            "outer_diameter_mm": 20,
            "inner_diameter_mm": 8,
            "length_mm": 10,
            "flange_diameter_mm": 30,
        },
    )
    assert "E_CONSTRAINT" in _codes(issues)


def test_bracket_derives_optionals():
    params, issues, missing = prepare(
        "bracket",
        {"length_mm": 60, "width_mm": 25, "thickness_mm": 4, "hole_diameter_mm": 3.4},
    )
    assert not missing
    assert not [i for i in issues if i.severity == "error"]
    assert params["holes_per_flange"] == 1
    assert params["hole_inset_mm"] == 3.7
    assert params["hole_pitch_mm"] == 8.5


def test_bracket_holes_do_not_fit():
    _, issues, _ = prepare(
        "bracket",
        {
            "length_mm": 12,
            "width_mm": 25,
            "thickness_mm": 4,
            "hole_diameter_mm": 3.4,
            "holes_per_flange": 2,
            "hole_inset_mm": 3.7,
            "hole_pitch_mm": 8.5,
        },
    )
    assert "E_CONSTRAINT" in _codes(issues)


def test_adapter_plate_hole_fit_constraint():
    _, issues, _ = prepare(
        "adapter_plate",
        {
            "length_mm": 40,
            "width_mm": 40,
            "thickness_mm": 5,
            "hole_diameter_mm": 4.5,
            "hole_spacing_x_mm": 39,
            "hole_spacing_y_mm": 20,
        },
    )
    assert "E_CONSTRAINT" in _codes(issues)


def test_fdm_warnings():
    _, issues, _ = prepare(
        "box", {"length_mm": 60, "width_mm": 40, "height_mm": 20, "wall_mm": 1.0}
    )
    assert "W_MIN_WALL" in _codes(issues)
    assert not [i for i in issues if i.severity == "error"]


def test_small_hole_warning():
    _, issues, _ = prepare(
        "spacer", {"outer_diameter_mm": 8, "inner_diameter_mm": 2.0, "length_mm": 5}
    )
    # spacer has no hole_diameter warning source, only wall; and 3mm wall => no warnings
    assert not [i for i in issues if i.severity == "error"]
    _, issues, _ = prepare(
        "bracket",
        {"length_mm": 60, "width_mm": 25, "thickness_mm": 4, "hole_diameter_mm": 1.8},
    )
    assert "W_SMALL_HOLE" in _codes(issues)


def test_unknown_template_in_spec():
    _, issues, missing = validate_spec(PartSpec(template="does_not_exist", params={}))
    assert "E_UNKNOWN_TEMPLATE" in _codes(issues)
    assert missing == []


def test_required_names_and_question():
    assert required_names("spacer") == [
        "outer_diameter_mm",
        "inner_diameter_mm",
        "length_mm",
    ]
    assert "мм" in question_for("spacer", "outer_diameter_mm")


def test_keycap_has_no_required_params_and_derives_defaults():
    params, issues, missing = prepare("keycap", {})
    assert not missing
    assert not [i for i in issues if i.severity == "error"]
    assert params["width_mm"] == 18.2 and params["depth_mm"] == 18.2
    assert params["height_mm"] == 8.0
    assert params["wall_mm"] == 1.4 and params["taper_mm"] == 2.0
    assert params["corner_radius_mm"] == 2.5 and params["top_thickness_mm"] == 1.6
    assert params["dish_depth_mm"] == 0.5 and params["stem_depth_mm"] == 4.2


def test_keycap_2u_flat_top():
    params, issues, missing = prepare(
        "keycap", {"width_mm": 37.25, "height_mm": 9.0, "dish_depth_mm": 0}
    )
    assert not missing
    assert not [i for i in issues if i.severity == "error"]
    assert params["dish_depth_mm"] == 0.0
    assert params["width_mm"] == 37.25


def test_keycap_constraints_and_warnings():
    _, issues, _ = prepare("keycap", {"wall_mm": 1.0})
    assert "W_MIN_WALL" in _codes(issues)
    assert not [i for i in issues if i.severity == "error"]

    _, issues, _ = prepare("keycap", {"taper_mm": 7.0})
    assert "E_CONSTRAINT" in _codes(issues)

    _, issues, _ = prepare("keycap", {"height_mm": 4.5})
    assert "E_CONSTRAINT" in _codes(issues)

    _, issues, _ = prepare("keycap", {"stem_depth_mm": 6.0, "height_mm": 8.0})
    assert "E_CONSTRAINT" in _codes(issues)

    _, issues, _ = prepare("keycap", {"dish_depth_mm": 2.0, "taper_mm": 3.5})
    assert "E_CONSTRAINT" in _codes(issues)
