import time
import json
import logging
import os
import re
from typing import Optional

from ...core.endpoints import openai_compatible_url
from ...core.security import get_ssl_context
from ..llm import llm_trace
from ..llm.model_transport import post_json, get_json
from ..llm.model_errors import ModelServiceError, ModelRequestCancelled
from ..rag.chunker.tokens import approx_token_count, detect_language, CHARS_PER_TOKEN

logger = logging.getLogger(__name__)

WHAT_CHUNKS = "chunk summaries"


def chunk_summary_budget(chunk: str) -> int:
    """Ten percent of the body using the project's language-aware token estimate."""
    body = chunk.strip()
    return approx_token_count(body, detect_language(body)) // 10


def limit_chunk_summary(summary: str, budget: int) -> str:
    """Bound model output locally; never pad short summaries or add an ellipsis."""
    text = summary.strip()
    if budget <= 0 or not text:
        return ""
    language = detect_language(text)
    if approx_token_count(text, language) <= budget:
        return text
    end = min(len(text), int(budget * CHARS_PER_TOKEN[language]))
    # Avoid cutting a Latin word in half. CJK text may be cut between characters.
    if 0 < end < len(text) and text[end - 1].isascii() and text[end - 1].isalnum() and text[end].isascii() and text[end].isalnum():
        end = text.rfind(' ', 0, end) + 1
    text = text[:end].strip()
    # A shortened mixed-language prefix may have a different language estimate.
    while text and approx_token_count(text, detect_language(text)) > budget:
        text = text[:-1].rstrip()
    return text


def _extractive_summary(content: str, filename: str = "") -> str:
    """Generate a clean, fast extractive summary when LLM is unavailable."""
    if not content or not content.strip():
        return f"Empty document {filename}."

    lines = [line.strip() for line in content.splitlines() if line.strip()]
    cleaned_parts = []
    
    for line in lines:
        if line.startswith("#"):
            cleaned_line = line.lstrip("#").strip()
            if cleaned_line and cleaned_line not in cleaned_parts:
                cleaned_parts.append(cleaned_line)
        elif not line.startswith("```") and not line.startswith("---"):
            # Regular text line
            clean_text = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", line)  # remove links
            clean_text = clean_text.replace("**", "").replace("*", "").strip()
            if clean_text:
                cleaned_parts.append(clean_text)
        
        if sum(len(p) for p in cleaned_parts) >= 280:
            break

    summary_text = " — ".join(cleaned_parts[:4])
    if len(summary_text) > 350:
        summary_text = summary_text[:347] + "..."
        
    prefix = f"Summary of {filename}: " if filename else ""
    return f"{prefix}{summary_text}"


def check_llm_configured(user_settings: Optional[dict]) -> tuple[bool, str]:
    """Check whether user has a valid, configured and accessible LLM."""
    if not user_settings:
        return False, "No LLM settings found. Please configure your LLM in Settings."

    chat_provider = (user_settings.get("chat_provider") or "ollama").strip().lower()
    chat_api_key = (user_settings.get("chat_api_key") or os.environ.get("OPENAI_API_KEY", "")).strip()
    chat_base_url = (user_settings.get("chat_base_url") or "http://localhost:11434").strip()
    chat_model = (user_settings.get("chat_model") or "llama3.2").strip()

    if chat_provider in ("openai", "custom", "online"):
        if not chat_api_key:
            return False, "LLM API Key is missing. Please configure your OpenAI API Key in Settings."
        return True, ""

    elif chat_provider == "ollama":
        if chat_model in ("unconfigured", "") or chat_base_url in ("http://unconfigured", ""):
            return False, "Ollama chat model or endpoint is not configured."
        # Check if Ollama is accessible and has the requested chat model installed
        try:
            tags = get_json(f"{chat_base_url.rstrip('/')}/api/tags", {"User-Agent": "KnowledgeHub/1.0"}, 3)
            installed = [m.get("name", "") for m in tags.get("models", [])]
            if not any(m == chat_model or m.startswith(f"{chat_model}:") for m in installed):
                return False, f"Ollama model '{chat_model}' is not installed locally. Run 'ollama pull {chat_model}' or configure an online LLM (OpenAI) in Settings."
            return True, ""
        except ModelServiceError as exc:
            return False, str(exc)
        except ModelRequestCancelled:
            raise
        except Exception as e:
            return False, f"Failed to connect to Ollama at {chat_base_url}: {e}"

    return False, f"Unsupported or unconfigured LLM provider: {chat_provider}"


def _parse_json_dict(raw: str) -> dict:
    """Safely parse LLM output into a dictionary mapping index to text."""
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text).strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if v}
        if isinstance(data, list):
            parsed = {}
            for item in data:
                if isinstance(item, dict):
                    idx = item.get("index") if item.get("index") is not None else item.get("chunk_index")
                    summ = item.get("summary") or item.get("context")
                    if idx is not None and summ:
                        parsed[str(idx)] = str(summ)
            return parsed
    except Exception:
        pass

    # Regex extraction fallback for "0": "summary text"
    matches = re.findall(r'["\']?(\d+)["\']?\s*:\s*["\']([^"\'\\]*(?:\\.[^"\'\\]*)*)["\']', text)
    if matches:
        return {k: v.replace('\\"', '"') for k, v in matches if v.strip()}
    return {}


