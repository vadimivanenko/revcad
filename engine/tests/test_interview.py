import json
import math
import types
from pathlib import Path

import cv2
import numpy as np
import pytest
import trimesh

from revcad_engine import agent_backends, websearch, drawing as drawing_mod
from revcad_engine.agent_backends import AgentBackendClient, AgentBackendError
from revcad_engine.drawing import drawing_summary_text
from revcad_engine.interview import (
    clear_session,
    create_session,
    export,
    get,
    reply,
    set_params,
    templates_payload,
)
from revcad_engine.llm import (
    LLMClient,
    LLMNotConfigured,
    OfflineLLMClient,
    active_backend_id,
    create_llm_client,
)
from revcad_engine.photo import photo_summary_text
from revcad_engine.prompts import build_messages, state_summary, system_prompt
from revcad_engine.scan import scan_summary_text
from revcad_engine.websearch import WebSearchError
from revcad_engine.schema import (
    PhotoObject,
    PhotoReference,
    PhotoReport,
    ScanReport,
    State,
)
from revcad_engine.templates import TEMPLATES, question_for


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("REVCAD_LLM_API_KEY", raising=False)
    monkeypatch.setenv("REVCAD_LLM_BACKEND", "none")


def _codes(state: State) -> set[str]:
    return {i.code for i in state.checks}


def _box_stl(tmp_path, extents=(60.0, 25.0, 4.0), name="scan.stl"):
    path = tmp_path / name
    trimesh.creation.box(extents=extents).export(path)
    return path


def _photo_jpg(tmp_path, name="photo.jpg"):
    img = np.full((900, 1200, 3), 245, np.uint8)
    # coin d=110 px = 22 mm (coin10) -> 0.2 mm/px; part 300x125 px -> 60x25 mm
    cv2.circle(img, (150, 150), 55, (60, 60, 60), -1)
    rect = ((700.0, 500.0), (300.0, 125.0), 0.0)
    cv2.fillPoly(img, [cv2.boxPoints(rect).astype(np.int32)], (40, 40, 40))
    path = tmp_path / name
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 97])
    return path


DRAWING_REPLY = {
    "template": "adapter_plate",
    "params": {
        "length_mm": 80,
        "width_mm": 60,
        "thickness_mm": 6,
        "hole_diameter_mm": "Ø4.5",
        "hole_spacing_x_mm": 64,
        "hole_spacing_y_mm": 44,
    },
    "found_dimensions": ["80x60x6", "4x Ø4.5 THRU", "64x44"],
    "summary": "Монтажная пластина 80×60×6 с 4 отверстиями Ø4.5",
    "unclear": [],
    "notes": ["все размеры в мм"],
}


def _drawing_png(tmp_path, name="drawing.png"):
    img = np.full((400, 600, 3), 255, np.uint8)
    cv2.rectangle(img, (50, 50), (400, 300), (0, 0, 0), 2)
    path = tmp_path / name
    cv2.imwrite(str(path), img)
    return path


class _FakeVisionClient:
    backend_id = "opencode"

    def __init__(self, reply=None, configured=True, raises=None):
        self._reply = reply
        self.configured = configured
        self._raises = raises
        self.calls = []

    def is_configured(self):
        return self.configured

    def complete(self, messages, files=None, model=None):
        self.calls.append(
            {"messages": messages, "files": files, "model": model}
        )
        if self._raises is not None:
            raise self._raises
        return self._reply


def _install_vision(monkeypatch, client):
    monkeypatch.setattr(drawing_mod, "AgentBackendClient", lambda: client)


def _clear_backend_env(monkeypatch):
    for name in (
        "REVCAD_LLM_BACKEND",
        "DEEPSEEK_API_KEY",
        "REVCAD_LLM_API_KEY",
        "REVCAD_AGENT_MODEL",
        "REVCAD_AGENT_CMD",
        "REVCAD_AGENT_PARSER",
        "REVCAD_AGENT_TIMEOUT",
        "REVCAD_AGENT_CWD",
    ):
        monkeypatch.delenv(name, raising=False)


def _enable_llm(monkeypatch, responses):
    """Configure a fake API LLM: env key set + LLMClient.complete monkeypatched."""
    monkeypatch.setenv("REVCAD_LLM_BACKEND", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.delenv("REVCAD_LLM_API_KEY", raising=False)
    calls = []
    seq = list(responses)

    def fake_complete(self, messages):
        calls.append(messages)
        if not seq:
            raise AssertionError("unexpected extra LLM call")
        item = seq.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, str):
            return item
        return json.dumps(item, ensure_ascii=False)

    monkeypatch.setattr(LLMClient, "complete", fake_complete)
    return calls


def _enable_agent(monkeypatch, responses, backend_id="opencode"):
    """Configure a fake CLI-agent backend (availability patched, complete faked)."""
    _clear_backend_env(monkeypatch)
    monkeypatch.setenv("REVCAD_LLM_BACKEND", backend_id)
    monkeypatch.setattr(agent_backends, "preset_available", lambda preset: True)
    calls = []
    seq = list(responses)

    def fake_complete(self, messages):
        calls.append(messages)
        if not seq:
            raise AssertionError("unexpected extra agent call")
        item = seq.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, str):
            return item
        return json.dumps(item, ensure_ascii=False)

    monkeypatch.setattr(AgentBackendClient, "complete", fake_complete)
    return calls


def _ask(message, template=None):
    return {
        "revcad": "1.0",
        "action": "ask",
        "message": message,
        "template": template,
        "spec": None,
    }


def _spec(template, params, assumptions=None):
    return {
        "spec_version": "1.0",
        "template": template,
        "units": "mm",
        "params": params,
        "assumptions": assumptions or [],
    }


def _build(template, params, message="Собираю.", assumptions=None, action="build"):
    return {
        "revcad": "1.0",
        "action": action,
        "message": message,
        "spec": _spec(template, params, assumptions),
    }


def _research(query, message="Уточню размеры.", template="bushing"):
    return {
        "revcad": "1.0",
        "action": "research",
        "message": message,
        "template": template,
        "query": query,
        "spec": None,
    }


BRACKET_PARAMS = {
    "length_mm": 60.0,
    "width_mm": 25.0,
    "thickness_mm": 4.0,
    "hole_diameter_mm": 3.4,
}
SPACER_PARAMS = {
    "outer_diameter_mm": 12.0,
    "inner_diameter_mm": 6.0,
    "length_mm": 10.0,
}


# ---------------------------------------------------------------------------
# Offline interviewer
# ---------------------------------------------------------------------------

def test_offline_bracket_cycle_get_and_export(tmp_path, offline):
    st = create_session(tmp_path, "нужен уголок 60x25x4 мм под M3")
    assert st.status == "model_ready"
    assert st.error is None
    assert st.template == "bracket"
    assert st.question is None
    assert st.missing == []
    assert st.params["length_mm"] == 60.0
    assert st.params["width_mm"] == 25.0
    assert st.params["thickness_mm"] == 4.0
    assert st.params["hole_diameter_mm"] == 3.4
    assert st.params["holes_per_flange"] == 1
    assert st.params["hole_inset_mm"] == 3.7
    assert st.params["hole_pitch_mm"] == 8.5
    assert any("M3" in a and "3.4" in a for a in st.assumptions)
    assert st.spec is not None
    assert st.spec.template == "bracket"
    assert st.spec.params["hole_diameter_mm"] == 3.4
    assert st.spec.assumptions == st.assumptions
    assert st.artifacts is not None
    step = Path(st.artifacts.step)
    stl = Path(st.artifacts.stl)
    assert step.is_file() and stl.is_file()
    assert step.parent == tmp_path / st.session_id
    assert step.read_text(errors="ignore").startswith("ISO-10303-21")
    assert stl.stat().st_size > 500
    assert st.volume_cm3 is not None and st.volume_cm3 > 0
    assert st.mass_g is not None and st.mass_g > 0
    assert not _codes(st)
    assert st.messages[0].role == "user"
    assert st.messages[-1].role == "assistant"
    assert "Готово" in st.messages[-1].text
    # spec.json is written normalized
    saved = json.loads((tmp_path / st.session_id / "spec.json").read_text("utf-8"))
    assert saved["spec_version"] == "1.0"
    assert saved["template"] == "bracket"
    assert saved["units"] == "mm"
    assert saved["params"]["hole_inset_mm"] == 3.7
    assert any("M3" in a for a in saved["assumptions"])
    # get returns the exact same state
    fetched = get(tmp_path, st.session_id)
    assert fetched.model_dump() == st.model_dump()
    assert State.model_validate_json(st.model_dump_json()).model_dump() == st.model_dump()
    # export step + stl into nested directories
    out_step = tmp_path / "export" / "nested" / "part.step"
    res = export(tmp_path, st.session_id, "step", str(out_step))
    assert res["revcad"] == "1.0"
    assert res["format"] == "step"
    assert Path(res["path"]) == out_step
    assert out_step.is_file()
    assert res["bytes"] == out_step.stat().st_size > 0
    assert out_step.read_text(errors="ignore").startswith("ISO-10303-21")
    assert "error" not in res
    out_stl = tmp_path / "export" / "part.stl"
    res_stl = export(tmp_path, st.session_id, "stl", str(out_stl))
    assert res_stl["format"] == "stl"
    assert out_stl.is_file()
    assert res_stl["bytes"] == out_stl.stat().st_size > 0
    assert "error" not in res_stl


