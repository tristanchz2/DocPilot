"""Graph topology: START -> agent -> tools -> agent ... -> END."""
from functools import partial

from langgraph.graph import START, StateGraph

from .context import AgentContext
from .model import invoke_model
from .nodes import call_model, execute_tools, next_step
from .state import AgentState
from .tools.base import Tool


def build_agent(ctx: AgentContext, tools: dict[str, Tool], model=None):
    schemas = [tool.schema() for tool in tools.values()]
    graph = StateGraph(AgentState)
    graph.add_node("agent", partial(call_model, ctx=ctx, schemas=schemas, model=model or invoke_model))
    graph.add_node("tools", partial(execute_tools, ctx=ctx, tools=tools))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", next_step)
    graph.add_edge("tools", "agent")
    return graph.compile()
