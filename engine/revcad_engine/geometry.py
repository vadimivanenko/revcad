"""Geometry builders (build123d / OpenCASCADE) and exporters for RevCAD v1."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .schema import Issue, PartSpec
from .templates import TEMPLATES, prepare

PLA_DENSITY_G_CM3 = 1.24


@dataclass
class BuildResult:
    step_path: str
    stl_path: str
    volume_cm3: float
    mass_g: float
    bbox_mm: tuple[float, float, float]


class GeometryError(RuntimeError):
    """Raised when a part cannot be built from a spec."""


# --------------------------------------------------------------------------
# Builders (algebra mode of build123d)
# --------------------------------------------------------------------------

def _build_bracket(p: dict[str, Any]):
    from build123d import Cylinder, Polyline, Pos, Rot, extrude, make_face

    L = float(p["length_mm"])
    W = float(p["width_mm"])
    T = float(p["thickness_mm"])
    hd = float(p["hole_diameter_mm"])
    n = int(p["holes_per_flange"])
    inset = float(p["hole_inset_mm"])
    pitch = float(p["hole_pitch_mm"])
    r = hd / 2.0

    outline = Polyline((0, 0), (L, 0), (L, T), (T, T), (T, L), (0, L), close=True)
    part = extrude(make_face(outline), amount=W)
    for i in range(n):
        pos = L - inset - i * pitch
        # hole through the horizontal flange (axis along Y)
        part = part - Pos(pos, 0, W / 2.0) * Rot(X=90) * Cylinder(r, T + 4.0)
        # hole through the vertical flange (axis along X)
        part = part - Pos(0, pos, W / 2.0) * Rot(Y=90) * Cylinder(r, T + 4.0)
    return part


def _build_adapter_plate(p: dict[str, Any]):
    from build123d import Axis, Box, Cylinder, Pos, fillet

    L = float(p["length_mm"])
    W = float(p["width_mm"])
    T = float(p["thickness_mm"])
    hd = float(p["hole_diameter_mm"])
    sx = float(p["hole_spacing_x_mm"])
    sy = float(p["hole_spacing_y_mm"])
    r = float(p.get("corner_radius_mm", 0.0) or 0.0)

    plate = Box(L, W, T)
    if r > 0:
        plate = fillet(plate.edges().filter_by(Axis.Z), radius=r)
    for x in (-sx / 2.0, sx / 2.0):
        for y in (-sy / 2.0, sy / 2.0):
            plate = plate - Pos(x, y, 0) * Cylinder(hd / 2.0, T * 2.0 + 4.0)
    return plate


def _build_bushing(p: dict[str, Any]):
    from build123d import Cylinder, Pos

    od = float(p["outer_diameter_mm"])
    idia = float(p["inner_diameter_mm"])
    L = float(p["length_mm"])
    fd = float(p.get("flange_diameter_mm", 0.0) or 0.0)
    ft = float(p.get("flange_thickness_mm", 0.0) or 0.0)

    part = Cylinder(od / 2.0, L)
    if fd > 0 and ft > 0:
        part = part + Pos(0, 0, -L / 2.0 + ft / 2.0) * Cylinder(fd / 2.0, ft)
    part = part - Cylinder(idia / 2.0, L + 2.0 * ft + 4.0)
    return part


def _build_spacer(p: dict[str, Any]):
    from build123d import Cylinder

    od = float(p["outer_diameter_mm"])
    idia = float(p["inner_diameter_mm"])
    L = float(p["length_mm"])
    return Cylinder(od / 2.0, L) - Cylinder(idia / 2.0, L + 4.0)


def _build_box(p: dict[str, Any]):
    from build123d import Axis, Box, Pos, fillet

    L = float(p["length_mm"])
    W = float(p["width_mm"])
    H = float(p["height_mm"])
    w = float(p.get("wall_mm", 2.4) or 2.4)
    r = float(p.get("corner_radius_mm", 0.0) or 0.0)

    outer = Box(L, W, H)
    if r > 0:
        outer = fillet(outer.edges().filter_by(Axis.Z), radius=r)
    inner = Box(L - 2.0 * w, W - 2.0 * w, H - w)
    ri = r - w
    if ri > 0.05:
        inner = fillet(inner.edges().filter_by(Axis.Z), radius=ri)
    inner = Pos(0, 0, w / 2.0) * inner
    return outer - inner


KEYCAP_STEM_LONG = 4.25  # MX cross slot, mm (printable clearance of the 4.1 mm stem arm)
KEYCAP_STEM_SHORT = 1.30
KEYCAP_BOSS_DIAMETER = 7.6
KEYCAP_BOSS_HEIGHT = 5.2


def _build_keycap(p: dict[str, Any]):
    """MX-style keycap: tapered rounded shell, hollow, center boss + cross slot, dished top."""
    from build123d import Box, Cylinder, Plane, Pos, RectangleRounded, Rot, loft

    W = float(p["width_mm"])
    D = float(p["depth_mm"])
    H = float(p["height_mm"])
    wall = float(p["wall_mm"])
    taper = float(p["taper_mm"])
    r = float(p["corner_radius_mm"])
    top_t = float(p["top_thickness_mm"])
    dish = float(p["dish_depth_mm"])
    stem = float(p["stem_depth_mm"])

    w_top = W - 2.0 * taper
    d_top = D - 2.0 * taper
    r_top = max(r - taper * 0.6, 0.4)

    outer = loft(
        [
            Plane.XY.offset(0) * RectangleRounded(W, D, r),
            Plane.XY.offset(H) * RectangleRounded(w_top, d_top, r_top),
        ]
    )
    inner = loft(
        [
            Plane.XY.offset(-1.0)
            * RectangleRounded(W - 2.0 * wall, D - 2.0 * wall, max(r - wall, 0.3)),
            Plane.XY.offset(H - top_t)
            * RectangleRounded(
                w_top - 2.0 * wall, d_top - 2.0 * wall, max(r_top - wall, 0.3)
            ),
        ]
    )
    part = outer - inner

    inner_ceil = H - top_t
    z_bot = max(1.0, inner_ceil - KEYCAP_BOSS_HEIGHT)
    part = part + Pos(0, 0, (z_bot + inner_ceil) / 2.0) * Cylinder(
        KEYCAP_BOSS_DIAMETER / 2.0, inner_ceil - z_bot
    )

    slot_z = z_bot + (stem - 1.0) / 2.0
    part = part - Pos(0, 0, slot_z) * Box(KEYCAP_STEM_LONG, KEYCAP_STEM_SHORT, stem + 1.0)
    part = part - Pos(0, 0, slot_z) * Box(KEYCAP_STEM_SHORT, KEYCAP_STEM_LONG, stem + 1.0)

    if dish > 0.02:
        a = d_top / 2.0
        radius = (a * a + dish * dish) / (2.0 * dish)
        part = part - Pos(0, 0, H + radius - dish) * Rot(Y=90) * Cylinder(radius, w_top + 4.0)
    return part


_BUILDERS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "bracket": _build_bracket,
    "adapter_plate": _build_adapter_plate,
    "bushing": _build_bushing,
    "spacer": _build_spacer,
    "box": _build_box,
    "keycap": _build_keycap,
}


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

def build_part(spec: PartSpec, out_dir: str | Path) -> tuple[BuildResult, list[Issue]]:
    """Validate `spec`, build the solid, export STEP+STL, compute stats."""
    if spec.template not in TEMPLATES:
        raise GeometryError(f"unknown template: {spec.template}")

    params, issues, missing = prepare(spec.template, spec.params)
    if missing:
        raise GeometryError(f"missing params: {missing}")
    errors = [i for i in issues if i.severity == "error"]
    if errors:
        raise GeometryError("; ".join(f"{i.code}: {i.text}" for i in errors))

    from build123d import export_step, export_stl

    part = _BUILDERS[spec.template](params)
    try:
        raw_valid = part.is_valid
        valid = bool(raw_valid() if callable(raw_valid) else raw_valid)
    except Exception:  # pragma: no cover - defensive
        valid = True
    if not valid:
        raise GeometryError("resulting solid is not valid")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    step_path = out / "part.step"
    stl_path = out / "part.stl"
    export_step(part, str(step_path))
    export_stl(part, str(stl_path), tolerance=0.05)

    volume_mm3 = float(part.volume)
    if not math.isfinite(volume_mm3) or volume_mm3 <= 0:
        raise GeometryError("computed volume is invalid")
    bb = part.bounding_box()
    dims = (
        float(bb.max.X - bb.min.X),
        float(bb.max.Y - bb.min.Y),
        float(bb.max.Z - bb.min.Z),
    )
    volume_cm3 = volume_mm3 / 1000.0
    mass_g = volume_cm3 * PLA_DENSITY_G_CM3
    result = BuildResult(
        step_path=str(step_path),
        stl_path=str(stl_path),
        volume_cm3=round(volume_cm3, 3),
        mass_g=round(mass_g, 2),
        bbox_mm=(round(dims[0], 2), round(dims[1], 2), round(dims[2], 2)),
    )
    return result, issues
