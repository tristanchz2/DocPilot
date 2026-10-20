"""Expert registry: database projects.expert selects one of these definitions."""
from .academic import ACADEMIC
from .base import Expert
from .basic import BASIC
from .requirement import REQUIREMENT

EXPERTS = {expert.name: expert for expert in (BASIC, ACADEMIC, REQUIREMENT)}

__all__ = ["EXPERTS", "Expert", "BASIC", "ACADEMIC", "REQUIREMENT"]
