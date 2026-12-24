"""Photo measurement: estimate part dimensions from one photo with a scale reference.

A reference object must lie in the same plane as the part:
  coin1 (20.5 mm), coin2 (23.0 mm), coin5 (25.0 mm), coin10 (22.0 mm) — Bank of Russia coins,
  card (85.6 mm long side), a4 (297 mm long side).

The result is a candidate for the interview (perspective error ~5-10%),
never a precise dimension — calipers remain the source of truth.
"""
from __future__ import annotations

from pathlib import Path

from .schema import PhotoObject, PhotoReference, PhotoReport

MAX_SIDE = 1600

REFERENCES: dict[str, float] = {
    "coin1": 20.5,
    "coin2": 23.0,
    "coin5": 25.0,
    "coin10": 22.0,
    "card": 85.6,
    "a4": 297.0,
}
RECT_KINDS = ("card", "a4")
COIN_KINDS = ("coin1", "coin2", "coin5", "coin10")
RECT_ASPECTS = {"card": 85.6 / 53.98, "a4": 297.0 / 210.0}
ASPECT_TOLERANCE = 0.08
VALID_REFS = ("auto",) + COIN_KINDS + RECT_KINDS


class PhotoError(RuntimeError):
    """Raised when a photo cannot be read or measured."""


# --------------------------------------------------------------------------
# OpenCV helpers (imported lazily so the module loads without cv2)
# --------------------------------------------------------------------------

def _load(path: Path):
    import cv2

    img = cv2.imread(str(path))
    if img is None:
        raise PhotoError(f"не удалось прочитать изображение: {path.name}")
    h, w = img.shape[:2]
    if max(h, w) > MAX_SIDE:
        scale = MAX_SIDE / float(max(h, w))
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return img


def _find_rect_reference(img, kinds: tuple[str, ...]):
    """Largest 4-corner contour whose aspect matches card/a4.

    Returns (kind, long_side_px, quad_points) or None.
    """
    import cv2
    import numpy as np

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 40, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    h, w = gray.shape
    img_area = float(h * w)

    best = None
    for cnt in contours:
        area = float(cv2.contourArea(cnt))
        if area < img_area * 0.01:
            continue
        peri = cv2.arcLength(cnt, True)
        if peri <= 0:
            continue
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        if len(approx) != 4:
            continue
        (_cx, _cy), (rw, rh), _ang = cv2.minAreaRect(approx)
        if rw <= 1 or rh <= 1:
            continue
        long_side, short_side = max(rw, rh), min(rw, rh)
        ratio = long_side / short_side
        for kind in kinds:
            target = RECT_ASPECTS[kind]
            if abs(ratio - target) / target <= ASPECT_TOLERANCE:
                if best is None or area > best[0]:
                    best = (area, kind, float(long_side), approx.reshape(-1, 2).astype(np.int32))
                break
    if best is None:
        return None
    return best[1], best[2], best[3]


