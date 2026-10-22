"""Keep complete evidence once and admit tool results before the next model call."""
import json


def source_key(source):
    return source.get("document_id"), source.get("chunk_index"), source.get("content")


def known_sources(messages):
    known = set()
    for message in messages:
        if message.get("role") != "tool":
            continue
        try:
            result = json.loads(message.get("content", ""))
        except (ValueError, TypeError):
            continue
        if isinstance(result, dict):
            for source in result.get("sources", []):
                if isinstance(source, dict) and isinstance(source.get("content"), str):
                    known.add(source_key(source))
    return known


def compact_result(result, known):
    if not isinstance(result, dict) or not isinstance(result.get("sources"), list):
        return result
    sources = []
    seen = set(known)
    for source in result["sources"]:
        item = dict(source)
        key = source_key(item)
        if key in seen:
            item.pop("content", None)
            item["content_reference"] = f"Earlier tool evidence: [{item.get('filename')} | Chunk #{item.get('chunk_index')}]"
        elif isinstance(item.get("content"), str):
            seen.add(key)
        sources.append(item)
    return {**result, "sources": sources}


def admit_result(result, messages, ctx, call, schemas):
    known = known_sources(messages)

    def encode(value):
        return json.dumps(compact_result(value, known), ensure_ascii=False, default=str)

    def fits(value):
        text = encode(value)
        observation = {"role": "tool", "tool_call_id": call["id"],
                       "name": call["function"]["name"], "content": text}
        return (len(text.encode("utf-8")) <= ctx.config.tool_result_bytes
                and ctx.fits([*messages, observation], schemas, reserve=1024))

    # Search/read pages may return fewer whole passages, never cut source text.
    if not fits(result) and call["function"]["name"] in {"search_knowledge", "read_passages"}:
        if isinstance(result, dict) and result.get("sources"):
            original = result["sources"]
            admitted = {**result, "sources": [], "returned_count": 0,
                        "budget_limited": True, "omitted_count": len(original)}
            for source in original:
                candidate = {**admitted, "sources": [*admitted["sources"], source],
                             "returned_count": len(admitted["sources"]) + 1,
                             "omitted_count": len(original) - len(admitted["sources"]) - 1}
                if fits(candidate):
                    admitted = candidate
            if admitted["sources"]:
                result = admitted
    if not fits(result):
        result = {"error": "Result exceeds the remaining evidence budget. Use earlier evidence or request fewer passages.",
                  "error_code": "evidence_budget"}
    new_sources = sum(source_key(source) not in known for source in result.get("sources", [])) if isinstance(result, dict) else 0
    return result, encode(result), new_sources
