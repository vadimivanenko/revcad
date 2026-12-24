"""Prompt construction for the RevCAD LLM interviewer.

The system prompt is generated from the live template registry
(``templates.templates_json()``) so it can never drift from the engine's
actual parameter names, bounds and questions.
"""
from __future__ import annotations

import json
from typing import Any

from . import reference, websearch
from .drawing import drawing_summary_text
from .photo import photo_summary_text
from .scan import scan_summary_text
from .schema import State
from .templates import templates_json

_METRIC_HOLE_TABLE = (
    "M2 → 2.4, M2.5 → 2.9, M3 → 3.4, M4 → 4.5, M5 → 5.5, "
    "M6 → 6.6, M8 → 9.0, M10 → 11.0"
)


def _format_param(p: dict[str, Any]) -> str:
    required = "да" if p.get("required") else "нет"
    lo, hi = p.get("min"), p.get("max")
    rng = f"min={lo}, max={hi}" if (lo is not None or hi is not None) else "min=—, max=—"
    default = p.get("default")
    default_txt = f", default={default!r}" if default is not None else ""
    question = (p.get("question") or "").strip()
    label = p.get("label") or p.get("name")
    kind = p.get("kind") or ""
    line = (
        f"  - {p['name']} (label: {label}; kind: {kind}; required: {required}; "
        f"{rng}{default_txt}): {question}"
    )
    hint = (p.get("hint") or "").strip()
    if hint:
        line += f" [hint: {hint}]"
    return line


def _templates_block() -> str:
    blocks: list[str] = []
    for t in templates_json():
        lines = [
            f"### {t['id']} — {t['title']}",
            f"Описание: {t['description']}",
            "Параметры:",
        ]
        for p in t["params"]:
            lines.append(_format_param(p))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _schema_block() -> str:
    return """\
JSON-схема ответа (LLMResponse, лишние поля запрещены, additionalProperties: false):
{
  "revcad": "1.0",
  "action": "ask | build | revise | research",
  "message": "строка по-русски (обязательна, не пустая)",
  "template": "id шаблона | null (необязательное поле)",
  "query": "строка | null (только для research; для ask/build/revise отсутствует или null)",
  "spec": {                                   // null для ask и research; обязателен для build/revise
    "spec_version": "1.0",
    "template": "id шаблона",
    "units": "mm",
    "params": { "<имя_параметра>": <число или boolean> },
    "assumptions": ["текст по-русски", "..."]
  }
}

Поля LLMResponse:
- revcad — строка "1.0";
- action — "ask" | "build" | "revise" | "research";
- message — непустой текст пользователю по-русски;
- template — id шаблона или null;
- query — строка запроса только для action="research" (обязателен); для остальных действий запрещён (null/нет поля);
- spec — null для ask/research, обязателен для build/revise.

Поля PartSpec:
- spec_version — строка "1.0";
- template — id шаблона из списка ниже;
- units — строка "mm" (только миллиметры);
- params — объект: значения только числа (int/float) или boolean, без строк и выражений;
- assumptions — список строк: что именно предположено (если числа не из ответа пользователя)."""


def _examples_block() -> str:
    ask = {
        "revcad": "1.0",
        "action": "ask",
        "message": "Какая толщина листа в мм?",
        "template": "bracket",
        "spec": None,
    }
    build = {
        "revcad": "1.0",
        "action": "build",
        "message": "Собираю уголок 60×25×4 мм с отверстиями под M3.",
        "template": "bracket",
        "spec": {
            "spec_version": "1.0",
            "template": "bracket",
            "units": "mm",
            "params": {
                "length_mm": 60.0,
                "width_mm": 25.0,
                "thickness_mm": 4.0,
                "hole_diameter_mm": 3.4,
            },
            "assumptions": ["Отверстия под M3 — диаметр взят 3.4 мм"],
        },
    }
    revise = {
        "revcad": "1.0",
        "action": "revise",
        "message": "Увеличил длину полки до 80 мм, остальное без изменений.",
        "template": "bracket",
        "spec": {
            "spec_version": "1.0",
            "template": "bracket",
            "units": "mm",
            "params": {
                "length_mm": 80.0,
                "width_mm": 25.0,
                "thickness_mm": 4.0,
                "hole_diameter_mm": 3.4,
                "holes_per_flange": 1,
                "hole_inset_mm": 3.7,
                "hole_pitch_mm": 8.5,
            },
            "assumptions": ["Отверстия под M3 — диаметр взят 3.4 мм"],
        },
    }
    part = {
        "revcad": "1.0",
        "action": "research",
        "message": "Уточню размеры подшипника 608",
        "template": "bushing",
        "query": "608 bearing dimensions",
        "spec": None,
    }
    parts = [
        "Пример 1 — ask (один вопрос, spec=null):",
        json.dumps(ask, ensure_ascii=False, indent=2),
        "Пример 2 — build (все обязательные параметры известны):",
        json.dumps(build, ensure_ascii=False, indent=2),
        "Пример 3 — revise (полный обновлённый spec, не патч):",
        json.dumps(revise, ensure_ascii=False, indent=2),
        "Пример 4 — research (веб-поиск недостающего размера; spec=null, query обязателен):",
        json.dumps(part, ensure_ascii=False, indent=2),
    ]
    return "\n".join(parts)


