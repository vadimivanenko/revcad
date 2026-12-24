"""Curated reference library of standard dimensions for the RevCAD interviewer.

Deterministic and local (no network): the AI interviewer receives
`catalog_text()` in its system prompt and can consult `search()` for exact
standard values (fastener clearances, bearings, keycap geometry, VESA,
Raspberry Pi, ...). Every entry carries a `source` so the model can cite it
in ``PartSpec.assumptions``.

Design rule: when the user does not know a dimension, the model must find it
itself (reference -> own knowledge of standards -> research action -> explicit
assumption) instead of interrogating the user.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RefEntry:
    id: str
    title: str
    aliases: tuple[str, ...]
    brief: str
    data: dict[str, Any]
    source: str
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "brief": self.brief,
            "data": self.data,
            "source": self.source,
            "note": self.note,
        }


def _screw_clearance() -> dict[str, dict[str, float]]:
    rows = {
        "M1.6": (1.7, 1.8, 2.0),
        "M2": (2.2, 2.4, 2.6),
        "M2.5": (2.7, 2.9, 3.1),
        "M3": (3.2, 3.4, 3.6),
        "M4": (4.3, 4.5, 4.8),
        "M5": (5.3, 5.5, 5.8),
        "M6": (6.4, 6.6, 7.0),
        "M8": (8.4, 9.0, 10.0),
        "M10": (10.5, 11.0, 12.0),
    }
    return {
        k: {"close": a, "medium": b, "coarse": c} for k, (a, b, c) in rows.items()
    }


_BEARINGS = {
    "624": (4, 13, 5),
    "625": (5, 16, 5),
    "626": (6, 19, 6),
    "627": (7, 22, 7),
    "608": (8, 22, 7),
    "686": (6, 13, 5),
    "688": (8, 16, 5),
    "6800": (10, 19, 5),
    "6801": (12, 21, 5),
    "6900": (10, 22, 6),
    "6901": (12, 24, 6),
    "6902": (15, 28, 7),
    "6000": (10, 26, 8),
    "6001": (12, 28, 8),
    "6002": (14, 32, 9),
    "6003": (17, 35, 10),
    "6200": (10, 30, 9),
    "6201": (12, 32, 10),
    "6202": (15, 35, 11),
    "6203": (17, 40, 12),
    "6204": (20, 47, 14),
    "6205": (25, 52, 15),
    "6700": (10, 15, 4),
    "6701": (12, 18, 4),
}


ENTRIES: tuple[RefEntry, ...] = (
    RefEntry(
        id="screw_clearance",
        title="Проходные отверстия под метрические винты (ISO 273), мм",
        aliases=("iso 273", "clearance", "clearance hole", "отверстие под винт",
                 "проходное отверстие", "зазор под винт", "винт", "болт"),
        brief=(
            "close/medium/coarse: M2 2.2/2.4/2.6; M2.5 2.7/2.9/3.1; M3 3.2/3.4/3.6; "
            "M4 4.3/4.5/4.8; M5 5.3/5.5/5.8; M6 6.4/6.6/7.0; M8 8.4/9.0/10.0; "
            "на FDM добавляйте +0.2–0.3 мм к диаметру (для M3 обычно берут 3.4–3.6 мм)"
        ),
        data={"unit": "mm", "holes": _screw_clearance()},
        source="ISO 273",
        note="Обычно используют средний ряд (medium). Для печати FDM — ближе к coarse.",
    ),
    RefEntry(
        id="screw_tap_drill",
        title="Отверстия под метчик (крупный шаг), мм",
        aliases=("tap drill", "метчик", "нарезать резьбу", "отверстие под резьбу"),
        brief="M2 1.6; M2.5 2.05; M3 2.5; M4 3.3; M5 4.2; M6 5.0; M8 6.8",
        data={"M2": 1.6, "M2.5": 2.05, "M3": 2.5, "M4": 3.3, "M5": 4.2, "M6": 5.0, "M8": 6.8},
        source="DIN 336 / ISO 2306",
        note="Для FDM-деталей резьбу обычно не нарезают: используют саморезы или heat-set вставки.",
    ),
    RefEntry(
        id="heat_set_inserts",
        title="Термозапрессовываемые вставки (heat-set), мм",
        aliases=("heat-set", "heat set", "heat-set insert", "термовставка", "термозапрессовка",
                 "вставка под винт", "запрессовка", "ruthex", "cnc kitchen"),
        brief="M3: отв. Ø4.0–4.2 (вставка Ø4.6–5.0, длина 4–6); M4: отв. Ø5.0–5.6; M5: отв. Ø6.0–6.5",
        data={
            "M3": {"hole_mm": "4.0–4.2", "insert_od_mm": "4.6–5.0", "insert_length_mm": "4–6"},
            "M4": {"hole_mm": "5.0–5.6", "insert_od_mm": "5.6–6.4", "insert_length_mm": "5–8"},
            "M5": {"hole_mm": "6.0–6.5", "insert_od_mm": "6.8–7.5", "insert_length_mm": "6–9"},
        },
        source="типовые вставки (Ruthex / CNC Kitchen)",
        note="Подбирайте отверстие по паспорту конкретной вставки; паяльник 220–240 °C для PLA.",
    ),
    RefEntry(
        id="screw_head_din912",
        title="Винты с внутренним шестигранником (DIN 912) и цековка (DIN 974), мм",
        aliases=("din 912", "din912", "винт с внутренним шестигранником", "цилиндрическая головка",
                 "цековка", "зенковка", "counterbore", "socket cap", "головка винта"),
        brief=(
            "M3 гол. Ø5.5×3.0, цековка Ø6.5×3.4; M4 Ø7.0×4.0 / Ø8.0×4.4; M5 Ø8.5×5.0 / Ø9.5×5.4; "
            "M6 Ø10×6.0 / Ø11×6.5; M8 Ø13×8.0 / Ø14×8.6"
        ),
        data={
            "M3": {"head_d_mm": 5.5, "head_h_mm": 3.0, "counterbore_d_mm": 6.5, "counterbore_depth_mm": 3.4},
            "M4": {"head_d_mm": 7.0, "head_h_mm": 4.0, "counterbore_d_mm": 8.0, "counterbore_depth_mm": 4.4},
            "M5": {"head_d_mm": 8.5, "head_h_mm": 5.0, "counterbore_d_mm": 9.5, "counterbore_depth_mm": 5.4},
            "M6": {"head_d_mm": 10.0, "head_h_mm": 6.0, "counterbore_d_mm": 11.0, "counterbore_depth_mm": 6.5},
            "M8": {"head_d_mm": 13.0, "head_h_mm": 8.0, "counterbore_d_mm": 14.0, "counterbore_depth_mm": 8.6},
        },
        source="DIN 912 / DIN 974-1",
    ),
    RefEntry(
        id="hex_nut_din934",
        title="Гайки шестигранные (DIN 934): размеры под паз, мм",
        aliases=("din 934", "din934", "гайка", "гайки", "hex nut", "nut", "паз под гайку", "гаечный паз"),
        brief="s (под ключ) × m (высота): M3 5.5×2.4; M4 7.0×3.2; M5 8.0×4.0; M6 10.0×5.0; M8 13.0×6.5",
        data={
            "M3": {"across_flats_mm": 5.5, "height_mm": 2.4},
            "M4": {"across_flats_mm": 7.0, "height_mm": 3.2},
            "M5": {"across_flats_mm": 8.0, "height_mm": 4.0},
            "M6": {"across_flats_mm": 10.0, "height_mm": 5.0},
            "M8": {"across_flats_mm": 13.0, "height_mm": 6.5},
        },
        source="DIN 934",
        note="Паз под гайку на FDM: размеры +0.2–0.3 мм к across_flats.",
    ),
    RefEntry(
        id="bearings",
        title="Подшипники шариковые радиальные: ID×OD×ширина, мм",
        aliases=("подшипник", "подшипники", "bearing", "bearings", "608zz", "608rs", "skf", "nsk"),
        brief=(
            "608 8×22×7; 624 4×13×5; 625 5×16×5; 626 6×19×6; 627 7×22×7; 686 6×13×5; 688 8×16×5; "
            "6800 10×19×5; 6900 10×22×6; 6000 10×26×8; 6001 12×28×8; 6002 14×32×9; 6003 17×35×10; "
            "6200 10×30×9; 6201 12×32×10; 6202 15×35×11; 6203 17×40×12; 6204 20×47×14; 6205 25×52×15; "
            "6700 10×15×4; 6701 12×18×4"
        ),
        data={
            k: {"id_mm": a, "od_mm": b, "width_mm": c} for k, (a, b, c) in _BEARINGS.items()
        },
        source="ISO 15 / каталоги SKF, NSK",
        note=(
            "Посадка в корпус: отверстие ≈ OD − 0.05…0.15 мм (на FDM подбирают по месту / с подогревом); "
            "вал ≈ ID (на FDM +0.05…0.1 мм, затем подогнать)."
        ),
    ),
    RefEntry(
        id="keyboards_mx",
        title="Клавиатуры: Cherry MX и совместимые (мм)",
        aliases=("keycap", "кейкап", "свитч", "switch", "cherry mx", "mx", "клавиатура", "клавиша",
                 "стабилизатор", "stab", "stabilizer", "stem"),
        brief=(
            "шаг свитчей 19.05; кейкап 1u 18.2×18.2; ширина N u = 19.05·N − 0.85 "
            "(1.25u 23.0; 1.5u 27.7; 2u 37.25; 2.25u 42.0; 6.25u 118.2); "
            "штырь MX 4.1×1.17; паз под печать 4.25×1.3×4.2; стабилизатор 2u — ±11.9 мм (23.8 между)"
        ),
        data={
            "switch_pitch_mm": 19.05,
            "keycap_1u_mm": 18.2,
            "keycap_width_formula": "width_mm = 19.05*N - 0.85",
            "keycap_widths_mm": {
                "1u": 18.2, "1.25u": 23.0, "1.5u": 27.7, "1.75u": 32.5,
                "2u": 37.25, "2.25u": 42.0, "2.75u": 51.5, "6.25u": 118.2,
            },
            "stem_arm_length_mm": 4.1,
            "stem_arm_width_mm": 1.17,
            "printable_socket_mm": {"long": 4.25, "short": 1.3, "depth": 4.2},
            "stabilizer_2u_spacing_mm": 23.8,
        },
        source="Cherry MX datasheet + community (KeyV2 / deskthority)",
        note="Клавиши ≥2u обычно требуют стабилизаторов (штырьки на ±11.9 мм для 2u).",
    ),
    RefEntry(
        id="vesa",
        title="VESA-крепления мониторов (мм)",
        aliases=("vesa", "vesa 75", "vesa 100", "монитор", "monitor", "крепление монитора", "mis-d"),
        brief="VESA 75: 75×75; VESA 100: 100×100; винты M4 (проходное Ø4.5, цековка Ø8×4.4)",
        data={
            "VESA 75": {"spacing_x_mm": 75, "spacing_y_mm": 75, "screw": "M4"},
            "VESA 100": {"spacing_x_mm": 100, "spacing_y_mm": 100, "screw": "M4"},
        },
        source="VESA MIS-D",
        note="Резьба в мониторе обычно M4×10–12 мм глубиной — не делайте винты длиннее.",
    ),
    RefEntry(
        id="raspberry_pi",
        title="Raspberry Pi 3/4/5: крепёжные отверстия (мм)",
        aliases=("raspberry pi", "raspberry", "rpi", "малина", "малинка"),
        brief="отверстия 58×49 мм, Ø2.7 (винт M2.5), 3.5 мм от краёв платы",
        data={"spacing_x_mm": 58, "spacing_y_mm": 49, "hole_diameter_mm": 2.7, "screw": "M2.5"},
        source="Raspberry Pi Foundation, mechanical drawings",
    ),
    RefEntry(
        id="fans_pc",
        title="Корпусные вентиляторы ПК: межцентровое отверстий (мм)",
        aliases=("вентилятор", "кулер", "fan", "pc fan", "80mm", "92mm", "120mm"),
        brief="80 мм: 71.5; 92 мм: 82.5; 120 мм: 105 (отверстия Ø4.3–4.5 под саморезы)",
        data={
            "80": {"spacing_mm": 71.5, "hole_d_mm": 4.4},
            "92": {"spacing_mm": 82.5, "hole_d_mm": 4.4},
            "120": {"spacing_mm": 105.0, "hole_d_mm": 4.4},
        },
        source="стандарт корпусных вентиляторов ПК",
    ),
    RefEntry(
        id="pipes_steel",
        title="Трубы стальные (наружный диаметр), мм",
        aliases=("труба", "трубы", "pipe", "хомут", "clamp", "1/2", "3/4"),
        brief='1/2" 21.3; 3/4" 26.9; 1" 33.7',
        data={"1/2": 21.3, "3/4": 26.9, "1": 33.7},
        source="ГОСТ 3262 / EN 10255",
        note="Клипса/хомут на FDM: внутренний диаметр ≈ OD + 0.3–0.5 мм.",
    ),
    RefEntry(
        id="photo_refs",
        title="Эталоны масштаба для фото (мм)",
        aliases=("монета", "монеты", "coin", "эталон", "фото", "card", "карта", "a4"),
        brief="coin10 22.0; coin5 25.0; coin2 23.0; coin1 20.5; card 85.6×53.98; A4 297×210",
        data={
            "coin10": 22.0, "coin5": 25.0, "coin2": 23.0, "coin1": 20.5,
            "card": "85.6×53.98", "a4": "297×210",
        },
        source="Банк России, ISO/IEC 7810 ID-1, ISO 216",
    ),
    RefEntry(
        id="threads_iso261",
        title="Метрическая резьба: крупный шаг (мм)",
        aliases=("резьба", "thread", "шаг резьбы", "iso 261", "metric thread"),
        brief="M2 0.4; M2.5 0.45; M3 0.5; M4 0.7; M5 0.8; M6 1.0; M8 1.25; M10 1.5",
        data={"M2": 0.4, "M2.5": 0.45, "M3": 0.5, "M4": 0.7, "M5": 0.8, "M6": 1.0, "M8": 1.25, "M10": 1.5},
        source="ISO 261",
    ),
)

_BY_ID: dict[str, RefEntry] = {e.id: e for e in ENTRIES}
_TOKEN_SPLIT = re.compile(r"[^0-9a-zа-я.\-]+", re.IGNORECASE)
_CYR_M = re.compile(r"^м(\d+(?:\.\d+)?)$")


def _norm(text: str) -> str:
    return (text or "").lower().replace("ё", "е")


def _tokens(query: str) -> list[str]:
    out: list[str] = []
    for tok in _TOKEN_SPLIT.split(_norm(query)):
        tok = tok.strip(".-")
        if not tok:
            continue
        m = _CYR_M.match(tok)  # "м3" -> "m3"
        if m:
            tok = "m" + m.group(1)
        out.append(tok)
    return out


def _score(entry: RefEntry, tokens: list[str]) -> int:
    keys = [_norm(entry.id), _norm(entry.title)]
    keys += [_norm(a) for a in entry.aliases]
    keys += [_norm(str(k)) for k in entry.data.keys()]
    blob = _norm(entry.brief + " " + json.dumps(entry.data, ensure_ascii=False))
    score = 0
    for tok in tokens:
        hit = 0
        for key in keys:
            if tok == key or (len(tok) >= 2 and tok in key.split()):
                hit = 6
                break
        if not hit:
            for key in keys:
                if len(tok) >= 2 and tok in key:
                    hit = 3
                    break
        if not hit and len(tok) >= 2 and tok in blob:
            hit = 1
        score += hit
    return score


def get(entry_id: str) -> dict[str, Any] | None:
    entry = _BY_ID.get(entry_id)
    return entry.as_dict() if entry else None


def search(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Return reference entries matching the query, best first."""
    tokens = _tokens(query)
    if not tokens:
        return []
    scored = []
    for entry in ENTRIES:
        score = _score(entry, tokens)
        if score > 0:
            scored.append((score, entry))
    scored.sort(key=lambda item: (-item[0], item[1].id))
    result = []
    for score, entry in scored[: max(1, int(limit))]:
        item = entry.as_dict()
        item["score"] = score
        result.append(item)
    return result


def catalog_text() -> str:
    """Compact catalogue injected into the LLM system prompt."""
    lines = ["СПРАВОЧНИК СТАНДАРТНЫХ РАЗМЕРОВ (reference; в скобках — источник):"]
    for entry in ENTRIES:
        lines.append(f"- {entry.id} — {entry.title}: {entry.brief} [{entry.source}]")
    return "\n".join(lines)
