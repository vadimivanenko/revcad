"""Interview engine for RevCAD v1.

A session is a dialog between the user and the engine that ends with a
validated ``PartSpec`` and a built model (``part.step`` + ``part.stl``).

Two interviewer modes:
- offline (default, no API key): deterministic keyword-based template
  selection and number parsing;
- online (``DEEPSEEK_API_KEY`` / ``REVCAD_LLM_API_KEY`` set): the LLM returns
  ``LLMResponse`` JSON objects with a bounded repair loop and an automatic
  fallback to the deterministic interviewer.

On-disk layout: ``<sessions_dir>/<session_id>/{session.json, part.step,
part.stl, spec.json}``. ``session.json`` contains extra private fields
(``_llm_messages``, ``_created_at``) but the public API always returns a
strict ``State`` model without extras.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import websearch
from .agent_backends import AgentBackendError
from .drawing import DrawingError, analyze_drawing, drawing_summary_text
from .geometry import build_part
from .llm import LLMClient, LLMError, create_llm_client
from .photo import PhotoError, analyze_photo, photo_summary_text
from .prompts import build_messages, state_summary
from .scan import ScanError, analyze_scan, scan_summary_text
from .websearch import WebSearchError, search_web
from .schema import (
    REVCAD_VERSION,
    Artifacts,
    ChatMessage,
    DrawingReport,
    Issue,
    LLMResponse,
    PartSpec,
    PhotoReport,
    ScanReport,
    State,
)
from .templates import (
    TEMPLATES,
    prepare,
    question_for,
    templates_json,
    validate_spec,
)

log = logging.getLogger("revcad_engine.interview")

_SAFE_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]+$")

_ORIGINAL_SEARCH_WEB = search_web
_MAX_RESEARCH_ROUNDS = 2
_MAX_REPAIRS = 2
_RESEARCH_LIMIT_MSG = (
    "Лимит research исчерпан — действуй: build/ask/revise, используя справочник и знания."
)

# Standard metric clearance-hole diameters (mm) used as explicit assumptions.
_METRIC_HOLE_MM: dict[str, float] = {
    "m2": 2.4,
    "m2.5": 2.9,
    "m3": 3.4,
    "m4": 4.5,
    "m5": 5.5,
    "m6": 6.6,
    "m8": 9.0,
    "m10": 11.0,
}

_NUMBER_RE = re.compile(r"(?<![\d.,])[-+]?\d+(?:[.,]\d+)?")
_METRIC_RE = re.compile(
    r"(?<![\w])[MМmм]\s*(\d+(?:[.,]\d+)?)"
    r"(?:\s*[xх×]\s*\d+(?:[.,]\d+)?)?(?!\d)"
)
_3D_RE = re.compile(r"(?i)(?<![\w])3\s*[dд](?![\w])")

# Extra simple synonyms (declension stems) on top of TemplateDef.keywords.
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "bracket": ("уголок", "кронштейн", "уголков", "кронштейнов", "l-образн", "г-образн", "скоба"),
    "adapter_plate": ("адаптер", "пластин", "plate", "пластина"),
    "bushing": ("втулк", "втулка", "гильз", "bushing"),
    "spacer": ("проставк", "шайб", "кольц", "spacer", "washer", "ролик"),
    "box": ("коробк", "короб", "ящик", "бокс", "контейнер", "стакан", "box"),
}


# ---------------------------------------------------------------------------
# Session storage helpers
# ---------------------------------------------------------------------------

@dataclass
class _Session:
    state: State
    llm_messages: list[dict[str, str]]
    created_at: str
    session_dir: Path


def default_sessions_dir() -> Path:
    env = os.environ.get("REVCAD_SESSIONS_DIR")
    if env and env.strip():
        return Path(env).expanduser()
    return (
        Path.home()
        / "Library"
        / "Application Support"
        / "RevCAD"
        / "sessions"
    )


def _resolve_dir(sessions_dir: str | Path | None) -> Path:
    if sessions_dir is None:
        return default_sessions_dir()
    if isinstance(sessions_dir, str) and not sessions_dir.strip():
        return default_sessions_dir()
    return Path(sessions_dir).expanduser()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _error_state(session_id: str, error: str) -> State:
    return State(session_id=str(session_id), status="error", error=error)


def _read_llm_messages(data: dict[str, Any], state: State) -> list[dict[str, str]]:
    raw = data.get("_llm_messages")
    out: list[dict[str, str]] = []
    if isinstance(raw, list):
        for item in raw:
            if (
                isinstance(item, dict)
                and item.get("role") in ("user", "assistant", "system")
                and isinstance(item.get("content"), str)
            ):
                out.append({"role": item["role"], "content": item["content"]})
    if not out:
        out = [{"role": m.role, "content": m.text} for m in state.messages]
    return out


def _load_session(
    sessions_dir: str | Path | None, session_id: str
) -> tuple[_Session | None, State | None]:
    base = _resolve_dir(sessions_dir)
    sid = str(session_id) if session_id is not None else ""
    if not sid or not _SAFE_SESSION_ID.match(sid):
        return None, _error_state(sid, f"Сессия не найдена: {sid or '<пустой id>'}")
    session_dir = base / sid
    path = session_dir / "session.json"
    if not path.is_file():
        return None, _error_state(sid, f"Сессия не найдена: {sid}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("session.json должен содержать JSON-объект")
        state = State.model_validate(data)
        llm_messages = _read_llm_messages(data, state)
        created_at = str(data.get("_created_at") or "")
    except Exception as exc:  # corrupt file must never raise to callers
        log.warning("cannot load session %s: %s", sid, exc)
        return None, _error_state(sid, f"Файл сессии повреждён: {exc}")
    state.session_id = sid
    return (
        _Session(
            state=state,
            llm_messages=llm_messages,
            created_at=created_at,
            session_dir=session_dir,
        ),
        None,
    )


def _save_session(sess: _Session) -> None:
    sess.session_dir.mkdir(parents=True, exist_ok=True)
    payload = sess.state.model_dump(mode="json")
    payload["_llm_messages"] = sess.llm_messages
    payload["_created_at"] = sess.created_at
    target = sess.session_dir / "session.json"
    tmp = sess.session_dir / "session.json.tmp"
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tmp.replace(target)


def _persist(sess: _Session) -> None:
    try:
        _save_session(sess)
    except OSError as exc:
        log.warning("cannot save session %s: %s", sess.state.session_id, exc)
        sess.state.status = "error"
        sess.state.error = f"Не удалось сохранить сессию: {exc}"
        sess.state.question = None
        sess.state.checks = []


def _set_internal_error(sess: _Session, exc: Exception) -> None:
    log.exception("unexpected engine error in session %s", sess.state.session_id)
    sess.state.status = "error"
    sess.state.error = f"Внутренняя ошибка движка: {exc}"
    sess.state.question = None
    sess.state.checks = []
    sess.state.missing = []


def _clear_model(state: State) -> None:
    state.spec = None
    state.artifacts = None
    state.volume_cm3 = None
    state.mass_g = None


# ---------------------------------------------------------------------------
# Small text helpers
# ---------------------------------------------------------------------------

def _template_question() -> str:
    titles = ", ".join(t.title for t in TEMPLATES.values())
    return f"Какая это деталь? Доступные типы: {titles}."


def _merge_assumptions(*groups: list[str] | tuple[str, ...] | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for group in groups:
        if not group:
            continue
        for item in group:
            text = str(item).strip()
            if text and text not in seen:
                seen.add(text)
                out.append(text)
    return out


def _short_error(errors: list[Issue]) -> str:
    if not errors:
        return "Проверка параметров не пройдена."
    parts = [f"{e.code}: {e.text}" for e in errors[:3]]
    if len(errors) > 3:
        parts.append(f"… ещё {len(errors) - 3}")
    return "; ".join(parts)


def _issues_message(errors: list[Issue], missing: list[str]) -> str:
    lines = ["Не удалось собрать деталь:"]
    for err in errors:
        loc = f" ({err.param})" if err.param else ""
        lines.append(f"— {err.code}{loc}: {err.text}")
    if missing:
        lines.append(
            "— E_MISSING_PARAM: не хватает обязательных параметров: "
            + ", ".join(missing)
        )
    lines.append("Исправьте значения и повторите.")
    return "\n".join(lines)


def _add_assistant(sess: _Session, text: str, *, to_llm: bool = True) -> None:
    sess.state.messages.append(ChatMessage(role="assistant", text=text))
    if to_llm:
        sess.llm_messages.append({"role": "assistant", "content": text})


def _to_number(token: str) -> float | None:
    try:
        value = float(token.replace(",", "."))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


# ---------------------------------------------------------------------------
# Offline parser: template detection + parameter extraction
# ---------------------------------------------------------------------------

def _detect_template(text: str) -> str | None:
    low = (text or "").lower().replace("ё", "е")
    if not low.strip():
        return None
    best_id: str | None = None
    best_score = 0
    for tid, tpl in TEMPLATES.items():
        candidates = list(tpl.keywords) + list(_SYNONYMS.get(tid, ()))
        score = 0
        for kw in candidates:
            k = kw.lower().replace("ё", "е").strip()
            if k and k in low:
                # longest matching keyword wins; length dominates count
                score = max(score, len(k) * 10 + 1)
        # small bonus for the number of distinct keyword hits
        hits = sum(
            1
            for kw in candidates
            if kw.lower().replace("ё", "е").strip()
            and kw.lower().replace("ё", "е").strip() in low
        )
        score += hits
        if score > best_score:
            best_id, best_score = tid, score
    return best_id


def _aliases_for(template_id: str) -> list[tuple[str, str]]:
    params = TEMPLATES[template_id].params
    labels: dict[str, str] = {}
    first_counts: Counter[str] = Counter()
    word_counts: Counter[str] = Counter()
    for pd in params:
        label = " ".join(pd.label.lower().split())
        labels[pd.name] = label
        for word in set(re.findall(r"[0-9a-zа-яё]+", label)):
            word_counts[word] += 1
        first = label.split()[0] if label else ""
        if first:
            first_counts[first] += 1
    pairs: set[tuple[str, str]] = set()
    for pd in params:
        bases = [pd.name]
        for suffix in ("_mm", "_deg", "_count"):
            if pd.name.endswith(suffix):
                bases.append(pd.name[: -len(suffix)])
        label = labels[pd.name]
        if label:
            bases.append(label)
            first = label.split()[0]
            # A single-word alias like "длина" is convenient only when the
            # word is unambiguous across all labels of this template.
            if (
                len(first) >= 3
                and first_counts[first] == 1
                and word_counts.get(first, 0) == 1
            ):
                bases.append(first)
        for alias in bases:
            alias = alias.strip()
            if alias:
                pairs.add((alias, pd.name))
    return sorted(pairs, key=lambda item: (-len(item[0]), item[0], item[1]))


def _alias_pattern(alias: str) -> re.Pattern[str]:
    body = r"\s+".join(re.escape(part) for part in alias.split())
    return re.compile(
        r"(?<![0-9A-Za-zА-Яа-яЁё_])"
        + body
        + r"(?![0-9A-Za-zА-Яа-яЁё_])"
        + r"\s*(?:[:=–—-]\s*)?(-?\d+(?:[.,]\d+)?)",
        re.IGNORECASE,
    )


def _value_valid(template_id: str, param: str, value: Any) -> bool:
    try:
        _, issues, _ = prepare(template_id, {param: value})
    except Exception:
        return False
    return not any(i.severity == "error" for i in issues)


def _apply_text(
    template_id: str, params: dict[str, Any], text: str
) -> tuple[dict[str, Any], list[str]]:
    """Extract named params, M-token hole diameters and positional numbers."""
    new_params = dict(params)
    added_assumptions: list[str] = []
    busy: list[tuple[int, int]] = []

    def overlaps(start: int, end: int) -> bool:
        return any(start < e and s < end for s, e in busy)

    # 1) Named values: "length 60", "length_mm=60", "длина 60".
    for alias, pname in _aliases_for(template_id):
        pattern = _alias_pattern(alias)
        for match in pattern.finditer(text):
            if overlaps(match.start(), match.end()):
                continue
            value = _to_number(match.group(1))
            if value is None:
                continue
            new_params[pname] = value
            busy.append((match.start(), match.end()))

    # 2) Metric thread tokens: M3 -> 3.4 mm for hole_diameter_mm.
    defs = {pd.name: pd for pd in TEMPLATES[template_id].params}
    has_hole = "hole_diameter_mm" in defs
    for match in _METRIC_RE.finditer(text):
        if overlaps(match.start(), match.end()):
            continue
        busy.append((match.start(), match.end()))
        if not has_hole:
            continue
        try:
            number = float(match.group(1).replace(",", "."))
        except ValueError:
            continue
        value = _METRIC_HOLE_MM.get(f"m{number:g}")
        if value is None:
            continue
        current = new_params.get("hole_diameter_mm")
        if current is not None and _value_valid(
            template_id, "hole_diameter_mm", current
        ):
            # Hole diameter already known: the M-token adds no number.
            continue
        new_params["hole_diameter_mm"] = value
        added_assumptions.append(
            f"Отверстие под M{number:g} — диаметр взят {value:g} мм"
        )

    # 3) Ignore "3D"/"3д" print mentions so they are not read as dimensions.
    for match in _3D_RE.finditer(text):
        busy.append((match.start(), match.end()))

    # 4) Positional numbers -> missing required params in template order.
    values: list[float] = []
    for match in _NUMBER_RE.finditer(text):
        if overlaps(match.start(), match.end()):
            continue
        value = _to_number(match.group(0))
        if value is not None:
            values.append(value)
    if values:
        _, _, remaining = prepare(template_id, new_params)
        for name, value in zip(remaining, values):
            new_params[name] = value

    return new_params, added_assumptions


# ---------------------------------------------------------------------------
# Core state transitions
# ---------------------------------------------------------------------------

def _build_and_store(
    sess: _Session,
    template: str,
    params_norm: dict[str, Any],
    assumptions: list[str],
    *,
    ready_message: str | None,
    announce: bool,
    to_llm: bool,
) -> None:
    state = sess.state
    tpl = TEMPLATES[template]
    spec_norm = PartSpec(
        template=template,
        params=dict(params_norm),
        assumptions=list(assumptions),
    )
    try:
        result, issues = build_part(spec_norm, sess.session_dir)
    except Exception as exc:
        log.warning("build failed for session %s: %s", state.session_id, exc)
        state.status = "error"
        state.error = f"Ошибка сборки модели: {exc}"
        state.checks = []
        state.question = None
        state.missing = []
        _clear_model(state)
        if announce:
            _add_assistant(
                sess, f"Не удалось собрать модель: {exc}", to_llm=to_llm
            )
        return

    try:
        (sess.session_dir / "spec.json").write_text(
            spec_norm.model_dump_json(indent=2), encoding="utf-8"
        )
    except OSError as exc:  # pragma: no cover - defensive
        log.warning("cannot write spec.json: %s", exc)

    state.status = "model_ready"
    state.template = template
    state.params = dict(params_norm)
    state.missing = []
    state.assumptions = list(assumptions)
    state.spec = spec_norm
    state.artifacts = Artifacts(step=result.step_path, stl=result.stl_path)
    state.checks = list(issues)
    state.volume_cm3 = result.volume_cm3
    state.mass_g = result.mass_g
    state.question = None
    state.error = None
    if announce:
        msg = ready_message or (
            f"Готово: {tpl.title} — объём {result.volume_cm3:g} см³, "
            f"масса {result.mass_g:g} г."
        )
        _add_assistant(sess, msg, to_llm=to_llm)


def _evaluate_and_apply(
    sess: _Session,
    template: str,
    raw_params: dict[str, Any],
    *,
    announce: bool,
    to_llm: bool = True,
    ready_message: str | None = None,
    ask_prefix: str = "",
) -> None:
    state = sess.state
    state.template = template
    params_norm, issues, missing = prepare(template, raw_params)
    state.params = params_norm
    state.missing = missing
    errors = [i for i in issues if i.severity == "error"]
    if errors:
        state.status = "error"
        state.error = _short_error(errors)
        state.checks = list(issues)
        state.question = None
        _clear_model(state)
        if announce:
            _add_assistant(
                sess, _issues_message(errors, missing), to_llm=to_llm
            )
        return
    if missing:
        state.status = "asking"
        state.error = None
        state.checks = []
        question = question_for(template, missing[0])
        state.question = question
        _clear_model(state)
        if announce:
            _add_assistant(sess, ask_prefix + question, to_llm=to_llm)
        return
    _build_and_store(
        sess,
        template,
        params_norm,
        list(state.assumptions),
        ready_message=ready_message,
        announce=announce,
        to_llm=to_llm,
    )


def _offline_apply(
    sess: _Session, text: str, *, announce: bool = True, to_llm: bool = True
) -> None:
    """One deterministic interviewer step for the user's latest text."""
    state = sess.state
    template = state.template if state.template in TEMPLATES else None
    had_template = template is not None

    if template is None:
        detected = _detect_template(text)
        if detected is None:
            all_user = " ".join(
                m.text for m in state.messages if m.role == "user"
            )
            detected = _detect_template(all_user)
        if detected is None:
            state.template = None
            state.params = {}
            state.missing = []
            state.status = "asking"
            state.question = _template_question()
            state.error = None
            state.checks = []
            _clear_model(state)
            if announce:
                _add_assistant(sess, state.question, to_llm=to_llm)
            return
        template = detected
        state.template = template
        state.params = {}

    allowed = {pd.name for pd in TEMPLATES[template].params}
    current = {k: v for k, v in state.params.items() if k in allowed}
    new_params, new_assumptions = _apply_text(template, current, text)
    recognized = (new_params != current) or bool(new_assumptions)
    if new_assumptions:
        state.assumptions = _merge_assumptions(state.assumptions, new_assumptions)
    state.template = template

    if not recognized and state.status == "model_ready" and current:
        # Nothing new to apply to an already built model: hint, keep the model.
        state.question = None
        state.error = None
        if announce:
            _add_assistant(
                sess,
                "Не удалось распознать новые размеры. Укажите параметр и "
                "значение, например «length 80» или «длина 80».",
                to_llm=to_llm,
            )
        return

    prefix = ""
    if had_template and not recognized and state.question:
        prefix = "Не удалось распознать значение. "
    _evaluate_and_apply(
        sess,
        template,
        new_params,
        announce=announce,
        to_llm=to_llm,
        ask_prefix=prefix,
    )


