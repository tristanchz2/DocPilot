import json
import os
import time
import urllib.error
import urllib.request

from ...core.endpoints import openai_compatible_url
from ...core.security import get_ssl_context
from ...schemas.settings import TestChatRequest, TestEmbeddingRequest
from . import llm_trace


def test_embedding_connection(payload: TestEmbeddingRequest) -> dict:
    provider = payload.provider.strip().lower()
    base_url = payload.base_url.strip().rstrip("/")
    model = payload.model.strip()
    test_prompt = (payload.test_prompt or "").strip() or "Knowledge Hub vector search test query"

    if provider == "ollama":
        available_models = []
        try:
            req = urllib.request.Request(f"{base_url}/api/tags", headers={"User-Agent": "KnowledgeHub/1.0"})
            with urllib.request.urlopen(req, timeout=5) as response:
                tags_data = json.loads(response.read().decode("utf-8"))
                available_models = [m.get("name", "") for m in tags_data.get("models", [])]
        except urllib.error.URLError:
            hint = ""
            if "localhost" in base_url or "127.0.0.1" in base_url:
                hint = " If running backend inside Docker, try using 'http://host.docker.internal:11434'."
            return {
                "success": False,
                "status": "failed",
                "message": f"Cannot connect to Ollama at {base_url}. Make sure Ollama is running ('ollama serve').{hint}",
                "available_models": [],
                "raw_output": f"Connection refused to {base_url}/api/tags.{hint}",
            }
        except Exception as e:
            return {
                "success": False,
                "status": "failed",
                "message": f"Error contacting Ollama: {str(e)}",
                "available_models": [],
                "raw_output": str(e),
            }

        start_time = time.time()
        used_model = model or (available_models[0] if available_models else "nomic-embed-text")
        embed_endpoints = [
            (f"{base_url}/api/embeddings", {"model": used_model, "prompt": test_prompt}),
            (f"{base_url}/api/embed", {"model": used_model, "input": test_prompt}),
        ]
        last_error = None
        detected_dim = None
        sample_vector = None

        for endpoint, body in embed_endpoints:
            try:
                data_bytes = json.dumps(body).encode("utf-8")
                req = urllib.request.Request(
                    endpoint,
                    data=data_bytes,
                    headers={"Content-Type": "application/json", "User-Agent": "KnowledgeHub/1.0"},
                )
                with urllib.request.urlopen(req, timeout=15) as response:
                    res = json.loads(response.read().decode("utf-8"))
                    raw_vec = None
                    if "embedding" in res and isinstance(res["embedding"], list):
                        raw_vec = res["embedding"]
                    elif "embeddings" in res and isinstance(res["embeddings"], list) and len(res["embeddings"]) > 0:
                        raw_vec = res["embeddings"][0]

                    if raw_vec is not None:
                        detected_dim = len(raw_vec)
                        sample_vector = [round(float(v), 5) for v in raw_vec[:8]]
                        break
            except urllib.error.HTTPError as e:
                try:
                    err_payload = json.loads(e.read().decode("utf-8"))
                    last_error = err_payload.get("error", e.reason)
                except Exception:
                    last_error = str(e.reason)
            except Exception as e:
                last_error = str(e)

        latency_ms = round((time.time() - start_time) * 1000, 1)

        if detected_dim is not None:
            dim_match = detected_dim == payload.dimension
            msg = (
                f"Model '{used_model}' returned {detected_dim}-dimensional vector ({latency_ms}ms)."
                if dim_match
                else f"Model generated {detected_dim} dimensions, but configured is {payload.dimension}."
            )
            raw_out = (
                f"> Endpoint: {base_url}/api/embeddings\n"
                f"> Model: {used_model}\n"
                f"> Prompt: \"{test_prompt}\"\n"
                f"> Status: 200 OK ({latency_ms}ms)\n"
                f"> Dimension: {detected_dim} floats [{'MATCH' if dim_match else 'MISMATCH - configured ' + str(payload.dimension)}]\n"
                f"> Sample Vector [0..7]:\n  {sample_vector}"
            )
            return {
                "success": True,
                "status": "verified" if dim_match else "mismatch",
                "message": msg,
                "detected_dimension": detected_dim,
                "dimension_match": dim_match,
                "latency_ms": latency_ms,
                "available_models": available_models,
                "detected_model": used_model,
                "sample_vector": sample_vector,
                "tested_prompt": test_prompt,
                "raw_output": raw_out,
            }
        elif available_models:
            raw_out = (
                f"> Endpoint: {base_url}/api/tags\n"
                f"> Status: 200 OK\n"
                f"> Available models in Ollama: {available_models}\n"
                f"> Note: '{used_model}' did not return embeddings ({last_error or 'not an embedding model'}).\n"
                f"> Tip: Run 'ollama pull nomic-embed-text' if you need a dedicated embedding model."
            )
            return {
                "success": True,
                "status": "models_found",
                "message": f"Connected to Ollama! Found {len(available_models)} model(s). Model '{used_model}' did not generate embeddings ({last_error or 'pull or select an embedding model'}).",
                "available_models": available_models,
                "detected_model": used_model,
                "raw_output": raw_out,
            }
        else:
            return {
                "success": False,
                "status": "failed",
                "message": f"Failed generating test embedding with '{model}': {last_error or 'unknown error'}.",
                "available_models": available_models,
                "raw_output": f"Embedding error: {last_error or 'unknown error'}",
            }

    elif provider in ("openai", "custom", "online"):
        if not payload.api_key.strip():
            return {
                "success": False,
                "status": "failed",
                "message": "API Key is required for online models. Please enter your API Key.",
                "available_models": [],
                "raw_output": "Error: Missing API Key for online model endpoint.",
            }
        start_time = time.time()
        endpoint = openai_compatible_url(base_url, "embeddings")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {payload.api_key.strip()}",
            "User-Agent": "KnowledgeHub/1.0",
        }
        body = json.dumps({"model": model, "input": test_prompt}).encode("utf-8")
        req = urllib.request.Request(endpoint, data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15, context=get_ssl_context()) as response:
                res = json.loads(response.read().decode("utf-8"))
                embedding = res.get("data", [{}])[0].get("embedding", [])
                detected_dim = len(embedding)
                sample_vector = [round(float(v), 5) for v in embedding[:8]]
                latency_ms = round((time.time() - start_time) * 1000, 1)
                dim_match = detected_dim == payload.dimension
                raw_out = (
                    f"> Endpoint: {endpoint}\n"
                    f"> Model: {model}\n"
                    f"> Prompt: \"{test_prompt}\"\n"
                    f"> Status: 200 OK ({latency_ms}ms)\n"
                    f"> Dimension: {detected_dim} floats [{'MATCH' if dim_match else 'MISMATCH'}]\n"
                    f"> Sample Vector [0..7]:\n  {sample_vector}"
                )
                return {
                    "success": True,
                    "status": "verified" if dim_match else "mismatch",
                    "message": f"Connection successful! Model '{model}' returned {detected_dim}-dimensional vector ({latency_ms}ms).",
                    "detected_dimension": detected_dim,
                    "dimension_match": dim_match,
                    "latency_ms": latency_ms,
                    "available_models": [],
                    "detected_model": model,
                    "sample_vector": sample_vector,
                    "tested_prompt": test_prompt,
                    "raw_output": raw_out,
                }
        except urllib.error.HTTPError as e:
            try:
                raw_err = e.read().decode("utf-8")
                parsed = json.loads(raw_err)
                if isinstance(parsed, dict) and "error" in parsed:
                    err_msg = parsed["error"].get("message", raw_err) if isinstance(parsed["error"], dict) else str(parsed["error"])
                elif isinstance(parsed, list) and len(parsed) > 0 and "error" in parsed[0]:
                    err_msg = parsed[0]["error"].get("message", raw_err) if isinstance(parsed[0]["error"], dict) else str(parsed[0]["error"])
                else:
                    err_msg = raw_err
            except Exception:
                err_msg = str(e)
            return {
                "success": False,
                "status": "failed",
                "message": f"API error ({e.code}): {err_msg}",
                "available_models": [],
                "raw_output": f"HTTP {e.code} Error:\n{err_msg}",
            }
        except Exception as e:
            return {
                "success": False,
                "status": "failed",
                "message": f"Connection failed: {str(e)}",
                "available_models": [],
                "raw_output": str(e),
            }

    return {
        "success": False,
        "status": "failed",
        "message": f"Unsupported provider: {provider}",
        "available_models": [],
        "raw_output": f"Unsupported provider: {provider}",
    }


