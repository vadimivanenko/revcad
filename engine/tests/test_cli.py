import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import cv2
import numpy as np
import trimesh

from revcad_engine import agent_backends, websearch, drawing as drawing_mod
from revcad_engine.agent_backends import AgentBackendClient
from revcad_engine.cli import main
from revcad_engine.drawing import drawing_summary_text
from revcad_engine.llm import LLMClient
from revcad_engine.schema import DrawingReport, PhotoReport, ScanReport
from revcad_engine.templates import question_for


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("REVCAD_LLM_API_KEY", raising=False)
    monkeypatch.setenv("REVCAD_LLM_BACKEND", "none")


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


def _run(capsys, argv):
    capsys.readouterr()
    code = main(argv)
    captured = capsys.readouterr()
    assert code == 0
    out = captured.out
    assert out.endswith("\n"), out
    lines = out.splitlines()
    assert len(lines) == 1, out
    assert lines[0].startswith("{") and lines[0].endswith("}")
    return json.loads(lines[0])


def test_cli_templates(capsys, offline, tmp_path):
    payload = _run(capsys, ["templates"])
    assert payload["revcad"] == "1.0"
    assert len(payload["templates"]) == 6
    ids = {t["id"] for t in payload["templates"]}
    assert ids == {"bracket", "adapter_plate", "bushing", "spacer", "box", "keycap"}
    for tpl in payload["templates"]:
        assert tpl["title"] and tpl["description"]
        for p in tpl["params"]:
            for key in (
                "name",
                "label",
                "kind",
                "required",
                "min",
                "max",
                "default",
                "question",
                "hint",
            ):
                assert key in p
    payload2 = _run(capsys, ["--sessions-dir", str(tmp_path), "templates"])
    assert payload2 == payload


def test_cli_new_reply_get_set_params_export(capsys, tmp_path, offline):
    sdir = tmp_path / "sessions"
    st = _run(
        capsys, ["--sessions-dir", str(sdir), "new", "--text", "нужен уголок"]
    )
    assert st["revcad"] == "1.0"
    assert st["status"] == "asking"
    assert st["template"] == "bracket"
    assert st["question"] == question_for("bracket", "length_mm")
    assert st["spec"] is None and st["artifacts"] is None
    sid = st["session_id"]

    st = _run(
        capsys,
        [
            "reply",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--text",
            "60x25x4 M3",
        ],
    )
    assert st["status"] == "model_ready"
    assert st["spec"]["params"]["length_mm"] == 60.0
    assert st["spec"]["params"]["hole_diameter_mm"] == 3.4
    assert Path(st["artifacts"]["step"]).is_file()
    assert Path(st["artifacts"]["stl"]).is_file()
    v1 = st["volume_cm3"]

    got = _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", sid])
    assert got == st

    patched = _run(
        capsys,
        [
            "set-params",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--params",
            json.dumps({"length_mm": 80}),
        ],
    )
    assert patched["status"] == "model_ready"
    assert patched["spec"]["params"]["length_mm"] == 80.0
    assert patched["volume_cm3"] > v1

    got2 = _run(capsys, ["--sessions-dir", str(sdir), "get", "--session-id", sid])
    assert got2 == patched

    out_step = tmp_path / "out" / "nested" / "part.step"
    exp = _run(
        capsys,
        [
            "export",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--format",
            "step",
            "--out",
            str(out_step),
        ],
    )
    assert exp["revcad"] == "1.0"
    assert exp["format"] == "step"
    assert Path(exp["path"]) == out_step
    assert exp["bytes"] == out_step.stat().st_size > 0
    assert out_step.read_text(errors="ignore").startswith("ISO-10303-21")

    out_stl = tmp_path / "out" / "part.stl"
    exp2 = _run(
        capsys,
        [
            "--sessions-dir",
            str(sdir),
            "export",
            "--session-id",
            sid,
            "--format",
            "stl",
            "--out",
            str(out_stl),
        ],
    )
    assert exp2["format"] == "stl"
    assert out_stl.is_file()
    assert exp2["bytes"] == out_stl.stat().st_size


