"""Dump JSON Schema files for RevCAD contracts (see docs/contract.md).

Usage (from ~/revcad/engine):
    ../.venv/bin/python scripts/export_schemas.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from revcad_engine.schema import LLMResponse, PartSpec, State  # noqa: E402

OUT_DIR = ROOT / "revcad_engine" / "schemas"

MODELS = {
    "part_spec.schema.json": PartSpec,
    "llm_response.schema.json": LLMResponse,
    "state.schema.json": State,
}


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, model in MODELS.items():
        schema = model.model_json_schema()
        schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        schema["title"] = f"RevCAD {model.__name__} v1.0"
        target = OUT_DIR / name
        target.write_text(
            json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"wrote {target}")


if __name__ == "__main__":
    main()
