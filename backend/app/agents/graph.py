"""The research workflow as a LangGraph state graph.

    understand_objective -> search_candidates -> [refine_search]* -> enrich -> score
      -> analyze -> propose_actions -> draft_outreach -> summarize

refine_search repeats while results are thin (up to MAX_SEARCH_ROUNDS); with no candidates
at all, or none that could be researched, the run goes straight to summarize.
"""

import time
from collections.abc import Awaitable, Hashable
from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph

from app.agents.context import RunContext
from app.agents.nodes import MAX_SEARCH_ROUNDS, AgentNodes
from app.agents.state import AgentState, TargetProfile
from app.models.enums import TraceKind, TraceStatus


class NodeFn(Protocol):
    # LangGraph's node protocol names the parameter `state`, so a plain Callable alias
    # (whose parameter is positional-only) doesn't match it.
    def __call__(self, state: AgentState) -> Awaitable[dict[str, Any]]: ...


AgentGraph = StateGraph[AgentState, None, AgentState, AgentState]


def _step(ctx: RunContext, name: str, fn: NodeFn) -> NodeFn:
    """Wrap a node with cancellation, step counting and a trace of what it produced."""

    async def wrapped(state: AgentState) -> dict[str, Any]:
        await ctx.check_cancelled()
        ctx.counters.graph_steps += 1
        started = time.perf_counter()
        update = await fn(state)
        await ctx.trace(
            node=name,
            kind=TraceKind.NODE,
            status=TraceStatus.OK,
            output={k: len(v) if isinstance(v, list | dict) else v for k, v in update.items()},
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        return update

    return wrapped


def _after_search(state: AgentState) -> str:
    candidates = state.get("candidates", [])
    wanted = TargetProfile.model_validate(state["target_profile"]).max_prospects
    if len(candidates) < wanted and state.get("search_rounds", 0) < MAX_SEARCH_ROUNDS:
        return "refine_search"
    return "enrich" if candidates else "summarize"


def _after_enrich(state: AgentState) -> str:
    return "score" if state.get("enriched") else "summarize"


def build_graph(ctx: RunContext) -> AgentGraph:
    nodes = AgentNodes(ctx)
    graph: AgentGraph = StateGraph(AgentState)
    for name, fn in (
        ("understand_objective", nodes.understand_objective),
        ("search_candidates", nodes.search_candidates),
        ("refine_search", nodes.refine_search),
        ("enrich", nodes.enrich),
        ("score", nodes.score),
        ("analyze", nodes.analyze),
        ("propose_actions", nodes.propose_actions),
        ("draft_outreach", nodes.draft_outreach),
        ("summarize", nodes.summarize),
    ):
        graph.add_node(name, _step(ctx, name, fn))

    graph.add_edge(START, "understand_objective")
    graph.add_edge("understand_objective", "search_candidates")
    routes: dict[Hashable, str] = {
        "refine_search": "refine_search",
        "enrich": "enrich",
        "summarize": "summarize",
    }
    graph.add_conditional_edges("search_candidates", _after_search, routes)
    graph.add_conditional_edges("refine_search", _after_search, routes)
    after_enrich: dict[Hashable, str] = {"score": "score", "summarize": "summarize"}
    graph.add_conditional_edges("enrich", _after_enrich, after_enrich)
    graph.add_edge("score", "analyze")
    graph.add_edge("analyze", "propose_actions")
    graph.add_edge("propose_actions", "draft_outreach")
    graph.add_edge("draft_outreach", "summarize")
    graph.add_edge("summarize", END)
    return graph
