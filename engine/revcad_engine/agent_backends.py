"""Subscription-backed LLM backends: use an AI CLI the user already pays for.

Instead of a raw API key, RevCAD can drive a headless run of an installed
coding-agent CLI (OpenCode, Claude Code, Codex CLI, Gemini CLI, Copilot CLI,
Cursor CLI or any custom command). The agent receives a flattened prompt
(system + dialogue) and must reply with a single JSON LLMResponse
(see docs/contract.md).

Environment:
  REVCAD_LLM_BACKEND    auto | opencode | claude | codex | gemini | copilot |
                        cursor | custom | none   (default: auto)
  REVCAD_AGENT_MODEL    optional model override passed to the CLI
  REVCAD_AGENT_CMD      custom command template ("{prompt}" placeholder, else stdin)
  REVCAD_AGENT_PARSER   custom output parser: text | opencode_json | claude_json | gemini_json
  REVCAD_AGENT_TIMEOUT  timeout in seconds (default 240)
  REVCAD_AGENT_CWD      working directory for the CLI (default: Application Support/RevCAD/agent-cwd)

`opencode` is verified live (v2.6.7: `run --format json` emits JSONL events
with `type: "text"` parts). Other presets are best-effort and marked
verified=False until checked on a machine where the CLI is installed; any of
them can be replaced via REVCAD_AGENT_CMD + REVCAD_LLM_BACKEND=custom.

Never writes to stdout: stdout is reserved for the CLI JSON protocol.
"""
from __future__ import annotations

import json
import logging
import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("revcad_engine.agent_backends")

DEFAULT_TIMEOUT_S = 240.0
BACKEND_ORDER = ("opencode", "claude", "codex", "gemini", "copilot", "cursor", "custom")


class AgentBackendError(RuntimeError):
    """Raised when a CLI backend is missing, fails or returns no usable text."""


# --------------------------------------------------------------------------
# Parsers: turn CLI stdout into the assistant text
# --------------------------------------------------------------------------

def parse_text(stdout: str) -> str:
    text = (stdout or "").strip()
    if not text:
        raise AgentBackendError("CLI-агент вернул пустой ответ.")
    return text


def parse_opencode_json(stdout: str) -> str:
    """Parse `opencode run --format json` output (JSONL events)."""
    parts: list[str] = []
    errors: list[str] = []
    saw_json = False
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        saw_json = True
        etype = event.get("type")
        if etype == "text":
            part = event.get("part") or {}
            text = part.get("text")
            if isinstance(text, str) and text:
                parts.append(text)
        elif etype in ("error", "session.error", "step_failed"):
            detail = event.get("error") or event.get("message") or event
            errors.append(json.dumps(detail, ensure_ascii=False)[:240])
    if parts:
        return "\n".join(parts).strip()
    if errors:
        raise AgentBackendError("OpenCode вернул ошибку: " + "; ".join(errors[:2]))
    if not saw_json and stdout.strip():
        return stdout.strip()
    raise AgentBackendError("OpenCode не вернул текст ответа.")


