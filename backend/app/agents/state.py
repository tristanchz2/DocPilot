"""Request-local graph state. Credentials and service handles live outside state."""
from typing import TypedDict, NotRequired


class AgentState(TypedDict):
    messages: list[dict]
    rounds: int
    phase: NotRequired[str]
