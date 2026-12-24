"""Technical drawing (чертёж) ingestion: a vision-capable LLM reads dimensions from an image.

The drawing is a measurement source, like a scan or a photo: the engine asks
the CLI agent backend (opencode with a multimodal model, Claude Code, Gemini…)
to read the drawing with the image attached (`--file`), extracts a JSON answer
(template guess, params in mm, found dimensions, unclear items) and feeds the
result into the normal interview as `DrawingReport`.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .agent_backends import AgentBackendClient, AgentBackendError
from .schema import DrawingReport
from .templates import TEMPLATES, prepare, templates_json

DRAWING_IMAGE_EXTS = ("png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff", "heic")


class DrawingError(RuntimeError):
    """Raised when a drawing file cannot be read at all (missing, bad format, PDF…)."""


def _build_prompt() -> str:
    lines: list[str] = []
    for tpl in templates_json():
        params = "; ".join(
            f"{p['name']} ({'обяз.' if p['required'] else 'опц.'}, {p['min']}–{p['max']}, по умолч. {p['default']})"
            for p in tpl["params"]
        )
        lines.append(f"- {tpl['id']} — {tpl['title']}: {params}")
    templates_block = "\n".join(lines)
    return (
        "Ты — инженер-конструктор. Прочитай технический чертёж на изображении и верни "
        "СТРОГО один JSON-объект без markdown:\n"
        '{"template": "<id шаблона RevCAD или null>", "params": {"<имя>": <число в мм>}, '
        '"found_dimensions": ["<что найдено: размер/диаметр/кол-во>"], '
        '"summary": "<1–3 предложения: что за деталь>", '
        '"unclear": ["<что не удалось прочитать или не указано>"], "notes": ["..."]}\n\n'
        "Правила:\n"
        "- все размеры в миллиметрах; другие единицы переведи в мм и отметь в notes;\n"
        "- диаметры (⌀, Ø, DIA) → hole_diameter_mm; количество отверстий → holes_per_flange "
        "у bracket или поясни в found_dimensions; расстояния между центрами отверстий → "
        "hole_spacing_x_mm / hole_spacing_y_mm;\n"
        "- резьба M3/M4/… → проходное отверстие по ISO 273 (M3 → 3.4, M4 → 4.5, M5 → 5.5) и отметь в notes;\n"
        "- НЕ ВЫДУМЫВАЙ размеры, которых нет на чертеже: если параметр не указан — не добавляй его "
        "в params, а напиши в unclear;\n"
        "- template выбирай, только если чертёж явно соответствует одному из шаблонов, иначе null;\n"
        "- summary — коротко по-русски.\n\n"
        f"Шаблоны RevCAD:\n{templates_block}"
    )


def _image_size(path: Path) -> tuple[int, int] | None:
    try:
        import cv2

        img = cv2.imread(str(path))
    except Exception:  # noqa: BLE001 - cv2 may fail on odd formats
        return None
    if img is None:
        return None
    h, w = img.shape[:2]
    return int(w), int(h)


def _extract_json(text: str) -> dict[str, Any] | None:
    t = (text or "").strip()
    t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
    t = re.sub(r"\s*```\s*$", "", t)
    try:
        obj = json.loads(t)
        if isinstance(obj, dict):
            return obj
    except (ValueError, TypeError):
        pass
    match = re.search(r"\{.*\}", t, re.S)
    if match:
        try:
            obj = json.loads(match.group(0))
            if isinstance(obj, dict):
                return obj
        except (ValueError, TypeError):
            return None
    return None


def _to_scalar(value: Any) -> float | bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", ".").replace("Ø", "").replace("⌀", "")
        match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
        if match:
            try:
                return float(match.group(0))
            except ValueError:
                return None
    return None


def analyze_drawing(path: str | Path, model: str | None = None) -> DrawingReport:
    """Read a technical drawing image with the vision-capable CLI agent."""
    p = Path(path).expanduser()
    if not p.exists():
        raise DrawingError(f"файл не найден: {p}")
    ext = p.suffix.lower().lstrip(".")
    if ext == "pdf":
        raise DrawingError(
            "PDF не читается напрямую: сконвертируйте первую страницу в PNG "
            "(приложение делает это само в «Импорт чертежа…»)."
        )
    if ext not in DRAWING_IMAGE_EXTS:
        raise DrawingError(
            f"формат .{ext} не поддерживается (PNG, JPG, WEBP, TIFF, BMP, HEIC; PDF — через приложение)"
        )
    size = _image_size(p)
    if size is None:
        raise DrawingError(f"не удалось прочитать изображение: {p.name}")

    report = DrawingReport(file=str(p), width_px=size[0], height_px=size[1])
    client = AgentBackendClient()
    if not client.is_configured():
        report.notes.append(
            "Чтение чертежа требует vision-бэкенда: OpenCode с мультимодальной моделью, "
            "Claude Code или Gemini CLI. Сейчас CLI-агент не настроен — чертёж не прочитан."
        )
        return report

    chosen_model = (model or os.environ.get("REVCAD_VISION_MODEL") or "").strip() or None
    try:
        raw_text = client.complete(
            [{"role": "user", "content": _build_prompt()}],
            files=[str(p)],
            model=chosen_model,
        )
    except AgentBackendError as exc:
        report.notes.append(f"Не удалось прочитать чертёж: {exc}")
        return report

    data = _extract_json(raw_text)
    if data is None:
        report.notes.append("ИИ вернул не-JSON ответ — чертёж не интерпретирован.")
        report.notes.append((raw_text or "").strip()[:300])
        return report

    report.analyzed = True
    report.backend = client.backend_id
    report.model = chosen_model or os.environ.get("REVCAD_AGENT_MODEL") or None
    report.summary = str(data.get("summary") or "").strip()
    report.found_dimensions = [
        str(x).strip() for x in (data.get("found_dimensions") or []) if str(x).strip()
    ][:20]
    report.unclear = [
        str(x).strip() for x in (data.get("unclear") or []) if str(x).strip()
    ][:20]
    report.notes += [
        str(x).strip() for x in (data.get("notes") or []) if str(x).strip()
    ][:10]

    tpl = data.get("template")
    if isinstance(tpl, str) and tpl in TEMPLATES:
        report.template = tpl
        raw_params = data.get("params") if isinstance(data.get("params"), dict) else {}
        numeric: dict[str, Any] = {}
        for key, value in raw_params.items():
            if not isinstance(key, str):
                continue
            scalar = _to_scalar(value)
            if scalar is not None:
                numeric[key] = scalar
        normalized, issues, missing = prepare(tpl, numeric)
        report.params = normalized
        for issue in issues:
            bucket = report.unclear if issue.severity == "error" else report.notes
            bucket.append(f"{issue.code}: {issue.text}")
        for name in missing:
            report.unclear.append(f"на чертеже не найден параметр {name}")
    elif isinstance(tpl, str) and tpl.strip():
        report.notes.append(f"ИИ предложил неизвестный шаблон «{tpl}» — проигнорирован.")
    return report


def drawing_summary_text(report: DrawingReport) -> str:
    """One-line Russian summary injected into the LLM interview context."""
    name = Path(report.file).name
    if not report.analyzed:
        note = f" — {report.notes[0]}" if report.notes else ""
        return f"Чертёж {name}: не прочитан{note}."
    parts = [f"Чертёж {name}"]
    if report.summary:
        parts.append(report.summary)
    if report.template:
        parts.append(f"шаблон: {report.template}")
    if report.params:
        params = ", ".join(f"{k}={v}" for k, v in report.params.items())
        parts.append(f"params: {params}")
    if report.found_dimensions:
        parts.append("найдено: " + "; ".join(report.found_dimensions[:8]))
    if report.unclear:
        parts.append("неясно: " + "; ".join(report.unclear[:5]))
    return "; ".join(parts) + "."
