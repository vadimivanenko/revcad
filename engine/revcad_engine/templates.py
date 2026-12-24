"""Template registry for RevCAD v1.

Every template declares its parameters (names follow docs/contract.md:
*_mm, *_deg, *_count), per-parameter bounds, default derivation and
cross-parameter constraints. `prepare()` validates raw parameter dicts,
fills derived defaults and returns typed issues.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal

from .schema import Issue, PartSpec

ParamKind = Literal["length_mm", "count", "bool", "angle_deg"]

KIND_RANGE: dict[str, tuple[float, float]] = {
    "length_mm": (0.5, 1000.0),
    "angle_deg": (0.5, 180.0),
    "count": (1, 8),
}


@dataclass(frozen=True)
class ParamDef:
    name: str
    label: str
    kind: ParamKind
    required: bool
    min: float | None
    max: float | None
    default: Any = None
    question: str = ""
    hint: str = ""

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "kind": self.kind,
            "required": self.required,
            "min": self.min,
            "max": self.max,
            "default": self.default,
            "question": self.question,
            "hint": self.hint,
        }


CheckFn = Callable[[dict[str, Any]], list[Issue]]
DeriveFn = Callable[[dict[str, Any]], None]


@dataclass(frozen=True)
class TemplateDef:
    id: str
    title: str
    description: str
    keywords: tuple[str, ...]
    params: tuple[ParamDef, ...]
    derive: DeriveFn | None = None
    check: CheckFn | None = None
    min_wall: Callable[[dict[str, Any]], float] | None = None
    hole_diameter: Callable[[dict[str, Any]], float | None] | None = None


def _len(
    name: str,
    label: str,
    *,
    required: bool = True,
    lo: float = 1.0,
    hi: float = 1000.0,
    default: Any = None,
    q: str = "",
    hint: str = "",
) -> ParamDef:
    return ParamDef(name, label, "length_mm", required, lo, hi, default, q, hint)


def _count(
    name: str,
    label: str,
    *,
    required: bool = False,
    lo: int = 1,
    hi: int = 4,
    default: int = 1,
    q: str = "",
    hint: str = "",
) -> ParamDef:
    return ParamDef(name, label, "count", required, lo, hi, default, q, hint)


# --------------------------------------------------------------------------
# bracket
# --------------------------------------------------------------------------

def _derive_bracket(p: dict[str, Any]) -> None:
    hd = float(p["hole_diameter_mm"])
    p.setdefault("holes_per_flange", 1)
    p.setdefault("hole_inset_mm", round(hd / 2.0 + 2.0, 1))
    p.setdefault("hole_pitch_mm", round(2.5 * hd, 1))


def _check_bracket(p: dict[str, Any]) -> list[Issue]:
    issues: list[Issue] = []
    L = float(p["length_mm"])
    W = float(p["width_mm"])
    T = float(p["thickness_mm"])
    hd = float(p["hole_diameter_mm"])
    n = int(p["holes_per_flange"])
    inset = float(p["hole_inset_mm"])
    pitch = float(p["hole_pitch_mm"])

    if 2.0 * T > L:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="thickness_mm",
                text="Толщина слишком велика: 2×thickness не помещается в длину полки.",
            )
        )
    if W < hd + 2.0:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="hole_diameter_mm",
                text=(
                    f"Отверстие {hd:g} мм не помещается в ширину {W:g} мм "
                    "(нужен запас ≥ 2 мм)."
                ),
            )
        )
    if inset < hd / 2.0 + 1.0:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="hole_inset_mm",
                text=(
                    f"Отступ {inset:g} мм мал: край отверстия должен быть ≥ 1 мм "
                    f"от края (нужно ≥ {round(hd / 2.0 + 1.0, 1):g})."
                ),
            )
        )
    x_last = L - inset - (n - 1) * pitch
    if x_last - hd / 2.0 < T + 1.0:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="holes_per_flange",
                text=(
                    "Отверстия не помещаются на полке: последнее слишком близко к углу. "
                    "Уменьшите количество/шаг или увеличьте длину."
                ),
            )
        )
    return issues


BRACKET = TemplateDef(
    id="bracket",
    title="Уголок (L-кронштейн)",
    description=(
        "L-образный кронштейн из листа: две полки одинаковой длины, "
        "на каждой полке отверстия под крепёж."
    ),
    keywords=("кронштейн", "уголок", "bracket", "l-bracket", "кронштейн l", "уголок крепёжный"),
    params=(
        _len(
            "length_mm",
            "Длина полки",
            lo=5,
            hi=500,
            q="Какая длина полки кронштейна (от угла до края) в мм?",
        ),
        _len("width_mm", "Ширина", lo=5, hi=500, q="Какая ширина кронштейна в мм?"),
        _len(
            "thickness_mm",
            "Толщина стенки",
            lo=1.0,
            hi=50,
            q="Какая толщина листа/стенки в мм?",
        ),
        _len(
            "hole_diameter_mm",
            "Диаметр отверстий",
            lo=1.5,
            hi=50,
            q="Какой диаметр крепёжных отверстий в мм? (M3 → 3.4; M4 → 4.5)",
        ),
        _count(
            "holes_per_flange",
            "Отверстий на полку",
            lo=1,
            hi=4,
            default=1,
            q="Сколько отверстий на каждой полке? (по умолчанию 1)",
        ),
        _len(
            "hole_inset_mm",
            "Отступ от края до центра отверстия",
            required=False,
            lo=1,
            hi=250,
            q="На каком расстоянии от края полки центр ближайшего отверстия в мм?",
        ),
        _len(
            "hole_pitch_mm",
            "Шаг между отверстиями",
            required=False,
            lo=3,
            hi=250,
            q="С каким шагом располагать отверстия в мм?",
        ),
    ),
    derive=_derive_bracket,
    check=_check_bracket,
    min_wall=lambda p: float(p["thickness_mm"]),
    hole_diameter=lambda p: float(p["hole_diameter_mm"]),
)


# --------------------------------------------------------------------------
# adapter_plate
# --------------------------------------------------------------------------

def _derive_adapter_plate(p: dict[str, Any]) -> None:
    p.setdefault("corner_radius_mm", 0)


def _check_adapter_plate(p: dict[str, Any]) -> list[Issue]:
    issues: list[Issue] = []
    L = float(p["length_mm"])
    W = float(p["width_mm"])
    hd = float(p["hole_diameter_mm"])
    sx = float(p["hole_spacing_x_mm"])
    sy = float(p["hole_spacing_y_mm"])
    r = float(p["corner_radius_mm"])

    if sx + hd + 2.0 > L:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="hole_spacing_x_mm",
                text=(
                    f"Отверстия не помещаются по длине: spacing_x {sx:g} + hole_d {hd:g} + 2 > "
                    f"length {L:g}."
                ),
            )
        )
    if sy + hd + 2.0 > W:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="hole_spacing_y_mm",
                text=(
                    f"Отверстия не помещаются по ширине: spacing_y {sy:g} + hole_d {hd:g} + 2 > "
                    f"width {W:g}."
                ),
            )
        )
    if sx < hd + 1.0:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="hole_spacing_x_mm",
                text="Отверстия по X пересекаются: spacing_x должен быть ≥ hole_d + 1 мм.",
            )
        )
    if sy < hd + 1.0:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="hole_spacing_y_mm",
                text="Отверстия по Y пересекаются: spacing_y должен быть ≥ hole_d + 1 мм.",
            )
        )
    if r > min(L, W) / 2.0 - 0.5:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="corner_radius_mm",
                text=f"Радиус скругления {r:g} слишком велик для пластины {L:g}×{W:g}.",
            )
        )
    return issues


ADAPTER_PLATE = TemplateDef(
    id="adapter_plate",
    title="Адаптерная пластина",
    description=(
        "Плоская пластина с четырьмя крепёжными отверстиями в углах прямоугольника "
        "(центр прямоугольника совпадает с центром пластины)."
    ),
    keywords=("пластина", "адаптер", "plate", "adapter plate", "фланец", "монтажная пластина", "plate adapter"),
    params=(
        _len("length_mm", "Длина", lo=10, hi=500, q="Какая длина пластины в мм?"),
        _len("width_mm", "Ширина", lo=10, hi=500, q="Какая ширина пластины в мм?"),
        _len("thickness_mm", "Толщина", lo=1.0, hi=50, q="Какая толщина пластины в мм?"),
        _len(
            "hole_diameter_mm",
            "Диаметр отверстий",
            lo=1.5,
            hi=50,
            q="Какой диаметр крепёжных отверстий в мм? (M3 → 3.4; M4 → 4.5)",
        ),
        _len(
            "hole_spacing_x_mm",
            "Расстояние между отверстиями по длине (центр-центр)",
            lo=3,
            hi=500,
            q="Какое расстояние между центрами отверстий по длине пластины в мм?",
        ),
        _len(
            "hole_spacing_y_mm",
            "Расстояние между отверстиями по ширине (центр-центр)",
            lo=3,
            hi=500,
            q="Какое расстояние между центрами отверстий по ширине пластины в мм?",
        ),
        _len(
            "corner_radius_mm",
            "Радиус скругления углов",
            required=False,
            lo=0,
            hi=200,
            q="Какой радиус скругления углов пластины в мм? (0 — без скругления)",
        ),
    ),
    derive=_derive_adapter_plate,
    check=_check_adapter_plate,
    min_wall=lambda p: float(p["thickness_mm"]),
    hole_diameter=lambda p: float(p["hole_diameter_mm"]),
)


# --------------------------------------------------------------------------
# bushing
# --------------------------------------------------------------------------

def _derive_bushing(p: dict[str, Any]) -> None:
    p.setdefault("flange_diameter_mm", 0.0)
    p.setdefault("flange_thickness_mm", 0.0)


def _check_bushing(p: dict[str, Any]) -> list[Issue]:
    issues: list[Issue] = []
    od = float(p["outer_diameter_mm"])
    idia = float(p["inner_diameter_mm"])
    fd = float(p["flange_diameter_mm"])
    ft = float(p["flange_thickness_mm"])
    wall = (od - idia) / 2.0

    if wall < 0.8:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="inner_diameter_mm",
                text=(
                    f"Стенка втулки {wall:g} мм < 0.8 мм: увеличьте наружный или "
                    "уменьшите внутренний диаметр."
                ),
            )
        )
    if fd > 0 and fd < od:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="flange_diameter_mm",
                text=f"Диаметр фланца {fd:g} меньше наружного диаметра {od:g}.",
            )
        )
    if fd > 0 and ft < 0.8:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="flange_thickness_mm",
                text="Толщина фланца должна быть ≥ 0.8 мм.",
            )
        )
    if fd == 0 and ft > 0:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="flange_diameter_mm",
                text="Задана толщина фланца, но диаметр фланца = 0. Укажите flange_diameter_mm.",
            )
        )
    if fd > 0 and ft == 0:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="flange_thickness_mm",
                text="Задан диаметр фланца, но толщина = 0. Укажите flange_thickness_mm.",
            )
        )
    return issues


BUSHING = TemplateDef(
    id="bushing",
    title="Втулка",
    description="Полый цилиндр (втулка), опционально с фланцем с одного торца.",
    keywords=("втулка", "bushing", "втулка с фланцем", "гильза", "втулка-фланец"),
    params=(
        _len(
            "outer_diameter_mm",
            "Наружный диаметр",
            lo=2,
            hi=500,
            q="Какой наружный диаметр втулки в мм?",
        ),
        _len(
            "inner_diameter_mm",
            "Внутренний диаметр",
            lo=1,
            hi=480,
            q="Какой внутренний диаметр отверстия втулки в мм?",
        ),
        _len("length_mm", "Длина", lo=1, hi=500, q="Какая длина втулки в мм?"),
        _len(
            "flange_diameter_mm",
            "Диаметр фланца",
            required=False,
            lo=0,
            hi=600,
            q="Какой диаметр фланца в мм? (0 — без фланца)",
        ),
        _len(
            "flange_thickness_mm",
            "Толщина фланца",
            required=False,
            lo=0,
            hi=100,
            q="Какая толщина фланца в мм? (0 — без фланца)",
        ),
    ),
    derive=_derive_bushing,
    check=_check_bushing,
    min_wall=lambda p: (float(p["outer_diameter_mm"]) - float(p["inner_diameter_mm"])) / 2.0,
    hole_diameter=None,
)


# --------------------------------------------------------------------------
# spacer
# --------------------------------------------------------------------------

def _check_spacer(p: dict[str, Any]) -> list[Issue]:
    issues: list[Issue] = []
    od = float(p["outer_diameter_mm"])
    idia = float(p["inner_diameter_mm"])
    wall = (od - idia) / 2.0
    if wall < 0.8:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="inner_diameter_mm",
                text=(
                    f"Стенка проставки {wall:g} мм < 0.8 мм: увеличьте наружный или "
                    "уменьшите внутренний диаметр."
                ),
            )
        )
    return issues


SPACER = TemplateDef(
    id="spacer",
    title="Проставка / шайба",
    description="Полый цилиндр: проставка, шайба, ролик.",
    keywords=("проставка", "шайба", "spacer", "washer", "втулка-проставка", "ролик"),
    params=(
        _len(
            "outer_diameter_mm",
            "Наружный диаметр",
            lo=2,
            hi=500,
            q="Какой наружный диаметр в мм?",
        ),
        _len(
            "inner_diameter_mm",
            "Внутренний диаметр",
            lo=1,
            hi=480,
            q="Какой внутренний диаметр отверстия в мм?",
        ),
        _len("length_mm", "Высота", lo=0.5, hi=500, q="Какая высота/длина в мм?"),
    ),
    derive=None,
    check=_check_spacer,
    min_wall=lambda p: (float(p["outer_diameter_mm"]) - float(p["inner_diameter_mm"])) / 2.0,
    hole_diameter=None,
)


# --------------------------------------------------------------------------
# box
# --------------------------------------------------------------------------

def _derive_box(p: dict[str, Any]) -> None:
    p.setdefault("wall_mm", 2.4)
    p.setdefault("corner_radius_mm", 0)


def _check_box(p: dict[str, Any]) -> list[Issue]:
    issues: list[Issue] = []
    L = float(p["length_mm"])
    W = float(p["width_mm"])
    H = float(p["height_mm"])
    w = float(p["wall_mm"])
    r = float(p["corner_radius_mm"])

    if 2.0 * w + 2.0 > min(L, W):
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="wall_mm",
                text=f"Стенка {w:g} мм слишком толстая для коробки {L:g}×{W:g} мм.",
            )
        )
    if H < w:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="height_mm",
                text=f"Высота {H:g} мм меньше толщины стенки {w:g} мм.",
            )
        )
    if r > min(L, W) / 2.0 - 0.5:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="corner_radius_mm",
                text=f"Радиус скругления {r:g} слишком велик для коробки {L:g}×{W:g}.",
            )
        )
    return issues


BOX = TemplateDef(
    id="box",
    title="Коробка (открытая сверху)",
    description="Открытая сверху коробка с дном; стенки и дно толщиной wall_mm.",
    keywords=("коробка", "бокс", "контейнер", "box", "короб", "корпус", "стакан"),
    params=(
        _len("length_mm", "Длина", lo=10, hi=1000, q="Какая длина коробки (внешняя) в мм?"),
        _len("width_mm", "Ширина", lo=10, hi=1000, q="Какая ширина коробки (внешняя) в мм?"),
        _len("height_mm", "Высота", lo=5, hi=1000, q="Какая высота коробки в мм?"),
        _len(
            "wall_mm",
            "Толщина стенок и дна",
            required=False,
            lo=0.8,
            hi=50,
            default=2.4,
            q="Какая толщина стенок и дна в мм? (по умолчанию 2.4)",
        ),
        _len(
            "corner_radius_mm",
            "Радиус скругления вертикальных рёбер",
            required=False,
            lo=0,
            hi=200,
            q="Какой радиус скругления углов в мм? (0 — без скругления)",
        ),
    ),
    derive=_derive_box,
    check=_check_box,
    min_wall=lambda p: float(p["wall_mm"]),
    hole_diameter=None,
)


# --------------------------------------------------------------------------
# keycap
# --------------------------------------------------------------------------

def _check_keycap(p: dict[str, Any]) -> list[Issue]:
    issues: list[Issue] = []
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
    if w_top <= 1.0 or d_top <= 1.0:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="taper_mm",
                text="Скос слишком велик: верхняя грань не помещается в размеры кейкапа.",
            )
        )
    elif min(w_top, d_top) - 2.0 * wall < 8.6:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="taper_mm",
                text=(
                    "Верхняя грань мала под центральный бобышек и крестовой паз: "
                    "нужно ≥ 8.6 мм внутри (уменьшите taper/wall или увеличьте размер)."
                ),
            )
        )
    if wall < 1.0:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="wall_mm",
                text="Стенка < 1.0 мм — для кейкапа слишком тонко (берите 1.2–1.6 мм).",
            )
        )
    if r > min(W, D) / 2.0 - 0.5:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="corner_radius_mm",
                text=f"Радиус скругления {r:g} слишком велик для кейкапа {W:g}×{D:g}.",
            )
        )
    if H - top_t < 3.0:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="height_mm",
                text="Высота должна быть больше толщины верха минимум на 3 мм.",
            )
        )
    inner_ceil = H - top_t
    z_bot = max(1.0, inner_ceil - 5.2)
    if z_bot + stem > inner_ceil - 0.5:
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="stem_depth_mm",
                text=(
                    "Крестовой паз не помещается по высоте: увеличьте height_mm "
                    "или уменьшите stem_depth_mm/top_thickness_mm."
                ),
            )
        )
    if dish > 0.4 * min(w_top, d_top):
        issues.append(
            Issue(
                code="E_CONSTRAINT",
                param="dish_depth_mm",
                text="Выемка сверху слишком глубокая для размеров верхней грани.",
            )
        )
    return issues


KEYCAP = TemplateDef(
    id="keycap",
    title="Кейкап (клавиша механической клавиатуры, Cherry MX)",
    description=(
        "Колпачок клавиши под MX-совместимый свитч (Cherry MX, Gateron, Kailh, Outemu и др.): "
        "скос стенок, полость снизу, центральный бобышек с крестовым пазом 4.25×1.3 мм (глубина 4.2 мм), "
        "цилиндрическая выемка сверху. 1u: 18.2×18.2 мм; для N u ширина ≈ 19.05·N − 0.85 мм (2u ≈ 37.25 мм)."
    ),
    keywords=("keycap", "кейкап", "кекап", "клавиш", "клавиатур", "свитч", "switch", "mx"),
    params=(
        _len(
            "width_mm",
            "Ширина",
            required=False,
            lo=10,
            hi=120,
            default=18.2,
            q="Какая ширина кейкапа в мм? (1u ≈ 18.2; 2u ≈ 37.25)",
        ),
        _len(
            "depth_mm",
            "Глубина",
            required=False,
            lo=10,
            hi=60,
            default=18.2,
            q="Какая глубина кейкапа в мм? (1u ≈ 18.2)",
        ),
        _len(
            "height_mm",
            "Высота",
            required=False,
            lo=4,
            hi=20,
            default=8.0,
            q="Какая высота кейкапа в мм? (обычно 7–9)",
        ),
        _len(
            "wall_mm",
            "Толщина стенки",
            required=False,
            lo=0.8,
            hi=4,
            default=1.4,
            q="Какая толщина стенки в мм? (по умолчанию 1.4)",
        ),
        _len(
            "taper_mm",
            "Скос стенки (на сторону)",
            required=False,
            lo=0,
            hi=8,
            default=2.0,
            q="На сколько мм верхняя грань уже нижней с каждой стороны? (по умолчанию 2.0)",
        ),
        _len(
            "corner_radius_mm",
            "Радиус углов",
            required=False,
            lo=0,
            hi=10,
            default=2.5,
            q="Какой радиус скругления углов в мм? (по умолчанию 2.5)",
        ),
        _len(
            "top_thickness_mm",
            "Толщина верха",
            required=False,
            lo=0.8,
            hi=6,
            default=1.6,
            q="Какая толщина верхней стенки в мм? (по умолчанию 1.6)",
        ),
        _len(
            "dish_depth_mm",
            "Глубина выемки сверху",
            required=False,
            lo=0,
            hi=2,
            default=0.5,
            q="Какая глубина цилиндрической выемки сверху в мм? (0 — плоский верх)",
        ),
        _len(
            "stem_depth_mm",
            "Глубина крестового паза",
            required=False,
            lo=2.5,
            hi=6,
            default=4.2,
            q="Какая глубина крестового паза под штырь свитча в мм? (стандарт 4.2)",
        ),
    ),
    derive=None,
    check=_check_keycap,
    min_wall=lambda p: float(p["wall_mm"]),
    hole_diameter=None,
)


TEMPLATES: dict[str, TemplateDef] = {
    t.id: t for t in (BRACKET, ADAPTER_PLATE, BUSHING, SPACER, BOX, KEYCAP)
}


# --------------------------------------------------------------------------
# Validation / preparation
# --------------------------------------------------------------------------

def _coerce(pd: ParamDef, val: Any) -> tuple[Any, Issue | None]:
    if pd.kind == "bool":
        if not isinstance(val, bool):
            return None, Issue(
                code="E_TYPE",
                param=pd.name,
                text=f"«{pd.label}» должно быть true/false.",
            )
        return val, None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None, Issue(
            code="E_TYPE",
            param=pd.name,
            text=f"«{pd.label}» должно быть числом (в мм), получено {type(val).__name__}.",
        )
    f = float(val)
    if pd.kind == "count":
        if abs(f - round(f)) > 1e-9:
            return None, Issue(
                code="E_TYPE",
                param=pd.name,
                text=f"«{pd.label}» должно быть целым числом.",
            )
        f = float(round(f))
    if pd.min is not None and pd.max is not None:
        lo, hi = pd.min, pd.max
    else:
        lo, hi = KIND_RANGE[pd.kind]
    if f < lo or f > hi:
        return None, Issue(
            code="E_RANGE",
            param=pd.name,
            text=f"«{pd.label}» = {val}: допустимый диапазон {lo:g}…{hi:g}.",
        )
    if pd.kind == "count":
        return int(round(f)), None
    return f, None


def _fdm_warnings(tpl: TemplateDef, p: dict[str, Any]) -> list[Issue]:
    out: list[Issue] = []
    if tpl.min_wall is not None:
        wall = float(tpl.min_wall(p))
        if wall < 1.2:
            out.append(
                Issue(
                    code="W_MIN_WALL",
                    severity="warning",
                    param=None,
                    text=(
                        f"Минимальная стенка {wall:g} мм < 1.2 мм — для FDM ненадёжно "
                        "(берите ≥ 1.2–1.6 мм)."
                    ),
                )
            )
    if tpl.hole_diameter is not None:
        hd = tpl.hole_diameter(p)
        if hd is not None and hd < 2.0:
            out.append(
                Issue(
                    code="W_SMALL_HOLE",
                    severity="warning",
                    param="hole_diameter_mm",
                    text=(
                        f"Отверстие {hd:g} мм < 2 мм — на FDM может заплыть; "
                        "заложите +0.2–0.4 мм."
                    ),
                )
            )
    return out


def prepare(
    template_id: str, raw_params: dict[str, Any]
) -> tuple[dict[str, Any], list[Issue], list[str]]:
    """Validate raw params against the template.

    Returns (normalized_params, issues, missing_required_names).
    Derived/default optional values are filled only when all required params
    are present and there are no errors.
    """
    tpl = TEMPLATES.get(template_id)
    if tpl is None:
        raise KeyError(template_id)

    issues: list[Issue] = []
    params: dict[str, Any] = {}
    defs = {pd.name: pd for pd in tpl.params}

    for key, val in raw_params.items():
        pd = defs.get(key)
        if pd is None:
            issues.append(
                Issue(
                    code="E_UNKNOWN_PARAM",
                    param=key,
                    text=f"Параметр «{key}» не описан для шаблона «{template_id}».",
                )
            )
            continue
        cv, err = _coerce(pd, val)
        if err is not None:
            issues.append(err)
            continue
        params[key] = cv

    missing = [pd.name for pd in tpl.params if pd.required and pd.name not in params]
    if missing or any(i.severity == "error" for i in issues):
        return params, issues, missing

    if tpl.derive is not None:
        tpl.derive(params)
    for pd in tpl.params:
        if pd.name not in params and pd.default is not None:
            params[pd.name] = pd.default

    if tpl.check is not None:
        issues.extend(tpl.check(params))
    if not any(i.severity == "error" for i in issues):
        issues.extend(_fdm_warnings(tpl, params))
    return params, issues, missing


def validate_spec(spec: PartSpec) -> tuple[dict[str, Any], list[Issue], list[str]]:
    if spec.template not in TEMPLATES:
        return (
            {},
            [
                Issue(
                    code="E_UNKNOWN_TEMPLATE",
                    param="template",
                    text=(
                        f"Неизвестный шаблон «{spec.template}». "
                        f"Доступны: {', '.join(TEMPLATES)}."
                    ),
                )
            ],
            [],
        )
    return prepare(spec.template, spec.params)


def templates_json() -> list[dict[str, Any]]:
    return [
        {
            "id": t.id,
            "title": t.title,
            "description": t.description,
            "params": [p.as_json() for p in t.params],
        }
        for t in TEMPLATES.values()
    ]


def required_names(template_id: str) -> list[str]:
    return [p.name for p in TEMPLATES[template_id].params if p.required]


def question_for(template_id: str, param_name: str) -> str:
    for p in TEMPLATES[template_id].params:
        if p.name == param_name:
            return p.question or f"Укажите «{p.label}» в мм."
    return f"Укажите значение параметра {param_name}."
