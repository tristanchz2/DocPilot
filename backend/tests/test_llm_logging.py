"""Every model call leaves one line in the log, and a rate limit says so.

These tests pin the behaviour that makes a stuck upload diagnosable: which stage called the
model, how long it took, and whether the provider pushed back with HTTP 429.
"""
import io
import json
import logging
import urllib.error
import urllib.request

import pytest

from app.core import logging_config
from app.services.llm import llm_trace
from app.services.llm.llm_service import chat_complete


class _Reply:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self.read1 = io.BytesIO(payload).read1

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> "_Reply":
        return self

    def __exit__(self, *_: object) -> bool:
        return False


def _online() -> dict:
    return {"chat_provider": "online", "chat_base_url": "https://openrouter.ai/api/v1", "chat_model": "gpt-4o-mini", "chat_api_key": "sk-test"}


def test_a_chat_call_is_logged_with_the_stage_that_made_it(monkeypatch, caplog):
    payload = json.dumps({"choices": [{"message": {"content": "hello"}}]}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda *args, **kwargs: _Reply(payload))

    with caplog.at_level(logging.INFO, logger="app.llm"):
        with llm_trace.call_context("requirement extraction p1/3"):
            assert chat_complete("system", "user", _online()) == "hello"

    assert "LLM ->" in caplog.text and "LLM <-" in caplog.text
    assert "requirement extraction p1/3" in caplog.text
    assert "online/gpt-4o-mini" in caplog.text


def test_a_rate_limit_is_logged_and_the_error_says_so(monkeypatch, caplog):
    def rate_limited(*args, **kwargs):
        raise urllib.error.HTTPError(
            "https://openrouter.ai/api/v1/chat/completions",
            429,
            "Too Many Requests",
            {},  # type: ignore[arg-type]
            io.BytesIO(b'{"error":"rate limit exceeded"}'),
        )

    monkeypatch.setattr(urllib.request, "urlopen", rate_limited)

    with caplog.at_level(logging.WARNING, logger="app.llm"):
        with pytest.raises(RuntimeError, match="rate limiting"):
            chat_complete("system", "user", _online())

    assert "HTTP 429" in caplog.text
    assert "rate limit exceeded" not in caplog.text


def test_ask_json_names_the_stage_for_every_call(caplog):
    from app.services.llm.llm_json import ask_json

    seen: list[str] = []

    def complete(system, user, settings, timeout):
        seen.append(llm_trace.name())
        return json.dumps({"ok": True})

    labels = []
    for part in (1, 2):
        labels.append(
            ask_json(
                "system",
                "prompt",
                {},
                lambda reply: json.loads(reply),
                complete=complete,
                timeout=10,
                part=part,
                total=2,
                what="requirement extraction",
            )
        )

    assert labels == [{"ok": True}, {"ok": True}]
    assert seen == ["requirement extraction p1/2", "requirement extraction p2/2"]


def test_log_level_follows_the_environment(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "debug")
    assert logging_config._level() == logging.DEBUG
    monkeypatch.setenv("LOG_LEVEL", "")
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "yes")
    assert logging_config._level() == logging.WARNING