def test_cli_new_full_description_box(capsys, tmp_path, offline):
    sdir = tmp_path / "sessions"
    st = _run(
        capsys,
        ["new", "--text", "коробка 80x50x30", "--sessions-dir", str(sdir)],
    )
    assert st["status"] == "model_ready"
    assert st["template"] == "box"
    assert st["volume_cm3"] > 0
    assert (sdir / st["session_id"] / "session.json").is_file()


def test_cli_errors_still_print_one_json_line(capsys, tmp_path, offline):
    sdir = tmp_path / "sessions"
    got = _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", "nope"])
    assert got["revcad"] == "1.0"
    assert got["status"] == "error" and got["error"]

    exp = _run(
        capsys,
        [
            "export",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            "nope",
            "--format",
            "step",
            "--out",
            str(tmp_path / "x.step"),
        ],
    )
    assert exp["revcad"] == "1.0" and "error" in exp

    missing_text = _run(capsys, ["new", "--sessions-dir", str(sdir)])
    assert missing_text["revcad"] == "1.0" and "error" in missing_text

    bad_fmt = _run(
        capsys,
        [
            "export",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            "x",
            "--format",
            "pdf",
            "--out",
            "y",
        ],
    )
    assert bad_fmt["revcad"] == "1.0" and "error" in bad_fmt

    bad_cmd = _run(capsys, ["bogus"])
    assert bad_cmd["revcad"] == "1.0" and "error" in bad_cmd

    no_cmd = _run(capsys, [])
    assert no_cmd["revcad"] == "1.0" and "error" in no_cmd

    st = _run(capsys, ["new", "--sessions-dir", str(sdir), "--text", "нужен уголок"])
    sid = st["session_id"]
    bad_json = _run(
        capsys,
        [
            "set-params",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--params",
            "not json",
        ],
    )
    assert bad_json["revcad"] == "1.0" and "error" in bad_json

    bad_type = _run(
        capsys,
        [
            "set-params",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--params",
            "[1, 2]",
        ],
    )
    assert bad_type["revcad"] == "1.0" and "error" in bad_type

    bad_range = _run(
        capsys,
        [
            "set-params",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--params",
            '{"length_mm": 0.1}',
        ],
    )
    assert bad_range["status"] == "error"
    assert any(i["code"] == "E_RANGE" for i in bad_range["checks"])


def test_cli_uses_env_sessions_dir(capsys, tmp_path, monkeypatch, offline):
    env_dir = tmp_path / "envsessions"
    monkeypatch.setenv("REVCAD_SESSIONS_DIR", str(env_dir))
    st = _run(capsys, ["new", "--text", "втулка 20x8x16"])
    assert st["status"] == "model_ready"
    assert (env_dir / st["session_id"] / "session.json").is_file()
    assert (env_dir / st["session_id"] / "part.step").is_file()


def test_cli_online_llm_path(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("REVCAD_LLM_BACKEND", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.delenv("REVCAD_LLM_API_KEY", raising=False)
    payload = {
        "revcad": "1.0",
        "action": "ask",
        "message": "Какая толщина стенки в мм?",
        "template": "box",
        "spec": None,
    }
    monkeypatch.setattr(
        LLMClient,
        "complete",
        lambda self, messages: json.dumps(payload, ensure_ascii=False),
    )
    st = _run(
        capsys,
        ["new", "--sessions-dir", str(tmp_path), "--text", "коробка"],
    )
    assert st["status"] == "asking"
    assert st["template"] == "box"
    assert st["question"] == "Какая толщина стенки в мм?"
    assert st["missing"] == ["length_mm", "width_mm", "height_mm"]


def test_cli_subprocess_prints_single_json_object(tmp_path):
    engine_dir = Path(__file__).resolve().parents[1]
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("DEEPSEEK_API_KEY", "REVCAD_LLM_API_KEY")
    }
    env["REVCAD_LLM_BACKEND"] = "none"
    env["PYTHONPATH"] = str(engine_dir)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "revcad_engine.cli",
            "--sessions-dir",
            str(tmp_path),
            "new",
            "--text",
            "уголок 60x25x4 M3",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(engine_dir),
        timeout=120,
    )
    assert proc.returncode == 0
    lines = proc.stdout.splitlines()
    assert len(lines) == 1, proc.stdout
    data = json.loads(lines[0])
    assert data["status"] == "model_ready"
    assert data["template"] == "bracket"
    assert Path(data["artifacts"]["step"]).is_file()


