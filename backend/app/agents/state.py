"""Request-local graph state. Credentials and service handles live outside state."""
from typing import TypedDict


class AgentState(TypedDict):
    messages: list[dict]
    rounds: int
