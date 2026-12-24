import pytest

from revcad_engine import websearch as ws


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("REVCAD_SEARCH_PROVIDER", "REVCAD_SEARCH_API_KEY", "REVCAD_SEARCH_URL"):
        monkeypatch.delenv(name, raising=False)


def test_not_configured():
    assert ws.search_available() is False
    with pytest.raises(ws.WebSearchError, match="не настроен|не задан"):
        ws.search_web("608 bearing dimensions")


def test_brave_provider(monkeypatch):
    monkeypatch.setenv("REVCAD_SEARCH_API_KEY", "k")
    monkeypatch.setenv("REVCAD_SEARCH_PROVIDER", "brave")
    captured = {}

    def fake(url, *, headers=None, payload=None, timeout=15.0):
        captured["url"] = url
        captured["headers"] = headers
        return {
            "web": {
                "results": [
                    {"title": "608 bearing", "url": "https://x", "description": "8x22x7 mm"},
                    {"title": "Second", "url": "https://y", "description": "other"},
                ]
            }
        }

    monkeypatch.setattr(ws, "_http_json", fake)
    assert ws.search_available() is True
    res = ws.search_web("608 bearing", limit=1)
    assert len(res) == 1
    assert res[0] == {"title": "608 bearing", "url": "https://x", "snippet": "8x22x7 mm"}
    assert "api.search.brave.com" in captured["url"]
    assert captured["headers"]["X-Subscription-Token"] == "k"


def test_tavily_provider(monkeypatch):
    monkeypatch.setenv("REVCAD_SEARCH_API_KEY", "tv")
    monkeypatch.setenv("REVCAD_SEARCH_PROVIDER", "tavily")
    captured = {}

    def fake(url, *, headers=None, payload=None, timeout=15.0):
        captured["payload"] = payload
        return {
            "results": [
                {"title": "VESA", "url": "https://v", "content": "75x75 and 100x100"},
            ]
        }

    monkeypatch.setattr(ws, "_http_json", fake)
    res = ws.search_web("VESA mount spacings")
    assert res[0]["snippet"] == "75x75 and 100x100"
    assert captured["payload"]["api_key"] == "tv"
    assert captured["payload"]["max_results"] == 5


def test_custom_provider(monkeypatch):
    monkeypatch.setenv("REVCAD_SEARCH_URL", "http://127.0.0.1:9999/search")
    monkeypatch.setenv("REVCAD_SEARCH_API_KEY", "ck")
    assert ws.search_available() is True
    captured = {}

    def fake(url, *, headers=None, payload=None, timeout=15.0):
        captured["url"] = url
        captured["headers"] = headers
        return {"results": [{"title": "T", "url": "u", "snippet": "s"}]}

    monkeypatch.setattr(ws, "_http_json", fake)
    res = ws.search_web("keycap 2u")
    assert res == [{"title": "T", "url": "u", "snippet": "s"}]
    assert captured["url"].startswith("http://127.0.0.1:9999/search?")
    assert captured["headers"]["X-API-Key"] == "ck"


def test_network_error_is_wrapped(monkeypatch):
    monkeypatch.setenv("REVCAD_SEARCH_API_KEY", "k")

    def fake(url, *, headers=None, payload=None, timeout=15.0):
        raise OSError("connection refused")

    monkeypatch.setattr(ws, "_http_json", fake)
    with pytest.raises(ws.WebSearchError, match="ошибка веб-поиска"):
        ws.search_web("anything")


def test_empty_query(monkeypatch):
    monkeypatch.setenv("REVCAD_SEARCH_API_KEY", "k")
    with pytest.raises(ws.WebSearchError, match="пустой"):
        ws.search_web("   ")


def test_auto_detect_brave_from_key(monkeypatch):
    monkeypatch.setenv("REVCAD_SEARCH_API_KEY", "k")
    assert ws.search_available() is True
    assert ws._provider() == "brave"
