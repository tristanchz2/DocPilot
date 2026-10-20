"""Node behavior: one model decision or one batch of tool calls."""
import json
import logging

from langgraph.graph import END
from pydantic import ValidationError

from .context import AgentBudgetExceeded, AgentContext
from .state import AgentState
from .tools.base import Tool
from ..services.agent_progress import progress_step

logger = logging.getLogger(__name__)


def call_model(state: AgentState, *, ctx: AgentContext, schemas: list[dict], model) -> dict:
    ctx.authorize()
    if state["rounds"] >= ctx.config.max_rounds:
        raise AgentBudgetExceeded("Agent reached its reasoning-round limit. Narrow the request.")
    with progress_step(f"{state.get('phase', 'model')}-{state['rounds'] + 1}", "model") as outcome:
        reply = model(ctx, state["messages"], schemas)
        if reply.get("tool_calls"):
            outcome["response"] = "Requested tools: " + ", ".join(
                call["function"]["name"] for call in reply["tool_calls"]
            )
        else:
            outcome["response"] = "Answer ready. Checking source access before displaying it."
    return {"messages": [*state["messages"], reply], "rounds": state["rounds"] + 1}


def execute_tools(state: AgentState, *, ctx: AgentContext, tools: dict[str, Tool]) -> dict:
    messages = list(state["messages"])
    calls = messages[-1]["tool_calls"]
    if ctx.tool_calls + len(calls) > ctx.config.max_tools:
        raise AgentBudgetExceeded("Agent tool-call budget exhausted.")
    for call in calls:
        ctx.authorize()
        ctx.tool_calls += 1
        name = call["function"]["name"]
        previous_sources = dict(ctx.sources)
        try:
            if name not in tools:
                raise ValueError("Tool is not available to this expert.")
            tool = tools[name]
            arguments = tool.arguments.model_validate(json.loads(call["function"]["arguments"]))
            with progress_step(f"tool-{ctx.tool_calls}",
                               "retrieval" if name == "search_knowledge" else "tool", name,
                               request=arguments.model_dump()) as outcome:
                result = tool.run(arguments)
                text = json.dumps(result, ensure_ascii=False, default=str)
                if len(text.encode("utf-8")) > ctx.config.tool_result_bytes:
                    ctx.sources = previous_sources
                    text = json.dumps({"error": "Result exceeds tool budget. Request a smaller page or scope."})
                    outcome["status"] = "failed"
                elif isinstance(result, dict) and "error" in result:
                    outcome["status"] = "failed"
                outcome["response"] = text
        except (ValidationError, ValueError, LookupError):
            text = json.dumps({"error": "Invalid tool or arguments. Check the schema and authorized IDs."})
        # Runtime/transport/permission failures terminate the request rather than
        # feeding potentially sensitive provider exceptions back to a model.
        ctx.check()
        logger.info("Agent expert=%s tool=%s call=%s", ctx.expert, name, ctx.tool_calls)
        messages.append({"role": "tool", "tool_call_id": call["id"], "name": name, "content": text})
    return {"messages": messages}


def next_step(state: AgentState) -> str:
    return "tools" if state["messages"][-1].get("tool_calls") else END
