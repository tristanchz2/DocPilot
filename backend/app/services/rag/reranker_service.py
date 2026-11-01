"""RRF candidate selection policy and validated cross-encoder reranking."""
import math
import os
import time

from ..llm.reranker_backend import load_ranker, score


def settings():
    enabled = os.getenv("RERANKER_ENABLED", "false").strip().lower() in {"true", "1", "yes"}
    model = os.getenv("RERANKER_MODEL", "ms-marco-TinyBERT-L-2-v2").strip()
    cache = os.getenv("RERANKER_CACHE_DIR", "/tmp/expertagent-reranker").strip()
    return enabled, model, cache


def candidate_count(top_k):
    """Bound the post-RRF pool independently from the final evidence count."""
    top_k = max(1, min(50, int(top_k)))
    return min(100, max(20, top_k * 4))


def _check_cancelled():
    from ..llm.cancellable_chat_service import CURRENT_TRANSPORT
    transport = CURRENT_TRANSPORT.get()
    if transport is not None and transport.stopped.is_set():
        raise RuntimeError("Document chat was cancelled.")


def rerank(query, candidates, top_k, mode="hybrid"):
    """Return original records with separate rerank scores, plus audit metadata.

    On unavailable/invalid model output keep the original RRF order. Never accept
    replacement text, unknown IDs, duplicate IDs or partial ranking output.
    """
    _check_cancelled()
    enabled, model, cache = settings()
    top_k = max(1, min(50, int(top_k)))
    pool = list(candidates[:candidate_count(top_k)])
    started = time.monotonic()
    metadata = dict(status="disabled", model=model, mode=mode, candidate_count=len(pool),
                    selected_count=min(top_k, len(pool)), max_length=512)

    def finish(rows, status, reason=None):
        metadata.update(status=status, elapsed_ms=round((time.monotonic() - started) * 1000, 3))
        if reason:
            metadata["reason"] = reason
        _check_cancelled()
        return rows[:top_k], metadata

    if not enabled:
        return finish(pool, "disabled")
    if len(pool) < 2 or not query.strip():
        return finish(pool, "skipped", "insufficient_candidates_or_empty_query")
    try:
        ranker = load_ranker(model, cache)
        passages = [{"id": index, "text": row["content"]} for index, row in enumerate(pool)]
        ranked = score(ranker, query, passages)
        indices = [item["id"] for item in ranked]
        if (len(indices) != len(pool) or any(type(i) is not int for i in indices)
                or set(indices) != set(range(len(pool)))):
            raise ValueError("Invalid reranker identities")
        scores = {item["id"]: float(item["score"]) for item in ranked}
        if not all(math.isfinite(value) for value in scores.values()):
            raise ValueError("Non-finite reranker scores")
        order = sorted(indices, key=lambda i: (-scores[i], i))
        selected = [{**pool[i], "rerank_score": scores[i], "rerank_rank": rank}
                    for rank, i in enumerate(order, 1)]
    except Exception as exc:
        return finish(pool, "unavailable", type(exc).__name__)
    return finish(selected, "applied")