def test_cli_scan_command(capsys, tmp_path, offline):
    path = _box_stl(tmp_path)
    payload = _run(capsys, ["scan", "--file", str(path)])
    assert payload["revcad"] == "1.0"
    assert "error" not in payload
    scan = payload["scan"]
    assert set(scan) == set(ScanReport.model_fields)
    assert scan["format"] == "stl"
    assert scan["unit_assumed"] == "mm"
    assert scan["watertight"] is True
    assert scan["vertices"] > 0 and scan["faces"] > 0
    assert scan["dims_sorted_mm"] == pytest.approx([60.0, 25.0, 4.0], abs=0.05)
    assert scan["volume_cm3"] == pytest.approx(6.0, rel=1e-2)

    small = _box_stl(tmp_path, extents=(6.0, 2.5, 0.4), name="small.stl")
    payload_cm = _run(
        capsys, ["scan", "--file", str(small), "--unit", "cm"]
    )
    assert payload_cm["scan"]["unit_assumed"] == "cm"
    assert payload_cm["scan"]["scale_applied"] == 10.0
    assert payload_cm["scan"]["dims_sorted_mm"] == pytest.approx(
        [60.0, 25.0, 4.0], abs=0.05
    )

    err = _run(capsys, ["scan", "--file", str(tmp_path / "missing.stl")])
    assert err["revcad"] == "1.0"
    assert "error" in err and err["error"]

    bad_unit = _run(capsys, ["scan", "--file", str(path), "--unit", "ft"])
    assert bad_unit["revcad"] == "1.0" and "error" in bad_unit

    no_file = _run(capsys, ["scan"])
    assert no_file["revcad"] == "1.0" and "error" in no_file


def test_cli_new_with_scan_offline_and_persistence(capsys, tmp_path, offline):
    sdir = tmp_path / "sessions"
    scan_path = _box_stl(tmp_path)
    st = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "нужен уголок",
            "--scan",
            str(scan_path),
            "--scan-unit",
            "auto",
        ],
    )
    assert st["status"] == "asking"
    assert st["template"] == "bracket"
    assert st["scan"] is not None
    assert st["scan"]["unit_assumed"] == "mm"
    assert st["scan"]["dims_sorted_mm"] == pytest.approx(
        [60.0, 25.0, 4.0], abs=0.05
    )
    scan_msgs = [
        m
        for m in st["messages"]
        if m["role"] == "assistant" and m["text"].startswith("Загружен скан: ")
    ]
    assert len(scan_msgs) == 1
    assert len(st["messages"]) == 3  # user, scan notice, question
    sid = st["session_id"]
    assert (sdir / sid / "session.json").is_file()

    got = _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", sid])
    assert got == st

    st2 = _run(
        capsys,
        [
            "reply",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--text",
            "60x25x4 M3",
        ],
    )
    assert st2["status"] == "model_ready"
    assert st2["scan"] == st["scan"]

    st3 = _run(
        capsys,
        [
            "set-params",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--params",
            '{"length_mm": 80}',
        ],
    )
    assert st3["status"] == "model_ready"
    assert st3["scan"] == st["scan"]
    got3 = _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", sid])
    assert got3["scan"] == st["scan"]


def test_cli_new_with_bad_scan_returns_error_and_no_session(
    capsys, tmp_path, offline
):
    sdir = tmp_path / "sessions"
    st = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "нужен уголок",
            "--scan",
            str(tmp_path / "missing.stl"),
        ],
    )
    assert st["revcad"] == "1.0"
    assert st["status"] == "error"
    assert st["error"].startswith("Скан:")
    assert st["scan"] is None
    assert not (sdir / st["session_id"]).exists()

    broken = tmp_path / "broken.stl"
    broken.write_text("not a mesh", encoding="utf-8")
    st2 = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "нужен уголок",
            "--scan",
            str(broken),
        ],
    )
    assert st2["status"] == "error"
    assert st2["error"].startswith("Скан:")
    assert not (sdir / st2["session_id"]).exists()

    bad_unit = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "нужен уголок",
            "--scan",
            str(broken),
            "--scan-unit",
            "ft",
        ],
    )
    assert bad_unit["revcad"] == "1.0" and "error" in bad_unit


