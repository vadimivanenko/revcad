import asyncio
import json
from pathlib import Path

import numpy as np
import pytest
import trimesh

from revcad_engine import mcp_server as srv


def _box(path, extents=(60.0, 25.0, 4.0)):
    mesh = trimesh.creation.box(extents=extents)
    mesh.export(path)
    return str(path)


def test_list_templates_tool():
    data = srv.list_templates()
    ids = {t["id"] for t in data}
    assert ids == {"bracket", "adapter_plate", "bushing", "spacer", "box", "keycap"}
    assert all("params" in t for t in data)


def test_analyze_scan_tool_ok(tmp_path):
    res = srv.analyze_scan(file=_box(tmp_path / "scan.stl"), unit="mm")
    assert res["ok"] is True
    assert res["scan"]["dims_sorted_mm"] == pytest.approx([60.0, 25.0, 4.0], abs=0.05)
    assert "60" in res["summary"]


def test_analyze_scan_tool_error(tmp_path):
    bad = tmp_path / "scan.xyz"
    bad.write_text("nope")
    res = srv.analyze_scan(file=str(bad))
    assert res["ok"] is False and "не поддерживается" in res["error"]


def test_validate_part_tool():
    ok = srv.validate_part("spacer", {"outer_diameter_mm": 12, "inner_diameter_mm": 6, "length_mm": 10})
    assert ok["ok"] is True and ok["missing"] == [] and ok["errors"] == []
    miss = srv.validate_part("spacer", {"outer_diameter_mm": 12})
    assert miss["ok"] is False and set(miss["missing"]) == {"inner_diameter_mm", "length_mm"}
    bad = srv.validate_part("nope", {})
    assert bad["ok"] is False and "available" in bad


def test_build_part_tool_success(tmp_path):
    res = srv.build_part(
        "spacer",
        {"outer_diameter_mm": 12, "inner_diameter_mm": 6, "length_mm": 10},
        assumptions=["проставка под M6"],
        out_dir=str(tmp_path),
    )
    assert res["ok"] is True
    step = Path(res["artifacts"]["step"])
    stl = Path(res["artifacts"]["stl"])
    assert step.exists() and stl.exists()
    assert step.read_text(errors="ignore").startswith("ISO-10303-21")
    assert res["volume_cm3"] == pytest.approx(0.848, rel=1e-2)
    assert res["spec"]["assumptions"] == ["проставка под M6"]
    spec = json.loads(Path(res["artifacts"]["spec"]).read_text())
    assert spec["template"] == "spacer"
    assert res["warnings"] == []


def test_build_part_tool_missing_and_errors(tmp_path):
    miss = srv.build_part("spacer", {"outer_diameter_mm": 12}, out_dir=str(tmp_path))
    assert miss["ok"] is False and "inner_diameter_mm" in miss["missing"]
    err = srv.build_part(
        "bushing",
        {"outer_diameter_mm": 10, "inner_diameter_mm": 9.5, "length_mm": 5},
        out_dir=str(tmp_path),
    )
    assert err["ok"] is False and err["errors"]
    warn = srv.build_part(
        "box", {"length_mm": 60, "width_mm": 40, "height_mm": 20, "wall_mm": 1.0}, out_dir=str(tmp_path)
    )
    assert warn["ok"] is True and any(w["code"] == "W_MIN_WALL" for w in warn["warnings"])


def test_lookup_reference_tool():
    res = srv.lookup_reference("подшипник 608")
    assert res["ok"] is True and res["found"] >= 1
    top = res["entries"][0]
    assert top["id"] == "bearings"
    assert top["data"]["608"]["od_mm"] == 22
    assert "ISO 15" in top["source"]
    empty = srv.lookup_reference("qwerty zxcvb")
    assert empty["ok"] is True and empty["found"] == 0


def test_mcp_server_registers_tools():
    tools = asyncio.run(srv.mcp.list_tools())
    names = {t.name for t in tools}
    assert {"list_templates", "lookup_reference", "analyze_scan", "validate_part", "build_part"} <= names
