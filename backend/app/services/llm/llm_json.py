import logging
from typing import Callable, TypeVar

from .llm_trace import call_context
from ...core.strict_json import strict_json_loads

logger = logging.getLogger(__name__)

RETRY_NOTE = "\n\nYour previous reply wasn't a valid JSON object in the required shape. Reply with the JSON object only."

T = TypeVar("T")


class JsonReplyError(RuntimeError):
    pass


def json_object(reply: str) -> dict:
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        raise JsonReplyError("The reply contains no JSON object.")
    try:
        data = strict_json_loads(reply[start : end + 1])
    except (ValueError, TypeError) as exc:
        raise JsonReplyError(str(exc)) from None
    if not isinstance(data, dict):
        raise JsonReplyError("The reply isn't a JSON object.")
    return data


def ask_json(
    system: str,
    prompt: str,
    user_settings: dict | None,
    parse: Callable[[str], T],
    *,
    complete: Callable,
    timeout: float,
    part: int,
    total: int,
    what: str,
) -> T:
    with call_context(f"{what} p{part}/{total}"):
        try:
            return parse(complete(system, prompt, user_settings, timeout=timeout))
        except JsonReplyError as problem:
            logger.warning("%s reply for part %d of %d wasn't usable (%s); asking once more", what, part, total, problem)
            with call_context(f"{what} p{part}/{total} retry"):
                try:
                    return parse(complete(system, prompt + RETRY_NOTE, user_settings, timeout=timeout))
                except JsonReplyError:
                    raise JsonReplyError(
                        f"The chat model didn't return usable {what} JSON for part {part} of {total}. "
                        "Retry, or choose a stronger chat model in Settings."
                    ) from None