def test_cli_backends(capsys, tmp_path, offline, monkeypatch):
    payload = _run(capsys, ["backends"])
    assert payload["revcad"] == "1.0"
    ids = [b["id"] for b in payload["backends"]]
    assert ids == [
        "opencode",
        "claude",
        "codex",
        "gemini",
        "copilot",
        "cursor",
        "custom",
    ]
    by_id = {b["id"]: b for b in payload["backends"]}
    assert by_id["opencode"]["available"] is True
    for b in payload["backends"]:
        for key in ("id", "title", "binary", "available", "verified", "description"):
            assert key in b
    assert payload["active"] is None  # offline fixture: REVCAD_LLM_BACKEND=none

    # --sessions-dir accepted after the command as well
    assert _run(capsys, ["backends", "--sessions-dir", str(tmp_path)]) == payload

    monkeypatch.setenv("REVCAD_LLM_BACKEND", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    assert _run(capsys, ["backends"])["active"] == "deepseek"

    monkeypatch.setenv("REVCAD_LLM_BACKEND", "opencode")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(agent_backends, "preset_available", lambda preset: True)
    assert _run(capsys, ["backends"])["active"] == "opencode"

    monkeypatch.setenv("REVCAD_LLM_BACKEND", "auto")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    assert _run(capsys, ["backends"])["active"] == "deepseek"

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("REVCAD_LLM_API_KEY", raising=False)
    assert _run(capsys, ["backends"])["active"] == "opencode"


def test_cli_online_agent_backend_path(capsys, tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("REVCAD_LLM_API_KEY", raising=False)
    monkeypatch.setenv("REVCAD_LLM_BACKEND", "opencode")
    monkeypatch.setattr(
        agent_backends, "preset_available", lambda preset: preset.id == "opencode"
    )
    payload = {
        "revcad": "1.0",
        "action": "ask",
        "message": "Подтвердите ширину 25 мм?",
        "template": "bracket",
        "spec": None,
    }
    monkeypatch.setattr(
        AgentBackendClient,
        "complete",
        lambda self, messages: json.dumps(payload, ensure_ascii=False),
    )
    st = _run(
        capsys, ["new", "--sessions-dir", str(tmp_path), "--text", "нужен уголок"]
    )
    assert st["status"] == "asking"
    assert st["template"] == "bracket"
    assert st["question"] == "Подтвердите ширину 25 мм?"


def test_cli_photo_command(capsys, tmp_path, offline):
    photo = _photo_jpg(tmp_path)
    payload = _run(capsys, ["photo", "--file", str(photo), "--ref", "coin10"])
    assert payload["revcad"] == "1.0"
    assert "error" not in payload
    rep = payload["photo"]
    assert set(rep) == set(PhotoReport.model_fields)
    assert rep["reference"]["type"] == "coin10"
    assert rep["reference"]["found"] is True
    assert rep["reference"]["known_mm"] == 22.0
    assert rep["mm_per_px"] == pytest.approx(0.2, rel=0.06)
    assert rep["object"]["found"] is True
    assert rep["object"]["dims_mm"] == pytest.approx([60.0, 25.0], rel=0.06)
    assert rep["notes"]

    auto = _run(capsys, ["photo", "--file", str(photo)])
    assert auto["photo"]["reference"]["type"] == "coin"
    assert auto["photo"]["reference"]["found"] is True
    assert auto["photo"]["mm_per_px"] is None
    assert auto["photo"]["object"]["found"] is True
    assert auto["photo"]["object"]["dims_mm"] is None

    err = _run(capsys, ["photo", "--file", str(tmp_path / "missing.jpg")])
    assert err["revcad"] == "1.0" and "error" in err and err["error"]

    broken = tmp_path / "broken.jpg"
    broken.write_text("not an image", encoding="utf-8")
    err2 = _run(capsys, ["photo", "--file", str(broken), "--ref", "coin10"])
    assert err2["revcad"] == "1.0" and "error" in err2

    bad_ref = _run(capsys, ["photo", "--file", str(photo), "--ref", "ruler"])
    assert bad_ref["revcad"] == "1.0" and "error" in bad_ref

    no_file = _run(capsys, ["photo"])
    assert no_file["revcad"] == "1.0" and "error" in no_file


def test_cli_new_with_photo_offline_and_persistence(capsys, tmp_path, offline):
    sdir = tmp_path / "sessions"
    photo = _photo_jpg(tmp_path)
    st = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "нужен уголок",
            "--photo",
            str(photo),
            "--photo-ref",
            "coin10",
        ],
    )
    assert st["status"] == "asking"
    assert st["template"] == "bracket"
    assert st["photo"] is not None
    assert st["photo"]["reference"]["type"] == "coin10"
    assert st["photo"]["object"]["dims_mm"] == pytest.approx(
        [60.0, 25.0], rel=0.06
    )
    photo_msgs = [
        m
        for m in st["messages"]
        if m["role"] == "assistant" and m["text"].startswith("Загружено фото: ")
    ]
    assert len(photo_msgs) == 1
    assert len(st["messages"]) == 3  # user, photo notice, question
    sid = st["session_id"]
    saved = json.loads((sdir / sid / "session.json").read_text(encoding="utf-8"))
    assert saved["photo"]["reference"]["type"] == "coin10"

    got = _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", sid])
    assert got == st

    st2 = _run(
        capsys,
        [
            "reply",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--text",
            "60x25x4 M3",
        ],
    )
    assert st2["status"] == "model_ready"
    assert st2["photo"] == st["photo"]

    st3 = _run(
        capsys,
        [
            "set-params",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--params",
            '{"length_mm": 80}',
        ],
    )
    assert st3["status"] == "model_ready"
    assert st3["photo"] == st["photo"]
    got3 = _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", sid])
    assert got3["photo"] == st["photo"]