def _finish_from_state(sess: _Session, *, to_llm: bool) -> None:
    """Deterministic finish using the state accumulated so far."""
    state = sess.state
    template = state.template if state.template in TEMPLATES else None
    if template is None:
        state.status = "asking"
        state.question = _template_question()
        state.missing = []
        state.error = None
        state.checks = []
        _clear_model(state)
        _add_assistant(sess, state.question, to_llm=to_llm)
        return
    _evaluate_and_apply(
        sess, template, dict(state.params), announce=True, to_llm=to_llm
    )


# ---------------------------------------------------------------------------
# LLM turn + repair loop
# ---------------------------------------------------------------------------

def _parse_llm_response(raw_text: str) -> tuple[LLMResponse | None, str | None]:
    text = (raw_text or "").strip()
    if not text:
        return None, "E_JSON: пустой ответ вместо JSON-объекта LLMResponse."
    try:
        data = json.loads(text)
    except Exception as exc:
        return None, f"E_JSON: невалидный JSON ({exc})."
    if not isinstance(data, dict):
        return None, "E_JSON: ожидается один JSON-объект LLMResponse."
    try:
        return LLMResponse.model_validate(data), None
    except ValidationError as exc:
        details: list[str] = []
        for err in exc.errors()[:6]:
            loc = ".".join(str(p) for p in err.get("loc", ())) or "root"
            details.append(f"{loc}: {err.get('msg')}")
        return None, "E_SCHEMA: " + "; ".join(details)


