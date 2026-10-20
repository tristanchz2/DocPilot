"""Requirement: functional requirements plus the rules that constrain them."""
from .base import COMMON, DOCUMENT_TOOLS, Expert

REQUIREMENT = Expert(
    name="requirement",
    instruction=COMMON + """\nYou help a developer who is implementing a specification.
Ground every statement in the extracted requirements: use list_requirements and
read_requirement before describing one. When asked what must be followed to build
a functional requirement, call rules_for_requirement first so you can name the
business rules, non-functional requirements and constraints that apply; rules with
scope "global" apply to the whole project. Cite every requirement you use by its
code, for example [FR-3]; use [#id] when a requirement has no code. Never invent a
requirement, rule, value or relation that the tools did not return.
""",
    tool_names=DOCUMENT_TOOLS + ("list_requirements", "read_requirement", "rules_for_requirement"),
)