def _call_llm_for_chunk_json(
    system_prompt: str,
    user_prompt: str,
    provider: str,
    base_url: str,
    model: str,
    api_key: str,
    user_settings: dict,
) -> dict[str, str]:
    if provider in ("openai", "custom", "online"):
        if not api_key:
            raise RuntimeError("API Key is missing for online LLM.")
        endpoint = openai_compatible_url(base_url, "chat/completions")
        body = {
            "model": model or "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": 1500,
            "temperature": 0.2,
        }
        started = llm_trace.log_request("online", model, len(user_prompt), 30, what=WHAT_CHUNKS)
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}", "User-Agent": "KnowledgeHub/1.0"}
        deadline = time.monotonic() + 30
        try:
            res = post_json(endpoint, body, headers, 30, context=get_ssl_context(), deadline=deadline)
        except ModelServiceError as exc:
            llm_trace.log_failure(started, "online", model, str(exc), what=WHAT_CHUNKS)
            # Some compatible endpoints reject JSON mode. Retry only validation errors,
            # within the original deadline, never authentication/rate-limit/server errors.
            if exc.status_code not in (400, 422):
                raise
            body.pop("response_format")
            res = post_json(endpoint, body, headers, max(0, deadline - time.monotonic()),
                            context=get_ssl_context(), deadline=deadline)
        choices = res.get("choices", [])
        if choices and "message" in choices[0] and "content" in choices[0]["message"]:
            raw_json = choices[0]["message"]["content"].strip()
            llm_trace.log_reply(started, "online", model, len(raw_json), what=WHAT_CHUNKS)
            return _parse_json_dict(raw_json)
        raise RuntimeError("Empty response from LLM for chunk summaries.")

    elif provider == "ollama":
        url = f"{base_url}/api/chat"
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.2},
        }
        started = llm_trace.log_request("ollama", model, len(user_prompt), 30, what=WHAT_CHUNKS)
        try:
            res = post_json(url, body, {"Content-Type": "application/json", "User-Agent": "KnowledgeHub/1.0"}, 30)
            raw_json = ((res.get("message") or {}).get("content") or res.get("response") or "").strip()
            if raw_json:
                llm_trace.log_reply(started, "ollama", model, len(raw_json), what=WHAT_CHUNKS)
                return _parse_json_dict(raw_json)
        except ModelServiceError as exc:
            llm_trace.log_failure(started, "ollama", model, str(exc), what=WHAT_CHUNKS)
            raise

        raise RuntimeError("Empty response from Ollama for chunk summaries.")

    raise RuntimeError(f"Unsupported LLM provider '{provider}'.")


def generate_chunk_summaries(
    content: str,
    chunks: list[str],
    filename: str = "",
    user_settings: Optional[dict] = None,
    batch_size: int = 8,
) -> list[str]:
    """
    Generate contextual summaries from a document preview, bounded to 10% of each
    chunk body's estimated tokens. This uses a language heuristic, not a model tokenizer.
    """
    if not chunks:
        return []
    if not content or not content.strip():
        return ["" for _ in chunks]

    if not user_settings:
        return ["" for _ in chunks]
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    budgets = [chunk_summary_budget(chunk) for chunk in chunks]

    provider = (user_settings.get("chat_provider") or "ollama").strip().lower()
    base_url = (user_settings.get("chat_base_url") or "http://localhost:11434").strip().rstrip("/")
    model = (user_settings.get("chat_model") or "llama3.2").strip()
    api_key = (user_settings.get("chat_api_key") or os.environ.get("OPENAI_API_KEY", "")).strip()

    # Cap full document preview to 28,000 characters to prevent prompt overflow
    doc_context = content[:28000]

    system_prompt = (
        "You are an expert AI text analyzer specialized in document retrieval (RAG).\n"
        "Given the document preview as context, generate a short contextual summary "
        "for each numbered chunk.\n"
        "Each chunk has a max_summary_tokens budget equal to 10% of its estimated body tokens. "
        "Stay within that budget; shorter summaries are fine. Use the chunk's language. "
        "If the budget is too small for useful context, return an empty string.\n"
        "Requirements:\n"
        "1. Situate each chunk within the overall document (identify the section, topic, and its role).\n"
        "2. Clarify pronouns, entities, and ambiguous references using the supplied document preview.\n"
        "3. Highlight dependencies, prerequisites, or cross-references to other parts of the document.\n"
        "4. DO NOT repeat or rewrite the chunk content verbatim.\n"
        "5. Output MUST be a valid JSON object mapping each chunk index to its summary, for example:\n"
        '{"0": "Contextual summary...", "1": "Contextual summary..."}'
    )

    results: list[str] = ["" for _ in chunks]

    for start_idx in range(0, len(chunks), batch_size):
        end_idx = min(start_idx + batch_size, len(chunks))
        batch_chunks = chunks[start_idx:end_idx]
        if not any(budgets[start_idx:end_idx]):
            continue

        user_prompt_lines = [
            f"<document filename=\"{filename}\">",
            doc_context,
            "</document>\n",
            "Generate concise contextual summaries for the following chunks from this document:\n",
        ]
        for i, text in enumerate(batch_chunks, start=start_idx):
            if budgets[i] == 0:
                continue
            preview = text[:1200]
            user_prompt_lines.append(f'<chunk index="{i}" max_summary_tokens="{budgets[i]}">\n{preview}\n</chunk>')

        prompt = "\n".join(user_prompt_lines)

        try:
            batch_result = _call_llm_for_chunk_json(
                system_prompt=system_prompt,
                user_prompt=prompt,
                provider=provider,
                base_url=base_url,
                model=model,
                api_key=api_key,
                user_settings=user_settings,
            )
            for i in range(start_idx, end_idx):
                summ = batch_result.get(str(i)) or batch_result.get(i) or ""
                if isinstance(summ, str) and summ.strip():
                    results[i] = limit_chunk_summary(summ, budgets[i])
        except ModelRequestCancelled:
            raise
        except Exception as e:
            logger.warning("Failed to generate contextual summaries for chunk batch %d-%d: %s", start_idx, end_idx - 1, e)

    return results

