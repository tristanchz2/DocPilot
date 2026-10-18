"""Shared tool definition, strict arguments, pagination and source formatting."""
from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field

from ..context import AgentContext


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Page(Arguments):
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=10, ge=1, le=20)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: type[BaseModel]
    run: Callable

    def schema(self):
        return {"type": "function", "function": {"name": self.name,
                "description": self.description, "parameters": self.arguments.model_json_schema()}}


def page(rows: list[dict], args: Page) -> dict:
    selected = rows[args.offset:args.offset + args.limit]
    return {"items": selected, "total": len(rows),
            "next_offset": args.offset + len(selected) if args.offset + len(selected) < len(rows) else None}


def sources_result(ctx: AgentContext, rows: list[dict]) -> list[dict]:
    sources = []
    for row in rows:
        doc = ctx.document(row["document_id"])
        sources.append(ctx.source(row, doc["filename"]))
    ctx.remember(sources)
    return [source.model_dump() for source in sources]
