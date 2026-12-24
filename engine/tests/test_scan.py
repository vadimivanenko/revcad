import numpy as np
import pytest
import trimesh

from revcad_engine.scan import ScanError, analyze_scan, scan_summary_text


def _box(path, extents=(60.0, 25.0, 4.0), rotate_z_deg=0.0):
    mesh = trimesh.creation.box(extents=extents)
    if rotate_z_deg:
        matrix = trimesh.transformations.rotation_matrix(
            np.deg2rad(rotate_z_deg), [0, 0, 1]
        )
        mesh.apply_transform(matrix)
    mesh.export(path)
    return path


@pytest.mark.parametrize("ext", ["stl", "obj", "ply", "glb"])
def test_reads_all_supported_formats(tmp_path, ext):
    path = _box(tmp_path / f"box.{ext}")
    report = analyze_scan(path, unit="mm")
    assert report.format == ext
    assert report.faces > 0 and report.vertices > 0
    assert report.watertight is True
    assert report.unit_assumed == "mm"
    assert report.scale_applied == 1.0
    assert report.dims_sorted_mm == pytest.approx([60.0, 25.0, 4.0], abs=0.05)
    assert report.volume_cm3 == pytest.approx(6.0, rel=1e-2)
    assert report.area_cm2 == pytest.approx(
        2 * (60 * 25 + 60 * 4 + 25 * 4) / 100.0, rel=1e-2
    )


def test_auto_detects_metres_from_iphone_scan(tmp_path):
    path = _box(tmp_path / "scan.stl", extents=(0.06, 0.025, 0.004))
    report = analyze_scan(path, unit="auto")
    assert report.unit_assumed == "m"
    assert report.scale_applied == 1000.0
    assert report.dims_sorted_mm == pytest.approx([60.0, 25.0, 4.0], abs=0.05)
    assert report.volume_cm3 == pytest.approx(6.0, rel=1e-2)
    assert any("автоматически" in n for n in report.notes)


def test_obb_aligns_rotated_scan(tmp_path):
    path = _box(tmp_path / "rotated.stl", rotate_z_deg=30.0)
    report = analyze_scan(path, unit="mm")
    # bbox in the original axes is larger than the object because of rotation,
    # while the oriented bounding box recovers the real part size
    assert report.bbox_mm["x"] > 60.0
    assert report.dims_sorted_mm == pytest.approx([60.0, 25.0, 4.0], abs=0.2)


def test_open_mesh_has_no_volume(tmp_path):
    mesh = trimesh.creation.box(extents=(60.0, 25.0, 4.0))
    mesh.update_faces(np.arange(len(mesh.faces))[:-4])
    mesh.remove_unreferenced_vertices()
    path = tmp_path / "open.stl"
    mesh.export(path)
    report = analyze_scan(path, unit="mm")
    assert report.watertight is False
    assert report.volume_cm3 is None
    assert report.dims_sorted_mm == pytest.approx([60.0, 25.0, 4.0], abs=0.05)
    assert any("не замкнут" in n for n in report.notes)


def test_usdz_gives_helpful_error(tmp_path):
    path = tmp_path / "scan.usdz"
    path.write_bytes(b"fake")
    with pytest.raises(ScanError, match="USDZ"):
        analyze_scan(path)


def test_unknown_format(tmp_path):
    path = tmp_path / "scan.xyz"
    path.write_text("nope")
    with pytest.raises(ScanError, match="не поддерживается"):
        analyze_scan(path)


def test_missing_file(tmp_path):
    with pytest.raises(ScanError, match="не найден"):
        analyze_scan(tmp_path / "nope.stl")


def test_broken_file(tmp_path):
    path = tmp_path / "broken.stl"
    path.write_text("this is not an stl file")
    with pytest.raises(ScanError):
        analyze_scan(path)


def test_explicit_unit_override(tmp_path):
    path = _box(tmp_path / "scan.stl", extents=(6.0, 2.5, 0.4))
    report = analyze_scan(path, unit="cm")
    assert report.unit_assumed == "cm"
    assert report.scale_applied == 10.0
    assert report.dims_sorted_mm == pytest.approx([60.0, 25.0, 4.0], abs=0.05)


def test_summary_text(tmp_path):
    path = _box(tmp_path / "scan.stl")
    text = scan_summary_text(analyze_scan(path, unit="mm"))
    assert "60" in text and "25" in text and "4" in text
    assert "мм" in text and "см³" in text
