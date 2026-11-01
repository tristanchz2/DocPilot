import os
import time
from urllib.parse import urlsplit

from ...core.endpoints import openai_compatible_url
from ...core.security import get_ssl_context
from ...core.embedding_identity import valid_vector
from ...schemas.settings import TestChatRequest, TestEmbeddingRequest
from . import llm_trace
from .model_transport import post_json, get_json
from .model_errors import ModelServiceError


def _diagnostic_failure(exc, **extra):
    return {"success": False, "status": "failed", "message": str(exc),
            "raw_output": str(exc), "error_code": exc.code,
            "http_status": exc.status_code, **extra}


def _validate_diagnostic_url(base):
    try:
        parsed = urlsplit(base)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError()
        parsed.port  # Validate malformed/non-numeric ports before making a request.
    except ValueError:
        raise ModelServiceError("Enter a valid HTTP or HTTPS model endpoint.", code="invalid_configuration") from None


def _invalid_response():
    return ModelServiceError("The model returned an empty or invalid response.", code="invalid_response_structure")


def test_embedding_connection(payload: TestEmbeddingRequest) -> dict:
    provider = payload.provider.strip().lower()
    base = payload.base_url.strip().rstrip("/")
    model = payload.model.strip()
    prompt = (payload.test_prompt or "").strip() or "Knowledge Hub vector search test query"
    models = []
    headers = {"Content-Type": "application/json", "User-Agent": "KnowledgeHub/1.0"}
    started = time.monotonic()
    try:
        _validate_diagnostic_url(base)
        if provider == "ollama":
            tags = get_json(f"{base}/api/tags", headers, 5)
            entries = tags.get("models", [])
            if not isinstance(entries, list) or any(not isinstance(m, dict) or not isinstance(m.get("name"), str) for m in entries):
                raise _invalid_response()
            models = [m["name"] for m in entries]
            model = model or (models[0] if models else "nomic-embed-text")
            endpoint = f"{base}/api/embeddings"
            try:
                res = post_json(endpoint, {"model": model, "prompt": prompt}, headers, 15)
            except ModelServiceError as exc:
                if exc.status_code not in (404, 405):
                    raise
                endpoint = f"{base}/api/embed"
                res = post_json(endpoint, {"model": model, "input": prompt}, headers, 15)
            vector = res.get("embedding")
            if vector is None:
                vectors = res.get("embeddings")
                vector = vectors[0] if isinstance(vectors, list) and vectors else None
            # A reachable server with installed models is distinct from a verified embedding.
            if vector is None and models:
                message = f"Connected to Ollama, but model '{model}' did not return embeddings. Select an embedding model."
                return {"success": True, "status": "models_found", "message": message,
                        "available_models": models, "detected_model": model, "raw_output": message}
        elif provider in ("openai", "custom", "online"):
            if not payload.api_key.strip():
                raise ModelServiceError("API Key is required for online models. Please enter your API Key.", code="missing_api_key")
            endpoint = openai_compatible_url(base, "embeddings")
            headers["Authorization"] = f"Bearer {payload.api_key.strip()}"
            res = post_json(endpoint, {"model": model, "input": prompt}, headers, 15, context=get_ssl_context())
            data = res.get("data")
            vector = data[0].get("embedding") if isinstance(data, list) and data and isinstance(data[0], dict) else None
        else:
            raise ModelServiceError(f"Unsupported provider: {provider}", code="unsupported_provider")
        if not valid_vector(vector):
            raise _invalid_response()
    except ModelServiceError as exc:
        return _diagnostic_failure(exc, available_models=models)
    dimension = len(vector)
    matched = dimension == payload.dimension
    latency = round((time.monotonic() - started) * 1000, 1)
    sample = [round(float(v), 5) for v in vector[:8]]
    message = (f"Model '{model}' returned {dimension}-dimensional vector ({latency}ms)." if matched
               else f"Model generated {dimension} dimensions, but configured is {payload.dimension}.")
    return {"success": True, "status": "verified" if matched else "mismatch", "message": message,
            "detected_dimension": dimension, "dimension_match": matched, "latency_ms": latency,
            "available_models": models, "detected_model": model, "sample_vector": sample,
            "tested_prompt": prompt,
            "raw_output": f"> Endpoint: {endpoint}\n> Model: {model}\n> Prompt: {prompt}\n> Status: 200 OK ({latency}ms)\n> Dimension: {dimension} [{'MATCH' if matched else 'MISMATCH'}]\n> Sample Vector [0..7]: {sample}"}


