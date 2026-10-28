"""Concepts, learning progress and unsaved practice drafts for Academic."""
from typing import Literal

from pydantic import Field

from ... import database as db
from ...services.llm.bounded_llm_service import bounded_chat
from ...services.academic.study_service import mastery_score, prepare_study_items
from ..context import AgentContext
from .base import Arguments, Page, Tool, page, sources_result


class Concept(Arguments):
    concept_id: int = Field(ge=1)


class ReviewAttempts(Concept):
    limit: int = Field(default=6, ge=1, le=12)


class Mistakes(Page):
    source: Literal["all", "flashcard", "quiz", "assessment"] = "all"
    attempt_id: int | None = Field(default=None, ge=1)
    question_id: int | None = Field(default=None, ge=1)


class Practice(Arguments):
    kind: Literal["flashcard", "quiz"]
    concept_ids: list[int] = Field(min_length=1, max_length=3)
    count: int = Field(default=5, ge=1, le=10)


def academic_tools(ctx: AgentContext) -> list[Tool]:
    """Bind learning operations; constructing definitions performs no I/O."""
    def list_concepts(args: Page):
        rows = db.list_project_concepts(ctx.project_id, ctx.user_id)
        return page([{k: row.get(k) for k in ("id", "name", "description", "chunk_count")}
                     for row in rows], args)

    def read_concept(args: Concept):
        concept = db.find_concept(args.concept_id, ctx.project_id, ctx.user_id)
        if concept is None:
            raise LookupError("Concept not found")
        rows = db.get_concept_chunks(args.concept_id, ctx.project_id, ctx.user_id)
        return {"name": concept["name"], "description": concept["description"],
                "sources": sources_result(ctx, rows[:6]), "total_passages": len(rows)}

    def progress(args: Page):
        rows = db.study_progress(ctx.project_id, ctx.user_id)
        result = [{"concept_id": row["concept_id"], "name": row["name"],
                   "mastery": mastery_score(row["results"]), "attempts": len(row["results"]),
                   "flashcards": row["flashcards"], "quizzes": row["quizzes"]} for row in rows]
        result.sort(key=lambda row: (row["mastery"] is None, row["mastery"] or 0, row["concept_id"]))
        return page(result, args)

    def review_attempts(args: ReviewAttempts):
        concept = db.find_concept(args.concept_id, ctx.project_id, ctx.user_id)
        if concept is None:
            raise LookupError("Concept not found")
        rows = db.list_quiz_review_attempts(args.concept_id, ctx.project_id, ctx.user_id, args.limit)
        return {"concept_id": args.concept_id, "name": concept["name"],
                "attempts": rows, "returned_count": len(rows), "limit": args.limit,
                "scope": "Latest saved quiz attempts, newest first; not the complete learning history.",
                "note": "Includes correct and incorrect attempts. Question payloads are current stored values. "
                        "No confidence, hint usage or response duration is recorded. No data was changed."}

    def mistakes(args: Mistakes):
        from ...services.academic.mistake_service import list_mistakes
        rows = list_mistakes(ctx.project_id, ctx.user_id, args.source, args.offset, args.limit + 1,
                             args.attempt_id, args.question_id)
        return {"items": rows[:args.limit], "next_offset": args.offset + args.limit if len(rows) > args.limit else None,
                "note": "Flashcard failures are self-ratings. Assessment entries include partial credit. "
                        "Review status is a manual workflow status, not mastery. Stored keys may be fallible; verify sources."}

    def complete(system, prompt, settings, timeout=180):
        return bounded_chat([{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                            ctx.settings, ctx.config.limits)

    def draft(args: Practice):
        # Bind document versions before generation to detect retries/deletion.
        for concept_id in args.concept_ids:
            if db.find_concept(concept_id, ctx.project_id, ctx.user_id) is None:
                raise LookupError("Concept not found")
            for row in db.get_concept_chunks(concept_id, ctx.project_id, ctx.user_id):
                ctx.document(row["document_id"])
        prepared = prepare_study_items(ctx.project_id, ctx.user_id, args.kind, args.concept_ids,
                                       args.count, ctx.settings, complete=complete)
        # Only positively verified items are exposed in agent drafts.
        items = [item for item in prepared.items if item.get("verified") is True]
        used = {source for item in items for source in item["sources"]}
        sources = sources_result(ctx, [p for p in prepared.passages if p["chunk_id"] in used])
        return {"saved": False, "kind": args.kind, "items": items, "sources": sources,
                "verified_count": len(items), "requested_count": args.count,
                "note": "Unsaved draft. Model verification is not proof of correctness. Use Study to create saved exercises."}

    return [
        Tool("list_mistakes", "Read saved flashcard, quiz and graded assessment mistakes with per-attempt review status. Filter by source or exact attempt and question IDs.", Mistakes, mistakes),
        Tool("list_concepts", "List course concepts and IDs, with pagination.", Page, list_concepts),
        Tool("read_concept", "Read a concept explanation and up to six original source passages.", Concept, read_concept),
        Tool("get_learning_progress", "List concept mastery (last five attempts), weakest first; null means unpractised.", Page, progress),
        Tool("get_review_attempts", "Read recent saved quiz answers, outcomes and question keys for one authorized concept, including successes; use to diagnose mistakes, not just mastery scores.", ReviewAttempts, review_attempts),
        Tool("draft_practice", "Generate source-checked unsaved practice for one to three known concepts. Does not save items or attempts.", Practice, draft),
    ]
