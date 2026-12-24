"""RevCAD MCP server: geometric tools for AI agents (OpenCode, Claude Code, Codex...).

Run over stdio:
    <python> -m revcad_engine.mcp_server

Connect from OpenCode (example):
    opencode mcp add revcad --global \
        --env PYTHONPATH=/Users/vadim/revcad/engine \
        -- /Users/vadim/revcad/.venv/bin/python -m revcad_engine.mcp_server

Tools:
    list_templates()                     registry of parametric templates (v1)
    analyze_scan(file, unit="auto")      measurements from an iPhone LiDAR / photogrammetry scan
    validate_part(template, params)      validate a PartSpec without building
    build_part(template, params, ...)    build the B-rep part, export STEP + STL, return checks

A scan is only a measurement source; the geometry is always a parametric template.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from .geometry import GeometryError
from .geometry import build_part as _build_part
from .reference import search as _reference_search
from .scan import ScanError
from .scan import analyze_scan as _analyze_scan
from .scan import scan_summary_text
from .schema import PartSpec
from .templates import TEMPLATES, prepare, templates_json

INSTRUCTIONS = (
    "RevCAD — параметрический CAD для 3D-печати (B-rep, экспорт STEP/STL). "
    "Работай так: 1) list_templates — выбери шаблон и узнай его параметры; "
    "2) стандартные размеры (винты/гайки/подшипники/кейкапы/VESA/…) бери из lookup_reference — не выдумывай числа; "
    "если пользователь не знает размер, найди его сам (справочник → известные стандарты → пометь как предположение) "
    "и укажи источник в assumptions; спрашивай пользователя только про его индивидуальные размеры; "
    "3) если есть скан с iPhone LiDAR — analyze_scan(file) и попроси подтвердить размеры; "
    "4) validate_part(template, params) при сомнениях; "
    "5) build_part(template, params, assumptions) — вернёт пути STEP и STL, объём, массу и предупреждения печатаемости; "
    "6) сообщи пользователю пути к файлам. Все размеры — только в миллиметрах, имена параметров — *_mm / *_count."
)

mcp = MCPServer("revcad", instructions=INSTRUCTIONS, version="0.1.0")


def _default_out_dir() -> Path:
    env = os.environ.get("REVCAD_SESSIONS_DIR", "").strip()
    root = (
        Path(env).expanduser()
        if env
        else Path.home() / "Library" / "Application Support" / "RevCAD" / "sessions"
    )
    return root / "mcp" / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"


def _issues(issues) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    errors = [i.model_dump() for i in issues if i.severity == "error"]
    warnings = [i.model_dump() for i in issues if i.severity == "warning"]
    return errors, warnings


@mcp.tool()
def list_templates() -> list[dict[str, Any]]:
    """Список шаблонов деталей RevCAD: id, название, описание и параметры (имя, тип, диапазон, обязательность, вопрос)."""
    return templates_json()


@mcp.tool()
def lookup_reference(query: str, limit: int = 5) -> dict[str, Any]:
    """Найти стандартные размеры в справочнике RevCAD: крепёж ISO 273 / DIN 912 / 934, heat-set вставки,
    подшипники (608, 6200…), кейкапы MX, VESA, Raspberry Pi, вентиляторы, трубы, резьбы, эталоны фото.

    Возвращает записи с точными значениями (data), кратким описанием (brief) и источником (source).
    Используй значения оттуда и указывай источник в assumptions — не выдумывай числа.
    """
    capped = max(1, min(int(limit), 10))
    entries = _reference_search(query, limit=capped)
    return {
        "ok": True,
        "query": query,
        "found": len(entries),
        "entries": entries,
        "hint": (
            "Укажи источник в assumptions, например «M3 → 3.4 мм (ISO 273)». "
            "Если ничего не найдено — используй свои знания стандартов и пометь как предположение."
        ),
    }


@mcp.tool()
def analyze_scan(file: str, unit: str = "auto") -> dict[str, Any]:
    """Измерить 3D-скан (STL/OBJ/PLY/GLB от iPhone LiDAR: Polycam, Scaniverse, 3D Scanner App).

    Возвращает габариты по главным осям в мм (dims_sorted_mm), объём (если меш замкнут), watertight, заметки.
    Единицы: unit = auto (макс. габарит < 3 → метры, иначе мм) | mm | cm | m.
    Это только источник размеров: геометрия всё равно строится шаблоном.
    """
    try:
        report = _analyze_scan(file, unit=unit)
    except ScanError as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "scan": report.model_dump(),
        "summary": scan_summary_text(report),
        "next": "Попроси пользователя подтвердить размеры и уточни допуски/посадки.",
    }


@mcp.tool()
def validate_part(template: str, params: dict[str, Any]) -> dict[str, Any]:
    """Проверить параметры детали (в мм) по шаблону без сборки: нормализует значения, сообщает missing/errors/warnings."""
    if template not in TEMPLATES:
        return {
            "ok": False,
            "error": f"Неизвестный шаблон «{template}». Доступны: {', '.join(TEMPLATES)}.",
            "available": list(TEMPLATES),
        }
    normalized, issues, missing = prepare(template, params)
    errors, warnings = _issues(issues)
    return {
        "ok": not errors and not missing,
        "template": template,
        "normalized_params": normalized,
        "missing": missing,
        "errors": errors,
        "warnings": warnings,
    }


@mcp.tool()
def build_part(
    template: str,
    params: dict[str, Any],
    assumptions: list[str] | None = None,
    out_dir: str | None = None,
) -> dict[str, Any]:
    """Собрать параметрическую деталь (B-rep, build123d/OCCT) и экспортировать STEP + STL для 3D-печати.

    template — id из list_templates; params — размеры в мм (имена *_mm / *_count);
    assumptions — что было предположено (например «M3 → 3.4 мм»);
    out_dir — каталог для артефактов (по умолчанию внутри Application Support/RevCAD/sessions/mcp).
    Возвращает пути step/stl/spec, volume_cm3, mass_g, bbox_mm и предупреждения печатаемости.
    """
    if template not in TEMPLATES:
        return {
            "ok": False,
            "error": f"Неизвестный шаблон «{template}». Доступны: {', '.join(TEMPLATES)}.",
            "available": list(TEMPLATES),
        }
    normalized, issues, missing = prepare(template, params)
    errors, warnings = _issues(issues)
    if missing or errors:
        return {
            "ok": False,
            "template": template,
            "missing": missing,
            "errors": errors,
            "warnings": warnings,
            "hint": "Уточни недостающие размеры у пользователя (в мм) и повтори build_part.",
        }
    spec = PartSpec(
        template=template,
        params=normalized,
        assumptions=list(assumptions or []),
    )
    out = Path(out_dir).expanduser() if out_dir else _default_out_dir()
    try:
        result, build_issues = _build_part(spec, out)
    except (GeometryError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    try:
        (out / "spec.json").write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    except OSError:
        pass
    _, final_warnings = _issues(build_issues)
    if final_warnings:
        warnings = final_warnings
    return {
        "ok": True,
        "template": template,
        "spec": json.loads(spec.model_dump_json()),
        "artifacts": {
            "step": result.step_path,
            "stl": result.stl_path,
            "spec": str(out / "spec.json"),
        },
        "volume_cm3": result.volume_cm3,
        "mass_g": result.mass_g,
        "bbox_mm": list(result.bbox_mm),
        "warnings": warnings,
        "message": (
            f"Готово: {template}, объём {result.volume_cm3:g} см³, масса ≈ {result.mass_g:g} г (PLA). "
            f"STEP: {result.step_path}; STL: {result.stl_path}."
        ),
    }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
