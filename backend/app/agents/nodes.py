"""Node behavior: one model decision or one batch of tool calls."""
import json
import logging

from langgraph.graph import END
from pydantic import ValidationError

from .context import AgentBudgetExceeded, AgentContext
from .state import AgentState
from .observations import admit_result
from .tools.base import Tool
from ..services.agent_progress import progress_step
from ..services.rag.retrieval_grader_service import grade_retrieval, assessment_message

logger = logging.getLogger(__name__)


def call_model(state: AgentState, *, ctx: AgentContext, schemas: list[dict], model) -> dict:
    ctx.authorize()
    if state["rounds"] >= ctx.config.max_rounds:
        raise AgentBudgetExceeded("Agent reached its reasoning-round limit. Narrow the request.")
    messages = [message for message in state["messages"] if message.get("name") != "retrieval_assessment"]
    final_phase = "revision" if state.get("phase", "").startswith("revision-") else "answer"
    report = grade_retrieval(ctx) if final_phase == "answer" else None
    if report:
        feedback = assessment_message(report)
        if ctx.fits([*messages, feedback], schemas, reserve=512):
            messages.append(feedback)
    finishing = (ctx.stalled_steps >= 2 or state["rounds"] >= ctx.config.max_rounds - 1
                 or ctx.tool_calls >= ctx.config.max_tools or not schemas
                 or not ctx.can_start("decision", messages, schemas))
    if (report and report["coverage"] in {"partial", "insufficient"}
            and report["suggested_query"].strip() and not ctx.retrieval_retry_used and not finishing
            and any(schema["function"]["name"] == "search_knowledge" for schema in schemas)):
        # One server-controlled follow-up, with the original question and scope intact.
        query = ctx.question + "\nAdditional retrieval focus: " + report["suggested_query"].strip()
        scope = []
        previous_queries = set()
        for message in state["messages"]:
            for call in message.get("tool_calls", []):
                if call["function"]["name"] == "search_knowledge":
                    from .tools.documents import Search
                    try:
                        arguments = Search.model_validate(json.loads(call["function"]["arguments"]))
                    except (ValidationError, ValueError, TypeError):
                        continue
                    scope = arguments.document_ids
                    previous_queries.add(" ".join(arguments.query.casefold().split()))
        if len(query) <= 4000 and " ".join(query.casefold().split()) not in previous_queries:
            ctx.retrieval_retry_used = True
            reply = {"role": "assistant", "content": "", "tool_calls": [{
                "id": "retrieval_grader_followup", "type": "function", "function": {
                    "name": "search_knowledge", "arguments": json.dumps({"query": query,
                    "document_ids": scope, "top_k": 5}, ensure_ascii=False)}}]}
            return {"messages": [*messages, reply], "rounds": state["rounds"] + 1}
    if finishing:
        schemas = []
    if finishing and final_phase != "revision":
        messages.append({"role": "user", "content":
            "Tool exploration is complete. Answer the original question using the evidence already supplied. "
            "State any missing evidence and coverage limitations. Do not claim to have read entire files "
            "from retrieved passages. Do not call more tools. Preserve any required answer format."})
    with progress_step(f"{state.get('phase', 'model')}-{state['rounds'] + 1}", "model") as outcome:
        with ctx.stage(final_phase if finishing else "decision"):
            reply = model(ctx, messages, schemas)
        if reply.get("ready_to_answer"):
            outcome["response"] = "Evidence gathering complete. Preparing the final answer."
        elif finishing and reply.get("tool_calls"):
            raise AgentBudgetExceeded("Agent requested tools after its exploration limit.")
        elif reply.get("tool_calls"):
            outcome["response"] = "Requested tools: " + ", ".join(
                call["function"]["name"] for call in reply["tool_calls"]
            )
        else:
            outcome["response"] = "Answer ready. Checking source access before displaying it."
    if reply.get("ready_to_answer"):
        messages.append({"role": "user", "content":
            "Write the final answer to the original question using the supplied evidence. "
            "Cite actual sources, explain evidence limitations, and do not call more tools."})
        with progress_step(f"{state.get('phase', 'model')}-{state['rounds'] + 1}-answer", "model") as outcome:
            with ctx.stage(final_phase):
                reply = model(ctx, messages, [])
            if reply.get("tool_calls"):
                raise AgentBudgetExceeded("Agent requested tools during final answer generation.")
            outcome["response"] = "Answer ready. Checking source access before displaying it."
    return {"messages": [*messages, reply], "rounds": state["rounds"] + 1}