def test_cli_new_with_bad_photo_returns_error_and_no_session(
    capsys, tmp_path, offline
):
    sdir = tmp_path / "sessions"
    st = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "нужен уголок",
            "--photo",
            str(tmp_path / "missing.jpg"),
        ],
    )
    assert st["revcad"] == "1.0"
    assert st["status"] == "error"
    assert st["error"].startswith("Фото:")
    assert st["photo"] is None
    assert not (sdir / st["session_id"]).exists()

    broken = tmp_path / "broken.jpg"
    broken.write_text("not an image", encoding="utf-8")
    st2 = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "нужен уголок",
            "--photo",
            str(broken),
            "--photo-ref",
            "coin10",
        ],
    )
    assert st2["status"] == "error"
    assert st2["error"].startswith("Фото:")
    assert not (sdir / st2["session_id"]).exists()

    bad_ref = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "нужен уголок",
            "--photo",
            str(broken),
            "--photo-ref",
            "ruler",
        ],
    )
    assert bad_ref["revcad"] == "1.0" and "error" in bad_ref


def test_cli_new_with_scan_and_photo_combination(capsys, tmp_path, offline):
    sdir = tmp_path / "sessions"
    scan = _box_stl(tmp_path)
    photo = _photo_jpg(tmp_path)
    st = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "нужен уголок",
            "--scan",
            str(scan),
            "--photo",
            str(photo),
            "--photo-ref",
            "coin10",
        ],
    )
    assert st["status"] == "asking"
    assert st["template"] == "bracket"
    assert st["scan"] is not None and st["photo"] is not None
    assert st["scan"]["dims_sorted_mm"] == pytest.approx(
        [60.0, 25.0, 4.0], abs=0.05
    )
    assert st["photo"]["object"]["dims_mm"] == pytest.approx(
        [60.0, 25.0], rel=0.06
    )
    assistant_texts = [
        m["text"] for m in st["messages"] if m["role"] == "assistant"
    ]
    assert any(t.startswith("Загружен скан: ") for t in assistant_texts)
    assert any(t.startswith("Загружено фото: ") for t in assistant_texts)
    assert len(st["messages"]) == 4  # user, scan notice, photo notice, question
    sid = st["session_id"]

    got = _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", sid])
    assert got["scan"] == st["scan"]
    assert got["photo"] == st["photo"]

    st2 = _run(
        capsys,
        [
            "reply",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--text",
            "60x25x4 M3",
        ],
    )
    assert st2["status"] == "model_ready"
    assert st2["scan"] == st["scan"]
    assert st2["photo"] == st["photo"]

    st3 = _run(
        capsys,
        [
            "set-params",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--params",
            '{"length_mm": 80}',
        ],
    )
    assert st3["status"] == "model_ready"
    assert st3["scan"] == st["scan"]
    assert st3["photo"] == st["photo"]


