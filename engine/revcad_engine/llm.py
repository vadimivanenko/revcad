"""LLM clients for the RevCAD interviewer: built-in API and CLI-agent backends.

Environment:
- ``DEEPSEEK_API_KEY`` (or fallback ``REVCAD_LLM_API_KEY``) — enables the API client;
- ``REVCAD_LLM_BASE_URL`` — default ``https://api.deepseek.com``;
- ``REVCAD_LLM_MODEL`` — default ``deepseek-chat``;
- ``REVCAD_LLM_BACKEND`` — ``auto`` (default) | ``deepseek``/``api`` |
  ``opencode|claude|codex|gemini|copilot|cursor|custom`` | ``none``/``off``.

``create_llm_client()`` picks the active backend (see ``select_llm_backend``)
and always returns an object with the ``is_configured()`` / ``complete()``
interface — an offline null-client when no backend is available.

Never writes to stdout: stdout is reserved for the CLI JSON protocol.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from . import agent_backends
from .agent_backends import AgentBackendClient

log = logging.getLogger("revcad_engine.llm")

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
_REQUEST_TIMEOUT_S = 60

_API_BACKENDS = frozenset({"deepseek", "api"})
_AGENT_BACKENDS = frozenset(
    {"opencode", "claude", "codex", "gemini", "copilot", "cursor", "custom"}
)
_OFFLINE_BACKENDS = frozenset({"none", "off", "disabled", "offline"})
_AUTO_BACKENDS = frozenset({"", "auto"})

_ORIGINAL_AGENT_CLIENT = AgentBackendClient


class LLMNotConfigured(RuntimeError):
    """Raised when ``complete`` is called without an API key."""


class LLMError(RuntimeError):
    """Raised when the LLM provider returns an unusable response."""


def _clean(value: str | None) -> str:
    return value.strip() if isinstance(value, str) else ""


class LLMClient:
    """Thin wrapper around ``openai.OpenAI`` chat completions (JSON mode).

    Environment variables are read at call time unless explicit overrides were
    passed to the constructor, so tests and long-running processes can change
    configuration without recreating clients.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ) -> None:
        self._api_key_override = api_key
        self._base_url_override = base_url
        self._model_override = model

    # -- configuration -----------------------------------------------------
    @property
    def api_key(self) -> str:
        if self._api_key_override is not None:
            return _clean(self._api_key_override)
        return _clean(os.environ.get("DEEPSEEK_API_KEY")) or _clean(
            os.environ.get("REVCAD_LLM_API_KEY")
        )

    @property
    def base_url(self) -> str:
        if self._base_url_override is not None:
            value = _clean(self._base_url_override)
        else:
            value = _clean(os.environ.get("REVCAD_LLM_BASE_URL"))
        return value or DEFAULT_BASE_URL

    @property
    def model(self) -> str:
        if self._model_override is not None:
            value = _clean(self._model_override)
        else:
            value = _clean(os.environ.get("REVCAD_LLM_MODEL"))
        return value or DEFAULT_MODEL

    def is_configured(self) -> bool:
        return bool(self.api_key)

    # -- transport ---------------------------------------------------------
    def complete(self, messages: list[dict[str, Any]]) -> str:
        """Send chat messages and return the assistant content as a string."""
        if not self.is_configured():
            raise LLMNotConfigured(
                "LLM не настроен: задайте DEEPSEEK_API_KEY (или REVCAD_LLM_API_KEY)."
            )

        # Imported lazily so offline mode never pays for / depends on openai import.
        from openai import OpenAI

        client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
        )
        try:
            response = client.chat.completions.create(
                model=self.model,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0.2,
                timeout=_REQUEST_TIMEOUT_S,
            )
        except Exception as exc:  # network / auth / provider errors
            log.warning("LLM request failed: %s", exc)
            raise LLMError(f"Ошибка обращения к LLM: {exc}") from exc

        try:
            content = response.choices[0].message.content
        except (AttributeError, IndexError, TypeError) as exc:
            log.warning("LLM returned an unexpected response shape: %r", exc)
            raise LLMError("LLM вернул ответ неожиданного формата.") from exc
        if content is None:
            return ""
        return str(content)


class OfflineLLMClient:
    """Null-object client used when the LLM backend is disabled/unavailable."""

    backend_id: str | None = None

    def is_configured(self) -> bool:
        return False

    def complete(self, messages: list[dict[str, Any]]) -> str:
        raise LLMNotConfigured(
            "LLM не настроен: выбран офлайн-режим (REVCAD_LLM_BACKEND=none)."
        )


def _agent_client_class() -> type:
    """Return the AgentBackendClient class, honouring test monkeypatches.

    Prefer a patched ``revcad_engine.llm.AgentBackendClient``; otherwise read
    the canonical class from ``agent_backends`` so patching either module works.
    """
    if AgentBackendClient is not _ORIGINAL_AGENT_CLIENT:
        return AgentBackendClient
    return agent_backends.AgentBackendClient


def _backend_choice(preferred: str | None = None) -> str:
    if preferred is not None:
        raw = preferred
    else:
        raw = os.environ.get("REVCAD_LLM_BACKEND")
    return _clean(raw).lower()


def select_llm_backend(preferred: str | None = None) -> tuple[Any, str | None]:
    """Choose the active LLM backend.

    Returns ``(client, active_id)`` where ``client`` always implements
    ``is_configured()`` and ``complete(messages)``.
    """
    choice = _backend_choice(preferred)

    if choice in _OFFLINE_BACKENDS:
        return OfflineLLMClient(), None

    if choice in _API_BACKENDS:
        client = LLMClient()
        return client, ("deepseek" if client.is_configured() else None)

    if choice in _AGENT_BACKENDS:
        client = _agent_client_class()(choice)
        return client, (choice if client.is_configured() else None)

    if choice in _AUTO_BACKENDS:
        api = LLMClient()
        if api.is_configured():
            return api, "deepseek"
        agent = _agent_client_class()()
        if agent.is_configured():
            active = getattr(agent, "backend_id", None)
            return agent, (str(active) if active else None)
        return OfflineLLMClient(), None

    log.warning("unknown REVCAD_LLM_BACKEND %r; using offline interviewer", choice)
    return OfflineLLMClient(), None


def create_llm_client(preferred: str | None = None) -> Any:
    """Factory returning the active LLM client (same interface for all modes)."""
    return select_llm_backend(preferred)[0]


def active_backend_id(preferred: str | None = None) -> str | None:
    """Return the active backend id (``deepseek`` / agent id / ``None``)."""
    return select_llm_backend(preferred)[1]
