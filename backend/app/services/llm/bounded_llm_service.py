"""New-path transport: configured model, bounded input/output, explicit completion.
No pytest shortcuts: tests must mock the HTTP boundary.
"""
from dataclasses import replace
import threading
import time

from ...core.document_chat import ModelLimits, fits_budget
from .chat_protocol import request_parts, completion
from .model_transport import post_json

_GENERATION_SLOT = threading.BoundedSemaphore(1)
_MAX_REPLY_BYTES = 2 * 1024 * 1024


def _sync_bounded_chat(messages: list[dict], settings: dict, limits: ModelLimits) -> str:
    if not fits_budget(messages, limits):
        raise RuntimeError('The complete input exceeds the configured context budget. Narrow the file or question scope.')
    provider, endpoint, headers, body, verify = request_parts(messages, settings, limits)
    context = None if verify is True else verify
    deadline = time.monotonic() + limits.timeout_seconds
    if not _GENERATION_SLOT.acquire(timeout=limits.timeout_seconds):
        raise RuntimeError('The document chat model is busy. Try again later.')
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('The document chat call timed out while waiting.')
        payload = post_json(endpoint, body, headers, remaining, context=context,
                            deadline=deadline, max_reply_bytes=_MAX_REPLY_BYTES)
        return completion(payload, provider)
    finally:
        _GENERATION_SLOT.release()


def bounded_chat(messages: list[dict], settings: dict, limits: ModelLimits) -> str:
    from ...core.document_hierarchy import CURRENT_BUDGET
    from .cancellable_chat_service import CURRENT_TRANSPORT
    budget = CURRENT_BUDGET.get()
    if budget is not None:
        limits = replace(limits, timeout_seconds=budget.charge(messages, limits))
    transport = CURRENT_TRANSPORT.get()
    if transport is not None:
        return transport.call(messages, settings, limits)
    return _sync_bounded_chat(messages, settings, limits)