def test_cli_reference_command(capsys, offline, tmp_path):
    payload = _run(capsys, ["reference", "--query", "подшипник 608"])
    assert payload["revcad"] == "1.0"
    assert payload["query"] == "подшипник 608"
    entries = payload["entries"]
    assert entries
    assert entries[0]["id"] == "bearings"
    assert entries[0]["data"]["608"] == {
        "id_mm": 8,
        "od_mm": 22,
        "width_mm": 7,
    }
    for key in ("id", "title", "brief", "data", "source", "note", "score"):
        assert key in entries[0]
    assert entries[0]["source"]
    assert "608 8×22×7" in entries[0]["brief"]

    one = _run(
        capsys, ["reference", "--query", "подшипник 608", "--limit", "1"]
    )
    assert len(one["entries"]) == 1
    assert one["entries"][0]["id"] == "bearings"

    default = _run(capsys, ["reference", "--query", "m3"])
    assert 1 <= len(default["entries"]) <= 5

    empty = _run(capsys, ["reference", "--query", "qwertyuiop zxcvbnm"])
    assert empty["revcad"] == "1.0"
    assert empty["entries"] == []

    missing_query = _run(capsys, ["reference"])
    assert missing_query["revcad"] == "1.0"
    assert "error" in missing_query

    # --sessions-dir is accepted for reference too
    with_dir = _run(
        capsys,
        [
            "reference",
            "--query",
            "подшипник 608",
            "--sessions-dir",
            str(tmp_path),
        ],
    )
    assert with_dir["entries"][0]["id"] == "bearings"


def test_cli_research_cycle(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("REVCAD_LLM_BACKEND", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.delenv("REVCAD_LLM_API_KEY", raising=False)
    research = {
        "revcad": "1.0",
        "action": "research",
        "message": "Уточню размеры подшипника 608",
        "template": "bushing",
        "query": "608 bearing dimensions",
        "spec": None,
    }
    build = {
        "revcad": "1.0",
        "action": "build",
        "message": "Готово.",
        "template": "bushing",
        "spec": {
            "spec_version": "1.0",
            "template": "bushing",
            "units": "mm",
            "params": {
                "outer_diameter_mm": 22,
                "inner_diameter_mm": 8,
                "length_mm": 7,
            },
            "assumptions": ["608 → 8×22×7 мм (каталог подшипников)"],
        },
    }
    calls = []
    responses = [research, build]

    def fake_complete(self, messages):
        calls.append(messages)
        return json.dumps(responses.pop(0), ensure_ascii=False)

    monkeypatch.setattr(LLMClient, "complete", fake_complete)
    searched = []

    def fake_search(query, limit=5):
        searched.append((query, limit))
        return [
            {
                "title": "608 bearing",
                "url": "https://example.test/608",
                "snippet": "8 × 22 × 7 мм",
            }
        ]

    monkeypatch.setattr(websearch, "search_web", fake_search)
    st = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(tmp_path),
            "--text",
            "нужен корпус подшипника 608",
        ],
    )
    assert st["status"] == "model_ready"
    assert st["template"] == "bushing"
    assert len(calls) == 2
    assert searched == [("608 bearing dimensions", 5)]
    assistant_texts = [
        m["text"] for m in st["messages"] if m["role"] == "assistant"
    ]
    assert assistant_texts == ["Готово."]


