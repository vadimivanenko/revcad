import cv2
import numpy as np
import pytest

from revcad_engine.photo import (
    PhotoError,
    analyze_photo,
    photo_summary_text,
)


def _canvas(w=1200, h=900):
    return np.full((h, w, 3), 245, np.uint8)


def _rot_rect(img, center, size, angle=0.0, color=(40, 40, 40)):
    rect = ((float(center[0]), float(center[1])), (float(size[0]), float(size[1])), float(angle))
    box = cv2.boxPoints(rect).astype(np.int32)
    cv2.fillPoly(img, [box], color)


def _save(tmp_path, img, name="photo.jpg"):
    p = tmp_path / name
    cv2.imwrite(str(p), img, [cv2.IMWRITE_JPEG_QUALITY, 97])
    return p


def test_coin10_reference_measures_object(tmp_path):
    img = _canvas()
    # coin diameter 110 px = 22 mm (coin10) -> 0.2 mm/px
    cv2.circle(img, (150, 150), 55, (60, 60, 60), -1)
    _rot_rect(img, (700, 500), (300, 125), 0)  # 60 x 25 mm
    rep = analyze_photo(_save(tmp_path, img), reference="coin10")
    assert rep.reference.found and rep.reference.type == "coin10"
    assert rep.reference.known_mm == 22.0
    assert rep.mm_per_px == pytest.approx(0.2, rel=0.06)
    assert rep.object.found
    assert rep.object.dims_mm == pytest.approx([60.0, 25.0], rel=0.06)
    assert "10%" not in " ".join(rep.notes) or any("оценка" in n for n in rep.notes)


def test_card_reference_and_rotated_object(tmp_path):
    img = _canvas(1400, 1000)
    # card 400 x 252 px = 85.6 mm long side -> ~0.214 mm/px
    _rot_rect(img, (1080, 200), (400, 252), -8, color=(200, 80, 40))
    _rot_rect(img, (560, 640), (300, 120), 15)  # ~64.2 x 25.7 mm
    rep = analyze_photo(_save(tmp_path, img), reference="card")
    assert rep.reference.type == "card" and rep.reference.found
    assert rep.mm_per_px == pytest.approx(85.6 / 400.0, rel=0.06)
    assert rep.object.found
    assert rep.object.dims_mm == pytest.approx([64.2, 25.7], rel=0.07)


def test_auto_detects_card(tmp_path):
    img = _canvas(1400, 1000)
    _rot_rect(img, (1050, 240), (400, 252), 5, color=(180, 90, 40))
    _rot_rect(img, (600, 650), (320, 130), -5)
    rep = analyze_photo(_save(tmp_path, img), reference="auto")
    assert rep.reference.type == "card" and rep.reference.found
    assert rep.object.found and rep.object.dims_mm is not None
    # 85.6/400 = 0.214 -> 320 px = 68.5 mm, 130 px = 27.8 mm
    assert rep.object.dims_mm == pytest.approx([68.5, 27.8], rel=0.08)


def test_auto_coin_without_nominal_gives_no_mm(tmp_path):
    img = _canvas()
    cv2.circle(img, (150, 150), 55, (60, 60, 60), -1)
    _rot_rect(img, (700, 500), (300, 125), 0)
    rep = analyze_photo(_save(tmp_path, img), reference="auto")
    assert rep.reference.found and rep.reference.type == "coin"
    assert rep.mm_per_px is None
    assert rep.object.found and rep.object.dims_mm is None
    assert any("номинал" in n for n in rep.notes)


def test_no_reference_no_mm(tmp_path):
    img = _canvas()
    _rot_rect(img, (600, 450), (300, 125), 0)
    rep = analyze_photo(_save(tmp_path, img), reference="auto")
    assert rep.reference.found is False
    assert rep.mm_per_px is None
    assert rep.object.found and rep.object.dims_mm is None
    assert any("Эталон" in n for n in rep.notes)


def test_empty_scene_reports_no_object(tmp_path):
    img = _canvas()
    cv2.circle(img, (150, 150), 55, (60, 60, 60), -1)  # only the coin, nothing else
    rep = analyze_photo(_save(tmp_path, img), reference="coin10")
    assert rep.reference.found
    assert rep.object.found is False
    assert any("не выделена" in n for n in rep.notes)


def test_missing_file_raises():
    with pytest.raises(PhotoError, match="не найден"):
        analyze_photo("/nonexistent/photo.jpg")


def test_broken_image_raises(tmp_path):
    p = tmp_path / "bad.jpg"
    p.write_text("not an image")
    with pytest.raises(PhotoError, match="прочитать"):
        analyze_photo(p)


def test_unknown_reference_raises(tmp_path):
    img = _canvas(200, 200)
    p = _save(tmp_path, img)
    with pytest.raises(PhotoError, match="эталон"):
        analyze_photo(p, reference="ruler")


def test_summary_text(tmp_path):
    img = _canvas()
    cv2.circle(img, (150, 150), 55, (60, 60, 60), -1)
    _rot_rect(img, (700, 500), (300, 125), 0)
    rep = analyze_photo(_save(tmp_path, img), reference="coin10")
    text = photo_summary_text(rep)
    assert "coin10" in text and "60" in text and "25" in text
    assert "подтвердить" in text
