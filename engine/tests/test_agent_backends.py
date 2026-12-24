import json
import os
import stat
from pathlib import Path

import pytest

from revcad_engine import agent_backends as ab
from revcad_engine.agent_backends import (
    AgentBackendClient,
    AgentBackendError,
    available_backends,
    build_prompt,
    parse_claude_json,
    parse_gemini_json,
    parse_opencode_json,
    parse_text,
    resolve_backend,
    run_agent_backend,
)

OPENCODE_EVENTS = "\n".join(
    [
        json.dumps({"type": "step_start", "sessionID": "ses_1"}),
        json.dumps({"type": "text", "part": {"type": "text", "text": '{"revcad":'}}),
        json.dumps({"type": "text", "part": {"type": "text", "text": '"1.0","action":"ask","message":"Диаметр?"}'}}),
        json.dumps({"type": "step_finish", "part": {"reason": "stop"}}),
    ]
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (
        "REVCAD_LLM_BACKEND",
        "REVCAD_AGENT_MODEL",
        "REVCAD_AGENT_CMD",
        "REVCAD_AGENT_PARSER",
        "REVCAD_AGENT_TIMEOUT",
        "REVCAD_AGENT_CWD",
    ):
        monkeypatch.delenv(name, raising=False)


# -- parsers ---------------------------------------------------------------

def test_parse_opencode_json_collects_text_parts():
    text = parse_opencode_json(OPENCODE_EVENTS)
    assert text.startswith('{"revcad":')
    assert '"action":"ask"' in text


def test_parse_opencode_json_error_event_without_text():
    events = json.dumps({"type": "error", "error": {"message": "quota exceeded"}})
    with pytest.raises(AgentBackendError, match="quota"):
        parse_opencode_json(events)


def test_parse_opencode_json_plain_text_fallback():
    assert parse_opencode_json("plain answer") == "plain answer"


def test_parse_opencode_json_empty_raises():
    with pytest.raises(AgentBackendError):
        parse_opencode_json("")


def test_parse_claude_json_result():
    out = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "{\"a\":1}"})
    assert parse_claude_json(out) == '{"a":1}'


def test_parse_claude_json_error_flag():
    out = json.dumps({"type": "result", "is_error": True, "result": "invalid api key"})
    with pytest.raises(AgentBackendError, match="invalid api key"):
        parse_claude_json(out)


def test_parse_gemini_json_response():
    assert parse_gemini_json(json.dumps({"response": "hello"})) == "hello"
    assert parse_gemini_json("raw text") == "raw text"


def test_parse_text_empty_raises():
    with pytest.raises(AgentBackendError):
        parse_text("   ")


# -- presets / argv --------------------------------------------------------

def test_all_presets_registered_and_described():
    data = available_backends()
    ids = [b["id"] for b in data]
    assert ids == ["opencode", "claude", "codex", "gemini", "copilot", "cursor", "custom"]
    by_id = {b["id"]: b for b in data}
    assert by_id["opencode"]["verified"] is True
    assert by_id["opencode"]["available"] is True  # installed on the dev machine


def test_opencode_argv_and_model():
    argv, stdin_prompt = ab.PRESETS["opencode"].argv("привет", None)
    assert argv[:3] == ["opencode", "run", "--standalone"]
    assert argv[-1] == "привет" and "-m" not in argv and stdin_prompt is None
    argv, _ = ab.PRESETS["opencode"].argv("привет", "opencode-go/deepseek-v4.1-flash")
    assert argv[-3:] == ["-m", "opencode-go/deepseek-v4.1-flash", "привет"]


def test_claude_argv_and_model():
    argv, _ = ab.PRESETS["claude"].argv("p", None)
    assert argv == ["claude", "-p", "p", "--output-format", "json"]
    argv, _ = ab.PRESETS["claude"].argv("p", "sonnet")
    assert "--model" in argv and "sonnet" in argv


