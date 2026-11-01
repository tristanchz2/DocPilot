"""Document discovery, retrieval and full-file analysis shared by both experts."""
from pydantic import Field

from ... import database as db
from ...core.document_chat import feature_enabled
from ...services.documents.document_chat_service import execute_project_chat
from ...services.documents.fulltext_service import get_fulltext, validate_fulltext
from ...services.rag.retrieval_service import retrieve_project_chunks
from ..context import AgentContext
from .base import Arguments, Page, Tool, page, sources_result


class Search(Arguments):
    query: str = Field(min_length=1, max_length=4000)
    document_ids: list[int] = Field(default_factory=list, max_length=10)
    top_k: int | None = Field(default=None, ge=1, le=20,
                               description="Choose 1-20 passages. The initial search requests five. Increase for missing evidence; decrease for focused follow-ups.")


class Document(Arguments):
    document_id: int = Field(ge=1)


class Passages(Document):
    start_chunk: int = Field(default=0, ge=0)
    count: int = Field(default=3, ge=1, le=10)


class Analyze(Document):
    question: str = Field(min_length=1, max_length=4000)


def document_tools(ctx: AgentContext) -> list[Tool]:
    """Bind document operations to the authenticated request context."""
    def list_documents(args: Page):
        rows = db.list_project_documents(ctx.project_id, ctx.user_id)
        return page([{k: row.get(k) for k in ("id", "filename", "status", "total_chunks")}
                     for row in rows], args)

    def search(args: Search):
        for document_id in args.document_ids:
            ctx.document(document_id)
        expansion = ({"expansion_terms": ctx.expansion_terms}
                     if ctx.tool_calls == 1 and args.query == ctx.expansion_query and ctx.expansion_terms else {})
        result = retrieve_project_chunks(ctx.project_id, ctx.user_id, args.query,
                                        top_k=args.top_k or ctx.top_k, mode=ctx.mode,
                                        document_ids=args.document_ids or None, **expansion)
        if not getattr(result, 'success', True):
            return {'error': 'Retrieval could not execute. Do not interpret this as missing document evidence.',
                    'retrieval_status': 'failed', 'warnings': result.warnings}
        sources = []
        for row in result.chunks:
            ctx.document(row.document_id)
            source = ctx.source(row.model_dump())
            source.score = row.rrf_score
            sources.append(source)
        ctx.remember(sources)
        return {"scope": "retrieved passages, not complete-file coverage",
                "retrieval_status": getattr(result, 'status', 'ok'),
                "warnings": getattr(result, 'warnings', []),
                "requested_top_k": args.top_k or ctx.top_k, "returned_count": len(sources),
                "sources": [source.model_dump() for source in sources]}

    def read_passages(args: Passages):
        ctx.document(args.document_id)
        rows = db.get_document_chunks(args.document_id, ctx.user_id)
        selected = [row for row in rows if row["chunk_index"] >= args.start_chunk][:args.count]
        return {"sources": sources_result(ctx, selected), "total_chunks": len(rows)}

    def read_document(args: Document):
        ctx.document(args.document_id)
        if not feature_enabled("DOCUMENT_FULLTEXT_CHAT_ENABLED"):
            return {"error": "Fulltext reading is disabled. Use passage search without claiming full coverage."}
        record = get_fulltext(args.document_id, ctx.project_id, ctx.user_id)
        if record is None:
            return {"error": "No saved fulltext exists. Re-upload with fulltext saving enabled."}
        chunks = db.get_document_chunks(args.document_id, ctx.user_id)
        validate_fulltext(record, chunks)
        if len(record["markdown"].encode("utf-8")) > ctx.config.tool_result_bytes - 2000:
            return {"error": "Fulltext exceeds tool budget. Use analyze_document for whole-file analysis."}
        sources_result(ctx, chunks)
        return {"filename": record["filename"], "markdown": record["markdown"],
                "version": str(record["version"]), "coverage": "complete normalized Markdown"}

    def analyze_document(args: Analyze):
        doc = ctx.document(args.document_id)
        if not (feature_enabled("DOCUMENT_CHAT_ROUTING_ENABLED")
                and feature_enabled("DOCUMENT_FULLTEXT_CHAT_ENABLED")):
            return {"error": "Whole-file analysis requires DOCUMENT_CHAT_ROUTING_ENABLED and DOCUMENT_FULLTEXT_CHAT_ENABLED."}
        response = execute_project_chat(ctx.project_id, ctx.user_id,
            f"Analyze the entire document named {doc['filename']!r}. Question: {args.question}",
            top_k=ctx.top_k, mode=ctx.mode)
        # A clarification or Top-K fallback is not a completed full-file analysis.
        if response.answer_path not in ("fulltext_direct", "fulltext_hierarchical"):
            return {"error": "Whole-file analysis was not completed.", "detail": response.answer}
        if any(source.document_id != args.document_id for source in response.sources):
            raise RuntimeError("Analysis returned a different document scope.")
        ctx.remember(response.sources)
        return {"analysis": response.answer, "filename": doc["filename"], "path": response.answer_path}

    return [
        Tool("list_documents", "List project files with IDs and readiness; supports pagination.", Page, list_documents),
        Tool("search_knowledge", "Retrieve evidence for a focused question. Optional authorized file IDs restrict search.", Search, search),
        Tool("read_passages", "Read consecutive original chunks from an authorized ready file.", Passages, read_passages),
        Tool("read_document", "Read complete normalized Markdown of a small file, when fulltext is enabled.", Document, read_document),
        Tool("analyze_document", "Analyze one entire file using the existing bounded fulltext/hierarchy service. Requires fulltext configuration.", Analyze, analyze_document),
    ]