def parse_claude_json(stdout: str) -> str:
    """Parse `claude -p ... --output-format json` (also matches cursor-agent)."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise AgentBackendError(f"Не удалось разобрать JSON ответа CLI: {exc}") from exc
    if isinstance(data, dict):
        if data.get("is_error"):
            raise AgentBackendError(
                "CLI-агент вернул ошибку: "
                + str(data.get("result") or data.get("error") or "unknown")[:300]
            )
        for key in ("result", "response", "text"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    raise AgentBackendError("CLI-агент вернул JSON без текста ответа.")


def parse_gemini_json(stdout: str) -> str:
    """Parse `gemini -p ... --output-format json` (best-effort)."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return parse_text(stdout)
    if isinstance(data, dict):
        for key in ("response", "result", "text", "output"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        err = data.get("error")
        if err:
            raise AgentBackendError(f"CLI-агент вернул ошибку: {str(err)[:300]}")
    raise AgentBackendError("CLI-агент вернул JSON без текста ответа.")


PARSERS: dict[str, Callable[[str], str]] = {
    "text": parse_text,
    "opencode_json": parse_opencode_json,
    "claude_json": parse_claude_json,
    "gemini_json": parse_gemini_json,
}


# --------------------------------------------------------------------------
# Presets: argv builders per CLI
# --------------------------------------------------------------------------

def _with_files_note(prompt: str, files: tuple[str, ...]) -> str:
    """For CLIs without a file-attach flag: list the files in the prompt text."""
    if not files:
        return prompt
    return prompt + "\n\n(Файлы для анализа: " + ", ".join(str(f) for f in files) + ")"


def _opencode_argv(
    prompt: str, model: str | None, files: tuple[str, ...] = ()
) -> tuple[list[str], str | None]:
    argv = ["opencode", "run", "--standalone", "--archived", "--format", "json"]
    if model:
        argv += ["-m", model]
    for f in files:
        argv += ["--file", str(f)]
    argv.append(prompt)
    return argv, None


def _claude_argv(prompt: str, model: str | None, files: tuple[str, ...] = ()) -> tuple[list[str], str | None]:
    argv = ["claude", "-p", _with_files_note(prompt, files), "--output-format", "json"]
    if model:
        argv += ["--model", model]
    return argv, None


def _codex_argv(prompt: str, model: str | None, files: tuple[str, ...] = ()) -> tuple[list[str], str | None]:
    argv = ["codex", "exec", "--skip-git-repo-check"]
    if model:
        argv += ["--model", model]
    argv.append(_with_files_note(prompt, files))
    return argv, None


def _gemini_argv(prompt: str, model: str | None, files: tuple[str, ...] = ()) -> tuple[list[str], str | None]:
    argv = ["gemini", "-p", _with_files_note(prompt, files), "--output-format", "json"]
    if model:
        argv += ["--model", model]
    return argv, None


def _copilot_argv(prompt: str, model: str | None, files: tuple[str, ...] = ()) -> tuple[list[str], str | None]:
    argv = ["copilot", "-p", _with_files_note(prompt, files)]
    if model:
        argv += ["--model", model]
    return argv, None


def _cursor_argv(prompt: str, model: str | None, files: tuple[str, ...] = ()) -> tuple[list[str], str | None]:
    argv = ["cursor-agent", "-p", _with_files_note(prompt, files), "--output-format", "json"]
    if model:
        argv += ["--model", model]
    return argv, None


def _custom_argv(prompt: str, model: str | None, files: tuple[str, ...] = ()) -> tuple[list[str], str | None]:
    template = os.environ.get("REVCAD_AGENT_CMD", "").strip()
    if not template:
        raise AgentBackendError(
            "REVCAD_AGENT_CMD не задан: укажите команду CLI с {prompt}."
        )
    prompt = _with_files_note(prompt, files)
    tokens = shlex.split(template)
    if any("{prompt}" in token for token in tokens):
        argv = [token.replace("{prompt}", prompt) for token in tokens]
        return argv, None
    argv = list(tokens)
    if model:
        argv += ["--model", model]
    return argv, prompt


@dataclass(frozen=True)
class BackendPreset:
    id: str
    title: str
    binary: str
    verified: bool
    description: str
    argv: Callable[[str, str | None, tuple[str, ...]], tuple[list[str], str | None]]
    parser: str


PRESETS: dict[str, BackendPreset] = {
    p.id: p
    for p in (
        BackendPreset(
            id="opencode",
            title="OpenCode",
            binary="opencode",
            verified=True,
            description="opencode run --format json (любая модель из настроенного OpenCode: подписка opencode-go, свои провайдеры, локальные модели)",
            argv=_opencode_argv,
            parser="opencode_json",
        ),
        BackendPreset(
            id="claude",
            title="Claude Code",
            binary="claude",
            verified=False,
            description="claude -p --output-format json (подписка Claude Pro/Max или API-ключ Anthropic)",
            argv=_claude_argv,
            parser="claude_json",
        ),
        BackendPreset(
            id="codex",
            title="Codex CLI",
            binary="codex",
            verified=False,
            description="codex exec (подписка ChatGPT Plus/Pro)",
            argv=_codex_argv,
            parser="text",
        ),
        BackendPreset(
            id="gemini",
            title="Gemini CLI",
            binary="gemini",
            verified=False,
            description="gemini -p --output-format json (аккаунт Google / Gemini)",
            argv=_gemini_argv,
            parser="gemini_json",
        ),
        BackendPreset(
            id="copilot",
            title="GitHub Copilot CLI",
            binary="copilot",
            verified=False,
            description="copilot -p (подписка GitHub Copilot)",
            argv=_copilot_argv,
            parser="text",
        ),
        BackendPreset(
            id="cursor",
            title="Cursor CLI",
            binary="cursor-agent",
            verified=False,
            description="cursor-agent -p --output-format json (подписка Cursor)",
            argv=_cursor_argv,
            parser="claude_json",
        ),
        BackendPreset(
            id="custom",
            title="Свой CLI (REVCAD_AGENT_CMD)",
            binary="",
            verified=True,
            description='Любая команда: REVCAD_AGENT_CMD="mycli --json {prompt}", парсер — REVCAD_AGENT_PARSER',
            argv=_custom_argv,
            parser="text",
        ),
    )
}


# --------------------------------------------------------------------------
# Availability / resolution
# --------------------------------------------------------------------------

def _clean(value: str | None) -> str:
    return value.strip() if isinstance(value, str) else ""


# GUI apps on macOS get a minimal PATH (/usr/bin:/bin:/usr/sbin:/sbin), so
# tools installed to ~/.opencode/bin, ~/.local/bin, /opt/homebrew/bin, ... are
# invisible to plain shutil.which(). Look there as a fallback.
EXTRA_BIN_DIRS = (
    "~/.opencode/bin",
    "~/.local/bin",
    "~/.cargo/bin",
    "~/.bun/bin",
    "~/go/bin",
    "~/.volta/bin",
    "~/.npm-global/bin",
    "~/.local/share/mise/shims",
    "/opt/homebrew/bin",
    "/usr/local/bin",
)


def _extra_dirs() -> list[str]:
    out: list[str] = []
    for raw in EXTRA_BIN_DIRS:
        path = os.path.expanduser(raw)
        if path not in out:
            out.append(path)
    return out


def _which(binary: str) -> str | None:
    """Find a CLI binary: PATH first, then well-known bin directories."""
    if not binary:
        return None
    found = shutil.which(binary)
    if found:
        return found
    for directory in _extra_dirs():
        candidate = os.path.join(directory, binary)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _env_with_path() -> dict[str, str]:
    """Process environment with known bin dirs prepended to PATH."""
    env = dict(os.environ)
    current = env.get("PATH", "")
    parts = _extra_dirs() + ([current] if current else [])
    env["PATH"] = ":".join(p for p in parts if p)
    return env


def _model_override() -> str | None:
    return _clean(os.environ.get("REVCAD_AGENT_MODEL")) or None


def preset_available(preset: BackendPreset) -> bool:
    if preset.id == "custom":
        return bool(_clean(os.environ.get("REVCAD_AGENT_CMD")))
    return _which(preset.binary) is not None


def available_backends() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for backend_id in BACKEND_ORDER:
        p = PRESETS[backend_id]
        out.append(
            {
                "id": p.id,
                "title": p.title,
                "binary": p.binary,
                "available": preset_available(p),
                "verified": p.verified,
                "description": p.description,
            }
        )
    return out


def resolve_backend(preferred: str | None = None) -> BackendPreset | None:
    choice = (
        _clean(preferred)
        if preferred is not None
        else _clean(os.environ.get("REVCAD_LLM_BACKEND"))
    ).lower() or "auto"
    if choice in ("none", "off", "disabled", "offline"):
        return None
    if choice != "auto":
        preset = PRESETS.get(choice)
        if preset is None:
            log.warning("unknown LLM backend %r", choice)
            return None
        return preset if preset_available(preset) else None
    for backend_id in BACKEND_ORDER:
        preset = PRESETS[backend_id]
        if preset_available(preset):
            return preset
    return None


def _agent_cwd() -> Path:
    value = _clean(os.environ.get("REVCAD_AGENT_CWD"))
    if value:
        return Path(value).expanduser()
    return Path.home() / "Library" / "Application Support" / "RevCAD" / "agent-cwd"


def _timeout(value: float | None) -> float:
    if value is not None:
        return float(value)
    raw = _clean(os.environ.get("REVCAD_AGENT_TIMEOUT"))
    if raw:
        try:
            parsed = float(raw)
            if parsed > 0:
                return parsed
        except ValueError:
            pass
    return DEFAULT_TIMEOUT_S


# --------------------------------------------------------------------------
# Prompt flattening and execution
# --------------------------------------------------------------------------

def build_prompt(messages: list[dict[str, Any]]) -> str:
    """Flatten chat messages into one prompt for a CLI agent."""
    chunks: list[str] = []
    for message in messages:
        role = message.get("role")
        content = str(message.get("content") or "")
        if role == "system":
            chunks.append(content)
        elif role == "user":
            chunks.append("=== СООБЩЕНИЕ ПОЛЬЗОВАТЕЛЯ ===\n" + content)
        elif role == "assistant":
            chunks.append("=== ПРЕДЫДУЩИЙ ОТВЕТ АССИСТЕНТА (для контекста) ===\n" + content)
        else:
            chunks.append(content)
    chunks.append(
        "=== ИНСТРУКЦИЯ ===\n"
        "Ответь ТОЛЬКО одним JSON-объектом LLMResponse по стандарту из системного "
        "сообщения (revcad, action, message, template, spec). Без markdown и пояснений."
    )
    return "\n\n".join(chunks)


def run_agent_backend(
    backend_id: str,
    prompt: str,
    timeout: float | None = None,
    files: list[str] | None = None,
    model: str | None = None,
) -> str:
    """Run a CLI backend with `prompt` (and optional attached files) and return the text."""
    preset = PRESETS.get(backend_id)
    if preset is None:
        raise AgentBackendError(
            f"Неизвестный бэкенд «{backend_id}». Доступны: {', '.join(PRESETS)}."
        )
    argv, stdin_prompt = preset.argv(
        prompt, _clean(model) or _model_override(), tuple(files or ())
    )
    if preset.id != "custom" and argv:
        resolved = _which(preset.binary) or _which(argv[0])
        if resolved:
            argv = [resolved] + list(argv[1:])
    parser_name = (
        _clean(os.environ.get("REVCAD_AGENT_PARSER")) or "text"
        if preset.id == "custom"
        else preset.parser
    )
    parser = PARSERS.get(parser_name)
    if parser is None:
        raise AgentBackendError(
            f"Неизвестный парсер «{parser_name}» (доступны: {', '.join(PARSERS)})."
        )

    cwd = _agent_cwd()
    try:
        cwd.mkdir(parents=True, exist_ok=True)
    except OSError:
        cwd = Path.cwd()

    limit = _timeout(timeout)
    try:
        proc = subprocess.run(
            argv,
            input=stdin_prompt,
            capture_output=True,
            text=True,
            timeout=limit,
            cwd=str(cwd),
            env=_env_with_path(),
        )
    except FileNotFoundError as exc:
        raise AgentBackendError(
            f"CLI «{preset.binary}» не найден в PATH. Установите его или выберите другой бэкенд."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise AgentBackendError(
            f"{preset.title}: превышен таймаут {limit:g} с (REVCAD_AGENT_TIMEOUT)."
        ) from exc
    except OSError as exc:
        raise AgentBackendError(f"{preset.title}: не удалось запустить CLI: {exc}") from exc

    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip().replace("\n", " ")[:300]
        raise AgentBackendError(
            f"{preset.title} завершился с кодом {proc.returncode}: {stderr or 'без вывода'}"
        )
    return parser(proc.stdout)


class AgentBackendClient:
    """LLMClient-compatible adapter (``is_configured`` / ``complete``)."""

    def __init__(self, backend_id: str | None = None, timeout: float | None = None) -> None:
        self._backend_id = backend_id
        self._timeout = timeout

    @property
    def backend(self) -> BackendPreset | None:
        return resolve_backend(self._backend_id)

    @property
    def backend_id(self) -> str | None:
        preset = self.backend
        return preset.id if preset else None

    def is_configured(self) -> bool:
        return self.backend is not None

    def describe(self) -> str:
        preset = self.backend
        return f"{preset.title} ({preset.id})" if preset else "—"

    def complete(
        self,
        messages: list[dict[str, Any]],
        files: list[str] | None = None,
        model: str | None = None,
    ) -> str:
        preset = self.backend
        if preset is None:
            raise AgentBackendError(
                "CLI-агент не найден: установите opencode/claude/codex/gemini или задайте REVCAD_AGENT_CMD."
            )
        return run_agent_backend(
            preset.id,
            build_prompt(messages),
            timeout=self._timeout,
            files=files,
            model=model,
        )
