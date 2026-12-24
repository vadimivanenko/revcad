"""Dev-only shim: `python -m revcad_engine.cli` from app/dev/engine runs fake_engine.py."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_FAKE = Path(__file__).resolve().parents[2] / "fake_engine.py"
_spec = importlib.util.spec_from_file_location("revcad_fake_engine", _FAKE)
if _spec is None or _spec.loader is None:
    raise SystemExit(f"fake_engine.py не найден: {_FAKE}")
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)

if __name__ == "__main__":
    raise SystemExit(_module.main())
