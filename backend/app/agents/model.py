"""Native OpenAI-compatible / Ollama tool calling over existing cancellable HTTP."""
import json
import logging
import uuid

from ..services.llm.cancellable_chat_service import CURRENT_TRANSPORT

logger = logging.getLogger(__name__)


class AgentResponseError(RuntimeError):
    """Invalid model output, distinct from transport/access/cancellation failures."""


class AgentResponseTruncated(AgentResponseError):
    pass


def parse_completion(payload, provider):
    try:
        if provider == "ollama":
            if payload.get("done_reason") == "length":
                logger.warning("Agent output truncated (provider=%s, reason=length)", provider)
                raise AgentResponseTruncated("Model output reached its token limit. Please request a shorter response.")
            if payload.get("done") is not True or payload.get("done_reason") != "stop":
                raise ValueError()
            message = payload["message"]
        else:
            choice = payload["choices"][0]
            if choice.get("finish_reason") == "length":
                logger.warning("Agent output truncated (provider=%s, reason=length)", provider)
                raise AgentResponseTruncated("Model output reached its token limit. Please request a shorter response.")
            message = choice["message"]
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
            raise ValueError()
        result = {"role": "assistant", "content": content}
        if calls:
            result["tool_calls"] = calls
        return result
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        # Metadata only: never log answer/document content or model reasoning.
        envelope = payload if isinstance(payload, dict) else {}
        raw_message = envelope.get("message") if provider == "ollama" else None
        raw_message = raw_message if isinstance(raw_message, dict) else {}
        logger.warning(
            "Agent returned invalid response structure (provider=%s, done=%s, done_reason=%s, "
            "content_chars=%s, has_tools=%s)",
            provider, envelope.get("done"), envelope.get("done_reason"),
            len(str(raw_message.get("content") or "")), bool(raw_message.get("tool_calls")),
        )
        raise AgentResponseError("The model returned an empty or malformed response. Please retry.") from None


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
