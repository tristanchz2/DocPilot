"""Expert registry: database projects.expert selects one of these definitions."""
from .academic import ACADEMIC
from .base import Expert
from .basic import BASIC

EXPERTS = {expert.name: expert for expert in (BASIC, ACADEMIC)}

__all__ = ["EXPERTS", "Expert", "BASIC", "ACADEMIC"]
