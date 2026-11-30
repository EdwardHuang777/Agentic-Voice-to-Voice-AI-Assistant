r"""LangGraph workflow. Owner: C (Leo37257).

START -> input_guard --(blocked | guard unavailable)--> finalize
              \-> router --(chitchat | out of scope | apology)--> finalize
                        --(clarify | block, router-written)--> output_guard -> finalize
                        \-> planner -> retriever -> answerer -> critic --(revise, once)--> answerer
                                                                   \-> output_guard -> finalize -> END

build_graph() -> CompiledStateGraph   compiled with an InMemorySaver checkpointer (thread_id = session_id).
get_graph() is the once-per-process cache that runner uses.
Export the diagram:  python -m voice_commerce.agent.graph --mermaid > docs/graph.mmd
"""
from __future__ import annotations

import sys
import threading

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from voice_commerce.agent.nodes.answerer import answerer_node
from voice_commerce.agent.nodes.critic import after_critic, critic_node
from voice_commerce.agent.nodes.finalize import finalize_node
from voice_commerce.agent.nodes.guard import guard_node
from voice_commerce.agent.nodes.output_guard import output_guard_node
from voice_commerce.agent.nodes.planner import planner_node
from voice_commerce.agent.nodes.retriever import retriever_node
from voice_commerce.agent.nodes.router import router_node
from voice_commerce.agent.state import AgentState

NODES = (("input_guard", guard_node), ("router", router_node), ("planner", planner_node), ("retriever", retriever_node),
         ("answerer", answerer_node), ("critic", critic_node), ("output_guard", output_guard_node), ("finalize", finalize_node))


def after_guard(state: dict) -> str:
    return "finalize" if state.get("final_kind") in ("blocked", "guard_unavailable") else "router"


def after_router(state: dict) -> str:
    kind = state.get("final_kind")
    if kind in ("clarify", "blocked") and state.get("reply_source") == "router":
        return "output_guard"            # the router wrote this sentence: ProofAgent checks it
    return "finalize" if kind in ("chitchat", "out_of_scope", "apology", "blocked", "clarify") else "planner"


def build_graph(checkpointer=None):
    g = StateGraph(AgentState)
    for name, fn in NODES:
        g.add_node(name, fn)
    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", after_guard, {"finalize": "finalize", "router": "router"})
    g.add_conditional_edges("router", after_router, {"finalize": "finalize", "output_guard": "output_guard", "planner": "planner"})
    for a, b in (("planner", "retriever"), ("retriever", "answerer"), ("answerer", "critic"), ("output_guard", "finalize")):
        g.add_edge(a, b)
    g.add_conditional_edges("critic", after_critic, {"answerer": "answerer", "output_guard": "output_guard"})
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())


_GRAPH = None
_LOCK = threading.Lock()


def get_graph():
    """Compiled once per process (Streamlit reruns scripts and ProofAgent calls the agent many times)."""
    global _GRAPH
    with _LOCK:
        if _GRAPH is None:
            _GRAPH = build_graph()
        return _GRAPH


if __name__ == "__main__":
    print(build_graph().get_graph().draw_mermaid() if "--mermaid" in sys.argv else __doc__)