def test_chat_connection(payload: TestChatRequest) -> dict:
    provider = payload.provider.strip().lower()
    base = payload.base_url.strip().rstrip("/")
    model = payload.model.strip()
    prompt = payload.prompt.strip() or "Respond with a short greeting and confirm Knowledge Hub LLM is connected."
    headers = {"Content-Type": "application/json", "User-Agent": "KnowledgeHub/1.0"}
    started = time.monotonic()
    try:
        _validate_diagnostic_url(base)
        if provider == "ollama":
            endpoint = f"{base}/api/generate"
            res = post_json(endpoint, {"model": model, "prompt": prompt, "stream": False}, headers, 30)
            reply = res.get("response")
        elif provider in ("openai", "custom", "online"):
            if not payload.api_key.strip():
                raise ModelServiceError("API Key is required for online models. Please enter your API Key.", code="missing_api_key")
            endpoint = openai_compatible_url(base, "chat/completions")
            headers["Authorization"] = f"Bearer {payload.api_key.strip()}"
            res = post_json(endpoint, {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 80}, headers, 30, context=get_ssl_context())
            choices = res.get("choices")
            message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
            reply = message.get("content") if isinstance(message, dict) else None
        else:
            raise ModelServiceError(f"Unsupported provider: {provider}", code="unsupported_provider")
        if not isinstance(reply, str) or not reply.strip():
            raise _invalid_response()
    except ModelServiceError as exc:
        return _diagnostic_failure(exc)
    reply = reply.strip()
    latency = round((time.monotonic() - started) * 1000, 1)
    return {"success": True, "status": "verified", "message": f"LLM responded in {latency}ms.",
            "response_text": reply, "latency_ms": latency, "model": model,
            "raw_output": f"> Endpoint: {endpoint}\n> Model: {model}\n> Prompt: {prompt}\n> Status: 200 OK ({latency}ms)\n> Output:\n{reply}"}


def chat_complete(system: str, user: str, user_settings: dict | None, timeout: float = 180, *, context_tokens: int | None = None, max_output_tokens: int | None = None) -> str:
    settings = user_settings or {}
    provider = (settings.get("chat_provider") or "ollama").strip().lower()
    base_url = (settings.get("chat_base_url") or "http://localhost:11434").strip().rstrip("/")
    model = (settings.get("chat_model") or "llama3.2").strip()
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    headers = {"Content-Type": "application/json", "User-Agent": "KnowledgeHub/1.0"}

    if provider == "ollama":
        url = f"{base_url}/api/chat"
        body = {"model": model, "messages": messages, "stream": False, "options": {"temperature": 0}}
        if context_tokens is not None:
            body["options"]["num_ctx"] = context_tokens
        if max_output_tokens is not None:
            body["options"]["num_predict"] = max_output_tokens
        context = None
    elif provider in ("openai", "custom", "online"):
        api_key = (settings.get("chat_api_key") or os.environ.get("OPENAI_API_KEY", "")).strip()
        if not api_key:
            raise RuntimeError("The online chat model has no API key. Add one in Settings.")
        url = openai_compatible_url(base_url, "chat/completions")
        body = {"model": model, "messages": messages, "temperature": 0}
        if max_output_tokens is not None:
            body["max_tokens"] = max_output_tokens
        headers["Authorization"] = f"Bearer {api_key}"
        context = get_ssl_context()
    else:
        raise RuntimeError(f"Chat provider '{provider}' isn't supported.")

    started = llm_trace.log_request(provider, model, len(system) + len(user), timeout)
    try:
        payload = post_json(url, body, headers, timeout, context=context)
    except ModelServiceError as exc:
        llm_trace.log_failure(started, provider, model, str(exc))
        raise

    if provider == "ollama":
        if max_output_tokens is not None and payload.get("done_reason") == "length":
            raise RuntimeError("The chat model output was truncated. Retry with less source material.")
        text = (payload.get("message") or {}).get("content", "")
    else:
        choices = payload.get("choices") or [{}]
        if max_output_tokens is not None and choices[0].get("finish_reason") == "length":
            raise RuntimeError("The chat model output was truncated. Retry with less source material.")
        text = (choices[0].get("message") or {}).get("content", "")
    if not text.strip():
        llm_trace.log_failure(started, provider, model, "empty reply")
        raise RuntimeError("The chat model returned an empty reply.")
    llm_trace.log_reply(started, provider, model, len(text))
    return text
