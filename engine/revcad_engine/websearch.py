"""Optional web search used by the AI interviewer's `research` action.

Configuration (environment):
  REVCAD_SEARCH_PROVIDER  brave | tavily | custom   (default: auto-detect)
  REVCAD_SEARCH_API_KEY   API key for Brave Search API or Tavily
  REVCAD_SEARCH_URL       URL of a custom JSON search proxy
                          (GET ?q=...&limit=N -> {"results":[{"title","url","snippet"}]})

If nothing is configured, ``search_available()`` is False and ``search_web()``
raises WebSearchError. The interviewer then tells the model that web search is
unavailable and the model falls back to the built-in reference library and its
own knowledge of standards.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any

USER_AGENT = "RevCAD/0.1 (+local CAD assistant; web search)"


class WebSearchError(RuntimeError):
    """Raised when web search is not configured or fails."""


def _clean(value: str | None) -> str:
    return value.strip() if isinstance(value, str) else ""


def _provider() -> str:
    p = _clean(os.environ.get("REVCAD_SEARCH_PROVIDER")).lower()
    if p in ("brave", "tavily", "custom"):
        return p
    if _clean(os.environ.get("REVCAD_SEARCH_URL")):
        return "custom"
    if _clean(os.environ.get("REVCAD_SEARCH_API_KEY")):
        return "brave"
    return "none"


def search_available() -> bool:
    provider = _provider()
    if provider == "custom":
        return bool(_clean(os.environ.get("REVCAD_SEARCH_URL")))
    if provider in ("brave", "tavily"):
        return bool(_clean(os.environ.get("REVCAD_SEARCH_API_KEY")))
    return False


def _http_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> Any:
    data = None
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def search_web(
    query: str, limit: int = 5, timeout: float = 15.0
) -> list[dict[str, str]]:
    """Run a web search and return ``[{title, url, snippet}]`` (best first)."""
    q = (query or "").strip()
    if not q:
        raise WebSearchError("пустой поисковый запрос")
    provider = _provider()
    key = _clean(os.environ.get("REVCAD_SEARCH_API_KEY"))
    limit = max(1, min(int(limit), 10))
    try:
        if provider == "brave":
            if not key:
                raise WebSearchError("REVCAD_SEARCH_API_KEY не задан")
            url = "https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode(
                {"q": q, "count": limit}
            )
            data = _http_json(
                url, headers={"X-Subscription-Token": key}, timeout=timeout
            )
            rows = (data.get("web") or {}).get("results") or []
            out = [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "snippet": r.get("description", ""),
                }
                for r in rows[:limit]
            ]
        elif provider == "tavily":
            if not key:
                raise WebSearchError("REVCAD_SEARCH_API_KEY не задан")
            data = _http_json(
                "https://api.tavily.com/search",
                payload={"api_key": key, "query": q, "max_results": limit},
                timeout=timeout,
            )
            rows = data.get("results") or []
            out = [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "snippet": r.get("content", ""),
                }
                for r in rows[:limit]
            ]
        elif provider == "custom":
            base = _clean(os.environ.get("REVCAD_SEARCH_URL"))
            sep = "&" if "?" in base else "?"
            url = base + sep + urllib.parse.urlencode({"q": q, "limit": limit})
            data = _http_json(
                url,
                headers={"X-API-Key": key} if key else None,
                timeout=timeout,
            )
            rows = data.get("results") or []
            out = [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "snippet": r.get("snippet", ""),
                }
                for r in rows[:limit]
            ]
        else:
            raise WebSearchError(
                "веб-поиск не настроен: задайте REVCAD_SEARCH_API_KEY (Brave/Tavily) "
                "или REVCAD_SEARCH_URL"
            )
    except WebSearchError:
        raise
    except Exception as exc:  # noqa: BLE001 - network / JSON errors
        raise WebSearchError(f"ошибка веб-поиска: {exc}") from exc
    return [r for r in out if r.get("title") or r.get("snippet")]