def _find_coin(img):
    """Largest detected circle: returns (diameter_px, (cx, cy, r)) or None."""
    import cv2

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (7, 7), 1.5)
    h, w = gray.shape
    min_r = max(8, int(min(h, w) * 0.02))
    max_r = max(min_r + 5, int(min(h, w) * 0.22))
    circles = cv2.HoughCircles(
        blur,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(20, min(h, w) // 10),
        param1=120,
        param2=35,
        minRadius=min_r,
        maxRadius=max_r,
    )
    if circles is None or len(circles[0]) == 0:
        return None
    cx, cy, r = max(circles[0], key=lambda c: c[2])
    return float(r * 2.0), (float(cx), float(cy), float(r))


def _find_object(img, exclude_quad=None, exclude_circle=None):
    """Largest foreground contour against the border-median background."""
    import cv2
    import numpy as np

    h, w = img.shape[:2]
    border = max(4, min(h, w) // 100)
    samples = np.concatenate(
        [
            img[:border].reshape(-1, 3),
            img[h - border :].reshape(-1, 3),
            img[:, :border].reshape(-1, 3),
            img[:, w - border :].reshape(-1, 3),
        ]
    ).astype(np.float32)
    bg = np.median(samples, axis=0).astype(np.uint8)
    diff = cv2.absdiff(img, np.broadcast_to(bg, img.shape))
    diff_gray = diff.max(axis=2)
    _t, mask = cv2.threshold(diff_gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    kernel = np.ones((7, 7), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8), iterations=1)

    if exclude_quad is not None:
        cv2.fillPoly(mask, [exclude_quad.astype(np.int32)], 0)
    if exclude_circle is not None:
        cx, cy, r = exclude_circle
        cv2.circle(mask, (int(round(cx)), int(round(cy))), int(round(r * 1.15)) + 2, 0, -1)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    cnt = max(contours, key=cv2.contourArea)
    area = float(cv2.contourArea(cnt))
    if area < float(h * w) * 0.004:
        return None
    (_cx, _cy), (rw, rh), angle = cv2.minAreaRect(cnt)
    if rw <= 1 or rh <= 1:
        return None
    long_px, short_px = max(rw, rh), min(rw, rh)
    return {
        "width_px": float(long_px),
        "height_px": float(short_px),
        "angle_deg": round(float(angle), 1),
    }


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

def analyze_photo(path: str | Path, reference: str = "auto") -> PhotoReport:
    """Estimate the measured object's size from a photo with a reference."""
    p = Path(path).expanduser()
    if not p.exists():
        raise PhotoError(f"файл не найден: {p}")
    if reference not in VALID_REFS:
        raise PhotoError(
            f"неизвестный эталон {reference!r} (доступны: auto|coin1|coin2|coin5|coin10|card|a4)"
        )

    img = _load(p)
    h, w = img.shape[:2]
    notes: list[str] = []

    ref_kind: str | None = None
    ref_found = False
    ref_size_px: float | None = None
    ref_known: float | None = None
    exclude_quad = None
    exclude_circle = None

    if reference in RECT_KINDS:
        res = _find_rect_reference(img, (reference,))
        if res is not None:
            ref_kind, ref_size_px, exclude_quad = res
            ref_found = True
    elif reference in COIN_KINDS:
        coin = _find_coin(img)
        if coin is not None:
            ref_size_px, exclude_circle = coin
            ref_kind = reference
            ref_found = True
    else:  # auto
        res = _find_rect_reference(img, RECT_KINDS)
        if res is not None:
            ref_kind, ref_size_px, exclude_quad = res
            ref_found = True
        else:
            coin = _find_coin(img)
            if coin is not None:
                ref_size_px, exclude_circle = coin
                ref_kind = "coin"
                ref_found = True

    if ref_found and ref_kind in REFERENCES:
        ref_known = REFERENCES[ref_kind]
    mm_per_px: float | None = None
    if ref_found and ref_known is not None and ref_size_px:
        mm_per_px = ref_known / ref_size_px

    obj_raw = _find_object(img, exclude_quad=exclude_quad, exclude_circle=exclude_circle)
    if obj_raw is None:
        obj = PhotoObject(found=False)
        notes.append(
            "Деталь не выделена на фоне: сфотографируйте на однотонном контрастном фоне."
        )
    else:
        dims_mm = None
        if mm_per_px is not None:
            dims_mm = [
                round(obj_raw["width_px"] * mm_per_px, 1),
                round(obj_raw["height_px"] * mm_per_px, 1),
            ]
        obj = PhotoObject(
            found=True,
            dims_mm=dims_mm,
            angle_deg=obj_raw["angle_deg"],
            width_px=round(obj_raw["width_px"], 1),
            height_px=round(obj_raw["height_px"], 1),
        )

    if not ref_found:
        notes.append(
            "Эталон масштаба не найден. Положите рядом монету или банковскую карту в "
            "плоскости детали и укажите --ref coin10|coin5|coin2|coin1|card|a4."
        )
    elif ref_kind == "coin":
        notes.append(
            "Обнаружена монета, но номинал не указан — укажите --ref coin10|coin5|coin2|coin1."
        )
    if mm_per_px is not None and obj.found:
        notes.append(
            "Габариты по фото — оценка (±5–10%, зависит от перспективы); "
            "точные размеры — штангенциркулем."
        )

    return PhotoReport(
        file=str(p),
        width_px=int(w),
        height_px=int(h),
        reference=PhotoReference(
            type=ref_kind or "unknown",
            found=ref_found,
            known_mm=ref_known,
            size_px=round(ref_size_px, 1) if ref_size_px else None,
        ),
        mm_per_px=round(mm_per_px, 5) if mm_per_px is not None else None,
        object=obj,
        notes=notes,
    )


def photo_summary_text(report: PhotoReport) -> str:
    """One-line Russian summary injected into the LLM interview context."""
    name = Path(report.file).name
    head = f"Фото {name} ({report.width_px}×{report.height_px} px)"
    ref = report.reference
    if ref.found and ref.known_mm and report.mm_per_px is not None:
        ref_text = f"эталон {ref.type} {ref.known_mm:g} мм найден"
    elif ref.found:
        ref_text = f"найден эталон {ref.type}, но номинал не указан"
    else:
        ref_text = "эталон масштаба не найден"
    obj = report.object
    if obj.found and obj.dims_mm:
        dims = " × ".join(f"{d:g}" for d in obj.dims_mm)
        return (
            f"{head}: {ref_text} → габариты детали ≈ {dims} мм (оценка по фото, ±10%). "
            "Попроси пользователя подтвердить размеры."
        )
    if obj.found:
        return (
            f"{head}: {ref_text}; деталь выделена, но размеры в мм не посчитаны. "
            "Попроси пользователя измерить деталь штангенциркулем."
        )
    return f"{head}: {ref_text}; деталь на фото не выделена."
