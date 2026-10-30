"""Public agent entry point called inside execute_cancellable's worker."""
import json
import logging

from .. import database as db
from ..schemas.chat import ChatResponse
from ..services.llm.cancellable_chat_service import CURRENT_MODEL_ADMISSION, CURRENT_MODEL_SETTLEMENT
from ..services.documents.summary_service import check_llm_configured
from ..services.agent_progress import progress_step
from ..services.rag.query_expansion_service import expand_query
from .config import AgentConfig
from .context import AgentContext
from .experts import EXPERTS
from .graph import build_agent
from .nodes import execute_tools
from .tools import make_tools
from .verification import verify_answer

logger = logging.getLogger(__name__)


def execute_agent_chat(project_id, user_id, query, history=None, top_k=5, mode="hybrid"):
    project = db.find_project_by_id(project_id, user_id)
    if not project:
        raise RuntimeError("Project not found.")
    expert = EXPERTS.get(project.get("expert", "basic"))
    if expert is None:
        raise RuntimeError("This expert does not have a LangGraph agent yet.")
    settings = db.get_user_settings(user_id)
    ready, problem = check_llm_configured(settings)
    if not ready:
        raise RuntimeError(f"LLM not configured: {problem}")
    top_k = max(1, min(20, top_k))
    ctx = AgentContext(project_id, user_id, expert.name, settings, AgentConfig.load(), top_k, mode)
    ctx.question = query
    # Client system messages never become trusted instructions.
    messages = [{"role": "system", "content": expert.instruction}]
    messages.extend({"role": "assistant" if msg.role == "assistant" else "user", "content": msg.content}
                    for msg in (history or []))
    messages.append({"role": "user", "content": query})
    token = CURRENT_MODEL_ADMISSION.set(ctx.charge)
    usage_token = CURRENT_MODEL_SETTLEMENT.set(ctx.settle)
    try:
        tools = make_tools(ctx, expert)
        expand_query(ctx, query)
        # Retrieval is server-controlled: even a model that never calls tools
        # must receive project evidence before its first answer.
        messages.append({"role": "assistant", "content": "", "tool_calls": [{
            "id": "initial_project_retrieval", "type": "function", "function": {
                "name": "search_knowledge",
                "arguments": json.dumps({"query": query, "top_k": 5}, ensure_ascii=False),
            },
        }]})
        initial = execute_tools({"messages": messages, "rounds": 0}, ctx=ctx, tools=tools)
        messages = initial["messages"]
        observation = json.loads(messages[-1]["content"])
        if "error" in observation:
            raise RuntimeError(f"Required project retrieval failed: {observation['error']}")
        graph = build_agent(ctx, tools)
        result = graph.invoke({"messages": messages, "rounds": 0},
                              {"recursion_limit": ctx.config.max_rounds * 2 + 2})
        answer, verification = result["messages"][-1]["content"], None
        if ctx.config.verification_enabled:
            answer, verification = verify_answer(ctx, tools, query, result)
        with progress_step("validate-sources", "validation"):
            ctx.validate_sources()
        return ChatResponse(answer=answer, sources=list(ctx.sources.values()),
                            requirements=ctx.cited_requirements(answer), verification=verification,
                            retrieval_grading=ctx.retrieval_grade,
                            model=settings["chat_model"], provider=settings["chat_provider"],
                            answer_path="agent", expert=expert.name)
    finally:
        CURRENT_MODEL_SETTLEMENT.reset(usage_token)
        CURRENT_MODEL_ADMISSION.reset(token)
        logger.info("Agent expert=%s model_calls=%s tool_calls=%s input_units=%s output_accounted=%s output_actual=%s settled_calls=%s",
                    expert.name, ctx.model_calls, ctx.tool_calls, ctx.input_units, ctx.output_reserved,
                    ctx.output_actual, ctx.settled_calls)