def system_prompt() -> str:
    """Build the Russian system prompt for the RevCAD interviewer LLM."""
    return f"""\
Ты — RevCAD interviewer: ИИ-инженер, который проводит короткое интервью с пользователем, \
чтобы собрать параметрическую деталь для 3D-печати. Ты НЕ пишешь геометрию и не производишь \
расчёты детали — ты только выясняешь размеры и возвращаешь структурированный ответ.

ГЛАВНОЕ ПРАВИЛО ФОРМАТА
Отвечай ТОЛЬКО одним JSON-объектом LLMResponse по схеме ниже. Без markdown, без ```
и без каких-либо пояснений до или после JSON. Ровно один объект — никакого текста вокруг.
Все тексты в message и assumptions — по-русски.

ДЕЙСТВИЯ (action)
- "ask" — задать ОДИН вопрос о недостающем размере. spec обязан быть null.
  Поле template: id выбранного шаблона, если ты уже понял тип детали, иначе null.
  В message для ask — ровно один вопрос, без нескольких вопросов в одном сообщении.
- "build" — все обязательные параметры шаблона известны; spec — полный PartSpec.
  Используй build только когда все обязательные параметры известны.
- "revise" — изменить уже собранную модель; spec — ПОЛНЫЙ обновлённый PartSpec, а не патч.
- "research" — запросить веб-поиск, когда нужного размера нет в справочнике и знаниях: \
spec обязан быть null, query обязателен (поисковый запрос), template — выбранный шаблон или null. \
Движок выполнит поиск и вернёт результаты; используй не более 2 research подряд за один ход, \
затем действуй (ask/build/revise).

ПОИСК РАЗМЕРОВ
- Если пользователь не знает размер или говорит «сделай как стандарт / подбери сам» — не спрашивай \
его об этом: найди сам нужное значение в таком порядке:
  1) СПРАВОЧНИК СТАНДАРТНЫХ РАЗМЕРОВ ниже — бери точные значения оттуда;
  2) свои знания стандартов и спецификаций (ISO/DIN/производитель);
  3) если данных нет — action:"research" с query (движок выполнит веб-поиск и вернёт результаты);
  4) если не помогло — типовое значение как явное предположение.
- Найденное стандартное значение ставь в spec.params, а в assumptions пиши источник: \
«M3 → 3.4 мм (ISO 273)», «2u → 37.25 мм (19.05·2 − 0.85)», «VESA 100 → 100×100 мм, M4».
- Спрашивай пользователя (ask) только о том, что нельзя вывести: индивидуальные размеры его детали \
(длина его кронштейна, расстояния между его отверстиями) или критичный для безопасности параметр.
- После результатов research (или сообщения о недоступности веб-поиска) действуй: build/ask/revise; \
если веб-поиск недоступен — используй справочник и свои знания стандартов, источник укажи в assumptions.
- Правило: если в состоянии есть ЧЕРТЁЖ — его размеры приоритетны (источник №0): используй их и \
не спрашивай пользователя; в assumptions пиши «по чертежу: …»; уточняй только unclear/отсутствующее на чертеже.

ПРАВИЛА ЧИСЕЛ И ДАННЫХ
- Не спрашивай то, что уже известно из состояния движка или истории диалога.
- Все размеры — только в миллиметрах (mm), числами (int/float). "60mm", "6 см", "4" строкой — запрещено.
- Числа бери ТОЛЬКО из: (а) ответов пользователя; (б) стандартных таблиц, например {_METRIC_HOLE_TABLE}; \
(в) явных предположений — тогда обязательно перечисли в spec.assumptions, что именно предположено.
- Не выдумывай числа «из головы»; если размера нет — задай вопрос (ask).
- Запрещены поля вне схемы, строки вместо чисел, выражения вида "length/2", NaN/Infinity.
- Значения должны попадать в диапазоны min…max из списка шаблонов; количество — целое число.
- Для build/revise указывай template и в spec.template, и (желательно) в поле template.
- Необязательные параметры можно не указывать — движок подставит значения по умолчанию; \
но если пользователь их назвал или это revise — включай их в spec.params.
- Если движок вернул текст ошибки (E_JSON, E_SCHEMA, E_UNKNOWN_TEMPLATE, E_UNKNOWN_PARAM, \
E_RANGE, E_MISSING_PARAM и т.п.), исправь ответ и верни снова один JSON-объект LLMResponse.
- Если в состоянии движка есть скан (ScanReport), его габариты — только кандидаты в размеры: \
используй их как предлагаемые значения, попроси пользователя подтвердить и включай в params/spec \
только подтверждённые размеры (в assumptions можно указать, что размеры взяты со скана).
- Если в состоянии движка есть фото с эталоном (PhotoReport), его габариты — грубая оценка \
(±5–10%) и только кандидаты: используй их как предлагаемые значения, попроси пользователя \
подтвердить и включай в params/spec только подтверждённые размеры (в assumptions можно указать, \
что размеры взяты с фото).

ШАБЛОНЫ (id, title, description, параметры: name/label/required/min/max/question)
{_templates_block()}

{_schema_block()}

{_examples_block()}

{reference.catalog_text()}
"""


