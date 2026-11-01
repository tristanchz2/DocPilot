"""Local cross-encoder adapter. Download weights explicitly, never during chat."""
from functools import lru_cache
from pathlib import Path
from threading import RLock

_lock = RLock()


@lru_cache(maxsize=2)
def _load(model: str, cache: str):
    from flashrank import Ranker
    from flashrank.Config import model_file_map, listwise_rankers
    if model not in model_file_map or model in listwise_rankers:
        raise ValueError("Configure a supported pairwise FlashRank model.")
    if not (Path(cache) / model / model_file_map[model]).is_file():
        raise FileNotFoundError("Reranker weights missing; run the reranker warmup command.")
    return Ranker(model_name=model, cache_dir=cache, max_length=512)


def load_ranker(model: str, cache: str):
    with _lock:
        return _load(model, cache)


def score(ranker, query, passages):
    from flashrank import RerankRequest
    # The cached tokenizer has mutable padding state; serialize shared use.
    with _lock:
        return ranker.rerank(RerankRequest(query=query, passages=passages))


if __name__ == "__main__":
    from flashrank import Ranker
    from ..rag.reranker_service import settings
    _, model, cache = settings()
    Ranker(model_name=model, cache_dir=cache, max_length=512)
    print(f"Reranker ready: {model} in {cache}")