def test_opencode_argv_with_files():
    argv, stdin_prompt = ab.PRESETS["opencode"].argv(
        "p", "m", ("/tmp/a.png", "/tmp/b.jpg")
    )
    assert argv.count("--file") == 2
    first = argv.index("--file")
    assert argv[first : first + 2] == ["--file", "/tmp/a.png"]
    assert argv[-1] == "p"
    assert stdin_prompt is None


def test_claude_argv_with_files_note():
    argv, _ = ab.PRESETS["claude"].argv("p", None, ("/tmp/a.png",))
    assert "/tmp/a.png" in argv[2]


def test_complete_passes_files_and_model(monkeypatch, tmp_path):
    captured = {}

    class FakeProc:
        returncode = 0
        stdout = OPENCODE_EVENTS
        stderr = ""

    def fake_run(argv, **kw):
        captured["argv"] = argv
        return FakeProc()

    monkeypatch.setattr(ab, "_which", lambda b: "/opt/opencode")
    monkeypatch.setattr(ab.subprocess, "run", fake_run)
    monkeypatch.setenv("REVCAD_AGENT_CWD", str(tmp_path))
    client = AgentBackendClient("opencode")
    text = client.complete(
        [{"role": "user", "content": "hi"}],
        files=["/tmp/drawing.png"],
        model="opencode-go/gemini-4-argon",
    )
    assert text.startswith('{"revcad":')
    argv = captured["argv"]
    assert argv[0] == "/opt/opencode"
    assert argv[argv.index("-m") + 1] == "opencode-go/gemini-4-argon"
    assert argv[argv.index("--file") + 1] == "/tmp/drawing.png"


def test_custom_argv_prompt_placeholder():
    os.environ["REVCAD_AGENT_CMD"] = "mycli --json --prompt {prompt}"
    argv, stdin_prompt = ab.PRESETS["custom"].argv("hello world", None)
    assert argv == ["mycli", "--json", "--prompt", "hello world"]
    assert stdin_prompt is None


def test_custom_argv_prompt_via_stdin():
    os.environ["REVCAD_AGENT_CMD"] = "mycli --stdin"
    argv, stdin_prompt = ab.PRESETS["custom"].argv("hello", None)
    assert argv == ["mycli", "--stdin"] and stdin_prompt == "hello"


# -- resolution ------------------------------------------------------------

def test_resolve_none_disables(monkeypatch):
    monkeypatch.setenv("REVCAD_LLM_BACKEND", "none")
    assert resolve_backend() is None


def test_resolve_auto_finds_opencode(monkeypatch):
    monkeypatch.setattr(ab, "_which", lambda b: "/usr/bin/" + b if b == "opencode" else None)
    preset = resolve_backend()
    assert preset is not None and preset.id == "opencode"


def test_resolve_auto_order_prefers_claude_when_only_claude(monkeypatch):
    monkeypatch.setattr(ab, "_which", lambda b: "/usr/bin/" + b if b == "claude" else None)
    preset = resolve_backend("auto")
    assert preset is not None and preset.id == "claude"


def test_resolve_explicit_missing_backend_returns_none(monkeypatch):
    monkeypatch.setattr(ab, "_which", lambda b: None)
    assert resolve_backend("claude") is None
    assert resolve_backend("nope") is None


def test_custom_backend_is_auto_when_command_set(monkeypatch):
    monkeypatch.setattr(ab, "_which", lambda b: None)
    monkeypatch.setenv("REVCAD_AGENT_CMD", "echo hi")
    preset = resolve_backend("auto")
    assert preset is not None and preset.id == "custom"


# -- prompt flattening -----------------------------------------------------

def test_build_prompt_contains_roles_and_final_instruction():
    prompt = build_prompt(
        [
            {"role": "system", "content": "SYS"},
            {"role": "user", "content": "USER1"},
            {"role": "assistant", "content": '{"action":"ask"}'},
            {"role": "user", "content": "USER2"},
        ]
    )
    assert "SYS" in prompt and "USER1" in prompt and "USER2" in prompt
    assert '{"action":"ask"}' in prompt
    assert "ТОЛЬКО одним JSON-объектом LLMResponse" in prompt