def test_cli_clear_command(capsys, tmp_path, offline):
    sdir = tmp_path / "sessions"
    st = _run(
        capsys, ["new", "--sessions-dir", str(sdir), "--text", "нужен уголок"]
    )
    sid = st["session_id"]
    assert st["status"] == "asking"
    assert st["messages"]
    question = st["question"]

    cleared = _run(
        capsys, ["clear", "--sessions-dir", str(sdir), "--session-id", sid]
    )
    assert cleared["status"] == "asking"
    assert cleared["messages"] == []
    assert cleared["question"] == question
    assert cleared["template"] == "bracket"
    assert cleared["missing"] == st["missing"]
    assert cleared["params"] == st["params"]
    assert cleared["error"] is None
    saved = json.loads((sdir / sid / "session.json").read_text(encoding="utf-8"))
    assert saved["messages"] == []
    assert saved["_llm_messages"] == []
    got = _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", sid])
    assert got == cleared

    full = _run(
        capsys,
        ["new", "--sessions-dir", str(sdir), "--text", "уголок 60x25x4 M3"],
    )
    sid2 = full["session_id"]
    assert full["status"] == "model_ready"
    cleared2 = _run(
        capsys,
        ["--sessions-dir", str(sdir), "clear", "--session-id", sid2],
    )
    assert cleared2["status"] == "model_ready"
    assert cleared2["messages"] == []
    assert cleared2["question"] is None
    assert cleared2["template"] == full["template"]
    assert cleared2["params"] == full["params"]
    assert cleared2["assumptions"] == full["assumptions"]
    assert cleared2["spec"] == full["spec"]
    assert cleared2["artifacts"] == full["artifacts"]
    assert cleared2["volume_cm3"] == full["volume_cm3"]
    assert cleared2["mass_g"] == full["mass_g"]
    assert cleared2["checks"] == full["checks"]
    assert (
        _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", sid2])
        == cleared2
    )

    err = _run(
        capsys, ["clear", "--sessions-dir", str(sdir), "--session-id", "nope"]
    )
    assert err["revcad"] == "1.0"
    assert err["status"] == "error"
    assert err["session_id"] == "nope"
    assert err["error"]
    assert err["messages"] == []

    missing_id = _run(capsys, ["clear", "--sessions-dir", str(sdir)])
    assert missing_id["revcad"] == "1.0"
    assert "error" in missing_id


def test_cli_drawing_command_via_fake_vision(
    capsys, tmp_path, offline, monkeypatch
):
    monkeypatch.delenv("REVCAD_VISION_MODEL", raising=False)
    client = _FakeVisionClient(
        reply=json.dumps(DRAWING_REPLY, ensure_ascii=False)
    )
    _install_vision(monkeypatch, client)
    png = _drawing_png(tmp_path)

    payload = _run(
        capsys,
        [
            "drawing",
            "--file",
            str(png),
            "--model",
            "opencode-go/gemini-4-argon",
        ],
    )
    assert payload["revcad"] == "1.0"
    assert "error" not in payload
    rep = payload["drawing"]
    assert set(rep) == set(DrawingReport.model_fields)
    assert rep["analyzed"] is True
    assert rep["template"] == "adapter_plate"
    assert rep["params"]["length_mm"] == 80.0
    assert rep["params"]["width_mm"] == 60.0
    assert rep["params"]["thickness_mm"] == 6.0
    assert rep["params"]["hole_diameter_mm"] == 4.5
    assert rep["params"]["hole_spacing_x_mm"] == 64.0
    assert rep["params"]["hole_spacing_y_mm"] == 44.0
    assert rep["params"]["corner_radius_mm"] == 0
    assert "80x60x6" in rep["found_dimensions"]
    assert rep["summary"]
    assert rep["backend"] == "opencode"
    assert rep["model"] == "opencode-go/gemini-4-argon"
    assert client.calls[0]["files"] == [str(png)]
    assert client.calls[0]["model"] == "opencode-go/gemini-4-argon"

    monkeypatch.setenv("REVCAD_VISION_MODEL", "opencode-go/gemini-4-argon")
    client.calls.clear()
    payload2 = _run(capsys, ["drawing", "--file", str(png)])
    assert payload2["drawing"]["analyzed"] is True
    assert client.calls[0]["model"] == "opencode-go/gemini-4-argon"

    err = _run(capsys, ["drawing", "--file", str(tmp_path / "missing.png")])
    assert err["revcad"] == "1.0"
    assert "error" in err and err["error"]

    pdf = tmp_path / "d.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    err2 = _run(capsys, ["drawing", "--file", str(pdf)])
    assert err2["revcad"] == "1.0"
    assert "PDF" in err2["error"]

    bad = _run(capsys, ["drawing"])
    assert bad["revcad"] == "1.0" and "error" in bad