def _repair_prompt(error_text: str) -> str:
    return (
        f"Твой предыдущий ответ отклонён движком: {error_text}\n"
        "Исправь ошибку и верни ТОЛЬКО один JSON-объект LLMResponse по схеме, "
        "без markdown и пояснений."
    )


def _validation_error_text(
    errors: list[Issue], missing: list[str], spec: PartSpec
) -> str:
    lines: list[str] = []
    for issue in errors:
        loc = f" ({issue.param})" if issue.param else ""
        lines.append(f"{issue.code}{loc}: {issue.text}")
    if missing:
        lines.append(
            f"E_MISSING_PARAM: для шаблона «{spec.template}» не хватает "
            f"обязательных параметров: {', '.join(missing)}."
        )
    return "Ответ отклонён проверкой движка: " + " | ".join(lines)


def _capture_spec_progress(
    sess: _Session, spec: PartSpec, params_norm: dict[str, Any], missing: list[str]
) -> None:
    state = sess.state
    state.template = spec.template
    state.params = dict(params_norm)
    state.missing = list(missing)
    state.assumptions = _merge_assumptions(state.assumptions, spec.assumptions)


def _accept_ask(sess: _Session, resp: LLMResponse) -> None:
    state = sess.state
    template = state.template if state.template in TEMPLATES else None
    if resp.template and resp.template in TEMPLATES:
        template = resp.template
    if template is not None:
        state.template = template
        allowed = {pd.name for pd in TEMPLATES[template].params}
        filtered = {k: v for k, v in state.params.items() if k in allowed}
        params_norm, _issues, missing = prepare(template, filtered)
        state.params = params_norm
        state.missing = missing
    else:
        state.template = None
        state.missing = []
    state.status = "asking"
    state.error = None
    state.checks = []
    state.question = resp.message.strip()
    _add_assistant(sess, state.question, to_llm=False)