def execute_tools(state: AgentState, *, ctx: AgentContext, tools: dict[str, Tool]) -> dict:
    messages = list(state["messages"])
    calls = messages[-1]["tool_calls"]
    schemas = [tool.schema() for tool in tools.values()]
    if ctx.tool_calls + len(calls) > ctx.config.max_tools:
        # Reject the entire batch without exceeding the limit. Pair every requested
        # call with an observation so the next model turn has valid tool history.
        ctx.authorize()
        ctx.stalled_steps = 2
        text = json.dumps({
            "error": "This tool batch exceeds the remaining tool-call budget and was not executed. "
                     "Answer using existing evidence and state any coverage limitations.",
            "error_code": "evidence_budget",
        })
        for call in calls:
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "name": call["function"]["name"], "content": text})
        logger.info("Agent expert=%s skipped tool batch: requested=%s remaining=%s; preparing answer",
                    ctx.expert, len(calls), ctx.config.max_tools - ctx.tool_calls)
        return {"messages": messages}
    for call in calls:
        ctx.authorize()
        ctx.tool_calls += 1
        name = call["function"]["name"]
        previous_sources = dict(ctx.sources)
        previous_requirements = dict(ctx.requirements)
        reused = False
        new_sources = 0
        failed = False
        try:
            if name not in tools:
                raise ValueError("Tool is not available to this expert.")
            tool = tools[name]
            arguments = tool.arguments.model_validate(json.loads(call["function"]["arguments"]))
            normalized = arguments.model_dump()
            if name == "search_knowledge":
                normalized["query"] = normalized["query"].strip()
                normalized["document_ids"] = sorted(set(normalized["document_ids"]))
                normalized["top_k"] = normalized["top_k"] or ctx.top_k
            key = (name, json.dumps(normalized, sort_keys=True, ensure_ascii=False))
            with progress_step(f"tool-{ctx.tool_calls}",
                               "retrieval" if name == "search_knowledge" else "tool", name,
                               request=arguments.model_dump()) as outcome:
                reused = key in ctx.tool_results
                if reused:
                    ctx.validate_sources()
                    result = ctx.tool_results[key]
                    if isinstance(result, dict) and "error" not in result and "sources" not in result:
                        result = {"result_reference": f"Use the earlier successful {name} result for these arguments.",
                                  "reused": True}
                else:
                    with ctx.stage("tool"):
                        result = tool.run(arguments)
                result, text, new_sources = admit_result(result, messages, ctx, call, schemas)
                ctx.tool_results[key] = result
                failed = isinstance(result, dict) and "error" in result
                if failed:
                    ctx.sources = previous_sources
                    ctx.requirements = previous_requirements
                    outcome["status"] = "failed"
                elif isinstance(result, dict) and result.get("budget_limited"):
                    retained = {(source["document_id"], source["chunk_index"]) for source in result["sources"]}
                    ctx.sources = {key: source for key, source in ctx.sources.items()
                                   if key in previous_sources or key in retained}
                outcome["response"] = text
        except AgentBudgetExceeded:
            # Optional nested generation must not consume the reserved answer.
            ctx.sources = previous_sources
            ctx.requirements = previous_requirements
            failed = True
            ctx.stalled_steps = 2
            text = json.dumps({"error": "No budget remains for this tool. Answer using existing evidence.",
                               "error_code": "evidence_budget"})
        except (ValidationError, ValueError, LookupError):
            ctx.sources = previous_sources
            ctx.requirements = previous_requirements
            failed = True
            text = json.dumps({"error": "Invalid tool or arguments. Check the schema and authorized IDs.",
                               "error_code": "invalid_tool"})
        # Runtime/transport/permission failures terminate the request rather than
        # feeding potentially sensitive provider exceptions back to a model.
        ctx.check()
        stalled = failed or reused or (name in {"search_knowledge", "read_passages"} and new_sources == 0)
        ctx.stalled_steps = ctx.stalled_steps + 1 if stalled else 0
        logger.info("Agent expert=%s tool=%s call=%s failed=%s reused=%s new_sources=%s",
                    ctx.expert, name, ctx.tool_calls, failed, reused, new_sources)
        messages.append({"role": "tool", "tool_call_id": call["id"], "name": name, "content": text})
    return {"messages": messages}


def next_step(state: AgentState) -> str:
    return "tools" if state["messages"][-1].get("tool_calls") else END