def test_chat_connection(payload: TestChatRequest) -> dict:
    provider = payload.provider.strip().lower()
    base_url = payload.base_url.strip().rstrip("/")
    model = payload.model.strip()
    prompt = payload.prompt.strip() or "Respond with a short greeting and confirm Knowledge Hub LLM is connected."

    start_time = time.time()
    if provider == "ollama":
        endpoint = f"{base_url}/api/generate"
        body = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode("utf-8")
        req = urllib.request.Request(endpoint, data=body, headers={"Content-Type": "application/json", "User-Agent": "KnowledgeHub/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                res = json.loads(response.read().decode("utf-8"))
                latency_ms = round((time.time() - start_time) * 1000, 1)
                reply = res.get("response", "").strip()
                raw_out = (
                    f"> Endpoint: {endpoint}\n"
                    f"> Model: {model}\n"
                    f"> Prompt: \"{prompt}\"\n"
                    f"> Status: 200 OK ({latency_ms}ms)\n"
                    f"> Output:\n{reply}"
                )
                return {
                    "success": True,
                    "status": "verified",
                    "message": f"LLM responded in {latency_ms}ms.",
                    "response_text": reply,
                    "latency_ms": latency_ms,
                    "model": model,
                    "raw_output": raw_out,
                }
        except urllib.error.HTTPError as e:
            try:
                err_text = e.read().decode("utf-8")
            except Exception:
                err_text = str(e)
            return {"success": False, "status": "failed", "message": f"Ollama error: {err_text}", "raw_output": err_text}
        except Exception as e:
            return {"success": False, "status": "failed", "message": f"Failed contacting Ollama: {str(e)}", "raw_output": str(e)}

    elif provider in ("openai", "custom", "online"):
        if not payload.api_key.strip():
            return {
                "success": False,
                "status": "failed",
                "message": "API Key is required for online models. Please enter your API Key.",
                "raw_output": "Error: Missing API Key for online model endpoint.",
            }
        endpoint = openai_compatible_url(base_url, "chat/completions")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {payload.api_key.strip()}",
            "User-Agent": "KnowledgeHub/1.0",
        }
        body = json.dumps({
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 80,
        }).encode("utf-8")
        req = urllib.request.Request(endpoint, data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30, context=get_ssl_context()) as response:
                res = json.loads(response.read().decode("utf-8"))
                latency_ms = round((time.time() - start_time) * 1000, 1)
                reply = res.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                raw_out = (
                    f"> Endpoint: {endpoint}\n"
                    f"> Model: {model}\n"
                    f"> Prompt: \"{prompt}\"\n"
                    f"> Status: 200 OK ({latency_ms}ms)\n"
                    f"> Output:\n{reply}"
                )
                return {
                    "success": True,
                    "status": "verified",
                    "message": f"LLM responded in {latency_ms}ms.",
                    "response_text": reply,
                    "latency_ms": latency_ms,
                    "model": model,
                    "raw_output": raw_out,
                }
        except urllib.error.HTTPError as e:
            try:
                raw_err = e.read().decode("utf-8")
                parsed = json.loads(raw_err)
                if isinstance(parsed, dict) and "error" in parsed:
                    err_msg = parsed["error"].get("message", raw_err) if isinstance(parsed["error"], dict) else str(parsed["error"])
                elif isinstance(parsed, list) and len(parsed) > 0 and "error" in parsed[0]:
                    err_msg = parsed[0]["error"].get("message", raw_err) if isinstance(parsed[0]["error"], dict) else str(parsed[0]["error"])
                else:
                    err_msg = raw_err
            except Exception:
                err_msg = str(e)
            return {"success": False, "status": "failed", "message": f"API error ({e.code}): {err_msg}", "raw_output": f"HTTP {e.code} Error:\n{err_msg}"}
        except Exception as e:
            return {"success": False, "status": "failed", "message": f"Connection failed: {str(e)}", "raw_output": str(e)}

    return {"success": False, "status": "failed", "message": f"Unsupported provider: {provider}", "raw_output": f"Unsupported provider: {provider}"}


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

    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)
    started = llm_trace.log_request(provider, model, len(system) + len(user), timeout)
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").strip()[:300]
        llm_trace.log_failure(started, provider, model, f"HTTP {exc.code}: {detail}")
        if exc.code == 429:
            raise RuntimeError(
                "The chat model is rate limiting this account (HTTP 429). Wait a moment, "
                f"upload fewer files at once, or choose a model with a higher limit. {detail}"
            ) from None
        raise RuntimeError(f"The chat model returned HTTP {exc.code}: {detail}") from None
    except urllib.error.URLError as exc:
        llm_trace.log_failure(started, provider, model, f"unreachable ({exc.reason})")
        raise RuntimeError(f"Can't reach the chat model at {base_url} ({exc.reason}).") from None
    except TimeoutError:
        llm_trace.log_failure(started, provider, model, f"no reply within {int(timeout)}s")
        raise RuntimeError(f"The chat model at {base_url} didn't reply within {int(timeout)} seconds.") from None
    except OSError as exc:
        llm_trace.log_failure(started, provider, model, f"connection lost ({exc})")
        raise RuntimeError(f"Lost the connection to the chat model at {base_url} ({exc}).") from None
    except ValueError:
        llm_trace.log_failure(started, provider, model, "reply isn't JSON")
        raise RuntimeError(f"The chat model at {base_url} sent a reply that isn't JSON.") from None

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