def _accept_validation_error(
    sess: _Session,
    spec: PartSpec,
    params_norm: dict[str, Any],
    issues: list[Issue],
    missing: list[str],
) -> None:
    state = sess.state
    state.template = spec.template
    state.params = dict(params_norm)
    state.missing = list(missing)
    state.assumptions = _merge_assumptions(state.assumptions, spec.assumptions)
    errors = [i for i in issues if i.severity == "error"]
    state.status = "error"
    state.error = _short_error(errors)
    state.checks = list(issues)
    state.question = None
    _clear_model(state)
    _add_assistant(sess, _issues_message(errors, missing), to_llm=False)


def _accept_build(
    sess: _Session,
    resp: LLMResponse,
    spec: PartSpec,
    params_norm: dict[str, Any],
) -> None:
    assumptions = _merge_assumptions(sess.state.assumptions, spec.assumptions)
    _build_and_store(
        sess,
        spec.template,
        params_norm,
        assumptions,
        ready_message=resp.message.strip(),
        announce=True,
        to_llm=False,
    )


def _web_search(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Call websearch.search_web, honouring monkeypatches on either module."""
    fn = search_web
    if fn is _ORIGINAL_SEARCH_WEB:
        fn = websearch.search_web
    return fn(query, limit=limit)


def _search_results_block(query: str, results: list[Any]) -> str:
    rows = list(results or [])
    lines = [f"РЕЗУЛЬТАТЫ ПОИСКА «{query}»:"]
    for idx, row in enumerate(rows[:5], 1):
        if isinstance(row, dict):
            title = str(row.get("title") or "").strip()
            snippet = str(row.get("snippet") or "").strip()
            url = str(row.get("url") or "").strip()
        else:
            title, snippet, url = str(row), "", ""
        lines.append(f"{idx}. {title} — {snippet} ({url})")
    if len(lines) == 1:
        lines.append(
            "Ничего не найдено. Используй справочник и свои знания стандартов; "
            "источник укажи в assumptions."
        )
    return "\n".join(lines)


def _web_search_unavailable_block(exc: Exception) -> str:
    detail = str(exc).strip() or "веб-поиск не настроен"
    return (
        f"ВЕБ-ПОИСК НЕДОСТУПЕН: {detail}. Используй справочник и свои знания "
        "стандартов; источник укажи в assumptions."
    )


def _llm_turn(sess: _Session, client: Any, user_text: str) -> bool:
    """Run the LLM interviewer for the latest user turn.

    Supports the ``research`` action (web search) with at most two search
    rounds per user turn, while keeping the bounded repair loop for invalid
    responses. Returns True when the turn was fully handled; False means the
    caller must fall back to the deterministic offline step for ``user_text``.
    """
    state = sess.state
    if client is None or not client.is_configured():
        return False

    research_rounds = 0
    limit_nudged = False
    repairs_used = 0
    calls = 0
    max_calls = 16  # defensive bound for mixed research/repair turns

    while calls < max_calls:
        calls += 1
        messages = build_messages(sess.llm_messages, state_summary(state))
        try:
            raw = client.complete(messages)
        except (LLMError, AgentBackendError) as exc:
            log.warning("LLM backend call failed, falling back to offline: %s", exc)
            return False
        except Exception as exc:
            log.warning("LLM call failed, falling back to offline: %s", exc)
            return False
        raw_text = raw if isinstance(raw, str) else ("" if raw is None else str(raw))
        sess.llm_messages.append({"role": "assistant", "content": raw_text})

        parsed, parse_err = _parse_llm_response(raw_text)
        if parsed is None:
            if repairs_used < _MAX_REPAIRS:
                repairs_used += 1
                sess.llm_messages.append(
                    {
                        "role": "user",
                        "content": _repair_prompt(parse_err or "невалидный ответ"),
                    }
                )
                continue
            return False

        if parsed.action == "research":
            if research_rounds >= _MAX_RESEARCH_ROUNDS:
                if not limit_nudged:
                    limit_nudged = True
                    sess.llm_messages.append(
                        {"role": "user", "content": _RESEARCH_LIMIT_MSG}
                    )
                    continue
                # Model keeps asking for research despite the limit notice.
                return False
            research_rounds += 1
            query = (parsed.query or "").strip()
            try:
                results = _web_search(query, limit=5)
            except (WebSearchError, websearch.WebSearchError) as exc:
                block = _web_search_unavailable_block(exc)
            except Exception as exc:
                block = _web_search_unavailable_block(exc)
            else:
                block = _search_results_block(query, results)
            # Raw research JSON is already in llm_messages (assistant); the
            # block is the next user message. State.messages stays untouched.
            sess.llm_messages.append({"role": "user", "content": block})
            continue

        if parsed.action == "ask":
            _accept_ask(sess, parsed)
            return True

        spec = parsed.spec
        if spec is None:  # defensive: schema forbids build/revise without spec
            if repairs_used < _MAX_REPAIRS:
                repairs_used += 1
                sess.llm_messages.append(
                    {
                        "role": "user",
                        "content": _repair_prompt(
                            "E_SCHEMA: для build/revise обязателен spec."
                        ),
                    }
                )
                continue
            return False

        params_norm, issues, missing = validate_spec(spec)
        errors = [i for i in issues if i.severity == "error"]
        repairable_errors = [i for i in errors if i.code != "E_CONSTRAINT"]
        progress = spec.template in TEMPLATES
        if progress:
            _capture_spec_progress(sess, spec, params_norm, missing)

        if repairable_errors or missing:
            if repairs_used < _MAX_REPAIRS:
                repairs_used += 1
                err_text = _validation_error_text(repairable_errors, missing, spec)
                sess.llm_messages.append(
                    {"role": "user", "content": _repair_prompt(err_text)}
                )
                continue
            # Repairs exhausted: deterministic fallback.
            if progress:
                _finish_from_state(sess, to_llm=False)
            else:
                _offline_apply(sess, user_text, to_llm=False)
            return True

        if errors:
            # Non-repairable validation error(s), e.g. E_CONSTRAINT.
            _accept_validation_error(sess, spec, params_norm, issues, missing)
            return True

        _accept_build(sess, parsed, spec, params_norm)
        return True

    return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def create_session(
    sessions_dir: str | Path | None,
    text: str,
    scan: str | Path | ScanReport | dict[str, Any] | None = None,
    scan_unit: str = "auto",
    photo: str | Path | PhotoReport | dict[str, Any] | None = None,
    photo_ref: str = "auto",
    drawing: str | Path | DrawingReport | dict[str, Any] | None = None,
) -> State:
    base = _resolve_dir(sessions_dir)
    sid = uuid.uuid4().hex
    user_text = "" if text is None else str(text)

    scan_report: ScanReport | None = None
    if scan is not None:
        try:
            if isinstance(scan, ScanReport):
                scan_report = scan
            elif isinstance(scan, dict):
                scan_report = ScanReport.model_validate(scan)
            else:
                scan_report = analyze_scan(scan, unit=scan_unit)
        except ScanError as exc:
            return _error_state(sid, f"Скан: {exc}")
        except Exception as exc:  # invalid scan payload / unexpected mesh error
            return _error_state(sid, f"Скан: {exc}")

    photo_report: PhotoReport | None = None
    if photo is not None:
        try:
            if isinstance(photo, PhotoReport):
                photo_report = photo
            elif isinstance(photo, dict):
                photo_report = PhotoReport.model_validate(photo)
            else:
                photo_report = analyze_photo(photo, reference=photo_ref)
        except PhotoError as exc:
            return _error_state(sid, f"Фото: {exc}")
        except Exception as exc:  # invalid photo payload / unexpected image error
            return _error_state(sid, f"Фото: {exc}")

    drawing_report: DrawingReport | None = None
    if drawing is not None:
        try:
            if isinstance(drawing, DrawingReport):
                drawing_report = drawing
            elif isinstance(drawing, dict):
                drawing_report = DrawingReport.model_validate(drawing)
            else:
                drawing_report = analyze_drawing(drawing)
        except DrawingError as exc:
            return _error_state(sid, f"Чертёж: {exc}")
        except Exception as exc:  # invalid drawing payload / unexpected error
            return _error_state(sid, f"Чертёж: {exc}")

    state = State(
        session_id=sid,
        status="asking",
        messages=[ChatMessage(role="user", text=user_text)],
    )
    if scan_report is not None:
        state.scan = scan_report
        state.messages.append(
            ChatMessage(
                role="assistant",
                text=f"Загружен скан: {scan_summary_text(scan_report)}",
            )
        )
    if photo_report is not None:
        state.photo = photo_report
        state.messages.append(
            ChatMessage(
                role="assistant",
                text=f"Загружено фото: {photo_summary_text(photo_report)}",
            )
        )

    drawing_tpl: str | None = None
    if drawing_report is not None:
        state.drawing = drawing_report
        state.messages.append(
            ChatMessage(
                role="assistant",
                text=f"Загружен чертёж: {drawing_summary_text(drawing_report)}",
            )
        )
        if drawing_report.analyzed and drawing_report.template in TEMPLATES:
            drawing_tpl = drawing_report.template
            params_norm, _issues, missing = prepare(
                drawing_tpl, drawing_report.params
            )
            state.template = drawing_tpl
            state.params = params_norm
            state.missing = missing
            drawing_note = drawing_report.summary.strip() or Path(
                drawing_report.file
            ).name
            state.assumptions = _merge_assumptions(
                state.assumptions, [f"по чертежу: {drawing_note}"]
            )

    sess = _Session(
        state=state,
        llm_messages=[{"role": "user", "content": user_text}],
        created_at=_now_iso(),
        session_dir=base / sid,
    )
    try:
        client = create_llm_client()
        configured = client.is_configured()
        if configured:
            handled = _llm_turn(sess, client, user_text)
            if not handled:
                _offline_apply(sess, user_text, to_llm=False)
        elif drawing_tpl is not None and drawing_report is not None:
            # Offline + drawing recognized: use the drawing template/params
            # directly (build immediately if complete, otherwise ask/error).
            _evaluate_and_apply(
                sess,
                drawing_tpl,
                drawing_report.params,
                announce=True,
                to_llm=True,
            )
        else:
            _offline_apply(sess, user_text, to_llm=True)
    except Exception as exc:
        _set_internal_error(sess, exc)
    _persist(sess)
    return sess.state.model_copy(deep=True)


def reply(sessions_dir: str | Path | None, session_id: str, text: str) -> State:
    sess, err = _load_session(sessions_dir, session_id)
    if err is not None:
        return err
    user_text = "" if text is None else str(text)
    sess.state.messages.append(ChatMessage(role="user", text=user_text))
    sess.llm_messages.append({"role": "user", "content": user_text})
    try:
        handled = False
        client = create_llm_client()
        configured = client.is_configured()
        if configured:
            handled = _llm_turn(sess, client, user_text)
        if not handled:
            _offline_apply(sess, user_text, to_llm=not configured)
    except Exception as exc:
        _set_internal_error(sess, exc)
    _persist(sess)
    return sess.state.model_copy(deep=True)


def set_params(
    sessions_dir: str | Path | None, session_id: str, params_patch: dict[str, Any]
) -> State:
    sess, err = _load_session(sessions_dir, session_id)
    if err is not None:
        return err
    state = sess.state
    if not isinstance(params_patch, dict):
        out = state.model_copy(deep=True)
        out.status = "error"
        out.error = "Параметры должны быть JSON-объектом вида {\"имя\": значение}."
        out.question = None
        out.checks = []
        return out
    if state.template not in TEMPLATES:
        out = state.model_copy(deep=True)
        out.status = "error"
        out.error = "Нельзя задать параметры: сначала уточните тип детали (шаблон ещё не выбран)."
        out.question = None
        out.checks = []
        out.missing = []
        return out
    template = state.template
    allowed = {pd.name for pd in TEMPLATES[template].params}
    merged = {k: v for k, v in state.params.items() if k in allowed}
    merged.update(params_patch)
    try:
        _evaluate_and_apply(sess, template, merged, announce=False, to_llm=True)
    except Exception as exc:
        _set_internal_error(sess, exc)
    _persist(sess)
    return sess.state.model_copy(deep=True)


def get(sessions_dir: str | Path | None, session_id: str) -> State:
    sess, err = _load_session(sessions_dir, session_id)
    if err is not None:
        return err
    return sess.state.model_copy(deep=True)


def clear_session(sessions_dir: str | Path | None, session_id: str) -> State:
    """Clear the chat history while keeping the part data and built model.

    Drops ``messages``, ``question``, ``error`` and the internal LLM dialog
    (``llm_messages``). Keeps template, params, assumptions, spec, scan,
    photo, artifacts, volume/mass and the last checks; then recomputes the
    status and the next question as if the conversation had just started.
    """
    sess, err = _load_session(sessions_dir, session_id)
    if err is not None:
        return err
    state = sess.state
    state.messages = []
    state.question = None
    state.error = None
    sess.llm_messages = []

    if state.spec is not None or state.artifacts is not None:
        # The model is already built: keep it (and checks) untouched.
        state.status = "model_ready"
        state.question = None
        state.error = None
        state.missing = []
    elif not state.template or state.template not in TEMPLATES:
        state.status = "asking"
        state.question = _template_question()
        state.error = None
        state.missing = []
    else:
        template = state.template
        params_norm, issues, missing = prepare(template, state.params)
        errors = [i for i in issues if i.severity == "error"]
        state.missing = missing
        if errors:
            state.status = "error"
            state.error = _short_error(errors)
            state.question = None
        elif missing:
            state.status = "asking"
            state.error = None
            state.question = question_for(template, missing[0])
        else:
            # Parameters are complete but no model yet: finish the build
            # silently (the chat was just cleared, so no assistant message).
            state.question = None
            state.error = None
            _build_and_store(
                sess,
                template,
                params_norm,
                list(state.assumptions),
                ready_message=None,
                announce=False,
                to_llm=False,
            )

    _persist(sess)
    return sess.state.model_copy(deep=True)


def export(
    sessions_dir: str | Path | None, session_id: str, fmt: str, out_path: str
) -> dict[str, Any]:
    fmt_norm = str(fmt or "").strip().lower()
    if fmt_norm not in ("step", "stl"):
        return {
            "revcad": REVCAD_VERSION,
            "error": f"Неизвестный формат экспорта: {fmt!r}. Доступны: step, stl.",
        }
    if out_path is None or not str(out_path).strip():
        return {"revcad": REVCAD_VERSION, "error": "Не указан путь экспорта."}
    sess, err = _load_session(sessions_dir, session_id)
    if err is not None:
        return {
            "revcad": REVCAD_VERSION,
            "error": (err.error if err.error else "Сессия не найдена."),
        }
    src = sess.session_dir / ("part.step" if fmt_norm == "step" else "part.stl")
    if not src.is_file():
        return {
            "revcad": REVCAD_VERSION,
            "error": f"Файл модели ещё не собран: {src.name} отсутствует.",
        }
    try:
        dest = Path(str(out_path)).expanduser()
        if dest.exists() and dest.is_dir():
            dest = dest / src.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        size = dest.stat().st_size
    except OSError as exc:
        return {
            "revcad": REVCAD_VERSION,
            "error": f"Не удалось экспортировать {fmt_norm}: {exc}",
        }
    return {
        "revcad": REVCAD_VERSION,
        "format": fmt_norm,
        "path": str(dest),
        "bytes": int(size),
    }


def templates_payload() -> dict[str, Any]:
    return {"revcad": REVCAD_VERSION, "templates": templates_json()}
