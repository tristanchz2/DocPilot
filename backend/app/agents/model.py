"""Native OpenAI-compatible / Ollama tool calling over existing cancellable HTTP."""
import json
import logging
import uuid

from ..services.llm.cancellable_chat_service import CURRENT_TRANSPORT

logger = logging.getLogger(__name__)


class AgentResponseError(RuntimeError):
    """Invalid model output, distinct from transport/access/cancellation failures."""

    def __init__(self, message, *, code="invalid_response_structure"):
        super().__init__(message)
        self.code = code


class AgentResponseTruncated(AgentResponseError):
    def __init__(self, message):
        super().__init__(message, code="response_truncated")


def parse_completion(payload, provider):
    failure_code = "invalid_response_structure"
    try:
        if isinstance(payload, dict) and payload.get("error") is not None:
            failure_code = "provider_error"
            raise ValueError()
        if provider == "ollama":
            if payload.get("done_reason") == "length":
                logger.warning("Agent output truncated (provider=%s, reason=length)", provider)
                raise AgentResponseTruncated("Model output reached its token limit. Please request a shorter response.")
            if payload.get("done") is not True or payload.get("done_reason") != "stop":
                raise ValueError()
            message = payload["message"]
        else:
            choice = payload["choices"][0]
            if choice.get("error") is not None:
                failure_code = "provider_error"
                raise ValueError()
            if choice.get("finish_reason") == "length":
                logger.warning("Agent output truncated (provider=%s, reason=length)", provider)
                raise AgentResponseTruncated("Model output reached its token limit. Please request a shorter response.")
            message = choice["message"]
            if choice.get("finish_reason") == "content_filter" or message.get("refusal"):
                failure_code = "response_refused"
                raise ValueError()
            reason = "tool_calls" if message.get("tool_calls") else "stop"
            if choice.get("finish_reason") != reason:
                raise ValueError()
        content = message.get("content") or ""
        if not isinstance(content, str):
            raise ValueError()
        calls = []
        seen = set()
        raw_calls = message.get("tool_calls") or []
        if not isinstance(raw_calls, list) or len(raw_calls) > 8:
            raise ValueError()
        for call in raw_calls:
            function = call["function"]
            name = function["name"]
            args = function["arguments"]
            if isinstance(args, str):
                args = json.loads(args)
            if not isinstance(args, dict) or not isinstance(name, str) or not name:
                raise ValueError()
            call_id = call.get("id") or (f"call_{uuid.uuid4().hex}" if provider == "ollama" else None)
            if not isinstance(call_id, str) or not call_id or call_id in seen:
                raise ValueError()
            seen.add(call_id)
            calls.append({"id": call_id, "type": "function", "function": {
                "name": name, "arguments": json.dumps(args, ensure_ascii=False)}})
        if not calls and not content.strip():
            failure_code = "empty_response"
            raise ValueError()
        result = {"role": "assistant", "content": content}
        if calls:
            result["tool_calls"] = calls
        return result
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        # Metadata only: never log answer/document content or model reasoning.
        envelope = payload if isinstance(payload, dict) else {}
        choices = envelope.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
        raw_message = envelope.get("message") if provider == "ollama" else choice.get("message")
        raw_message = raw_message if isinstance(raw_message, dict) else {}
        content = raw_message.get("content")
        finish = envelope.get("done_reason") if provider == "ollama" else choice.get("finish_reason")
        # Whitelist even metadata values: malformed responses may contain arbitrary text.
        finish = finish if isinstance(finish, str) and finish in {"stop", "length", "tool_calls", "content_filter"} else "missing_or_unknown"
        logger.warning(
            "Agent response rejected (provider=%s, code=%s, finish_reason=%s, choices=%s, "
            "content_type=%s, content_chars=%s, has_tools=%s)",
            provider, failure_code, finish, len(choices) if isinstance(choices, list) else 0,
            type(content).__name__, len(content) if isinstance(content, str) else 0,
            bool(raw_message.get("tool_calls")),
        )
        raise AgentResponseError("The model returned an unusable response.", code=failure_code) from None


def wire_messages(messages, provider):
    if provider != "ollama":
        return messages
    converted = []
    for message in messages:
        item = dict(message)
        if item.get("tool_calls"):
            item["tool_calls"] = [{"type": "function", "function": {
                "name": call["function"]["name"],
                "arguments": json.loads(call["function"]["arguments"])}}
                for call in item["tool_calls"]]
        if item["role"] == "tool":
            item.pop("tool_call_id", None)
            item["tool_name"] = item.pop("name")
        converted.append(item)
    return converted


def invoke_model(ctx, messages, tools):
    transport = CURRENT_TRANSPORT.get()
    if transport is None:
        raise RuntimeError("Agent execution requires the cancellable request transport.")
    provider = (ctx.settings.get("chat_provider") or "ollama").strip().lower()
    deciding = ctx.phase == "decision" and bool(tools)
    if deciding:
        # Keep answer writing out of the small decision-output allowance.
        messages = [*messages, {"role": "user", "content":
            "This is a tool-selection step only. Call the available tools if more evidence is necessary. "
            "Otherwise reply exactly READY. Do not draft the answer; a separate answer-writing step follows."}]
    payload = transport.call(wire_messages(messages, provider), ctx.settings, ctx.phase_limits(), tools=tools)
    reply = parse_completion(payload, provider)
    if deciding and not reply.get("tool_calls"):
        return {"role": "assistant", "content": "", "ready_to_answer": True}
    return reply