def test_offline_interview_asks_one_question_at_a_time(tmp_path, offline):
    st = create_session(tmp_path, "нужен уголок")
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.question == question_for("bracket", "length_mm")
    assert st.missing == [
        "length_mm",
        "width_mm",
        "thickness_mm",
        "hole_diameter_mm",
    ]
    assert st.messages[-1].role == "assistant"
    assert st.messages[-1].text == st.question
    assert st.spec is None and st.artifacts is None
    assert st.volume_cm3 is None and st.mass_g is None
    assert st.error is None

    st = reply(tmp_path, st.session_id, "60x25x4")
    assert st.status == "asking"
    assert st.params["length_mm"] == 60.0
    assert st.params["width_mm"] == 25.0
    assert st.params["thickness_mm"] == 4.0
    assert st.missing == ["hole_diameter_mm"]
    assert st.question == question_for("bracket", "hole_diameter_mm")
    assert len([m for m in st.messages if m.role == "user"]) == 2

    st = reply(tmp_path, st.session_id, "M3")
    assert st.status == "model_ready"
    assert st.params["hole_diameter_mm"] == 3.4
    assert st.missing == []
    assert st.artifacts is not None
    assert Path(st.artifacts.step).is_file()


def test_offline_reasks_with_hint_when_no_numbers(tmp_path, offline):
    st = create_session(tmp_path, "нужен уголок")
    q1 = st.question
    st = reply(tmp_path, st.session_id, "не знаю")
    assert st.status == "asking"
    assert st.question == q1
    assert st.messages[-1].text.startswith("Не удалось распознать")
    assert q1 in st.messages[-1].text


def test_offline_unknown_template_then_choice(tmp_path, offline):
    st = create_session(tmp_path, "нужна деталь из металла")
    assert st.status == "asking"
    assert st.template is None
    assert st.question is not None
    assert st.question.startswith("Какая это деталь? Доступные типы:")
    for tpl in TEMPLATES.values():
        assert tpl.title in st.question
    st = reply(tmp_path, st.session_id, "это кронштейн")
    assert st.template == "bracket"
    assert st.status == "asking"
    assert st.question == question_for("bracket", "length_mm")


def test_offline_name_value_and_decimal_comma_box(tmp_path, offline):
    st = create_session(tmp_path, "нужна коробка")
    assert st.status == "asking"
    assert st.template == "box"
    st = reply(tmp_path, st.session_id, "length 80")
    assert st.params.get("length_mm") == 80.0
    assert st.status == "asking"
    st = reply(tmp_path, st.session_id, "ширина 50")
    assert st.params.get("width_mm") == 50.0
    assert st.status == "asking"
    st = reply(tmp_path, st.session_id, "высота 30,5")
    assert st.status == "model_ready"
    assert st.spec is not None
    assert st.spec.params["height_mm"] == pytest.approx(30.5)
    assert st.spec.params["wall_mm"] == 2.4
    assert st.spec.params["corner_radius_mm"] == 0


def test_offline_box_build(tmp_path, offline):
    st = create_session(tmp_path, "нужна коробка 80x50x30")
    assert st.status == "model_ready"
    assert st.template == "box"
    expected = (80 * 50 * 30 - 75.2 * 45.2 * 27.6) / 1000.0
    assert st.volume_cm3 == pytest.approx(expected, rel=0.02)
    assert st.spec.params["wall_mm"] == 2.4


def test_offline_bushing_and_spacer_build(tmp_path, offline):
    st = create_session(tmp_path, "втулка 20x8x16")
    assert st.status == "model_ready"
    assert st.template == "bushing"
    body = math.pi * (10**2 - 4**2) * 16 / 1000.0
    assert st.volume_cm3 == pytest.approx(body, rel=2e-2)
    assert st.artifacts is not None and Path(st.artifacts.stl).is_file()

    st2 = create_session(tmp_path, "проставка 12x6x10")
    assert st2.status == "model_ready"
    assert st2.template == "spacer"
    expected = math.pi * ((12 / 2) ** 2 - (6 / 2) ** 2) * 10 / 1000.0
    assert st2.volume_cm3 == pytest.approx(expected, rel=1e-3)


def test_offline_cyrillic_separators_3d_and_m4(tmp_path, offline):
    st = create_session(tmp_path, "уголок для 3D-печати 60х25х4 под M4.")
    assert st.status == "model_ready"
    assert st.template == "bracket"
    assert st.params["length_mm"] == 60.0
    assert st.params["width_mm"] == 25.0
    assert st.params["thickness_mm"] == 4.0
    assert st.params["hole_diameter_mm"] == 4.5
    assert any("M4" in a and "4.5" in a for a in st.assumptions)


def test_offline_reply_revises_named_param(tmp_path, offline):
    st = create_session(tmp_path, "коробка 80x50x30")
    assert st.status == "model_ready"
    v1 = st.volume_cm3
    st = reply(tmp_path, st.session_id, "length 100")
    assert st.status == "model_ready"
    assert st.spec.params["length_mm"] == 100.0
    assert st.volume_cm3 > v1
    st = reply(tmp_path, st.session_id, "спасибо")
    assert st.status == "model_ready"
    assert "Не удалось распознать" in st.messages[-1].text


# ---------------------------------------------------------------------------
# set_params / get / storage
# ---------------------------------------------------------------------------

def test_set_params_rebuild_and_errors(tmp_path, offline):
    st = create_session(tmp_path, "нужен уголок 60x25x4 мм под M3")
    assert st.status == "model_ready"
    sid = st.session_id
    v1 = st.volume_cm3

    st2 = set_params(tmp_path, sid, {"length_mm": 80})
    assert st2.status == "model_ready"
    assert st2.spec.params["length_mm"] == 80.0
    assert st2.volume_cm3 > v1
    assert st2.artifacts is not None and Path(st2.artifacts.step).is_file()
    assert st2.error is None

    bad = set_params(tmp_path, sid, {"thickness_mm": 0.1})
    assert bad.status == "error"
    assert bad.error is not None and "E_RANGE" in bad.error
    assert "E_RANGE" in _codes(bad)
    assert bad.question is None
    assert bad.spec is None and bad.artifacts is None

    ok = set_params(tmp_path, sid, {"thickness_mm": 4})
    assert ok.status == "model_ready"
    assert ok.spec.params["length_mm"] == 80.0

    thin = set_params(tmp_path, sid, {"thickness_mm": 1.0})
    assert thin.status == "model_ready"
    assert "W_MIN_WALL" in _codes(thin)
    assert all(i.severity == "warning" for i in thin.checks)

    bad2 = set_params(tmp_path, sid, {"thickness_mm": 45})
    assert bad2.status == "error"
    assert "E_CONSTRAINT" in _codes(bad2)
    assert bad2.spec is None and bad2.question is None

    bad3 = set_params(tmp_path, sid, {"foo_mm": 1})
    assert bad3.status == "error"
    assert "E_UNKNOWN_PARAM" in _codes(bad3)

    # missing -> asking with next question
    box = create_session(tmp_path, "коробка")
    assert box.template == "box" and box.status == "asking"
    part = set_params(tmp_path, box.session_id, {"length_mm": 80})
    assert part.status == "asking"
    assert part.question == question_for("box", "width_mm")
    assert part.missing == ["width_mm", "height_mm"]
    done = set_params(
        tmp_path, box.session_id, {"width_mm": 50, "height_mm": 30}
    )
    assert done.status == "model_ready"
    assert done.template == "box"
    assert done.spec is not None and done.spec.params["wall_mm"] == 2.4

    # template not chosen yet
    unknown = create_session(tmp_path, "нужна деталь")
    assert unknown.template is None
    err = set_params(tmp_path, unknown.session_id, {"length_mm": 60})
    assert err.status == "error"
    assert err.error is not None
    assert "уточните тип детали" in err.error.lower()

    # non-dict patch does not raise
    err2 = set_params(tmp_path, box.session_id, ["not", "a", "dict"])  # type: ignore[arg-type]
    assert err2.status == "error" and err2.error


def test_missing_corrupt_sessions_and_payload(tmp_path, offline):
    missing = get(tmp_path, "does_not_exist")
    assert missing.status == "error"
    assert missing.error and missing.session_id == "does_not_exist"
    assert reply(tmp_path, "does_not_exist", "60").status == "error"
    assert set_params(tmp_path, "does_not_exist", {"length_mm": 60}).status == "error"
    exp = export(tmp_path, "does_not_exist", "step", str(tmp_path / "x.step"))
    assert exp["revcad"] == "1.0" and "error" in exp
    assert get(tmp_path, "../etc").status == "error"

    corrupt = tmp_path / "corrupt1"
    corrupt.mkdir()
    (corrupt / "session.json").write_text("{not json", encoding="utf-8")
    bad = get(tmp_path, "corrupt1")
    assert bad.status == "error" and bad.error
    assert reply(tmp_path, "corrupt1", "60").status == "error"
    assert set_params(tmp_path, "corrupt1", {"length_mm": 1}).status == "error"

    # export before build / bad format
    fresh = create_session(tmp_path, "нужен уголок")
    assert "error" in export(tmp_path, fresh.session_id, "step", str(tmp_path / "p.step"))
    assert "error" in export(tmp_path, fresh.session_id, "pdf", str(tmp_path / "p.pdf"))

    payload = templates_payload()
    assert payload["revcad"] == "1.0"
    assert len(payload["templates"]) == 6
    assert {t["id"] for t in payload["templates"]} == set(TEMPLATES)


