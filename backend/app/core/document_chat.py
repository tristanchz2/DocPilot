"""Opt-in settings for the new paths. Legacy RAG does not require these settings."""
import json
import os
from dataclasses import dataclass


def feature_enabled(name: str) -> bool:
    value = os.environ.get(name, 'false').strip().lower()
    if value not in ('true', 'false'):
        raise RuntimeError(f'{name} must be true or false.')
    return value == 'true'


@dataclass(frozen=True)
class ModelLimits:
    context_tokens: int
    max_output_tokens: int
    timeout_seconds: float
    safety_tokens: int = 512


def model_limits(settings: dict) -> ModelLimits:
    key = f"{settings.get('chat_provider', 'ollama').strip().lower()}/{settings.get('chat_model', 'llama3.2').strip()}"
    try:
        profiles = json.loads(os.environ.get('DOCUMENT_CHAT_MODEL_LIMITS', '{}'))
        profile = profiles[key]
        context = profile['context_tokens']
        output = profile['max_output_tokens']
        timeout = profile['timeout_seconds']
        if (type(context) is not int or type(output) is not int
                or type(timeout) not in (int, float)
                or not 1 <= output < context <= 1_000_000
                or not 0 < timeout <= 180 or context <= output + 512):
            raise ValueError()
        return ModelLimits(context, output, float(timeout))
    except (KeyError, TypeError, ValueError):
        raise RuntimeError(f'DOCUMENT_CHAT_MODEL_LIMITS needs valid context_tokens, max_output_tokens and timeout_seconds for {key}.') from None


def input_units(messages: list[dict]) -> int:
    # Conservative UTF-8 byte admission units, NOT actual model token usage.
    # Reserve additional space for chat framing. Never truncate a message.
    return sum(len(m['content'].encode('utf-8')) + 32 for m in messages) + 32


def fits_budget(messages: list[dict], limits: ModelLimits) -> bool:
    return input_units(messages) + limits.max_output_tokens + limits.safety_tokens <= limits.context_tokens
