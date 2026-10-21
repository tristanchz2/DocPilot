"""Agent feature switch and execution limits loaded from the environment."""
import os
from dataclasses import dataclass, field

from ..core.document_chat import ModelLimits


def flag(name: str) -> bool:
    value = os.getenv(name, "true").strip().lower()
    if value not in ("true", "false"):
        raise RuntimeError(f"{name} must be true or false.")
    return value == "true"


def enabled() -> bool:
    return flag("AGENTS_ENABLED")


@dataclass(frozen=True)
class AgentConfig:
    max_rounds: int = 6
    max_tools: int = 8
    max_model_calls: int = 16
    max_input_units: int = 160000
    max_output_tokens: int = 16000
    tool_result_bytes: int = 18000
    total_seconds: int = 180
    verification_enabled: bool = True
    verification_revisions: int = 3
    limits: ModelLimits = field(default_factory=lambda: ModelLimits(32768, 2048, 45))

    @classmethod
    def load(cls):
        def number(name, default, low, high):
            try:
                value = int(os.getenv(name, str(default)))
                if not low <= value <= high:
                    raise ValueError()
                return value
            except ValueError:
                raise RuntimeError(f"{name} must be between {low} and {high}.") from None
        context = number("AGENT_CONTEXT_UNITS", 32768, 4096, 200000)
        output = number("AGENT_OUTPUT_TOKENS", 2048, 256, 8192)
        if output + 512 >= context:
            raise RuntimeError("AGENT_CONTEXT_UNITS must exceed output and safety reserves.")
        return cls(
            verification_enabled=flag("VERIFICATION_ENABLED"),
            verification_revisions=number("VERIFICATION_MAX_REVISIONS", 3, 0, 3),
            max_rounds=number("AGENT_MAX_ROUNDS", 6, 1, 12),
            max_tools=number("AGENT_MAX_TOOL_CALLS", 8, 1, 24),
            total_seconds=number("AGENT_TIMEOUT_SECONDS", 180, 10, 180),
            limits=ModelLimits(context, output, 45),
        )
