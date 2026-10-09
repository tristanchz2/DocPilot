"""Request-local limits. Byte admission units are conservative, not usage tokens."""
import os
import time
from contextvars import ContextVar
from dataclasses import dataclass

from .document_chat import input_units


def number(name, default, low, high, kind=int):
    try:
        value = kind(os.environ.get(name, str(default)))
        if not low <= value <= high:
            raise ValueError()
        return value
    except ValueError:
        raise RuntimeError(f'{name} must be between {low} and {high}.') from None


@dataclass(frozen=True)
class HierarchyConfig:
    groups: int = 6
    levels: int = 2
    calls: int = 12
    note_tokens: int = 768
    note_bytes: int = 8192
    input_units: int = 120000
    output_tokens: int = 12000
    total_seconds: float = 180
    final_seconds: float = 45
    reduction: float = .20

    @classmethod
    def load(cls):
        p = 'DOCUMENT_HIERARCHY_'
        config = cls(
            number(p+'MAX_GROUPS', 6, 2, 64), number(p+'MAX_MERGE_LEVELS', 2, 0, 8),
            number(p+'MAX_CALLS', 12, 3, 128), number(p+'NOTE_OUTPUT_TOKENS', 768, 64, 4096),
            number(p+'NOTE_MAX_BYTES', 8192, 256, 65536),
            number(p+'MAX_TOTAL_INPUT_UNITS', 120000, 1024, 2000000),
            number(p+'MAX_TOTAL_OUTPUT_TOKENS', 12000, 256, 100000),
            number(p+'TOTAL_TIMEOUT_SECONDS', 180, 10, 180, float),
            number(p+'FINAL_RESERVE_SECONDS', 45, 1, 120, float),
            number(p+'MIN_REDUCTION_RATIO', .20, .01, .90, float))
        if config.final_seconds >= config.total_seconds:
            raise RuntimeError('The final time reserve must be smaller than the total deadline.')
        return config


class JobBudget:
    def __init__(self, config, active=True):
        self.active = active
        self.config = config
        self.deadline = time.monotonic() + config.total_seconds
        self.calls = self.inputs = self.outputs = 0
        self.final_reserved = False
        self.usage = []

    def remaining(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('Document processing reached its total deadline; no complete answer was returned.')
        return remaining

    def check_plan(self, calls, inputs, outputs):
        if (self.calls + calls > self.config.calls or self.inputs + inputs > self.config.input_units
                or self.outputs + outputs > self.config.output_tokens):
            raise RuntimeError('The complete hierarchy exceeds the shared call/input/output budget. Narrow the scope.')
        if self.remaining() <= self.config.final_seconds + max(0, calls-1):
            raise RuntimeError('Insufficient time remains for complete hierarchical processing.')

    def charge(self, messages, limits):
        if self.active:
            self.check_capacity(1, input_units(messages), limits.max_output_tokens)
        remaining = self.remaining()
        if self.final_reserved:
            remaining -= self.config.final_seconds
        if remaining <= 0:
            raise RuntimeError('The hierarchy exhausted its processing time reserve.')
        self.calls += 1
        self.inputs += input_units(messages)
        self.outputs += limits.max_output_tokens
        return min(limits.timeout_seconds, remaining)

    def check_capacity(self, calls, inputs, outputs):
        if (self.calls+calls > self.config.calls or self.inputs+inputs > self.config.input_units
                or self.outputs+outputs > self.config.output_tokens):
            raise RuntimeError('The shared call/input/output budget is exhausted; no complete answer was returned.')


CURRENT_BUDGET = ContextVar('document_job_budget', default=None)
