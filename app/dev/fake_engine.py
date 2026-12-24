#!/usr/bin/env python3
"""RevCAD dev stub engine (fake_engine.py).

Имитирует CLI-контракт движка (docs/contract.md, раздел 6) без build123d и LLM —
нужен только для отладки UI:

    python app/dev/fake_engine.py templates
    python app/dev/fake_engine.py new --text "уголок 60×25×4"

Чтобы приложение использовало заглушку, укажите в настройках Engine dir =
~/revcad/app/dev/engine (там лежит shim-пакет revcad_engine.cli, вызывающий этот файл).
Сессии пишутся в --sessions-dir / $REVCAD_SESSIONS_DIR / стандартный каталог.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import struct
import sys
import uuid
from pathlib import Path
from typing import Any

NUM = r"\d+(?:[.,]\d+)?"
REVISION = "1.0"
STATE_KEYS = [
    "session_id", "status", "messages", "question", "template", "params",
    "missing", "assumptions", "spec", "artifacts", "checks", "volume_cm3",
    "mass_g", "error", "scan",
]


def _p(
    name: str,
    label: str,
    kind: str,
    *,
    required: bool = True,
    lo: float | None = None,
    hi: float | None = None,
    default: Any = None,
    question: str = "",
    hint: str = "",
) -> dict[str, Any]:
    if lo is None and kind == "length_mm":
        lo = 0.5
    if hi is None and kind == "length_mm":
        hi = 1000.0
    if lo is None and kind == "count":
        lo = 1
    if hi is None and kind == "count":
        hi = 8
    if not question:
        suffix = {"length_mm": " в мм", "count": " (целое число)", "angle_deg": " в градусах", "bool": " (да/нет)"}.get(kind, "")
        question = f"Укажите «{label}»{suffix}?"
    return {
        "name": name, "label": label, "kind": kind, "required": required,
        "min": lo, "max": hi, "default": default, "question": question, "hint": hint,
    }


def _templates() -> list[dict[str, Any]]:
    return [
        {
            "id": "bracket", "title": "Уголок (L-кронштейн)",
            "description": "L-профиль из двух полок с отверстиями под крепёж.",
            "params": [
                _p("length_mm", "Длина полки", "length_mm", hint="Длина каждой полки уголка."),
                _p("width_mm", "Ширина полки", "length_mm", hint="Ширина полки уголка."),
                _p("thickness_mm", "Толщина полки", "length_mm", hint="Толщина стенки уголка."),
                _p("hole_diameter_mm", "Диаметр отверстий", "length_mm", lo=0.5, hi=200.0),
                _p("holes_per_flange", "Отверстий на полку", "count", required=False, default=1),
                _p("hole_inset_mm", "Отступ отверстий от края", "length_mm", required=False, lo=0.0),
                _p("hole_pitch_mm", "Шаг отверстий", "length_mm", required=False, lo=0.0),
            ],
        },
        {
            "id": "adapter_plate", "title": "Адаптерная пластина",
            "description": "Пластина с четырьмя отверстиями в углах прямоугольника.",
            "params": [
                _p("length_mm", "Длина", "length_mm"),
                _p("width_mm", "Ширина", "length_mm"),
                _p("thickness_mm", "Толщина", "length_mm"),
                _p("hole_diameter_mm", "Диаметр отверстий", "length_mm", lo=0.5, hi=200.0),
                _p("hole_spacing_x_mm", "Шаг отверстий по X", "length_mm"),
                _p("hole_spacing_y_mm", "Шаг отверстий по Y", "length_mm"),
                _p("corner_radius_mm", "Радиус скругления углов", "length_mm", required=False, lo=0.0, default=0),
            ],
        },
        {
            "id": "bushing", "title": "Втулка",
            "description": "Полый цилиндр с опциональным фланцем.",
            "params": [
                _p("outer_diameter_mm", "Внешний диаметр", "length_mm"),
                _p("inner_diameter_mm", "Внутренний диаметр", "length_mm"),
                _p("length_mm", "Длина", "length_mm"),
                _p("flange_diameter_mm", "Диаметр фланца", "length_mm", required=False, lo=0.0, default=0),
                _p("flange_thickness_mm", "Толщина фланца", "length_mm", required=False, lo=0.0, default=0),
            ],
        },
        {
            "id": "spacer", "title": "Проставка / шайба",
            "description": "Полый цилиндр без фланца.",
            "params": [
                _p("outer_diameter_mm", "Внешний диаметр", "length_mm"),
                _p("inner_diameter_mm", "Внутренний диаметр", "length_mm"),
                _p("length_mm", "Длина", "length_mm"),
            ],
        },
        {
            "id": "box", "title": "Коробка",
            "description": "Открытая сверху коробка со стенками и дном.",
            "params": [
                _p("length_mm", "Длина", "length_mm"),
                _p("width_mm", "Ширина", "length_mm"),
                _p("height_mm", "Высота", "length_mm"),
                _p("wall_mm", "Толщина стенки", "length_mm", required=False, lo=0.0, default=2.4),
                _p("corner_radius_mm", "Радиус скругления рёбер", "length_mm", required=False, lo=0.0, default=0),
            ],
        },
    ]


TEMPLATES = _templates()
TEMPLATES_BY_ID = {t["id"]: t for t in TEMPLATES}


# ---------------------------------------------------------------------------
# Sessions storage / helpers


def resolve_sessions_dir(arg: str | None) -> Path:
    raw = arg or os.environ.get("REVCAD_SESSIONS_DIR") or "~/Library/Application Support/RevCAD/sessions"
    return Path(raw).expanduser()


def session_dir(sessions_dir: Path, session_id: str) -> Path:
    return sessions_dir / session_id


def session_file(sessions_dir: Path, session_id: str) -> Path:
    return session_dir(sessions_dir, session_id) / "session.json"


def load_session(sessions_dir: Path, session_id: str) -> dict[str, Any]:
    path = session_file(sessions_dir, session_id)
    if not path.exists():
        raise KeyError(f"E_SESSION: сессия {session_id} не найдена")
    data = json.loads(path.read_text(encoding="utf-8"))
    return data


def save_session(sessions_dir: Path, sess: dict[str, Any]) -> None:
    directory = session_dir(sessions_dir, sess["session_id"])
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "session.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(sess, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def public_state(sess: dict[str, Any]) -> dict[str, Any]:
    state: dict[str, Any] = {"revcad": REVISION}
    for key in STATE_KEYS:
        state[key] = sess.get(key)
    return state


def empty_state(session_id: str) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "status": "asking",
        "messages": [],
        "question": None,
        "template": None,
        "params": {},
        "missing": [],
        "assumptions": [],
        "spec": None,
        "artifacts": None,
        "checks": [],
        "volume_cm3": None,
        "mass_g": None,
        "error": None,
        "scan": None,
    }


def param_def(template_id: str | None, name: str) -> dict[str, Any] | None:
    tpl = TEMPLATES_BY_ID.get(template_id or "")
    if not tpl:
        return None
    return next((p for p in tpl["params"] if p["name"] == name), None)


def missing_params(template_id: str | None, params: dict[str, Any]) -> list[str]:
    tpl = TEMPLATES_BY_ID.get(template_id or "")
    if not tpl:
        return []
    return [p["name"] for p in tpl["params"] if p["required"] and p["name"] not in params]


def question_for(template_id: str | None, name: str) -> str:
    pdef = param_def(template_id, name)
    if pdef:
        return pdef["question"]
    return f"Укажите значение параметра {name}?"


def to_float(raw: str) -> float:
    value = float(raw.replace(",", "."))
    if not math.isfinite(value):
        raise ValueError("E_TYPE: значение должно быть конечным числом")
    return value


# ---------------------------------------------------------------------------
# Text parsing (very naive "LLM")


def guess_template(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("уголок", "кронштейн", "bracket", "l-профил")):
        return "bracket"
    if any(k in low for k in ("пластин", "adapter", "plate")):
        return "adapter_plate"
    if any(k in low for k in ("втулк", "bushing")):
        return "bushing"
    if any(k in low for k in ("проставк", "шайб", "spacer")):
        return "spacer"
    if any(k in low for k in ("коробк", "ящик", "box")):
        return "box"
    return "bracket"


def parse_description(template_id: str, text: str) -> dict[str, Any]:
    low = text.lower()
    params: dict[str, Any] = {}
    match = re.search(rf"({NUM})\s*[×xх*]\s*({NUM})(?:\s*[×xх*]\s*({NUM}))?", low)
    dims = [to_float(g) for g in match.groups() if g is not None] if match else []
    if template_id == "bracket":
        # Отверстия намеренно не угадываем из «M3» — чтобы можно было пройти вопрос движка.
        for name, value in zip(("length_mm", "width_mm", "thickness_mm"), dims):
            params[name] = value
    elif template_id == "adapter_plate":
        for name, value in zip(("length_mm", "width_mm", "thickness_mm"), dims):
            params[name] = value
        hole = re.search(rf"(?:m|d\s*=?\s*|диаметр\w*\s*)({NUM})", low)
        if hole:
            params["hole_diameter_mm"] = to_float(hole.group(1))
    elif template_id in ("bushing", "spacer"):
        for name, value in zip(("outer_diameter_mm", "inner_diameter_mm", "length_mm"), dims):
            params[name] = value
    elif template_id == "box":
        for name, value in zip(("length_mm", "width_mm", "height_mm"), dims):
            params[name] = value
        wall = re.search(rf"стенк\w*\s*({NUM})", low)
        if wall:
            params["wall_mm"] = to_float(wall.group(1))
    return params


# ---------------------------------------------------------------------------
# Model build


def build_model(sessions_dir: Path, sess: dict[str, Any]) -> None:
    template_id = sess["template"]
    tpl = TEMPLATES_BY_ID.get(template_id or "")
    params: dict[str, Any] = sess["params"]
    if not sess.get("assumptions"):
        sess["assumptions"] = ["Заглушка движка (fake_engine): геометрия и расчёт условные."]
    if tpl:
        for pdef in tpl["params"]:
            if not pdef["required"] and pdef["name"] not in params and pdef["default"] is not None:
                params[pdef["name"]] = pdef["default"]

    directory = session_dir(sessions_dir, sess["session_id"])
    directory.mkdir(parents=True, exist_ok=True)
    step_path = directory / "part.step"
    stl_path = directory / "part.stl"
    step_path.write_text(
        "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('RevCAD fake STEP'),'2;1');\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n",
        encoding="utf-8",
    )
    stl_path.write_text("solid revcad_fake\nendsolid revcad_fake\n", encoding="utf-8")
    (directory / "spec.json").write_text(
        json.dumps(
            {
                "spec_version": "1.0", "template": template_id, "units": "mm",
                "params": params, "assumptions": sess["assumptions"],
            },
            ensure_ascii=False, indent=2,
        ),
        encoding="utf-8",
    )

    checks: list[dict[str, Any]] = []
    wall_name = next((n for n in ("wall_mm", "thickness_mm") if isinstance(params.get(n), (int, float))), None)
    if wall_name and params[wall_name] < 1.2:
        checks.append({
            "code": "W_MIN_WALL", "severity": "warning", "param": wall_name,
            "text": f"Стенка {params[wall_name]} мм тоньше 1.2 мм — FDM может не пропечатать.",
        })
    hole_name = next((n for n in ("hole_diameter_mm", "inner_diameter_mm") if isinstance(params.get(n), (int, float))), None)
    if hole_name and params[hole_name] < 2.0:
        checks.append({
            "code": "W_SMALL_HOLE", "severity": "warning", "param": hole_name,
            "text": f"Отверстие {params[hole_name]} мм меньше 2.0 мм — печать может заплыть.",
        })

    numeric = [float(v) for v in params.values() if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0]
    volume = 1.0
    if numeric:
        for value in numeric[:3]:
            volume *= value
        volume = max(0.1, volume * 0.55 / 1000.0)
    mass = volume * 1.24

    sess["status"] = "model_ready"
    sess["question"] = None
    sess["missing"] = []
    sess["spec"] = {
        "spec_version": "1.0", "template": template_id, "units": "mm",
        "params": dict(params), "assumptions": list(sess["assumptions"]),
    }
    sess["artifacts"] = {"step": str(step_path), "stl": str(stl_path)}
    sess["checks"] = checks
    sess["volume_cm3"] = round(volume, 2)
    sess["mass_g"] = round(mass, 2)
    sess["error"] = None


def recompute(sessions_dir: Path, sess: dict[str, Any]) -> bool:
    """Пересчитывает missing/status. Возвращает True, если модель собрана."""
    missing = missing_params(sess.get("template"), sess.get("params") or {})
    sess["missing"] = missing
    if missing:
        sess["status"] = "asking"
        sess["question"] = question_for(sess.get("template"), missing[0])
        sess["spec"] = None
        sess["artifacts"] = None
        sess["checks"] = []
        sess["volume_cm3"] = None
        sess["mass_g"] = None
        sess["error"] = None
        return False
    build_model(sessions_dir, sess)
    return True


# ---------------------------------------------------------------------------
# Commands


def cmd_templates(_: argparse.Namespace) -> dict[str, Any]:
    return {"revcad": REVISION, "templates": TEMPLATES}


def cmd_new(args: argparse.Namespace) -> dict[str, Any]:
    sessions_dir = resolve_sessions_dir(args.sessions_dir)
    sessions_dir.mkdir(parents=True, exist_ok=True)
    session_id = uuid.uuid4().hex[:12]
    template_id = guess_template(args.text)
    sess = empty_state(session_id)
    sess["template"] = template_id
    sess["params"] = parse_description(template_id, args.text)
    if args.scan:
        report = scan_file(args.scan, args.scan_unit or "auto")
        sess["scan"] = report
        dims = report.get("dims_sorted_mm") or []
        if len(dims) >= 3:
            if template_id == "bracket":
                for name, value in zip(("length_mm", "width_mm", "thickness_mm"), dims[:3]):
                    sess["params"].setdefault(name, value)
            elif template_id in ("adapter_plate", "box"):
                names = ("length_mm", "width_mm", "thickness_mm" if template_id == "adapter_plate" else "height_mm")
                for name, value in zip(names, dims[:3]):
                    sess["params"].setdefault(name, value)
            elif template_id in ("bushing", "spacer"):
                sess["params"].setdefault("outer_diameter_mm", dims[0])
                sess["params"].setdefault("length_mm", dims[1])
                sess["params"].setdefault("inner_diameter_mm", dims[2])
        dims_text = " × ".join(f"{v:g}" for v in dims[:3])
        sess["assumptions"] = [f"Размеры взяты из скана {Path(args.scan).name}: {dims_text} мм (заглушка)."]
    sess["messages"] = [{"role": "user", "text": args.text}]
    built = recompute(sessions_dir, sess)
    if built:
        sess["messages"].append({"role": "assistant", "text": "Готово: модель собрана. Проверьте параметры и экспортируйте STEP или STL."})
    else:
        sess["messages"].append({"role": "assistant", "text": sess["question"]})
    save_session(sessions_dir, sess)
    return public_state(sess)


def cmd_reply(args: argparse.Namespace) -> dict[str, Any]:
    sessions_dir = resolve_sessions_dir(args.sessions_dir)
    sess = load_session(sessions_dir, args.session_id)
    text = args.text.strip()
    sess["messages"].append({"role": "user", "text": text})

    if sess.get("status") == "model_ready":
        sess["messages"].append({
            "role": "assistant",
            "text": "Модель уже собрана. Измените параметры в инспекторе или начните новый диалог.",
        })
        save_session(sessions_dir, sess)
        return public_state(sess)

    recompute(sessions_dir, sess)
    missing = sess.get("missing") or []
    if missing:
        target = missing[0]
        pdef = param_def(sess.get("template"), target)
        kind = pdef["kind"] if pdef else "length_mm"
        assigned = False
        if kind == "bool":
            low = text.lower()
            if low in ("да", "true", "1", "yes", "вкл", "on"):
                sess["params"][target] = True
                assigned = True
            elif low in ("нет", "false", "0", "no", "выкл", "off"):
                sess["params"][target] = False
                assigned = True
        else:
            number = re.search(r"-?\d+(?:[.,]\d+)?", text)
            if number:
                value = to_float(number.group(0))
                low_bound = pdef.get("min") if pdef else None
                high_bound = pdef.get("max") if pdef else None
                if (low_bound is not None and value < low_bound) or (high_bound is not None and value > high_bound):
                    q = sess.get("question") or question_for(sess.get("template"), target)
                    sess["messages"].append({
                        "role": "assistant",
                        "text": f"Значение {value:g} вне диапазона {low_bound:g}…{high_bound:g}. {q}",
                    })
                    save_session(sessions_dir, sess)
                    return public_state(sess)
                if kind == "count":
                    value = int(round(value))
                sess["params"][target] = value
                assigned = True
        if not assigned:
            q = sess.get("question") or question_for(sess.get("template"), target)
            sess["messages"].append({"role": "assistant", "text": "Не понял значение. " + q})
            sess["question"] = q
            save_session(sessions_dir, sess)
            return public_state(sess)

    built = recompute(sessions_dir, sess)
    if built:
        sess["messages"].append({
            "role": "assistant",
            "text": "Готово: модель собрана. Проверьте параметры и экспортируйте STEP или STL.",
        })
    else:
        sess["messages"].append({"role": "assistant", "text": sess["question"]})
    save_session(sessions_dir, sess)
    return public_state(sess)


def cmd_set_params(args: argparse.Namespace) -> dict[str, Any]:
    sessions_dir = resolve_sessions_dir(args.sessions_dir)
    sess = load_session(sessions_dir, args.session_id)
    try:
        incoming = json.loads(args.params)
    except json.JSONDecodeError as exc:
        raise ValueError(f"E_JSON: невалидный JSON параметров ({exc})") from exc
    if not isinstance(incoming, dict):
        raise ValueError("E_TYPE: --params должен быть JSON-объектом")
    if not sess.get("template"):
        raise ValueError("E_CONSTRAINT: шаблон ещё не определён")
    for name, value in incoming.items():
        pdef = param_def(sess["template"], name)
        if pdef is None:
            raise ValueError(f"E_UNKNOWN_PARAM: параметр {name} не принадлежит шаблону {sess['template']}")
        if pdef["kind"] == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"E_TYPE: {name} должен быть true/false")
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"E_TYPE: {name} должен быть числом")
        elif not math.isfinite(float(value)):
            raise ValueError(f"E_TYPE: {name} должен быть конечным числом")
        else:
            lo, hi = pdef.get("min"), pdef.get("max")
            if (lo is not None and value < lo) or (hi is not None and value > hi):
                raise ValueError(f"E_RANGE: {name}={value} вне диапазона {lo}…{hi}")
            if pdef["kind"] == "count":
                if float(value) != int(value):
                    raise ValueError(f"E_TYPE: {name} должен быть целым")
                value = int(value)
        sess["params"][name] = value
    recompute(sessions_dir, sess)
    save_session(sessions_dir, sess)
    return public_state(sess)


def cmd_get(args: argparse.Namespace) -> dict[str, Any]:
    sessions_dir = resolve_sessions_dir(args.sessions_dir)
    sess = load_session(sessions_dir, args.session_id)
    recompute(sessions_dir, sess)
    save_session(sessions_dir, sess)
    return public_state(sess)


def cmd_clear(args: argparse.Namespace) -> dict[str, Any]:
    """Очищает переписку, сохраняя template/params/assumptions/spec/artifacts/scan/photo/объём/массу."""
    sessions_dir = resolve_sessions_dir(args.sessions_dir)
    sess = load_session(sessions_dir, args.session_id)
    sess["messages"] = []
    sess["question"] = None
    sess["error"] = None
    if sess.get("template"):
        recompute(sessions_dir, sess)
        if not sess.get("missing") and sess.get("artifacts"):
            sess["status"] = "model_ready"
            sess["question"] = None
    else:
        sess["status"] = "asking"
        sess["question"] = "Опишите деталь — укажите тип и размеры."
    save_session(sessions_dir, sess)
    return public_state(sess)


def cmd_export(args: argparse.Namespace) -> dict[str, Any]:
    sessions_dir = resolve_sessions_dir(args.sessions_dir)
    sess = load_session(sessions_dir, args.session_id)
    if sess.get("status") != "model_ready" or not sess.get("artifacts"):
        raise ValueError("E_CONSTRAINT: модель ещё не собрана")
    fmt = args.format.lower()
    source = (sess["artifacts"].get(fmt) or "")
    if not source:
        raise ValueError(f"E_CONSTRAINT: артефакт {fmt} отсутствует")
    out_path = Path(args.out).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "step":
        content = Path(source).read_text(encoding="utf-8") if Path(source).exists() else "ISO-10303-21;\nEND-ISO-10303-21;\n"
        out_path.write_text(content, encoding="utf-8")
    else:
        content = Path(source).read_text(encoding="utf-8") if Path(source).exists() else "solid revcad_fake\nendsolid revcad_fake\n"
        out_path.write_text(content, encoding="utf-8")
    return {"revcad": REVISION, "format": fmt, "path": str(out_path), "bytes": out_path.stat().st_size}


# ---------------------------------------------------------------------------
# Scan (dev stub)

SCAN_FORMATS = {"stl", "obj", "ply", "glb", "gltf", "usdz"}
_FLOAT = r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def _stl_geometry(data: bytes) -> tuple[list[tuple[float, float, float]], int]:
    if len(data) >= 84:
        count = struct.unpack_from("<I", data, 80)[0]
        if count > 0 and 84 + count * 50 == len(data):
            vertices: list[tuple[float, float, float]] = []
            for index in range(count):
                offset = 84 + index * 50 + 12
                for _ in range(3):
                    x, y, z = struct.unpack_from("<fff", data, offset)
                    vertices.append((float(x), float(y), float(z)))
                    offset += 12
            return vertices, count
    text = data.decode("utf-8", errors="ignore")
    vertices = [
        (float(m.group(1)), float(m.group(2)), float(m.group(3)))
        for m in re.finditer(rf"vertex\s+({_FLOAT})\s+({_FLOAT})\s+({_FLOAT})", text)
    ]
    faces = len(re.findall(r"\bendfacet\b", text))
    return vertices, faces


def _obj_geometry(text: str) -> tuple[list[tuple[float, float, float]], int]:
    vertices: list[tuple[float, float, float]] = []
    faces = 0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("v "):
            parts = stripped.split()
            if len(parts) >= 4:
                try:
                    vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
                except ValueError:
                    pass
        elif stripped.startswith("f "):
            faces += 1
    return vertices, faces


def scan_file(path_arg: str, unit_arg: str | None) -> dict[str, Any]:
    path = Path(path_arg).expanduser()
    if not path.is_file():
        raise ValueError(f"E_SCAN: файл не найден: {path}")
    fmt = path.suffix.lower().lstrip(".")
    if fmt not in SCAN_FORMATS:
        raise ValueError(f"E_SCAN: формат «{fmt or '?'}» не поддерживается (stl, obj, ply, glb, gltf, usdz)")
    unit = (unit_arg or "auto").strip().lower()
    if unit not in ("auto", "mm", "cm", "m"):
        raise ValueError(f"E_UNIT: неизвестная единица {unit}")

    data = path.read_bytes()
    vertices: list[tuple[float, float, float]] = []
    faces = 0
    notes: list[str] = []
    if fmt == "stl":
        vertices, faces = _stl_geometry(data)
    elif fmt == "obj":
        vertices, faces = _obj_geometry(data.decode("utf-8", errors="ignore"))

    if vertices:
        xs = [v[0] for v in vertices]
        ys = [v[1] for v in vertices]
        zs = [v[2] for v in vertices]
        dx, dy, dz = max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)
        watertight = fmt == "stl" and faces > 0
    else:
        dx, dy, dz = 60.0, 25.0, 4.0
        watertight = False
        notes.append(f"Заглушка: геометрия {fmt.upper()} не разобрана, габариты условные 60 × 25 × 4.")

    if unit == "auto":
        unit_assumed, scale = "mm", 1.0
        notes.append("Единицы приняты как мм (auto, заглушка).")
    else:
        unit_assumed = unit
        scale = {"mm": 1.0, "cm": 10.0, "m": 1000.0}[unit]

    dx, dy, dz = dx * scale, dy * scale, dz * scale
    dims = sorted([dx, dy, dz], reverse=True)
    volume = round(dx * dy * dz / 1000.0, 2) if dx > 0 and dy > 0 and dz > 0 else None
    area = round(2.0 * (dx * dy + dy * dz + dx * dz) / 100.0, 2) if dx > 0 or dy > 0 or dz > 0 else None
    return {
        "file": str(path.resolve()),
        "format": fmt,
        "vertices": len(vertices),
        "faces": faces,
        "watertight": watertight,
        "unit_assumed": unit_assumed,
        "scale_applied": scale,
        "dims_sorted_mm": [round(v, 3) for v in dims],
        "bbox_mm": {"x": round(dx, 3), "y": round(dy, 3), "z": round(dz, 3)},
        "volume_cm3": volume,
        "area_cm2": area,
        "notes": notes or ["Заглушка движка: параметры скана условные."],
    }


def cmd_scan(args: argparse.Namespace) -> dict[str, Any]:
    return {"revcad": REVISION, "scan": scan_file(args.file, args.unit)}


# ---------------------------------------------------------------------------
# LLM backends (dev stub)

BACKEND_DEFS = [
    ("opencode", "OpenCode", "opencode", "CLI-агент OpenCode"),
    ("claude", "Claude Code", "claude", "CLI-агент Claude Code"),
    ("codex", "Codex CLI", "codex", "CLI-агент Codex"),
    ("gemini", "Gemini CLI", "gemini", "CLI-агент Gemini"),
    ("copilot", "GitHub Copilot CLI", "copilot", "CLI-агент Copilot"),
    ("cursor", "Cursor Agent", "cursor-agent", "CLI-агент Cursor"),
    ("deepseek", "DeepSeek API", "", "API по ключу DEEPSEEK_API_KEY"),
]


def cmd_backends(_: argparse.Namespace) -> dict[str, Any]:
    has_key = bool(os.environ.get("DEEPSEEK_API_KEY", "").strip())
    backends: list[dict[str, Any]] = []
    for backend_id, title, binary, description in BACKEND_DEFS:
        if backend_id == "deepseek":
            available = has_key
        else:
            available = bool(binary and shutil.which(binary))
        backends.append({
            "id": backend_id,
            "title": title,
            "binary": binary or "api",
            "available": available,
            "verified": available,
            "description": description,
        })
    preference = (os.environ.get("REVCAD_LLM_BACKEND") or "auto").strip().lower()
    if preference == "none":
        active = None
    elif preference in ("opencode", "deepseek"):
        active = preference
    elif preference == "auto":
        if has_key:
            active = "deepseek"
        elif shutil.which("opencode"):
            active = "opencode"
        else:
            active = None
    else:
        active = None
    return {"revcad": REVISION, "backends": backends, "active": active}


# ---------------------------------------------------------------------------
# CLI


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--sessions-dir", default=None)

    parser = argparse.ArgumentParser(prog="fake_engine", description="RevCAD dev stub engine")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("templates", parents=[common], help="Список шаблонов")

    p_new = sub.add_parser("new", parents=[common], help="Новая сессия")
    p_new.add_argument("--text", required=True)
    p_new.add_argument("--scan", default=None)
    p_new.add_argument("--scan-unit", default="auto", choices=["auto", "mm", "cm", "m"])

    p_scan = sub.add_parser("scan", parents=[common], help="Анализ скана")
    p_scan.add_argument("--file", required=True)
    p_scan.add_argument("--unit", default="auto", choices=["auto", "mm", "cm", "m"])

    sub.add_parser("backends", parents=[common], help="LLM-бэкенды")

    p_reply = sub.add_parser("reply", parents=[common], help="Ответ в сессии")
    p_reply.add_argument("--session-id", required=True)
    p_reply.add_argument("--text", required=True)

    p_set = sub.add_parser("set-params", parents=[common], help="Обновить параметры")
    p_set.add_argument("--session-id", required=True)
    p_set.add_argument("--params", required=True)

    p_get = sub.add_parser("get", parents=[common], help="Состояние сессии")
    p_get.add_argument("--session-id", required=True)

    p_clear = sub.add_parser("clear", parents=[common], help="Очистить переписку, сохранив деталь")
    p_clear.add_argument("--session-id", required=True)

    p_export = sub.add_parser("export", parents=[common], help="Экспорт STEP/STL")
    p_export.add_argument("--session-id", required=True)
    p_export.add_argument("--format", required=True, choices=["step", "stl"])
    p_export.add_argument("--out", required=True)
    return parser


COMMANDS = {
    "templates": cmd_templates,
    "new": cmd_new,
    "reply": cmd_reply,
    "set-params": cmd_set_params,
    "get": cmd_get,
    "clear": cmd_clear,
    "export": cmd_export,
    "scan": cmd_scan,
    "backends": cmd_backends,
}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = COMMANDS[args.command](args)
    except Exception as exc:  # noqa: BLE001 — по контракту ошибка в поле error, код 0
        result = {"revcad": REVISION, "error": str(exc)}
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
