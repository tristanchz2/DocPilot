import json
import logging
import time
import urllib.error
import urllib.request
from typing import List, Optional

from ...core.endpoints import openai_compatible_url
from ...core.security import get_ssl_context
from ..llm import llm_trace

logger = logging.getLogger(__name__)


def generate_single_embedding(
    text: str,
    provider: str,
    base_url: str,
    model: str,
    api_key: str = "",
) -> Optional[List[float]]:
    provider = (provider or "ollama").strip().lower()
    base_url = (base_url or "http://localhost:11434").strip().rstrip("/")
    model = (model or "nomic-embed-text").strip()

    if provider == "ollama":
        endpoints = [
            (f"{base_url}/api/embeddings", {"model": model, "prompt": text}),
            (f"{base_url}/api/embed", {"model": model, "input": text}),
        ]
        for url, body in endpoints:
            try:
                data_bytes = json.dumps(body).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=data_bytes,
                    headers={"Content-Type": "application/json", "User-Agent": "KnowledgeHub/1.0"},
                )
                with urllib.request.urlopen(req, timeout=10) as response:
                    res = json.loads(response.read().decode("utf-8"))
                    if "embedding" in res and isinstance(res["embedding"], list):
                        return res["embedding"]
                    if "embeddings" in res and isinstance(res["embeddings"], list) and len(res["embeddings"]) > 0:
                        return res["embeddings"][0]
            except Exception as e:
                logger.debug("Ollama embedding attempt at %s failed: %s", url, e)
        return None

    elif provider in ("openai", "custom", "online"):
        endpoint = openai_compatible_url(base_url, "embeddings")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "KnowledgeHub/1.0",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        body = {"model": model, "input": text}
        try:
            data_bytes = json.dumps(body).encode("utf-8")
            req = urllib.request.Request(endpoint, data=data_bytes, headers=headers)
            with urllib.request.urlopen(req, timeout=15, context=get_ssl_context()) as response:
                res = json.loads(response.read().decode("utf-8"))
                data = res.get("data", [])
                if data and isinstance(data, list) and "embedding" in data[0]:
                    return data[0]["embedding"]
        except Exception as e:
            logger.debug("OpenAI embedding attempt at %s failed: %s", endpoint, e)
        return None

    return None


def generate_embeddings_for_chunks(
    texts: List[str],
    user_settings: Optional[dict] = None,
) -> List[Optional[List[float]]]:
    if not texts:
        return []
    if not user_settings:
        return [None] * len(texts)

    provider = user_settings.get("embedding_provider", "ollama")
    base_url = user_settings.get("embedding_base_url", "http://localhost:11434")
    model = user_settings.get("embedding_model", "nomic-embed-text")
    api_key = user_settings.get("embedding_api_key", "")

    embeddings: List[Optional[List[float]]] = []
    started = time.monotonic()
    for text in texts:
        # Avoid embedding overly large chunk text or empty text
        if not text.strip():
            embeddings.append(None)
            continue
        try:
            vec = generate_single_embedding(
                text=text,
                provider=provider,
                base_url=base_url,
                model=model,
                api_key=api_key,
            )
            embeddings.append(vec)
        except Exception as e:
            logger.warning("Error generating embedding for chunk: %s", e)
            embeddings.append(None)

    logger.info(
        "Embeddings <- %-26s | %s/%s | %.2fs | %d/%d ok",
        llm_trace.name_or("embeddings"),
        provider,
        model,
        time.monotonic() - started,
        sum(1 for vec in embeddings if vec is not None),
        len(texts),
    )
    return embeddings


def generate_query_embedding(
    query: str,
    user_settings: Optional[dict] = None,
) -> Optional[List[float]]:
    """Generate vector embedding for a search query string."""
    if not query or not query.strip():
        return None
    if not user_settings:
        return None

    provider = user_settings.get("embedding_provider", "ollama")
    base_url = user_settings.get("embedding_base_url", "http://localhost:11434")
    model = user_settings.get("embedding_model", "nomic-embed-text")
    api_key = user_settings.get("embedding_api_key", "")

    try:
        return generate_single_embedding(
            text=query.strip(),
            provider=provider,
            base_url=base_url,
            model=model,
            api_key=api_key,
        )
    except Exception as e:
        logger.warning("Error generating embedding for query: %s", e)
        return None