def test_cli_new_with_drawing_offline_builds_immediately(
    capsys, tmp_path, offline, monkeypatch
):
    _install_vision(
        monkeypatch,
        _FakeVisionClient(reply=json.dumps(DRAWING_REPLY, ensure_ascii=False)),
    )
    png = _drawing_png(tmp_path)
    sdir = tmp_path / "sessions"
    st = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "сделай по чертежу",
            "--drawing",
            str(png),
        ],
    )
    assert st["status"] == "model_ready"
    assert st["template"] == "adapter_plate"
    assert st["drawing"] is not None
    assert st["drawing"]["analyzed"] is True
    assert st["drawing"]["params"]["length_mm"] == 80.0
    assert st["params"]["length_mm"] == 80.0
    assert st["params"]["corner_radius_mm"] == 0
    assert st["spec"]["template"] == "adapter_plate"
    assert st["spec"]["params"]["corner_radius_mm"] == 0
    assert st["artifacts"] is not None
    assert Path(st["artifacts"]["step"]).is_file()
    assert st["volume_cm3"] is not None and st["volume_cm3"] > 0
    assistant_texts = [
        m["text"] for m in st["messages"] if m["role"] == "assistant"
    ]
    assert any(t.startswith("Загружен чертёж: ") for t in assistant_texts)
    assert any("по чертежу" in a for a in st["assumptions"])

    sid = st["session_id"]
    saved = json.loads((sdir / sid / "session.json").read_text(encoding="utf-8"))
    assert saved["drawing"]["template"] == "adapter_plate"
    got = _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", sid])
    assert got["drawing"] == st["drawing"]

    cleared = _run(
        capsys, ["clear", "--sessions-dir", str(sdir), "--session-id", sid]
    )
    assert cleared["status"] == "model_ready"
    assert cleared["messages"] == []
    assert cleared["drawing"] == st["drawing"]
    assert cleared["artifacts"] == st["artifacts"]

    st2 = _run(
        capsys,
        [
            "reply",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--text",
            "length 90",
        ],
    )
    assert st2["status"] == "model_ready"
    assert st2["drawing"] == st["drawing"]
    assert st2["spec"]["params"]["length_mm"] == 90.0


def test_cli_new_with_drawing_not_analyzed_keeps_normal_session(
    capsys, tmp_path, offline, monkeypatch
):
    _install_vision(monkeypatch, _FakeVisionClient(reply=None, configured=False))
    png = _drawing_png(tmp_path)
    sdir = tmp_path / "sessions"
    st = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "нужен уголок",
            "--drawing",
            str(png),
        ],
    )
    assert st["status"] == "asking"
    assert st["template"] == "bracket"
    assert st["question"] == question_for("bracket", "length_mm")
    assert st["drawing"] is not None
    assert st["drawing"]["analyzed"] is False
    assert any(
        m["role"] == "assistant" and m["text"].startswith("Загружен чертёж: ")
        for m in st["messages"]
    )
    sid = st["session_id"]
    got = _run(capsys, ["get", "--sessions-dir", str(sdir), "--session-id", sid])
    assert got["drawing"] == st["drawing"]
    st2 = _run(
        capsys,
        [
            "reply",
            "--sessions-dir",
            str(sdir),
            "--session-id",
            sid,
            "--text",
            "60x25x4 M3",
        ],
    )
    assert st2["status"] == "model_ready"
    assert st2["drawing"] == st["drawing"]


def test_cli_new_with_missing_drawing_returns_error_without_session(
    capsys, tmp_path, offline
):
    sdir = tmp_path / "sessions"
    st = _run(
        capsys,
        [
            "new",
            "--sessions-dir",
            str(sdir),
            "--text",
            "сделай по чертежу",
            "--drawing",
            str(tmp_path / "missing.png"),
        ],
    )
    assert st["revcad"] == "1.0"
    assert st["status"] == "error"
    assert st["error"].startswith("Чертёж:")
    assert st["drawing"] is None
    assert st["messages"] == []
    assert not (sdir / st["session_id"]).exists()
