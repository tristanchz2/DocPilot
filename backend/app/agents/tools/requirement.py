"""Requirements and the rules attached to them, for the Requirement expert."""
from pydantic import Field

from ... import database as db
from ..context import AgentContext
from .base import Arguments, Page, Tool, page

KINDS = ("functional", "non_functional", "business_rule", "constraint", "other")
LIST_FIELDS = ("id", "code", "title", "text", "kind", "status")


class Requirement(Arguments):
    requirement_id: int = Field(ge=1)


class ListRequirements(Page):
    kind: str = Field(default="", max_length=20)


def requirement_tools(ctx: AgentContext) -> list[Tool]:
    """Bind requirement lookups; constructing the definitions performs no I/O."""
    def list_requirements(args: ListRequirements):
        # Draft FRs are not authoritative yet, so the expert only sees confirmed ones (plus rules).
        rows = db.list_project_requirements(ctx.project_id, ctx.user_id, include_drafts=False)
        if args.kind:
            rows = [row for row in rows if row["kind"] == args.kind]
        return page([{field: row.get(field) for field in LIST_FIELDS} for row in rows], args)

    def read_requirement(args: Requirement):
        row = db.find_requirement(args.requirement_id, ctx.project_id, ctx.user_id)
        if row is None:
            return {"error": "Requirement not found in this project."}
        ctx.remember_requirements([row])
        return {"requirement": {field: row.get(field) for field in LIST_FIELDS}}

    def rules_for_requirement(args: Requirement):
        row = db.find_requirement(args.requirement_id, ctx.project_id, ctx.user_id)
        if row is None:
            return {"error": "Requirement not found in this project."}
        overrides = db.list_rule_overrides(ctx.project_id, args.requirement_id)
        links = [
            *db.list_fr_rules(ctx.project_id, ctx.user_id, args.requirement_id),
            *(link for link in db.list_global_rules(ctx.project_id, ctx.user_id)
              if overrides.get(link["rule_id"]) != "dismissed"),
        ]
        ctx.remember_requirements([row, *(
            {"id": link["rule_id"], "code": link["rule_code"], "title": link["rule_title"],
             "kind": link["rule_kind"]}
            for link in links
        )])
        return {
            "requirement": {"id": row["id"], "code": row["code"], "kind": row["kind"]},
            "rules": [
                {"scope": link["scope"], "strength": link["strength"], "rule_id": link["rule_id"],
                 "code": link["rule_code"], "kind": link["rule_kind"], "title": link["rule_title"],
                 "text": link["rule_text"], "rationale": link["rationale"]}
                for link in links
            ],
        }

    return [
        Tool("list_requirements",
             "List the project's extracted requirements with ids, codes and kinds. Optional kind filter "
             "(functional, non_functional, business_rule, constraint, other).",
             ListRequirements, list_requirements),
        Tool("read_requirement", "Read one requirement's full text by its id.", Requirement, read_requirement),
        Tool("rules_for_requirement",
             "List the business rules, non-functional requirements and constraints that apply to one functional "
             "requirement. Scope 'global' applies to the whole project.",
             Requirement, rules_for_requirement),
    ]
