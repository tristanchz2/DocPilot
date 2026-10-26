"""Tracing for model calls: one log line per request, reply and failure.

One line per call makes it obvious where the token budget and the rate limits go: which
stage talked to the model, how big the prompt was, how long it took, and how it failed.
Everything goes to the ``app.llm`` logger, so ``LOG_LEVEL=INFO`` shows it.

Callers that cannot wrap their call in ``call_context`` (services that build their own
HTTP request) pass ``what=`` explicitly instead.
"""
import contextvars
import logging
import time
from contextlib import contextmanager

logger = logging.getLogger("app.llm")

# The stage that is currently talking to the model, e.g. "requirement extraction p1/3".
# ask_json (and the other callers) set it, the transport reads it for its log line.
CURRENT_CALL: contextvars.ContextVar[str] = contextvars.ContextVar("llm_call", default="")


@contextmanager
def call_context(label: str):
    """Name the model calls made inside this block, so the log line says what they were for."""
    token = CURRENT_CALL.set(label)
    try:
        yield
    finally:
        CURRENT_CALL.reset(token)


def name(what: str | None = None) -> str:
    return what or CURRENT_CALL.get() or "chat"


def name_or(fallback: str) -> str:
    """The stage set by ``call_context``, or ``fallback`` when nothing set one."""
    return CURRENT_CALL.get() or fallback


def log_request(provider: str, model: str, prompt_chars: int, timeout: float, *, what: str | None = None) -> float:
    logger.info(
        "LLM -> %-26s | %s/%s | prompt=%d ch | timeout=%ds",
        name(what),
        provider,
        model,
        prompt_chars,
        round(timeout),
    )
    return time.monotonic()


def log_reply(started: float, provider: str, model: str, reply_chars: int, *, what: str | None = None) -> None:
    logger.info(
        "LLM <- %-26s | %s/%s | %.2fs | reply=%d ch",
        name(what),
        provider,
        model,
        time.monotonic() - started,
        reply_chars,
    )


def log_failure(started: float, provider: str, model: str, error: object, *, what: str | None = None) -> None:
    logger.warning(
        "LLM !! %-26s | %s/%s | %.2fs | %s",
        name(what),
        provider,
        model,
        time.monotonic() - started,
        error,
    )
