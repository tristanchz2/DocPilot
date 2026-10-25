"""Local CPU cross-encoder after RRF; never call a paid generation model."""
import logging
import math
import os
import threading
from functools import lru_cache
from pathlib import Path

from ..llm.cancellable_chat_service import CURRENT_TRANSPORT

logger = logging.getLogger(__name__)
DEFAULT_MODEL = "ms-marco-TinyBERT-L-2-v2"
MODELS = {DEFAULT_MODEL, "ms-marco-MiniLM-L-12-v2"}
_LOCK = threading.Lock()


def settings():
    enabled = os.getenv("RERANKER_ENABLED", "true").strip().lower()
    if enabled not in {"true", "false"}:
        raise ValueError("RERANKER_ENABLED must be true or false")
    model = os.getenv("RERANKER_MODEL", DEFAULT_MODEL).strip()
    if model not in MODELS:
        raise ValueError("Unsupported local cross-encoder model")
    return enabled == "true", model, os.getenv("RERANKER_CACHE_DIR", "/opt/rerank-models")


def check_cancelled():
    transport = CURRENT_TRANSPORT.get()
    if transport is not None and transport.stopped.is_set():
        raise RuntimeError("Document chat was cancelled.")


@lru_cache(maxsize=1)
def load_ranker(model, cache_dir):
    from flashrank import Ranker
    from flashrank.Config import model_file_map
    # Downloads belong to setup, never a user's timed Chat request.
    folder = Path(cache_dir) / model
    for name in (model_file_map[model], "config.json", "tokenizer.json",
                 "tokenizer_config.json", "special_tokens_map.json"):
        if not (folder / name).is_file():
            raise FileNotFoundError("Local reranker model has not been prepared")
    return Ranker(model_name=model, cache_dir=cache_dir, max_length=512, log_level="WARNING")


def candidate_count(top_k):
    """Bound CPU work, while reranking more than the final five passages."""
    return max(top_k, min(50, max(20, top_k * 4)))


def rerank(query, candidates, top_k, mode="hybrid"):
    enabled, model, cache_dir = settings()
    metadata = {"status": "disabled", "model": model, "candidate_count": len(candidates)}
    if not enabled or mode != "hybrid":
        metadata["reason"] = "disabled" if not enabled else "non_hybrid_mode"
        return candidates[:top_k], metadata
    if not query.strip() or not candidates:
        metadata.update(status="skipped", reason="empty_query_or_candidates")
        return candidates[:top_k], metadata
    check_cancelled()
    if not _LOCK.acquire(timeout=0.25):
        check_cancelled()
        metadata.update(status="unavailable", reason="busy")
        return candidates[:top_k], metadata
    try:
        try:
            from flashrank import RerankRequest
            ranker = load_ranker(model, cache_dir)
            # IDs refer only to this candidate array; never trust returned passage text.
            passages = [{"id": i, "text": row["content"]} for i, row in enumerate(candidates)]
            scores = {}
            for start in range(0, len(passages), 8):
                check_cancelled()
                ranked = ranker.rerank(RerankRequest(query=query, passages=passages[start:start+8]))
                expected = set(range(start, min(start+8, len(passages))))
                actual = []
                for result in ranked:
                    identity, score = result["id"], float(result["score"])
                    if type(identity) is not int or identity not in expected or not math.isfinite(score) or not 0 <= score <= 1:
                        raise ValueError("Invalid reranker score or identity")
                    actual.append(identity)
                    scores[identity] = score
                if len(actual) != len(expected) or set(actual) != expected:
                    raise ValueError("Reranker did not score every candidate exactly once")
            ordered = sorted(range(len(candidates)), key=lambda i: (-scores[i], i))
            result = [{**candidates[i], "rerank_score": scores[i]} for i in ordered[:top_k]]
            metadata.update(status="applied", reason="local_cross_encoder")
        except Exception as error:
            check_cancelled()
            logger.warning("Reranker unavailable; retaining RRF order: error_type=%s", type(error).__name__)
            result = candidates[:top_k]
            metadata.update(status="unavailable", reason="model_unavailable_or_invalid_output")
    finally:
        _LOCK.release()
    check_cancelled()
    return result, metadata


def prepare_model():
    """Explicit setup command; download public weights, without document data."""
    from flashrank import Ranker
    _, model, cache_dir = settings()
    Ranker(model_name=model, cache_dir=cache_dir, max_length=512)
    print(f"Local reranker ready: {model}")


if __name__ == "__main__":
    prepare_model()
