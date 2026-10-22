"""Agent feature switch and execution limits loaded from the environment."""
import os
from dataclasses import dataclass, field

from ..core.document_chat import ModelLimits


def enabled() -> bool:
    value = os.getenv("AGENTS_ENABLED", "true").strip().lower()
    if value not in ("true", "false"):
        raise RuntimeError("AGENTS_ENABLED must be true or false.")
    return value == "true"


@dataclass(frozen=True)
class AgentConfig:
    max_rounds: int = 6
    max_tools: int = 8
    max_model_calls: int = 12
    max_input_units: int = 300000
    max_output_tokens: int = 20000
    tool_result_bytes: int = 18000
    total_seconds: int = 180
    verification_rounds: int = 4
    verification_tools: int = 6
    verification_revisions: int = 1
    decision_output_tokens: int = 1024
    verification_output_tokens: int = 1024
    revision_output_tokens: int = 4096
    decision_timeout: int = 30
    verification_timeout: int = 30
    revision_timeout: int = 60
    limits: ModelLimits = field(default_factory=lambda: ModelLimits(65536, 4096, 60))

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
        context = number("AGENT_CONTEXT_UNITS", 65536, 4096, 200000)
        output = number("AGENT_OUTPUT_TOKENS", 4096, 256, 8192)
        decision = number("AGENT_DECISION_OUTPUT_TOKENS", 1024, 128, 4096)
        verification = number("AGENT_VERIFICATION_OUTPUT_TOKENS", 1024, 256, 4096)
        revision = number("AGENT_REVISION_OUTPUT_TOKENS", 4096, 256, 8192)
        if max(output, decision, verification, revision) + 512 >= context:
            raise RuntimeError("AGENT_CONTEXT_UNITS must exceed output and safety reserves.")
        return cls(
            verification_rounds=number("VERIFICATION_MAX_ROUNDS", 4, 1, 6),
            verification_tools=number("VERIFICATION_MAX_TOOL_CALLS", 6, 0, 12),
            verification_revisions=number("VERIFICATION_MAX_REVISIONS", 1, 0, 3),
            max_model_calls=number("AGENT_MAX_MODEL_CALLS", 12, 2, 64),
            max_input_units=number("AGENT_MAX_TOTAL_INPUT_UNITS", 300000, 8192, 2000000),
            max_output_tokens=number("AGENT_MAX_TOTAL_OUTPUT_TOKENS", 20000, 1024, 100000),
            decision_output_tokens=decision,
            verification_output_tokens=verification,
            revision_output_tokens=revision,
            decision_timeout=number("AGENT_DECISION_TIMEOUT_SECONDS", 30, 1, 180),
            verification_timeout=number("AGENT_VERIFICATION_TIMEOUT_SECONDS", 30, 1, 180),
            revision_timeout=number("AGENT_REVISION_TIMEOUT_SECONDS", 60, 1, 180),
            max_rounds=number("AGENT_MAX_ROUNDS", 6, 1, 12),
            max_tools=number("AGENT_MAX_TOOL_CALLS", 8, 1, 24),
            total_seconds=number("AGENT_TIMEOUT_SECONDS", 180, 10, 180),
            limits=ModelLimits(context, output, number("AGENT_ANSWER_TIMEOUT_SECONDS", 60, 1, 180)),
        )
