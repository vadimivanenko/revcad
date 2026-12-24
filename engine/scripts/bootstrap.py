#!/usr/bin/env python3
"""RevCAD bootstrap: check the local environment and install what is missing.

Runs with any Python 3.9+ using the standard library only (including the
macOS system python3), so it works even when ``~/revcad/.venv`` is missing or
broken. The desktop app calls it for the "Проверить окружение" and
"Установить недостающее" buttons.

Usage:
    python3 engine/scripts/bootstrap.py check   --json [--python PATH] [--engine-dir DIR]
    python3 engine/scripts/bootstrap.py install --json [--python PATH] [--engine-dir DIR]

``check`` prints a single JSON report (stdout); ``install`` does the same after
trying to create the venv and install the runtime dependencies with uv (preferred)
or python -m venv + pip. Exit code is always 0; errors live in the ``error`` field.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REVCAD_VERSION = "1.0"
MODULES = ("build123d", "pydantic", "openai", "trimesh", "numpy", "scipy", "mcp", "cv2")
PREFERRED_PYTHON = "3.12"
SUPPORTED_MINOR = (10, 13)  # 3.10 .. 3.13
FALLBACK_DEPS = [
    "build123d>=0.9",
    "pydantic>=2.7",
    "openai>=1.40",
    "trimesh>=4",
    "numpy>=1.26",
    "scipy>=1.11",
    "mcp>=2.0",
    "opencv-python-headless>=4.10",
]
TOOLS = (
    "uv",
    "brew",
    "python3.12",
    "python3.13",
    "python3.11",
    "python3.10",
    "opencode",
    "claude",
    "codex",
    "gemini",
    "copilot",
    "cursor-agent",
    "xcodegen",
)
EXTRA_PATHS = (
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "~/.local/bin",
    "~/.opencode/bin",
    "~/.cargo/bin",
    "~/.bun/bin",
)

PROBE_CODE = r'''
import importlib.metadata as md, json, sys
mods = ["build123d", "pydantic", "openai", "trimesh", "numpy", "scipy", "mcp", "cv2"]
out = {
    "version": "%d.%d.%d" % sys.version_info[:3],
    "venv": sys.prefix != sys.base_prefix,
    "modules": {},
}
for m in mods:
    try:
        __import__(m)
        try:
            out["modules"][m] = md.version(m)
        except Exception:
            out["modules"][m] = "installed"
    except Exception:
        out["modules"][m] = None
print("REVCAD_PROBE=" + json.dumps(out))
'''


# --------------------------------------------------------------------------
# low-level helpers
# --------------------------------------------------------------------------

def _augmented_env() -> dict[str, str]:
    env = dict(os.environ)
    extra = [os.path.expanduser(p) for p in EXTRA_PATHS]
    current = env.get("PATH", "")
    env["PATH"] = ":".join(extra + ([current] if current else []))
    env["HOMEBREW_NO_AUTO_UPDATE"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    return env


def _which(name: str) -> str | None:
    return shutil.which(name, path=_augmented_env().get("PATH"))


def _run(cmd: list[str], timeout: float = 600.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_augmented_env(),
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", "not found: " + cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "timeout after %gs" % timeout
    except OSError as exc:  # pragma: no cover - defensive
        return 126, "", str(exc)


def _version_ok(version: str | None) -> bool:
    if not version:
        return False
    try:
        parts = str(version).split(".")
        return int(parts[0]) == 3 and SUPPORTED_MINOR[0] <= int(parts[1]) <= SUPPORTED_MINOR[1]
    except (ValueError, IndexError):
        return False


def _probe_python(path: str, timeout: float = 120.0) -> dict[str, Any]:
    info: dict[str, Any] = {
        "path": path,
        "usable": False,
        "version": None,
        "is_venv": False,
        "modules": {},
        "missing": list(MODULES),
        "supported": False,
    }
    if not path or not Path(os.path.expanduser(path)).exists():
        info["error"] = "не найден"
        return info
    code, out, err = _run([os.path.expanduser(path), "-c", PROBE_CODE], timeout=timeout)
    data = None
    for line in out.splitlines():
        if line.startswith("REVCAD_PROBE="):
            try:
                data = json.loads(line[len("REVCAD_PROBE="):])
            except ValueError:
                data = None
            break
    if code != 0 or not isinstance(data, dict):
        info["error"] = (err or out).strip()[:240] or ("код %d" % code)
        return info
    info["usable"] = True
    info["version"] = data.get("version")
    info["is_venv"] = bool(data.get("venv"))
    modules = data.get("modules") or {}
    info["modules"] = modules
    info["missing"] = [m for m in MODULES if not modules.get(m)]
    info["supported"] = _version_ok(info["version"])
    return info


def _candidate_paths(python: str | None, engine_dir: Path) -> list[str]:
    repo_root = engine_dir.parent
    candidates: list[str] = []
    if python:
        candidates.append(os.path.expanduser(python))
    candidates.append(str(repo_root / ".venv" / "bin" / "python"))
    for name in ("python3.12", "python3.13", "python3.11", "python3.10", "python3"):
        found = _which(name)
        if found:
            candidates.append(found)
    seen: set[str] = set()
    unique: list[str] = []
    for item in candidates:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def _deps_from_pyproject(engine_dir: Path) -> list[str]:
    try:
        text = (engine_dir / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return list(FALLBACK_DEPS)
    match = re.search(r"dependencies\s*=\s*\[(.*?)\]", text, re.S)
    if not match:
        return list(FALLBACK_DEPS)
    deps = re.findall(r"[\"']([^\"']+)[\"']", match.group(1))
    return deps or list(FALLBACK_DEPS)


# --------------------------------------------------------------------------
# check
# --------------------------------------------------------------------------

def check(engine_dir: str | Path, python: str | None = None) -> dict[str, Any]:
    """Inspect the environment and return a JSON-serialisable report."""
    root = Path(engine_dir).expanduser().resolve()
    pkg_dir = root / "revcad_engine"
    engine_ok = (pkg_dir / "cli.py").is_file() and (pkg_dir / "geometry.py").is_file()

    probes: list[dict[str, Any]] = []
    best_full: dict[str, Any] | None = None
    best_supported: dict[str, Any] | None = None
    first_usable: dict[str, Any] | None = None
    for path in _candidate_paths(python, root):
        probe = _probe_python(path)
        probes.append(probe)
        if not probe["usable"]:
            continue
        if first_usable is None:
            first_usable = probe
        if probe["supported"]:
            if best_supported is None:
                best_supported = probe
            if not probe["missing"]:
                best_full = probe
                break

    chosen = best_full or best_supported or first_usable
    chosen_min = None
    if chosen is not None:
        chosen_min = {
            "path": chosen["path"],
            "version": chosen["version"],
            "usable": chosen["usable"],
            "is_venv": chosen["is_venv"],
            "supported": chosen["supported"],
            "missing": chosen["missing"],
        }

    missing = list(chosen["missing"]) if chosen is not None else list(MODULES)
    packages = []
    for name in MODULES:
        version = (chosen or {}).get("modules", {}).get(name) if chosen else None
        packages.append({"name": name, "ok": bool(version), "version": version})

    tools = []
    for tool in TOOLS:
        path = _which(tool)
        tools.append({"id": tool, "available": path is not None, "path": path})
    by_id = {t["id"]: t for t in tools}

    base_python = None
    for name in ("python3.12", "python3.13", "python3.11", "python3.10"):
        if by_id[name]["available"]:
            base_python = by_id[name]["path"]
            break
    installer = {
        "uv": by_id["uv"]["path"],
        "brew": by_id["brew"]["path"],
        "base_python": base_python,
    }

    ok = bool(engine_ok and best_full is not None)
    can_install = bool(engine_ok and (installer["uv"] or installer["brew"] or installer["base_python"]))

    hints: list[str] = []
    if not engine_ok:
        hints.append(
            "Каталог движка не найден или неполный: %s (ожидается revcad_engine/cli.py). "
            "Проверьте путь к движку в настройках." % root
        )
    if chosen is None:
        hints.append(
            "Python не найден. Установите Python 3.12 (brew install python@3.12) или uv (brew install uv)."
        )
    elif not chosen["supported"]:
        hints.append(
            "Найден Python %s — нужен Python 3.10–3.13 (рекомендуется 3.12). "
            "Нажмите «Установить недостающее»: установщик создаст окружение на 3.12."
            % (chosen["version"] or "?")
        )
    elif missing:
        hints.append(
            "Не хватает пакетов: %s. Нажмите «Установить недостающее»."
            % ", ".join(missing)
        )
    if ok and not any(by_id[t]["available"] for t in ("opencode", "claude", "codex", "gemini", "copilot", "cursor-agent")):
        hints.append(
            "AI-бэкенд: задайте DEEPSEEK_API_KEY в настройках, установите CLI-агент "
            "(opencode/claude/codex/…) или работайте в офлайн-режиме."
        )

    return {
        "revcad": REVCAD_VERSION,
        "action": "check",
        "ok": ok,
        "python": chosen_min,
        "packages": packages,
        "missing_packages": missing,
        "engine": {"dir": str(root), "ok": engine_ok, "package": pkg_dir.is_dir()},
        "tools": tools,
        "installer": installer,
        "can_install": can_install,
        "installed": [],
        "actions": [],
        "hints": hints,
        "error": None,
    }


# --------------------------------------------------------------------------
# install
# --------------------------------------------------------------------------

def _venv_create_cmd(
    uv: str | None, base_python: str | None, venv_dir: Path, clear: bool
) -> list[str] | None:
    if uv:
        cmd = [uv, "venv", "--python", PREFERRED_PYTHON]
        if clear:
            cmd.append("--clear")
        cmd.append(str(venv_dir))
        return cmd
    if base_python:
        cmd = [base_python, "-m", "venv"]
        if clear:
            cmd.append("--clear")
        cmd.append(str(venv_dir))
        return cmd
    return None


def _pip_install_cmd(uv: str | None, target_python: str, deps: list[str]) -> list[str]:
    if uv:
        return [uv, "pip", "install", "--python", target_python] + list(deps)
    return [target_python, "-m", "pip", "install", "--disable-pip-version-check"] + list(deps)


def install(engine_dir: str | Path, python: str | None = None) -> dict[str, Any]:
    """Try to create the venv and install missing runtime packages."""
    root = Path(engine_dir).expanduser().resolve()
    before = check(root, python)
    if before["ok"]:
        before["action"] = "install"
        before["actions"] = ["Окружение уже готово — установка не требуется."]
        return before

    actions: list[str] = []
    error: str | None = None
    if not before["engine"]["ok"]:
        before["action"] = "install"
        before["actions"] = actions
        before["error"] = (
            "Каталог движка не найден — установка невозможна. Проверьте путь к движку в настройках."
        )
        return before

    deps = _deps_from_pyproject(root)
    uv = before["installer"]["uv"]
    brew = before["installer"]["brew"]
    base_python = before["installer"]["base_python"]

    py = before["python"] or {}
    usable_venv = bool(py.get("usable") and py.get("is_venv") and py.get("supported"))

    if not uv and not usable_venv and not base_python and brew:
        code, out, err = _run([brew, "install", "uv"], timeout=600.0)
        actions.append("brew install uv → код %d" % code)
        uv = _which("uv")

    venv_dir = root.parent / ".venv"
    venv_python = str(venv_dir / "bin" / "python")
    if usable_venv:
        target = str(py["path"])
    else:
        cmd = _venv_create_cmd(uv, base_python, venv_dir, clear=venv_dir.exists())
        if cmd is None:
            before["action"] = "install"
            before["actions"] = actions
            before["error"] = (
                "Нечем создать окружение: установите uv (`brew install uv`) или Python 3.12 "
                "(`brew install python@3.12`)."
            )
            return before
        code, out, err = _run(cmd, timeout=900.0)
        actions.append("создание venv: %s → код %d" % (" ".join(cmd[:3]), code))
        target = venv_python
        if code != 0:
            error = "Не удалось создать виртуальное окружение: " + (err or out).strip()[-300:]

    if error is None:
        cmd = _pip_install_cmd(uv, target, deps)
        code, out, err = _run(cmd, timeout=1200.0)
        actions.append(
            "установка пакетов (%s): код %d" % ("uv" if uv else "pip", code)
        )
        if code != 0:
            error = "Не удалось установить пакеты: " + (err or out).strip()[-300:]

    after = check(root, python)
    after["action"] = "install"
    after["actions"] = actions
    after["installed"] = list(before["missing_packages"]) if after["ok"] else []
    after["error"] = error or after.get("error")
    return after


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def _human(report: dict[str, Any]) -> str:
    lines = ["RevCAD — %s: %s" % (report["action"], "OK" if report["ok"] else "есть проблемы")]
    py = report.get("python")
    if py:
        lines.append("  Python: %s (%s)%s" % (py["path"], py["version"], "" if py.get("is_venv") else " [не venv]"))
    for p in report.get("packages", []):
        lines.append("  %s %s: %s" % ("✓" if p["ok"] else "✗", p["name"], p.get("version") or "нет"))
    if report.get("installed"):
        lines.append("  установлено: " + ", ".join(report["installed"]))
    for a in report.get("actions", []):
        lines.append("  · " + a)
    for h in report.get("hints", []):
        lines.append("  ! " + h)
    if report.get("error"):
        lines.append("  ОШИБКА: " + report["error"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RevCAD bootstrap: check / install environment")
    parser.add_argument("action", choices=("check", "install"))
    parser.add_argument("--json", action="store_true", help="print one JSON report to stdout")
    parser.add_argument("--python", default=None, help="candidate Python interpreter (default: auto-detect)")
    parser.add_argument("--engine-dir", default=None, help="engine directory (default: parent of scripts/)")
    ns = parser.parse_args(argv)
    engine_dir = Path(ns.engine_dir).expanduser() if ns.engine_dir else Path(__file__).resolve().parent.parent
    if ns.action == "check":
        report = check(engine_dir, ns.python)
    else:
        report = install(engine_dir, ns.python)
    if ns.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(_human(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