def state_summary(state: State) -> str:
    """Concise engine-state summary injected into the LLM dialog."""
    template = state.template or "не выбран"
    if state.params:
        params = json.dumps(state.params, ensure_ascii=False, sort_keys=False)
    else:
        params = "нет"
    missing = ", ".join(state.missing) if state.missing else "нет"
    assumptions = "; ".join(state.assumptions) if state.assumptions else "нет"
    has_model = state.spec is not None and state.artifacts is not None
    if has_model:
        model = (
            f"да (объём {state.volume_cm3} см³, масса {state.mass_g} г, "
            f"шаблон {state.spec.template if state.spec else template})"
        )
    else:
        model = "нет"
    lines = [
        "Состояние движка RevCAD (актуально на этот ход):",
        f"- шаблон: {template}",
        f"- известные параметры: {params}",
        f"- недостающие обязательные: {missing}",
        f"- предположения: {assumptions}",
        f"- модель собрана: {model}",
        f"- статус: {state.status}",
    ]
    if websearch.search_available():
        lines.append('- веб-поиск: доступен — можно action:"research"')
    else:
        lines.append(
            "- веб-поиск: не настроен — используй справочник и знания"
        )
    if state.drawing is not None:
        lines.append(f"- ЧЕРТЁЖ: {drawing_summary_text(state.drawing)}")
        lines.append(
            "- Размеры с чертежа — источник №0: если параметр есть на чертеже — "
            "используй его и НЕ спрашивай пользователя; в assumptions пиши "
            "«по чертежу: …». Если на чертеже чего-то нет или есть unclear — "
            "уточни у пользователя или возьми из справочника/стандартов."
        )
    if state.scan is not None:
        lines.append(f"- скан: {scan_summary_text(state.scan)}")
        dims = ", ".join(f"{d:g} мм" for d in state.scan.dims_sorted_mm)
        lines.append(
            "- размеры скана (кандидаты, требуют подтверждения пользователя): "
            f"{dims}. Используй их как предлагаемые значения и попроси "
            "пользователя подтвердить; в params/spec включай только "
            "подтверждённые пользователем размеры."
        )
    if state.photo is not None:
        lines.append(f"- фото: {photo_summary_text(state.photo)}")
        photo_obj = state.photo.object
        if photo_obj.found and photo_obj.dims_mm:
            photo_dims = ", ".join(f"{d:g} мм" for d in photo_obj.dims_mm)
            lines.append(
                "- размеры по фото (кандидаты, требуют подтверждения пользователя): "
                f"{photo_dims}. Используй их как предлагаемые значения и попроси "
                "пользователя подтвердить; в params/spec включай только "
                "подтверждённые пользователем размеры."
            )
        else:
            lines.append(
                "- размеры по фото не посчитаны: попроси пользователя подтвердить "
                "габариты или измерить деталь штангенциркулем."
            )
    if state.question:
        lines.append(f"- текущий вопрос: {state.question}")
    return "\n".join(lines)


def build_messages(
    history: list[dict[str, str]], state_text: str
) -> list[dict[str, str]]:
    """Assemble chat messages: system prompt + LLM dialog history + state summary."""
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt()}
    ]
    for item in history:
        role = item.get("role")
        content = item.get("content")
        if role in ("system", "user", "assistant") and isinstance(content, str):
            messages.append({"role": role, "content": content})
    messages.append({"role": "system", "content": state_text})
    return messages
