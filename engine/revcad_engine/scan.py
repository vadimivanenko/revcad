"""iPhone LiDAR / photogrammetry scan ingestion.

Loads triangle meshes (STL, OBJ, PLY, GLB/GLTF) exported by scanner apps
(Polycam, Scaniverse, 3D Scanner App, KIRI, Object Capture), aligns them by
their minimum-volume oriented bounding box (PCA fallback) and reports
measurements that feed the interview.

A scan is a measurement source, never the output geometry: the engine still
builds a parametric B-rep part from a template.
"""
from __future__ import annotations

from pathlib import Path

from .schema import ScanReport

SUPPORTED_FORMATS = ("stl", "obj", "ply", "glb", "gltf", "off")
UNIT_SCALE = {"mm": 1.0, "cm": 10.0, "m": 1000.0}


class ScanError(RuntimeError):
    """Raised when a scan file cannot be read or measured."""


def _load_mesh(path: Path):
    import trimesh

    try:
        loaded = trimesh.load(str(path), force="mesh")
    except Exception as exc:  # noqa: BLE001 - trimesh raises many unrelated types
        raise ScanError(f"не удалось прочитать скан {path.name}: {exc}") from exc
    if isinstance(loaded, trimesh.Scene):
        geoms = [
            g for g in loaded.geometry.values() if isinstance(g, trimesh.Trimesh)
        ]
        if not geoms:
            raise ScanError(f"в файле {path.name} нет треугольной геометрии")
        loaded = trimesh.util.concatenate(geoms)
    if (
        not isinstance(loaded, trimesh.Trimesh)
        or len(loaded.vertices) == 0
        or len(loaded.faces) == 0
    ):
        raise ScanError(f"в файле {path.name} нет треугольной геометрии")
    return loaded


def _pca_extents(vertices):
    """Fallback: extents (largest..smallest) along the principal axes."""
    import numpy as np

    pts = np.asarray(vertices, dtype=np.float64)
    centered = pts - pts.mean(axis=0)
    cov = centered.T @ centered / max(len(pts), 1)
    eigvals, eigvecs = np.linalg.eigh(cov)  # ascending eigenvalues
    order = np.argsort(eigvals)[::-1]
    basis = eigvecs[:, order]
    if np.linalg.det(basis) < 0:  # keep a right-handed frame
        basis[:, 2] *= -1.0
    proj = centered @ basis
    return np.ptp(proj, axis=0)


def _oriented_extents(mesh):
    """Extents (largest..smallest) of the minimum-volume oriented bounding box.

    Unlike plain vertex PCA, OBB stays stable when a scan is partial (holes,
    missing bottom) or unevenly tessellated.
    """
    import numpy as np
    import trimesh

    try:
        _to_origin, extents = trimesh.bounds.oriented_bounds(mesh)
        ext = np.asarray(extents, dtype=np.float64).reshape(-1)
        if ext.shape == (3,) and np.all(np.isfinite(ext)) and np.all(ext > 0):
            return np.sort(ext)[::-1]
    except Exception:  # noqa: BLE001 - fall back to PCA on any OBB failure
        pass
    return _pca_extents(mesh.vertices)


def analyze_scan(path: str | Path, unit: str = "auto") -> ScanReport:
    """Load a scan mesh, align it by OBB (PCA fallback) and measure it in mm."""
    p = Path(path).expanduser()
    if not p.exists():
        raise ScanError(f"файл не найден: {p}")
    ext = p.suffix.lower().lstrip(".")
    if ext == "usdz":
        raise ScanError(
            "USDZ пока не поддерживается напрямую: экспортируйте скан из приложения "
            "сканера в OBJ, STL, PLY или GLB (Polycam, Scaniverse и 3D Scanner App "
            "это умеют)."
        )
    if ext not in SUPPORTED_FORMATS:
        raise ScanError(
            f"формат .{ext} не поддерживается (доступны: STL, OBJ, PLY, GLB/GLTF)"
        )
    if unit not in ("auto", "mm", "cm", "m"):
        raise ScanError(f"неизвестная единица {unit!r} (auto|mm|cm|m)")

    mesh = _load_mesh(p)
    extents = _oriented_extents(mesh)
    max_extent = float(extents.max())

    notes: list[str] = []
    if unit == "auto":
        unit_assumed = "m" if max_extent < 3.0 else "mm"
        notes.append(
            f"единицы определены автоматически: {unit_assumed} "
            f"(макс. габарит {max_extent:.3g})"
        )
    else:
        unit_assumed = unit
    scale = UNIT_SCALE[unit_assumed]

    dims = [round(float(e) * scale, 2) for e in extents]
    bounds = mesh.bounds  # [[min x, min y, min z], [max x, max y, max z]]
    raw_extents = bounds[1] - bounds[0]
    bbox = {
        "x": round(float(raw_extents[0]) * scale, 2),
        "y": round(float(raw_extents[1]) * scale, 2),
        "z": round(float(raw_extents[2]) * scale, 2),
    }

    watertight = bool(mesh.is_watertight)
    volume_cm3: float | None = None
    if watertight:
        vol = abs(float(mesh.volume))
        if vol > 0:
            volume_cm3 = round(vol * (scale**3) / 1000.0, 3)
    else:
        notes.append(
            "меш не замкнут: объём не считается (на измерение габаритов это не влияет)"
        )

    area_cm2 = round(float(mesh.area) * (scale**2) / 100.0, 2)

    return ScanReport(
        file=str(p),
        format=ext,
        vertices=int(len(mesh.vertices)),
        faces=int(len(mesh.faces)),
        watertight=watertight,
        unit_assumed=unit_assumed,
        scale_applied=scale,
        dims_sorted_mm=dims,
        bbox_mm=bbox,
        volume_cm3=volume_cm3,
        area_cm2=area_cm2,
        notes=notes,
    )


def scan_summary_text(report: ScanReport) -> str:
    """One-line Russian summary injected into the LLM interview context."""
    dims = " × ".join(f"{d:g}" for d in report.dims_sorted_mm)
    parts = [
        f"Скан {Path(report.file).name} ({report.format.upper()}): "
        f"{report.faces} треугольников, габариты по главным осям {dims} мм"
    ]
    if report.volume_cm3 is not None:
        parts.append(f"объём ≈ {report.volume_cm3:g} см³")
    if not report.watertight:
        parts.append("меш не замкнут")
    return ", ".join(parts) + "."