def test_state_has_no_private_fields_and_roundtrips(tmp_path, offline):
    st = create_session(tmp_path, "втулка 20x8x16")
    raw = json.loads(
        (tmp_path / st.session_id / "session.json").read_text(encoding="utf-8")
    )
    assert "_llm_messages" in raw
    assert "_created_at" in raw
    fetched = get(tmp_path, st.session_id)
    dumped = fetched.model_dump()
    assert set(dumped.keys()) == set(State.model_fields.keys())
    assert "llm_messages" not in dumped
    assert "llm_messages" not in dumped and "_llm_messages" not in dumped
    assert State.model_validate(dumped).model_dump() == dumped
    assert State.model_validate_json(fetched.model_dump_json()).model_dump() == dumped


# ---------------------------------------------------------------------------
# LLM path (LLMClient.complete is monkeypatched; no network)
# ---------------------------------------------------------------------------

def test_llm_ask_then_build_then_revise(tmp_path, monkeypatch):
    ask = _ask("Какая длина полки?", "bracket")
    build = _build(
        "bracket",
        BRACKET_PARAMS,
        message="Собираю уголок.",
        assumptions=["Отверстия под M3 — 3.4 мм"],
    )
    revise = _build(
        "bracket",
        {**BRACKET_PARAMS, "length_mm": 80.0},
        message="Увеличил длину до 80.",
        assumptions=["Отверстия под M3 — 3.4 мм"],
        action="revise",
    )
    calls = _enable_llm(monkeypatch, [ask, build, revise])

    st = create_session(tmp_path, "нужен уголок")
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.question == "Какая длина полки?"
    assert st.missing == [
        "length_mm",
        "width_mm",
        "thickness_mm",
        "hole_diameter_mm",
    ]
    assert st.messages[-1].role == "assistant"
    assert st.messages[-1].text == "Какая длина полки?"
    assert len(calls) == 1
    first_call = calls[0]
    assert first_call[0]["role"] == "system"
    assert "LLMResponse" in first_call[0]["content"]
    assert "bracket" in first_call[0]["content"]
    assert "adapter_plate" in first_call[0]["content"]
    assert first_call[1] == {"role": "user", "content": "нужен уголок"}
    assert first_call[-1]["role"] == "system"
    assert "шаблон: не выбран" in first_call[-1]["content"]

    st = reply(tmp_path, st.session_id, "60x25x4 M3")
    assert st.status == "model_ready"
    assert st.error is None
    assert st.template == "bracket"
    assert st.spec.params["length_mm"] == 60.0
    assert st.spec.params["hole_diameter_mm"] == 3.4
    assert st.spec.params["holes_per_flange"] == 1
    assert "Отверстия под M3 — 3.4 мм" in st.assumptions
    assert st.artifacts is not None and Path(st.artifacts.step).is_file()
    assert st.messages[-1].role == "assistant"
    assert st.messages[-1].text == "Собираю уголок."
    assert len(calls) == 2
    second_call = calls[1]
    assert second_call[0]["role"] == "system"
    assert {"role": "assistant", "content": json.dumps(ask, ensure_ascii=False)} in second_call
    assert {"role": "user", "content": "60x25x4 M3"} in second_call
    assert second_call[-1]["role"] == "system"
    assert "length_mm" in second_call[-1]["content"]

    v_old = st.volume_cm3
    st = reply(tmp_path, st.session_id, "сделай длину 80")
    assert st.status == "model_ready"
    assert st.spec.params["length_mm"] == 80.0
    assert st.volume_cm3 > v_old
    assert st.messages[-1].text == "Увеличил длину до 80."
    assert len(calls) == 3


def test_llm_ask_with_invalid_template_keeps_current(tmp_path, monkeypatch):
    calls = _enable_llm(
        monkeypatch,
        [_ask("Какой тип детали?", None), _ask("Какая длина?", "unknown_tpl")],
    )
    st = create_session(tmp_path, "деталь")
    assert st.status == "asking"
    assert st.template is None
    assert st.question == "Какой тип детали?"
    st = reply(tmp_path, st.session_id, "это уголок")
    assert len(calls) == 2
    assert st.template is None
    assert st.status == "asking"
    assert st.question == "Какая длина?"


def test_llm_invalid_json_repair_then_build(tmp_path, monkeypatch):
    build = _build("bracket", BRACKET_PARAMS, message="Собираю.")
    calls = _enable_llm(
        monkeypatch, ["это не json", json.dumps(build, ensure_ascii=False)]
    )
    st = create_session(tmp_path, "уголок 60x25x4 M3")
    assert st.status == "model_ready"
    assert len(calls) == 2
    repairs = [
        m
        for m in calls[1]
        if m["role"] == "user" and "отклонён" in m["content"]
    ]
    assert len(repairs) == 1
    assert "E_JSON" in repairs[0]["content"]
    assert st.messages[-1].text == "Собираю."


@pytest.mark.parametrize(
    "bad_payload",
    [
        # string instead of number -> PartSpec Pydantic error
        _build(
            "spacer",
            {"outer_diameter_mm": "12", "inner_diameter_mm": 6, "length_mm": 10},
        ),
        # extra field at LLMResponse level
        {**_ask("?", None), "extra": "nope"},
        # build without spec
        {"revcad": "1.0", "action": "build", "message": "?"},
    ],
)
def test_llm_schema_errors_repaired(tmp_path, monkeypatch, bad_payload):
    good = _build("spacer", SPACER_PARAMS, message="Готово, проставка.")
    calls = _enable_llm(monkeypatch, [bad_payload, good])
    st = create_session(tmp_path, "проставка 12 6 10")
    assert st.status == "model_ready"
    assert len(calls) == 2
    repairs = [
        m for m in calls[1] if m["role"] == "user" and "E_SCHEMA" in m["content"]
    ]
    assert repairs, calls[1]


@pytest.mark.parametrize(
    "bad_template,bad_params,expected_code",
    [
        ("nope", {"length_mm": 60}, "E_UNKNOWN_TEMPLATE"),
        (
            "spacer",
            {**SPACER_PARAMS, "foo_mm": 1},
            "E_UNKNOWN_PARAM",
        ),
        (
            "spacer",
            {**SPACER_PARAMS, "length_mm": 0.1},
            "E_RANGE",
        ),
    ],
)
def test_llm_validation_errors_repaired(
    tmp_path, monkeypatch, bad_template, bad_params, expected_code
):
    bad = _build(bad_template, bad_params)
    good = _build("spacer", SPACER_PARAMS)
    calls = _enable_llm(monkeypatch, [bad, good])
    st = create_session(tmp_path, "проставка 12 6 10")
    assert st.status == "model_ready"
    assert st.template == "spacer"
    assert len(calls) == 2
    repairs = [
        m
        for m in calls[1]
        if m["role"] == "user" and expected_code in m["content"]
    ]
    assert repairs, calls[1]


def test_llm_missing_required_falls_back_to_deterministic_question(
    tmp_path, monkeypatch
):
    partial = _build("bracket", {"length_mm": 60})
    calls = _enable_llm(monkeypatch, [partial, partial, partial])
    st = create_session(tmp_path, "уголок 60 25 4 M3")
    assert len(calls) == 3  # initial + 2 repairs
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.params == {"length_mm": 60.0}
    assert st.missing == ["width_mm", "thickness_mm", "hole_diameter_mm"]
    assert st.question == question_for("bracket", "width_mm")
    assert st.messages[-1].role == "assistant"
    assert st.messages[-1].text == st.question
    assert st.spec is None and st.artifacts is None
    assert st.error is None
    repairs = [
        m
        for m in calls[1]
        if m["role"] == "user" and "E_MISSING_PARAM" in m["content"]
    ]
    assert repairs, calls[1]


def test_llm_constraint_error_is_terminal_without_repair(tmp_path, monkeypatch):
    bad = _build(
        "bracket",
        {
            "length_mm": 20,
            "width_mm": 25,
            "thickness_mm": 15,
            "hole_diameter_mm": 3.4,
        },
    )
    calls = _enable_llm(monkeypatch, [bad])
    st = create_session(tmp_path, "уголок 20x25x15 M3")
    assert len(calls) == 1
    assert st.status == "error"
    assert st.error is not None and "E_CONSTRAINT" in st.error
    assert "E_CONSTRAINT" in _codes(st)
    assert st.question is None
    assert st.spec is None and st.artifacts is None
    assert st.template == "bracket"
    assert st.messages[-1].role == "assistant"
    assert "E_CONSTRAINT" in st.messages[-1].text
    assert any(i.severity == "error" for i in st.checks)


def test_llm_exhausted_repairs_falls_back_to_offline(tmp_path, monkeypatch):
    calls = _enable_llm(monkeypatch, ["oops", "still not json", "{bad"])
    st = create_session(tmp_path, "нужен уголок 60x25x4 мм под M3")
    assert len(calls) == 3
    assert st.status == "model_ready"
    assert st.template == "bracket"
    assert st.spec.params["length_mm"] == 60.0
    assert st.artifacts is not None and Path(st.artifacts.step).is_file()


def test_llm_transport_exception_falls_back_to_offline(tmp_path, monkeypatch):
    calls = _enable_llm(monkeypatch, [RuntimeError("network down")])
    st = create_session(tmp_path, "коробка 80x50x30")
    assert len(calls) == 1
    assert st.status == "model_ready"
    assert st.template == "box"


def test_llm_unknown_template_fallback_uses_offline_text(tmp_path, monkeypatch):
    bad = _build("nope", {"length_mm": 60})
    calls = _enable_llm(monkeypatch, [bad, bad, bad])
    st = create_session(tmp_path, "уголок")
    assert len(calls) == 3
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.question == question_for("bracket", "length_mm")


