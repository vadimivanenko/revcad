import cv2
import numpy as np
import pytest

from revcad_engine import drawing as dr
from revcad_engine.agent_backends import AgentBackendError


def _png(tmp_path, name="drawing.png"):
    img = np.full((400, 600, 3), 255, np.uint8)
    cv2.rectangle(img, (50, 50), (400, 300), (0, 0, 0), 2)
    p = tmp_path / name
    cv2.imwrite(str(p), img)
    return p


class FakeClient:
    configured = True
    backend_id = "opencode"

    def __init__(self, reply=None, raises=None):
        self._reply = reply
        self._raises = raises
        self.calls = []

    def is_configured(self):
        return self.configured

    def complete(self, messages, files=None, model=None):
        self.calls.append({"messages": messages, "files": files, "model": model})
        if self._raises is not None:
            raise self._raises
        return self._reply


def _install(monkeypatch, client):
    monkeypatch.setattr(dr, "AgentBackendClient", lambda: client)


def test_analyze_drawing_parses_vision_json(tmp_path, monkeypatch):
    reply = "```json\n" + (
        '{"template": "adapter_plate", "params": {"length_mm": "80", "width_mm": 60, '
        '"thickness_mm": "6 мм", "hole_diameter_mm": "Ø4.5", "hole_spacing_x_mm": 64, '
        '"hole_spacing_y_mm": "44"}, "found_dimensions": ["80x60x6", "4x Ø4.5", "64x44"], '
        '"summary": "Монтажная пластина", "unclear": [], "notes": ["все размеры в мм"]}\n```'
    )
    client = FakeClient(reply=reply)
    _install(monkeypatch, client)
    rep = dr.analyze_drawing(_png(tmp_path))
    assert rep.analyzed is True
    assert rep.template == "adapter_plate"
    assert rep.params["length_mm"] == 80.0
    assert rep.params["thickness_mm"] == 6.0
    assert rep.params["hole_diameter_mm"] == 4.5
    assert rep.params["hole_spacing_y_mm"] == 44.0
    assert rep.params["corner_radius_mm"] == 0  # derived default applied
    assert rep.summary == "Монтажная пластина"
    assert rep.found_dimensions[0] == "80x60x6"
    assert rep.backend == "opencode"
    assert rep.width_px == 600 and rep.height_px == 400
    # the image path is attached and the prompt lists the templates
    assert client.calls[0]["files"] == [str(rep.file)]
    prompt = client.calls[0]["messages"][0]["content"]
    assert "adapter_plate" in prompt and "keycap" in prompt


def test_analyze_drawing_reports_unclear_and_missing(tmp_path, monkeypatch):
    reply = (
        '{"template": "bracket", "params": {"length_mm": 60, "width_mm": 25}, '
        '"found_dimensions": ["60", "25"], "summary": "Уголок", '
        '"unclear": ["толщина не указана"], "notes": []}'
    )
    _install(monkeypatch, FakeClient(reply=reply))
    rep = dr.analyze_drawing(_png(tmp_path))
    assert rep.analyzed and rep.template == "bracket"
    assert rep.params["length_mm"] == 60.0
    assert any("thickness_mm" in u for u in rep.unclear)
    assert any("hole_diameter_mm" in u for u in rep.unclear)
    assert "толщина не указана" in rep.unclear


def test_analyze_drawing_unknown_template_ignored(tmp_path, monkeypatch):
    reply = '{"template": "spaceship", "params": {}, "summary": "x", "unclear": [], "notes": []}'
    _install(monkeypatch, FakeClient(reply=reply))
    rep = dr.analyze_drawing(_png(tmp_path))
    assert rep.analyzed is True and rep.template is None
    assert any("spaceship" in n for n in rep.notes)


def test_analyze_drawing_without_vision_backend(tmp_path, monkeypatch):
    class Off(FakeClient):
        configured = False

    _install(monkeypatch, Off())
    rep = dr.analyze_drawing(_png(tmp_path))
    assert rep.analyzed is False and rep.template is None
    assert any("vision" in n for n in rep.notes)


def test_analyze_drawing_backend_error(tmp_path, monkeypatch):
    _install(monkeypatch, FakeClient(raises=AgentBackendError("boom")))
    rep = dr.analyze_drawing(_png(tmp_path))
    assert rep.analyzed is False
    assert any("boom" in n for n in rep.notes)


def test_analyze_drawing_non_json_reply(tmp_path, monkeypatch):
    _install(monkeypatch, FakeClient(reply="не могу прочитать чертёж"))
    rep = dr.analyze_drawing(_png(tmp_path))
    assert rep.analyzed is False
    assert any("не-JSON" in n for n in rep.notes)


def test_analyze_drawing_passes_vision_model_env(tmp_path, monkeypatch):
    monkeypatch.setenv("REVCAD_VISION_MODEL", "opencode-go/gemini-4-argon")
    client = FakeClient(reply='{"template": null, "params": {}, "summary": "", "unclear": [], "notes": []}')
    _install(monkeypatch, client)
    rep = dr.analyze_drawing(_png(tmp_path))
    assert client.calls[0]["model"] == "opencode-go/gemini-4-argon"
    assert rep.model == "opencode-go/gemini-4-argon"


def test_analyze_drawing_errors(tmp_path):
    with pytest.raises(dr.DrawingError, match="не найден"):
        dr.analyze_drawing(tmp_path / "nope.png")
    pdf = tmp_path / "d.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    with pytest.raises(dr.DrawingError, match="PDF"):
        dr.analyze_drawing(pdf)
    bad = tmp_path / "d.xyz"
    bad.write_text("x")
    with pytest.raises(dr.DrawingError, match="не поддерживается"):
        dr.analyze_drawing(bad)
    broken = tmp_path / "broken.png"
    broken.write_text("not an image")
    with pytest.raises(dr.DrawingError, match="прочитать изображение"):
        dr.analyze_drawing(broken)


def test_drawing_summary_text(tmp_path, monkeypatch):
    reply = (
        '{"template": "spacer", "params": {"outer_diameter_mm": 12, "inner_diameter_mm": 6, '
        '"length_mm": 10}, "found_dimensions": ["Ø12", "Ø6", "10"], "summary": "Проставка", '
        '"unclear": [], "notes": []}'
    )
    _install(monkeypatch, FakeClient(reply=reply))
    rep = dr.analyze_drawing(_png(tmp_path))
    text = dr.drawing_summary_text(rep)
    assert "Чертёж" in text and "spacer" in text and "12" in text and "Проставка" in text
    empty = dr.DrawingReport(file="x.png", notes=["нет бэкенда"])
    assert "не прочитан" in dr.drawing_summary_text(empty)