# -- end-to-end with a fake CLI -------------------------------------------

def _make_fake_cli(tmp_path, body: str, name: str = "opencode") -> str:
    path = tmp_path / name
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


def test_agent_client_runs_fake_opencode_cli(tmp_path, monkeypatch):
    _make_fake_cli(
        tmp_path,
        "cat <<'EOF'\n"
        + OPENCODE_EVENTS
        + "\nEOF",
    )
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ.get('PATH', '')}")
    monkeypatch.setenv("REVCAD_AGENT_CWD", str(tmp_path / "cwd"))
    client = AgentBackendClient("opencode")
    assert client.is_configured() is True
    text = client.complete(
        [{"role": "system", "content": "S"}, {"role": "user", "content": "U"}]
    )
    assert text.startswith('{"revcad":')
    assert (tmp_path / "cwd").is_dir()


def test_run_agent_backend_reports_nonzero_exit(tmp_path, monkeypatch):
    _make_fake_cli(tmp_path, "echo 'boom' >&2; exit 3")
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ.get('PATH', '')}")
    monkeypatch.setenv("REVCAD_AGENT_CWD", str(tmp_path))
    with pytest.raises(AgentBackendError, match="кодом 3"):
        run_agent_backend("opencode", "hi", timeout=30)


def test_run_agent_backend_timeout(tmp_path, monkeypatch):
    _make_fake_cli(tmp_path, "sleep 5")
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ.get('PATH', '')}")
    monkeypatch.setenv("REVCAD_AGENT_CWD", str(tmp_path))
    with pytest.raises(AgentBackendError, match="таймаут"):
        run_agent_backend("opencode", "hi", timeout=0.5)


def test_agent_client_not_configured_when_no_cli(monkeypatch):
    monkeypatch.setattr(ab, "_which", lambda b: None)
    client = AgentBackendClient("auto")
    assert client.is_configured() is False
    with pytest.raises(AgentBackendError):
        client.complete([{"role": "user", "content": "x"}])


def test_which_falls_back_to_extra_dirs(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "revcad-test-cli"
    exe.write_text("#!/bin/sh\necho ok\n")
    exe.chmod(0o755)
    monkeypatch.setattr(ab, "EXTRA_BIN_DIRS", (str(bin_dir),))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert ab._which("revcad-test-cli") == str(exe)
    assert ab._which("definitely-missing-cli-xyz") is None


def test_auto_finds_opencode_with_minimal_gui_path(monkeypatch):
    """Simulates a Finder-launched app: PATH has no ~/.opencode/bin."""
    monkeypatch.setenv("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    if not (Path.home() / ".opencode/bin/opencode").exists():
        pytest.skip("opencode is not installed in ~/.opencode/bin")
    preset = resolve_backend("auto")
    assert preset is not None and preset.id == "opencode"


def test_run_agent_backend_resolves_absolute_binary_and_env(monkeypatch, tmp_path):
    captured = {}

    class FakeProc:
        returncode = 0
        stdout = OPENCODE_EVENTS
        stderr = ""

    def fake_run(argv, **kw):
        captured["argv"] = argv
        captured["env"] = kw.get("env")
        return FakeProc()

    monkeypatch.setattr(ab, "_which", lambda b: "/Users/x/.opencode/bin/opencode")
    monkeypatch.setattr(ab.subprocess, "run", fake_run)
    monkeypatch.setenv("REVCAD_AGENT_CWD", str(tmp_path))
    out = ab.run_agent_backend("opencode", "hi", timeout=5)
    assert out.startswith('{"revcad":')
    assert captured["argv"][0] == "/Users/x/.opencode/bin/opencode"
    assert captured["argv"][1:3] == ["run", "--standalone"]
    assert "/opt/homebrew/bin" in captured["env"]["PATH"]
    assert ".opencode/bin" in captured["env"]["PATH"]