# ---------------------------------------------------------------------------
# LLMClient / prompts helpers
# ---------------------------------------------------------------------------

def test_llm_client_env_and_openai_call(monkeypatch):
    for key in (
        "DEEPSEEK_API_KEY",
        "REVCAD_LLM_API_KEY",
        "REVCAD_LLM_BASE_URL",
        "REVCAD_LLM_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    client = LLMClient()
    assert client.is_configured() is False
    assert client.base_url == "https://api.deepseek.com"
    assert client.model == "deepseek-chat"
    with pytest.raises(LLMNotConfigured):
        client.complete([{"role": "user", "content": "hi"}])

    monkeypatch.setenv("REVCAD_LLM_API_KEY", "k-fallback")
    monkeypatch.setenv("REVCAD_LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("REVCAD_LLM_MODEL", "my-model")
    client = LLMClient()
    assert client.is_configured() is True

    captured = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            msg = types.SimpleNamespace(content='{"ok":true}')
            return types.SimpleNamespace(
                choices=[types.SimpleNamespace(message=msg)]
            )

    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured["client_kwargs"] = kwargs
            self.chat = types.SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
    out = client.complete([{"role": "user", "content": "hi"}])
    assert out == '{"ok":true}'
    assert captured["client_kwargs"]["api_key"] == "k-fallback"
    assert captured["client_kwargs"]["base_url"] == "https://example.test/v1"
    assert captured["model"] == "my-model"
    assert captured["response_format"] == {"type": "json_object"}
    assert captured["temperature"] == 0.2
    assert captured["timeout"] == 60
    assert captured["messages"] == [{"role": "user", "content": "hi"}]

    monkeypatch.setenv("DEEPSEEK_API_KEY", "k-main")
    assert LLMClient().api_key == "k-main"


def test_system_prompt_and_build_messages():
    prompt = system_prompt()
    assert "RevCAD" in prompt
    assert "LLMResponse" in prompt
    assert "ТОЛЬКО" in prompt
    assert "markdown" in prompt.lower()
    assert '"action": "ask"' in prompt
    assert '"action": "build"' in prompt
    assert '"action": "revise"' in prompt
    assert "M3 → 3.4" in prompt
    assert "assumptions" in prompt
    for tid in TEMPLATES:
        assert tid in prompt
    for pname in (
        "length_mm",
        "hole_spacing_x_mm",
        "outer_diameter_mm",
        "wall_mm",
        "holes_per_flange",
    ):
        assert pname in prompt
    assert "required: да" in prompt and "required: нет" in prompt
    assert "min=" in prompt and "max=" in prompt

    st = State(
        session_id="s1",
        template="bracket",
        params={"length_mm": 60.0},
        missing=["width_mm"],
        assumptions=["Отверстия под M3 — 3.4 мм"],
        question="Какая ширина?",
    )
    text = state_summary(st)
    assert "bracket" in text
    assert "length_mm" in text
    assert "width_mm" in text
    assert "Отверстия под M3" in text
    assert "модель собрана: нет" in text
    msgs = build_messages(
        [
            {"role": "user", "content": "привет"},
            {"role": "assistant", "content": "?"},
        ],
        text,
    )
    assert msgs[0]["role"] == "system"
    assert "LLMResponse" in msgs[0]["content"]
    assert "bracket" in msgs[0]["content"]
    assert msgs[1] == {"role": "user", "content": "привет"}
    assert msgs[2] == {"role": "assistant", "content": "?"}
    assert msgs[-1] == {"role": "system", "content": text}
    assert "скан" in prompt.lower()
    assert "подтверд" in prompt.lower()
    assert "фото" in prompt.lower()


# ---------------------------------------------------------------------------
# Unified backend selection (REVCAD_LLM_BACKEND)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("alias", ["deepseek", "api", "DEEPSEEK"])
def test_factory_api_aliases(monkeypatch, alias):
    _clear_backend_env(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    monkeypatch.setenv("REVCAD_LLM_BACKEND", alias)
    client = create_llm_client()
    assert isinstance(client, LLMClient)
    assert client.is_configured() is True
    assert active_backend_id() == "deepseek"


def test_factory_explicit_api_without_key_is_offline_active(monkeypatch):
    _clear_backend_env(monkeypatch)
    monkeypatch.setenv("REVCAD_LLM_BACKEND", "deepseek")
    client = create_llm_client()
    assert isinstance(client, LLMClient)
    assert client.is_configured() is False
    assert active_backend_id() is None


@pytest.mark.parametrize("choice", ["none", "off", "NONE", " off "])
def test_factory_offline_values(monkeypatch, choice):
    _clear_backend_env(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    monkeypatch.setenv("REVCAD_LLM_BACKEND", choice)
    monkeypatch.setattr(agent_backends, "preset_available", lambda preset: True)
    client = create_llm_client()
    assert isinstance(client, OfflineLLMClient)
    assert client.is_configured() is False
    assert active_backend_id() is None
    with pytest.raises(LLMNotConfigured):
        client.complete([{"role": "user", "content": "x"}])


@pytest.mark.parametrize(
    "backend_id",
    ["opencode", "claude", "codex", "gemini", "copilot", "cursor", "custom"],
)
def test_factory_explicit_agent_backends(monkeypatch, backend_id):
    _clear_backend_env(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")  # explicit agent wins over API
    monkeypatch.setenv("REVCAD_LLM_BACKEND", backend_id)
    monkeypatch.setattr(agent_backends, "preset_available", lambda preset: True)
    client = create_llm_client()
    assert isinstance(client, AgentBackendClient)
    assert client.backend_id == backend_id
    assert client.is_configured() is True
    assert active_backend_id() == backend_id


def test_factory_explicit_agent_unavailable_is_inactive(monkeypatch):
    _clear_backend_env(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    monkeypatch.setenv("REVCAD_LLM_BACKEND", "claude")
    monkeypatch.setattr(agent_backends, "preset_available", lambda preset: False)
    client = create_llm_client()
    assert isinstance(client, AgentBackendClient)
    assert client.is_configured() is False
    assert active_backend_id() is None


@pytest.mark.parametrize("env_value", [None, "", "auto", " auto "])
def test_factory_auto_prefers_api(monkeypatch, env_value):
    _clear_backend_env(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    monkeypatch.setattr(agent_backends, "preset_available", lambda preset: True)
    if env_value is not None:
        monkeypatch.setenv("REVCAD_LLM_BACKEND", env_value)
    assert isinstance(create_llm_client(), LLMClient)
    assert active_backend_id() == "deepseek"


def test_factory_auto_agent_then_offline(monkeypatch):
    _clear_backend_env(monkeypatch)
    monkeypatch.setattr(
        agent_backends, "preset_available", lambda preset: preset.id == "claude"
    )
    client = create_llm_client()
    assert isinstance(client, AgentBackendClient)
    assert client.backend_id == "claude"
    assert client.is_configured() is True
    assert active_backend_id() == "claude"

    monkeypatch.setattr(agent_backends, "preset_available", lambda preset: False)
    client2 = create_llm_client()
    assert isinstance(client2, OfflineLLMClient)
    assert client2.is_configured() is False
    assert active_backend_id() is None


def test_factory_unknown_backend_is_offline(monkeypatch):
    _clear_backend_env(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    monkeypatch.setenv("REVCAD_LLM_BACKEND", "garbage")
    client = create_llm_client()
    assert isinstance(client, OfflineLLMClient)
    assert active_backend_id() is None


# ---------------------------------------------------------------------------
# Agent backend through the interview (complete is monkeypatched)
# ---------------------------------------------------------------------------

def test_agent_backend_ask_then_build(tmp_path, monkeypatch):
    ask = _ask("Какой тип крепежа?", "bracket")
    build = _build("bracket", BRACKET_PARAMS, message="Собираю уголок.")
    calls = _enable_agent(monkeypatch, [ask, build])
    base = tmp_path / "sessions"
    st = create_session(base, "нужен уголок")
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.question == "Какой тип крепежа?"
    assert active_backend_id() == "opencode"
    st = reply(base, st.session_id, "60x25x4 M3")
    assert st.status == "model_ready"
    assert st.template == "bracket"
    assert st.artifacts is not None and Path(st.artifacts.step).is_file()
    assert len(calls) == 2
    assert calls[0][0]["role"] == "system"
    assert "LLMResponse" in calls[0][0]["content"]
    assert calls[0][1] == {"role": "user", "content": "нужен уголок"}


def test_agent_backend_repair_then_build(tmp_path, monkeypatch):
    build = _build("spacer", SPACER_PARAMS)
    calls = _enable_agent(monkeypatch, ["это не json", build], backend_id="custom")
    st = create_session(tmp_path / "sessions", "проставка 12 6 10")
    assert st.status == "model_ready"
    assert len(calls) == 2
    assert any(
        m["role"] == "user" and "E_JSON" in m["content"] for m in calls[1]
    )


def test_agent_backend_error_falls_back_to_offline(tmp_path, monkeypatch):
    calls = _enable_agent(
        monkeypatch, [AgentBackendError("CLI-агент упал")]
    )
    st = create_session(tmp_path / "sessions", "коробка 80x50x30")
    assert len(calls) == 1
    assert st.status == "model_ready"
    assert st.template == "box"
    assert st.error is None
    assert st.artifacts is not None and Path(st.artifacts.step).is_file()


def test_agent_backend_error_during_repair_falls_back(tmp_path, monkeypatch):
    calls = _enable_agent(
        monkeypatch, ["не json", AgentBackendError("таймаут CLI")]
    )
    st = create_session(tmp_path / "sessions", "нужен уголок 60x25x4 M3")
    assert len(calls) == 2
    assert st.status == "model_ready"
    assert st.template == "bracket"
    assert st.error is None


# ---------------------------------------------------------------------------
# Scans in the interview
# ---------------------------------------------------------------------------

def test_create_session_with_scan_persists_and_notifies(tmp_path, offline):
    scan_path = _box_stl(tmp_path)
    base = tmp_path / "sessions"
    st = create_session(base, "нужен уголок", scan=scan_path)
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.scan is not None
    assert isinstance(st.scan, ScanReport)
    assert st.scan.format == "stl"
    assert st.scan.unit_assumed == "mm"
    assert st.scan.watertight is True
    assert st.scan.dims_sorted_mm == pytest.approx([60.0, 25.0, 4.0], abs=0.05)
    assert st.scan.volume_cm3 == pytest.approx(6.0, rel=1e-2)
    scan_msgs = [
        m
        for m in st.messages
        if m.role == "assistant" and m.text.startswith("Загружен скан: ")
    ]
    assert len(scan_msgs) == 1
    assert scan_summary_text(st.scan) in scan_msgs[0].text
    assert len(st.messages) == 3  # user, scan notice, question

    fetched = get(base, st.session_id)
    assert fetched.model_dump() == st.model_dump()
    assert fetched.scan == st.scan

    st2 = reply(base, st.session_id, "60x25x4 M3")
    assert st2.status == "model_ready"
    assert st2.scan == st.scan
    assert st2.artifacts is not None and Path(st2.artifacts.step).is_file()

    st3 = set_params(base, st.session_id, {"length_mm": 80})
    assert st3.status == "model_ready"
    assert st3.scan == st.scan
    assert get(base, st.session_id).scan == st.scan
    assert State.model_validate_json(st3.model_dump_json()).scan == st.scan


def test_create_session_bad_scan_returns_error_without_saving(tmp_path, offline):
    base = tmp_path / "sessions"
    st = create_session(base, "нужен уголок", scan=tmp_path / "nope.stl")
    assert st.status == "error"
    assert st.error is not None and st.error.startswith("Скан:")
    assert st.messages == []
    assert st.scan is None
    assert not (base / st.session_id).exists()

    scan_path = _box_stl(tmp_path)
    st2 = create_session(base, "нужен уголок", scan=scan_path, scan_unit="ft")
    assert st2.status == "error"
    assert st2.error is not None and st2.error.startswith("Скан:")
    assert not (base / st2.session_id).exists()


def test_llm_prompt_includes_scan_summary_and_confirmation_rule(
    tmp_path, monkeypatch
):
    scan_path = _box_stl(tmp_path)
    build = _build("bracket", BRACKET_PARAMS, message="Собираю уголок.")
    calls = _enable_llm(monkeypatch, [build])
    base = tmp_path / "sessions"
    st = create_session(base, "уголок", scan=scan_path)
    assert st.status == "model_ready"
    assert st.scan is not None
    assert len(calls) == 1
    joined = "\n".join(m["content"] for m in calls[0])
    assert scan_summary_text(st.scan) in joined
    assert "60" in joined and "25" in joined
    assert "кандидат" in joined.lower()
    assert "подтверд" in joined.lower()
    # system prompt also tells the model how to treat scan dimensions
    assert "скан" in calls[0][0]["content"].lower()
    assert "подтверд" in calls[0][0]["content"].lower()
    assert any(
        m.role == "assistant" and m.text.startswith("Загружен скан: ")
        for m in st.messages
    )
    assert get(base, st.session_id).scan == st.scan


def test_state_summary_contains_scan_dims(tmp_path, offline):
    scan_path = _box_stl(tmp_path)
    st = create_session(tmp_path / "sessions", "нужен уголок", scan=scan_path)
    text = state_summary(st)
    assert "скан:" in text
    assert scan_summary_text(st.scan) in text
    assert "60 мм" in text and "25 мм" in text
    assert "кандидат" in text.lower() and "подтверд" in text.lower()


# ---------------------------------------------------------------------------
# Photos with a scale reference in the interview
# ---------------------------------------------------------------------------

def test_state_summary_contains_photo_candidates():
    report = PhotoReport(
        file="/tmp/photo.jpg",
        width_px=1200,
        height_px=900,
        reference=PhotoReference(
            type="coin10", found=True, known_mm=22.0, size_px=110.0
        ),
        mm_per_px=0.2,
        object=PhotoObject(
            found=True,
            dims_mm=[60.0, 25.0],
            angle_deg=0.0,
            width_px=300.0,
            height_px=125.0,
        ),
        notes=[],
    )
    st = State(session_id="s1", template="bracket", photo=report)
    text = state_summary(st)
    assert photo_summary_text(report) in text
    assert "≈ 60 × 25 мм" in text
    assert "подтвердить" in text
    assert "кандидат" in text.lower()


def test_create_session_with_photo_persists_and_notifies(tmp_path, offline):
    photo_path = _photo_jpg(tmp_path)
    base = tmp_path / "sessions"
    st = create_session(base, "нужен уголок", photo=photo_path, photo_ref="coin10")
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.photo is not None
    assert isinstance(st.photo, PhotoReport)
    assert st.photo.reference.type == "coin10"
    assert st.photo.reference.found is True
    assert st.photo.reference.known_mm == 22.0
    assert st.photo.mm_per_px == pytest.approx(0.2, rel=0.06)
    assert st.photo.object.found is True
    assert st.photo.object.dims_mm == pytest.approx([60.0, 25.0], rel=0.06)

    photo_msgs = [
        m
        for m in st.messages
        if m.role == "assistant" and m.text.startswith("Загружено фото: ")
    ]
    assert len(photo_msgs) == 1
    assert photo_summary_text(st.photo) in photo_msgs[0].text
    assert len(st.messages) == 3  # user, photo notice, question

    fetched = get(base, st.session_id)
    assert fetched.model_dump() == st.model_dump()
    assert fetched.photo == st.photo

    st2 = reply(base, st.session_id, "60x25x4 M3")
    assert st2.status == "model_ready"
    assert st2.photo == st.photo
    assert st2.artifacts is not None and Path(st2.artifacts.step).is_file()

    st3 = set_params(base, st.session_id, {"length_mm": 80})
    assert st3.status == "model_ready"
    assert st3.photo == st.photo
    assert get(base, st.session_id).photo == st.photo
    assert State.model_validate_json(st3.model_dump_json()).photo == st.photo


def test_create_session_bad_photo_returns_error_without_saving(tmp_path, offline):
    base = tmp_path / "sessions"
    st = create_session(base, "нужен уголок", photo=tmp_path / "nope.jpg")
    assert st.status == "error"
    assert st.error is not None and st.error.startswith("Фото:")
    assert st.messages == []
    assert st.photo is None
    assert not (base / st.session_id).exists()

    broken = tmp_path / "broken.jpg"
    broken.write_text("not an image", encoding="utf-8")
    st2 = create_session(base, "нужен уголок", photo=broken, photo_ref="coin10")
    assert st2.status == "error"
    assert st2.error is not None and st2.error.startswith("Фото:")
    assert not (base / st2.session_id).exists()

    photo_path = _photo_jpg(tmp_path)
    st3 = create_session(base, "нужен уголок", photo=photo_path, photo_ref="ruler")
    assert st3.status == "error"
    assert st3.error is not None and st3.error.startswith("Фото:")
    assert not (base / st3.session_id).exists()


def test_llm_prompt_includes_photo_summary_and_confirmation_rule(
    tmp_path, monkeypatch
):
    photo_path = _photo_jpg(tmp_path)
    build = _build("bracket", BRACKET_PARAMS, message="Собираю уголок.")
    calls = _enable_llm(monkeypatch, [build])
    base = tmp_path / "sessions"
    st = create_session(base, "уголок", photo=photo_path, photo_ref="coin10")
    assert st.status == "model_ready"
    assert st.photo is not None
    assert len(calls) == 1
    joined = "\n".join(m["content"] for m in calls[0])
    assert photo_summary_text(st.photo) in joined
    assert "≈" in joined and "×" in joined and "мм" in joined
    assert "60" in joined and "25" in joined
    assert "подтвердить" in joined.lower()
    assert "кандидат" in joined.lower()
    # system prompt also tells the model how to treat photo dimensions
    assert "фото" in calls[0][0]["content"].lower()
    assert "подтверд" in calls[0][0]["content"].lower()
    assert any(
        m.role == "assistant" and m.text.startswith("Загружено фото: ")
        for m in st.messages
    )
    assert get(base, st.session_id).photo == st.photo


def test_scan_and_photo_combination_persists_and_prompts_both(
    tmp_path, monkeypatch
):
    scan_path = _box_stl(tmp_path)
    photo_path = _photo_jpg(tmp_path)
    build = _build("bracket", BRACKET_PARAMS, message="Собираю уголок.")
    calls = _enable_llm(monkeypatch, [build])
    base = tmp_path / "sessions"
    st = create_session(
        base,
        "уголок",
        scan=scan_path,
        photo=photo_path,
        photo_ref="coin10",
    )
    assert st.status == "model_ready"
    assert st.scan is not None and st.photo is not None
    assert len(calls) == 1
    joined = "\n".join(m["content"] for m in calls[0])
    assert scan_summary_text(st.scan) in joined
    assert photo_summary_text(st.photo) in joined
    assert "подтвердить" in joined.lower()

    assistant_texts = [m.text for m in st.messages if m.role == "assistant"]
    assert any(t.startswith("Загружен скан: ") for t in assistant_texts)
    assert any(t.startswith("Загружено фото: ") for t in assistant_texts)

    fetched = get(base, st.session_id)
    assert fetched.scan == st.scan
    assert fetched.photo == st.photo


# ---------------------------------------------------------------------------
# Reference library, websearch availability and the research action
# ---------------------------------------------------------------------------

def test_system_prompt_contains_reference_and_research_rules():
    prompt = system_prompt()
    assert "СПРАВОЧНИК СТАНДАРТНЫХ РАЗМЕРОВ" in prompt
    assert "19.05·N − 0.85" in prompt
    assert "ПОИСК РАЗМЕРОВ" in prompt
    assert "не спрашивай" in prompt.lower()
    assert "найди сам" in prompt.lower()
    assert "сделай как стандарт" in prompt
    assert "подбери сам" in prompt
    assert "research" in prompt
    assert '"action": "research"' in prompt
    assert '"query": "608 bearing dimensions"' in prompt
    assert "Уточню размеры подшипника 608" in prompt
    assert "M3 → 3.4 мм (ISO 273)" in prompt
    assert "2u → 37.25 мм (19.05·2 − 0.85)" in prompt
    assert "VESA 100 → 100×100 мм, M4" in prompt
    assert "608 8×22×7" in prompt


def test_state_summary_reports_websearch_availability(monkeypatch):
    st = State(session_id="s1")
    monkeypatch.setattr(websearch, "search_available", lambda: False)
    text = state_summary(st)
    assert "веб-поиск: не настроен — используй справочник и знания" in text
    monkeypatch.setattr(websearch, "search_available", lambda: True)
    text2 = state_summary(st)
    assert 'веб-поиск: доступен — можно action:"research"' in text2


def test_llm_research_then_build(tmp_path, monkeypatch):
    research = _research("608 bearing dimensions")
    build = _build(
        "bushing",
        {"outer_diameter_mm": 22, "inner_diameter_mm": 8, "length_mm": 7},
        message="Собираю втулку под подшипник 608.",
    )
    calls = _enable_llm(monkeypatch, [research, build])
    search_calls = []

    def fake_search(query, limit=5):
        search_calls.append((query, limit))
        return [
            {
                "title": "608 bearing dimensions",
                "url": "https://example.test/608",
                "snippet": "8x22x7 mm",
            },
            {
                "title": "608-ZZ",
                "url": "https://example.test/608zz",
                "snippet": "8 × 22 × 7 mm",
            },
        ]

    monkeypatch.setattr(websearch, "search_web", fake_search)
    base = tmp_path / "sessions"
    st = create_session(base, "нужен корпус под подшипник 608")
    assert len(calls) == 2
    assert search_calls == [("608 bearing dimensions", 5)]
    assert st.status == "model_ready"
    assert st.template == "bushing"
    assert st.spec is not None
    assert st.spec.params["outer_diameter_mm"] == 22.0
    assert st.artifacts is not None and Path(st.artifacts.step).is_file()

    assistant_texts = [m.text for m in st.messages if m.role == "assistant"]
    assert assistant_texts == ["Собираю втулку под подшипник 608."]

    saved = json.loads(
        (base / st.session_id / "session.json").read_text(encoding="utf-8")
    )
    llm_messages = saved["_llm_messages"]
    joined = "\n".join(m["content"] for m in llm_messages)
    assert "РЕЗУЛЬТАТЫ ПОИСКА «608 bearing dimensions»:" in joined
    assert "1. 608 bearing dimensions — 8x22x7 mm (https://example.test/608)" in joined
    assert "2. 608-ZZ — 8 × 22 × 7 mm (https://example.test/608zz)" in joined
    assert any(
        m["role"] == "assistant" and '"action": "research"' in m["content"]
        for m in llm_messages
    )

    second = calls[1]
    result_msgs = [
        m
        for m in second
        if m["role"] == "user"
        and "РЕЗУЛЬТАТЫ ПОИСКА «608 bearing dimensions»" in m["content"]
    ]
    assert len(result_msgs) == 1
    assert any(
        m["role"] == "assistant" and '"action": "research"' in m["content"]
        for m in second
    )


def test_llm_research_websearch_error_block_then_build(tmp_path, monkeypatch):
    research = _research("608 bearing", template="bushing")
    build = _build(
        "bushing",
        {"outer_diameter_mm": 22, "inner_diameter_mm": 8, "length_mm": 7},
        message="Готово.",
    )
    calls = _enable_llm(monkeypatch, [research, build])

    def fail_search(query, limit=5):
        raise WebSearchError("веб-поиск не настроен: задайте REVCAD_SEARCH_API_KEY")

    monkeypatch.setattr(websearch, "search_web", fail_search)
    base = tmp_path / "sessions"
    st = create_session(base, "нужен корпус подшипника 608")
    assert len(calls) == 2
    assert st.status == "model_ready"

    saved = json.loads(
        (base / st.session_id / "session.json").read_text(encoding="utf-8")
    )
    joined = "\n".join(m["content"] for m in saved["_llm_messages"])
    assert (
        "ВЕБ-ПОИСК НЕДОСТУПЕН: веб-поиск не настроен: задайте REVCAD_SEARCH_API_KEY."
        in joined
    )
    assert (
        "Используй справочник и свои знания стандартов; источник укажи в assumptions."
        in joined
    )
    assert [m.text for m in st.messages if m.role == "assistant"] == ["Готово."]
    error_blocks = [
        m["content"]
        for m in calls[1]
        if m["role"] == "user" and "ВЕБ-ПОИСК НЕДОСТУПЕН" in m["content"]
    ]
    assert len(error_blocks) == 1


def test_llm_research_limit_reached_then_fallback(tmp_path, monkeypatch):
    research = _research("608 bearing dimensions", template="bushing")
    calls = _enable_llm(monkeypatch, [research, research, research, research])
    search_calls = []

    def fake_search(query, limit=5):
        search_calls.append((query, limit))
        return [{"title": "t", "url": "https://u.test", "snippet": "s"}]

    monkeypatch.setattr(websearch, "search_web", fake_search)
    base = tmp_path / "sessions"
    st = create_session(base, "коробка 80x50x30")
    assert len(search_calls) == 2
    assert len(calls) == 4
    assert st.status == "model_ready"  # offline fallback built the box
    assert st.template == "box"

    saved = json.loads(
        (base / st.session_id / "session.json").read_text(encoding="utf-8")
    )
    joined = "\n".join(m["content"] for m in saved["_llm_messages"])
    limit_msg = (
        "Лимит research исчерпан — действуй: build/ask/revise, "
        "используя справочник и знания."
    )
    assert limit_msg in joined
    assert joined.count("Лимит research исчерпан") == 1
    assistant_texts = [m.text for m in st.messages if m.role == "assistant"]
    assert len(assistant_texts) == 1
    assert assistant_texts[0].startswith("Готово:")
    assert not any("research" in t for t in assistant_texts)


def test_llm_research_limit_message_then_build(tmp_path, monkeypatch):
    research = _research("608 bearing dimensions", template="bushing")
    build = _build(
        "bushing",
        {"outer_diameter_mm": 22, "inner_diameter_mm": 8, "length_mm": 7},
        message="Готово.",
    )
    calls = _enable_llm(monkeypatch, [research, research, research, build])
    search_calls = []

    def fake_search(query, limit=5):
        search_calls.append(query)
        return [{"title": "t", "url": "https://u.test", "snippet": "s"}]

    monkeypatch.setattr(websearch, "search_web", fake_search)
    base = tmp_path / "sessions"
    st = create_session(base, "нужен корпус подшипника 608")
    assert len(search_calls) == 2
    assert len(calls) == 4
    assert st.status == "model_ready"

    saved = json.loads(
        (base / st.session_id / "session.json").read_text(encoding="utf-8")
    )
    joined = "\n".join(m["content"] for m in saved["_llm_messages"])
    assert "Лимит research исчерпан" in joined
    assert any(
        m["role"] == "user" and "Лимит research исчерпан" in m["content"]
        for m in calls[3]
    )


def test_research_keeps_scan_photo_and_state_messages_clean(tmp_path, monkeypatch):
    scan_path = _box_stl(tmp_path)
    photo_path = _photo_jpg(tmp_path)
    research = _research("608 bearing dimensions", template="bushing")
    build = _build(
        "bushing",
        {"outer_diameter_mm": 22, "inner_diameter_mm": 8, "length_mm": 7},
        message="Готово.",
    )
    calls = _enable_llm(monkeypatch, [research, build])
    monkeypatch.setattr(
        websearch,
        "search_web",
        lambda query, limit=5: [
            {"title": "Bearing", "url": "https://e.test/608", "snippet": "8x22x7"}
        ],
    )
    base = tmp_path / "sessions"
    st = create_session(
        base,
        "нужен корпус подшипника",
        scan=scan_path,
        photo=photo_path,
        photo_ref="coin10",
    )
    assert st.status == "model_ready"
    assert st.scan is not None and st.photo is not None
    assert len(calls) == 2
    first_joined = "\n".join(m["content"] for m in calls[0])
    assert scan_summary_text(st.scan) in first_joined
    assert photo_summary_text(st.photo) in first_joined

    assistant_texts = [m.text for m in st.messages if m.role == "assistant"]
    assert any(t.startswith("Загружен скан: ") for t in assistant_texts)
    assert any(t.startswith("Загружено фото: ") for t in assistant_texts)
    assert assistant_texts[-1] == "Готово."
    assert not any("РЕЗУЛЬТАТЫ ПОИСКА" in t for t in assistant_texts)
    got = get(base, st.session_id)
    assert got.scan == st.scan and got.photo == st.photo


def test_llm_research_without_query_repaired_then_build(tmp_path, monkeypatch):
    bad = {
        "revcad": "1.0",
        "action": "research",
        "message": "Ищу.",
        "template": "bushing",
        "spec": None,
    }
    build = _build(
        "bushing",
        {"outer_diameter_mm": 22, "inner_diameter_mm": 8, "length_mm": 7},
        message="Готово.",
    )
    calls = _enable_llm(monkeypatch, [bad, build])
    search_calls = []
    monkeypatch.setattr(
        websearch,
        "search_web",
        lambda query, limit=5: search_calls.append(query) or [],
    )
    base = tmp_path / "sessions"
    st = create_session(base, "нужен корпус подшипника 608")
    assert st.status == "model_ready"
    assert len(calls) == 2
    assert search_calls == []  # invalid research never triggers a web search
    assert any(
        m["role"] == "user" and "E_SCHEMA" in m["content"] for m in calls[1]
    )


# ---------------------------------------------------------------------------
# clear_session: clear the chat, keep the part data/model
# ---------------------------------------------------------------------------

def test_clear_asking_keeps_template_params_and_reasks(tmp_path, offline):
    base = tmp_path / "sessions"
    st = create_session(base, "нужен уголок")
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.question == question_for("bracket", "length_mm")

    st = reply(base, st.session_id, "60x25x4")
    assert st.status == "asking"
    assert st.question == question_for("bracket", "hole_diameter_mm")
    assert st.missing == ["hole_diameter_mm"]
    assert len(st.messages) == 4
    params_before = dict(st.params)
    missing_before = list(st.missing)
    question_before = st.question

    cleared = clear_session(base, st.session_id)
    assert cleared.messages == []
    assert cleared.status == "asking"
    assert cleared.template == "bracket"
    assert cleared.question == question_before
    assert cleared.question == question_for("bracket", "hole_diameter_mm")
    assert cleared.params == params_before
    assert cleared.missing == missing_before
    assert cleared.error is None
    assert cleared.spec is None and cleared.artifacts is None

    saved = json.loads(
        (base / st.session_id / "session.json").read_text(encoding="utf-8")
    )
    assert saved["messages"] == []
    assert saved["_llm_messages"] == []
    assert saved["template"] == "bracket"
    assert get(base, st.session_id).model_dump() == cleared.model_dump()


def test_clear_without_template_asks_template_question(tmp_path, offline):
    base = tmp_path / "sessions"
    st = create_session(base, "нужна деталь")
    assert st.template is None
    assert st.question is not None and st.question.startswith("Какая это деталь?")
    cleared = clear_session(base, st.session_id)
    assert cleared.messages == []
    assert cleared.template is None
    assert cleared.status == "asking"
    assert cleared.question is not None
    assert cleared.question.startswith("Какая это деталь?")
    assert cleared.question == st.question


def test_clear_model_ready_preserves_model_and_attachments(tmp_path, offline):
    base = tmp_path / "sessions"
    scan = _box_stl(tmp_path)
    photo = _photo_jpg(tmp_path)
    st = create_session(
        base, "уголок 60x25x4 M3", scan=scan, photo=photo, photo_ref="coin10"
    )
    assert st.status == "model_ready"
    assert st.spec is not None and st.artifacts is not None
    assert st.scan is not None and st.photo is not None
    assert len(st.messages) >= 4
    before = st.model_dump()

    cleared = clear_session(base, st.session_id)
    assert cleared.messages == []
    assert cleared.status == "model_ready"
    assert cleared.question is None
    assert cleared.error is None
    assert cleared.template == before["template"]
    assert cleared.params == before["params"]
    assert cleared.assumptions == before["assumptions"]
    assert cleared.spec == st.spec
    assert cleared.artifacts == st.artifacts
    assert cleared.volume_cm3 == st.volume_cm3
    assert cleared.mass_g == st.mass_g
    assert cleared.scan == st.scan
    assert cleared.photo == st.photo
    assert cleared.checks == st.checks
    assert cleared.missing == []

    saved = json.loads(
        (base / st.session_id / "session.json").read_text(encoding="utf-8")
    )
    assert saved["messages"] == []
    assert saved["_llm_messages"] == []
    assert saved["spec"] == before["spec"]
    assert saved["scan"] == before["scan"]
    assert saved["photo"] == before["photo"]
    assert Path(cleared.artifacts.step).is_file()
    assert get(base, st.session_id).model_dump() == cleared.model_dump()

    # The cleared chat can continue normally.
    again = reply(base, st.session_id, "length 80")
    assert again.status == "model_ready"
    assert again.spec.params["length_mm"] == 80.0
    assert [m.role for m in again.messages] == ["user", "assistant"]
    assert again.scan == st.scan and again.photo == st.photo


def test_clear_error_state_recomputes_error_and_keeps_checks(tmp_path, offline):
    base = tmp_path / "sessions"
    st = create_session(base, "уголок 60x25x4 M3")
    assert st.status == "model_ready"
    bad = set_params(base, st.session_id, {"thickness_mm": 45})
    assert bad.status == "error"
    assert "E_CONSTRAINT" in {i.code for i in bad.checks}

    cleared = clear_session(base, st.session_id)
    assert cleared.messages == []
    assert cleared.status == "error"
    assert cleared.question is None
    assert cleared.error is not None and "E_CONSTRAINT" in cleared.error
    assert cleared.checks == bad.checks
    assert cleared.template == "bracket"


def test_clear_complete_params_without_model_builds_silently(tmp_path, offline):
    base = tmp_path / "sessions"
    st = create_session(base, "нужен уголок")
    path = base / st.session_id / "session.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["params"] = {
        "length_mm": 60.0,
        "width_mm": 25.0,
        "thickness_mm": 4.0,
        "hole_diameter_mm": 3.4,
    }
    raw["missing"] = []
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    cleared = clear_session(base, st.session_id)
    assert cleared.status == "model_ready"
    assert cleared.messages == []
    assert cleared.question is None
    assert cleared.spec is not None
    assert cleared.spec.params["hole_diameter_mm"] == 3.4
    assert cleared.artifacts is not None and Path(cleared.artifacts.step).is_file()
    assert cleared.volume_cm3 is not None and cleared.volume_cm3 > 0


def test_clear_drops_llm_history_and_dialogue_starts_fresh(tmp_path, monkeypatch):
    ask = _ask("Какая длина полки?", "bracket")
    build = _build("bracket", BRACKET_PARAMS, message="Собираю уголок.")
    calls = _enable_llm(monkeypatch, [ask, build])
    base = tmp_path / "sessions"
    st = create_session(base, "нужен уголок")
    assert st.status == "asking"
    assert st.question == "Какая длина полки?"
    saved = json.loads(
        (base / st.session_id / "session.json").read_text(encoding="utf-8")
    )
    assert len(saved["_llm_messages"]) >= 2

    cleared = clear_session(base, st.session_id)
    assert cleared.messages == []
    assert cleared.status == "asking"
    assert cleared.template == "bracket"
    assert cleared.question == question_for("bracket", "length_mm")
    saved2 = json.loads(
        (base / st.session_id / "session.json").read_text(encoding="utf-8")
    )
    assert saved2["_llm_messages"] == []

    st2 = reply(base, st.session_id, "60x25x4 M3")
    assert st2.status == "model_ready"
    assert len(calls) == 2
    second_messages = calls[1]
    assert {"role": "user", "content": "60x25x4 M3"} in second_messages
    assert not any(m["content"] == "нужен уголок" for m in second_messages)
    assert not any(m["content"] == "Какая длина полки?" for m in second_messages)


def test_clear_unknown_and_corrupt_session(tmp_path, offline):
    base = tmp_path / "sessions"
    st = clear_session(base, "nope")
    assert st.status == "error"
    assert st.error and st.session_id == "nope"
    assert st.messages == []

    corrupt = base / "bad1"
    corrupt.mkdir(parents=True)
    (corrupt / "session.json").write_text("{oops", encoding="utf-8")
    st2 = clear_session(base, "bad1")
    assert st2.status == "error"
    assert st2.error and st2.session_id == "bad1"


# ---------------------------------------------------------------------------
# Drawings (vision-LLM) in create_session
# ---------------------------------------------------------------------------

def test_create_session_with_drawing_offline_builds_immediately(
    tmp_path, offline, monkeypatch
):
    monkeypatch.delenv("REVCAD_VISION_MODEL", raising=False)
    client = _FakeVisionClient(
        reply=json.dumps(DRAWING_REPLY, ensure_ascii=False)
    )
    _install_vision(monkeypatch, client)
    base = tmp_path / "sessions"
    png = _drawing_png(tmp_path)

    st = create_session(base, "сделай по чертежу", drawing=png)
    assert st.status == "model_ready"
    assert st.template == "adapter_plate"
    assert st.drawing is not None
    assert st.drawing.analyzed is True
    assert st.drawing.template == "adapter_plate"
    assert st.drawing.params["length_mm"] == 80.0
    assert st.drawing.params["corner_radius_mm"] == 0
    assert st.drawing.backend == "opencode"
    assert st.params["length_mm"] == 80.0
    assert st.params["width_mm"] == 60.0
    assert st.params["thickness_mm"] == 6.0
    assert st.params["hole_diameter_mm"] == 4.5
    assert st.params["hole_spacing_x_mm"] == 64.0
    assert st.params["hole_spacing_y_mm"] == 44.0
    assert st.params["corner_radius_mm"] == 0
    assert st.spec is not None and st.spec.template == "adapter_plate"
    assert st.spec.params["corner_radius_mm"] == 0
    assert any("по чертежу" in a for a in st.assumptions)
    assert st.artifacts is not None
    assert Path(st.artifacts.step).is_file()
    assert Path(st.artifacts.stl).is_file()
    assert st.volume_cm3 is not None and st.volume_cm3 > 0
    assert st.error is None
    assert len(client.calls) == 1
    assert client.calls[0]["files"] == [str(png)]
    assert client.calls[0]["model"] is None

    assistant_texts = [m.text for m in st.messages if m.role == "assistant"]
    assert any(t.startswith("Загружен чертёж: ") for t in assistant_texts)
    assert any(drawing_summary_text(st.drawing) in t for t in assistant_texts)
    assert any(t.startswith("Готово:") for t in assistant_texts)

    saved = json.loads(
        (base / st.session_id / "session.json").read_text(encoding="utf-8")
    )
    assert saved["drawing"]["analyzed"] is True
    assert saved["drawing"]["template"] == "adapter_plate"

    assert get(base, st.session_id).drawing == st.drawing
    st2 = set_params(base, st.session_id, {"length_mm": 90})
    assert st2.status == "model_ready"
    assert st2.spec is not None and st2.spec.params["length_mm"] == 90.0
    assert st2.drawing == st.drawing
    cleared = clear_session(base, st.session_id)
    assert cleared.drawing == st.drawing
    assert cleared.status == "model_ready"
    assert cleared.messages == []
    assert get(base, st.session_id).drawing == st.drawing


def test_create_session_drawing_missing_or_broken_returns_error_no_session(
    tmp_path, offline, monkeypatch
):
    base = tmp_path / "sessions"
    st = create_session(base, "сделай по чертежу", drawing=tmp_path / "missing.png")
    assert st.status == "error"
    assert st.error is not None and st.error.startswith("Чертёж:")
    assert st.drawing is None
    assert st.messages == []
    assert not (base / st.session_id).exists()

    broken = tmp_path / "broken.png"
    broken.write_text("not an image", encoding="utf-8")
    st2 = create_session(base, "сделай по чертежу", drawing=broken)
    assert st2.status == "error"
    assert st2.error is not None and st2.error.startswith("Чертёж:")
    assert not (base / st2.session_id).exists()

    pdf = tmp_path / "d.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    st3 = create_session(base, "сделай по чертежу", drawing=pdf)
    assert st3.status == "error"
    assert st3.error is not None and "PDF" in st3.error
    assert not (base / st3.session_id).exists()


def test_create_session_drawing_not_analyzed_uses_normal_flow(
    tmp_path, offline, monkeypatch
):
    client = _FakeVisionClient(reply=None, configured=False)
    _install_vision(monkeypatch, client)
    base = tmp_path / "sessions"
    png = _drawing_png(tmp_path)

    st = create_session(base, "нужен уголок", drawing=png)
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.question == question_for("bracket", "length_mm")
    assert st.drawing is not None
    assert st.drawing.analyzed is False
    assistant_texts = [m.text for m in st.messages if m.role == "assistant"]
    assert len(assistant_texts) == 2
    assert assistant_texts[0].startswith("Загружен чертёж: ")
    assert "не прочитан" in assistant_texts[0]
    assert assistant_texts[1] == st.question

    st2 = reply(base, st.session_id, "60x25x4 M3")
    assert st2.status == "model_ready"
    assert st2.drawing == st.drawing
    assert get(base, st.session_id).drawing == st.drawing
    assert clear_session(base, st.session_id).drawing == st.drawing


def test_create_session_drawing_partial_asks_missing_params(
    tmp_path, offline, monkeypatch
):
    vision_reply = json.dumps(
        {
            "template": "bracket",
            "params": {"length_mm": 60, "width_mm": 25},
            "found_dimensions": ["60", "25"],
            "summary": "Уголок",
            "unclear": ["толщина не указана"],
            "notes": [],
        },
        ensure_ascii=False,
    )
    _install_vision(monkeypatch, _FakeVisionClient(reply=vision_reply))
    base = tmp_path / "sessions"
    png = _drawing_png(tmp_path)

    st = create_session(base, "сделай по чертежу", drawing=png)
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.drawing is not None and st.drawing.analyzed is True
    assert st.params["length_mm"] == 60.0
    assert st.params["width_mm"] == 25.0
    assert st.missing == ["thickness_mm", "hole_diameter_mm"]
    assert st.question == question_for("bracket", "thickness_mm")
    assert st.spec is None and st.artifacts is None

    st2 = reply(base, st.session_id, "4 M3")
    assert st2.status == "model_ready"
    assert st2.params["thickness_mm"] == 4.0
    assert st2.params["hole_diameter_mm"] == 3.4
    assert st2.drawing == st.drawing


def test_create_session_drawing_without_template_uses_normal_flow(
    tmp_path, offline, monkeypatch
):
    vision_reply = json.dumps(
        {
            "template": None,
            "params": {},
            "found_dimensions": [],
            "summary": "Непонятная деталь",
            "unclear": ["нет размеров"],
            "notes": [],
        },
        ensure_ascii=False,
    )
    _install_vision(monkeypatch, _FakeVisionClient(reply=vision_reply))
    base = tmp_path / "sessions"
    png = _drawing_png(tmp_path)

    st = create_session(base, "нужен уголок", drawing=png)
    assert st.status == "asking"
    assert st.template == "bracket"
    assert st.question == question_for("bracket", "length_mm")
    assert st.drawing is not None
    assert st.drawing.analyzed is True
    assert st.drawing.template is None


def test_llm_prompt_contains_drawing_block(tmp_path, monkeypatch):
    _install_vision(
        monkeypatch,
        _FakeVisionClient(reply=json.dumps(DRAWING_REPLY, ensure_ascii=False)),
    )
    build = _build(
        "adapter_plate",
        {
            "length_mm": 80,
            "width_mm": 60,
            "thickness_mm": 6,
            "hole_diameter_mm": 4.5,
            "hole_spacing_x_mm": 64,
            "hole_spacing_y_mm": 44,
        },
        message="Собираю по чертежу.",
        assumptions=["по чертежу: параметры взяты с чертежа"],
    )
    calls = _enable_llm(monkeypatch, [build])
    base = tmp_path / "sessions"
    png = _drawing_png(tmp_path)

    st = create_session(base, "сделай по чертежу", drawing=png)
    assert st.status == "model_ready"
    assert st.drawing is not None
    assert len(calls) == 1
    joined = "\n".join(m["content"] for m in calls[0])
    assert "ЧЕРТЁЖ" in joined
    assert "по чертежу" in joined
    assert drawing_summary_text(st.drawing) in joined
    assert "источник №0" in joined
    assert "ЧЕРТЁЖ" in calls[0][0]["content"]
    assert "по чертежу" in calls[0][0]["content"]
    assert any("по чертежу" in a for a in st.assumptions)
    assert st.spec is not None and st.spec.params["length_mm"] == 80.0
    assert get(base, st.session_id).drawing == st.drawing


def test_drawing_combines_with_scan_and_photo_in_context(
    tmp_path, monkeypatch
):
    _install_vision(
        monkeypatch,
        _FakeVisionClient(reply=json.dumps(DRAWING_REPLY, ensure_ascii=False)),
    )
    scan_path = _box_stl(tmp_path)
    photo_path = _photo_jpg(tmp_path)
    png = _drawing_png(tmp_path)
    build = _build(
        "adapter_plate",
        {
            "length_mm": 80,
            "width_mm": 60,
            "thickness_mm": 6,
            "hole_diameter_mm": 4.5,
            "hole_spacing_x_mm": 64,
            "hole_spacing_y_mm": 44,
        },
        message="Готово.",
    )
    calls = _enable_llm(monkeypatch, [build])
    base = tmp_path / "sessions"
    st = create_session(
        base,
        "сделай по чертежу",
        scan=scan_path,
        photo=photo_path,
        photo_ref="coin10",
        drawing=png,
    )
    assert st.status == "model_ready"
    assert st.scan is not None and st.photo is not None and st.drawing is not None
    joined = "\n".join(m["content"] for m in calls[0])
    assert scan_summary_text(st.scan) in joined
    assert photo_summary_text(st.photo) in joined
    assert drawing_summary_text(st.drawing) in joined
    assert "ЧЕРТЁЖ" in joined
    assistant_texts = [m.text for m in st.messages if m.role == "assistant"]
    assert any(t.startswith("Загружен скан: ") for t in assistant_texts)
    assert any(t.startswith("Загружено фото: ") for t in assistant_texts)
    assert any(t.startswith("Загружен чертёж: ") for t in assistant_texts)
    got = get(base, st.session_id)
    assert got.scan == st.scan
    assert got.photo == st.photo
    assert got.drawing == st.drawing
    cleared = clear_session(base, st.session_id)
    assert cleared.scan == st.scan
    assert cleared.photo == st.photo
    assert cleared.drawing == st.drawing
