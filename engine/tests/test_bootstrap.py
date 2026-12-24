import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ENGINE_DIR = Path(__file__).resolve().parent.parent
SCRIPT = ENGINE_DIR / "scripts" / "bootstrap.py"
ALL_MODULES = {"build123d", "pydantic", "openai", "trimesh", "numpy", "scipy", "mcp", "cv2"}


@pytest.fixture(scope="module")
def bs():
    spec = importlib.util.spec_from_file_location("revcad_bootstrap", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_script_compiles(bs):
    res = subprocess.run([sys.executable, "-m", "py_compile", str(SCRIPT)], capture_output=True, text=True)
    assert res.returncode == 0


def test_script_is_stdlib_only(bs):
    # the script must run on the macOS system python: no third-party imports at module level
    src = SCRIPT.read_text(encoding="utf-8")
    for bad in ("import numpy", "import pydantic", "import build123d", "import trimesh"):
        assert bad not in src


def test_deps_from_pyproject(bs):
    deps = bs._deps_from_pyproject(ENGINE_DIR)
    joined = " ".join(deps)
    dist_names = {"cv2": "opencv-python-headless"}  # module name != distribution name
    for name in ALL_MODULES:
        assert dist_names.get(name, name) in joined, name
    assert deps and all(isinstance(d, str) for d in deps)


def test_version_ok(bs):
    assert bs._version_ok("3.12.16")
    assert bs._version_ok("3.10.0")
    assert bs._version_ok("3.13.1")
    assert not bs._version_ok("3.15.3")
    assert not bs._version_ok("3.9.6")
    assert not bs._version_ok(None)
    assert not bs._version_ok("garbage")


def test_check_real_environment_is_ok(bs):
    rep = bs.check(ENGINE_DIR)
    assert rep["revcad"] == "1.0"
    assert rep["action"] == "check"
    assert rep["ok"] is True, rep
    assert rep["missing_packages"] == []
    assert rep["engine"]["ok"] is True
    assert rep["python"]["is_venv"] is True
    assert rep["python"]["version"].startswith("3.12")
    assert {p["name"] for p in rep["packages"]} == ALL_MODULES
    assert all(p["ok"] and p["version"] for p in rep["packages"])
    tools = {t["id"]: t for t in rep["tools"]}
    assert tools["uv"]["available"] is True
    assert tools["opencode"]["available"] is True
    assert rep["error"] is None


def test_check_reports_missing_engine(bs, tmp_path):
    rep = bs.check(tmp_path / "nope")
    assert rep["ok"] is False
    assert rep["engine"]["ok"] is False
    assert rep["can_install"] is False
    assert any("движк" in h.lower() for h in rep["hints"])


def test_check_detects_missing_packages_with_bare_python(bs, tmp_path):
    bare = shutil.which("python3")
    if not bare or Path(bare).resolve() == Path(sys.executable).resolve():
        pytest.skip("no separate bare python3 on PATH")
    eng = tmp_path / "engine"
    (eng / "revcad_engine").mkdir(parents=True)
    (eng / "revcad_engine" / "cli.py").write_text("")
    (eng / "revcad_engine" / "geometry.py").write_text("")
    (eng / "pyproject.toml").write_text('dependencies = ["build123d>=0.9", "trimesh>=4"]\n')
    rep = bs.check(eng, python=bare)
    assert rep["engine"]["ok"] is True
    assert rep["ok"] is False
    assert set(rep["missing_packages"]) == ALL_MODULES
    assert not any(p["ok"] for p in rep["packages"])
    assert rep["can_install"] is True  # uv/brew/base python are present on the dev machine


def test_install_noop_when_ok(bs):
    rep = bs.install(ENGINE_DIR)
    assert rep["action"] == "install"
    assert rep["ok"] is True
    assert rep["actions"] and "уже готово" in rep["actions"][0].lower()


def test_install_missing_engine_returns_error(bs, tmp_path):
    rep = bs.install(tmp_path / "nope")
    assert rep["action"] == "install"
    assert rep["ok"] is False
    assert rep["error"] and "движк" in rep["error"].lower()


def test_venv_create_cmd(bs, tmp_path):
    vd = tmp_path / ".venv"
    assert bs._venv_create_cmd("/opt/homebrew/bin/uv", None, vd, clear=False) == [
        "/opt/homebrew/bin/uv", "venv", "--python", "3.12", str(vd)
    ]
    assert bs._venv_create_cmd("/opt/homebrew/bin/uv", None, vd, clear=True) == [
        "/opt/homebrew/bin/uv", "venv", "--python", "3.12", "--clear", str(vd)
    ]
    assert bs._venv_create_cmd(None, "/usr/bin/python3.12", vd, clear=False) == [
        "/usr/bin/python3.12", "-m", "venv", str(vd)
    ]
    assert bs._venv_create_cmd(None, "/usr/bin/python3.12", vd, clear=True) == [
        "/usr/bin/python3.12", "-m", "venv", "--clear", str(vd)
    ]
    assert bs._venv_create_cmd(None, None, vd, clear=False) is None


def test_pip_install_cmd(bs):
    deps = ["build123d>=0.9", "mcp>=2.0"]
    assert bs._pip_install_cmd("/opt/homebrew/bin/uv", "/x/venv/bin/python", deps) == [
        "/opt/homebrew/bin/uv", "pip", "install", "--python", "/x/venv/bin/python", *deps
    ]
    assert bs._pip_install_cmd(None, "/x/venv/bin/python", deps) == [
        "/x/venv/bin/python", "-m", "pip", "install", "--disable-pip-version-check", *deps
    ]


def test_cli_json_output():
    res = subprocess.run(
        [sys.executable, str(SCRIPT), "check", "--json"],
        capture_output=True, text=True, cwd=str(ENGINE_DIR), timeout=180,
    )
    assert res.returncode == 0
    lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["action"] == "check" and data["ok"] is True and data["revcad"] == "1.0"


def test_cli_human_output():
    res = subprocess.run(
        [sys.executable, str(SCRIPT), "check", "--engine-dir", "/nonexistent/engine"],
        capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 0
    assert "RevCAD" in res.stdout and "Python" in res.stdout
