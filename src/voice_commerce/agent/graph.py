"""LangGraph workflow. Owner: C (Leo37257).

START -> input_guard --block--> finalize
              \\-allow-> router --(unsafe | out_of_scope | chitchat | clarification)--> finalize
                           \\-> planner -> retriever --(0 usable hits and retry_count < 1)--> planner (relax soft constraints)
                                              \\-> reconciler -> answerer -> critic --(revise, once)--> answerer
                                                                              \\-> output_guard --(block, once)--> answerer
                                                                                        \\-> finalize -> END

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
from voice_commerce.agent.nodes.guard_nodes import (
    after_input_guard,
    after_output_guard,
    input_guard_node,
    output_guard_node,
)
from voice_commerce.agent.nodes.planner import planner_node
from voice_commerce.agent.nodes.reconciler import reconciler_node
from voice_commerce.agent.nodes.retriever import after_retriever, retriever_node
from voice_commerce.agent.nodes.router import after_router, router_node
from voice_commerce.agent.state import AgentState


def build_graph(checkpointer=None):
    g = StateGraph(AgentState)
    for name, fn in (("input_guard", input_guard_node), ("router", router_node), ("planner", planner_node),
                     ("retriever", retriever_node), ("reconciler", reconciler_node), ("answerer", answerer_node),
                     ("critic", critic_node), ("output_guard", output_guard_node), ("finalize", finalize_node)):
        g.add_node(name, fn)
    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", after_input_guard, {"finalize": "finalize", "router": "router"})
    g.add_conditional_edges("router", after_router, {"finalize": "finalize", "planner": "planner"})
    g.add_edge("planner", "retriever")
    g.add_conditional_edges("retriever", after_retriever, {"planner": "planner", "reconciler": "reconciler"})
    g.add_edge("reconciler", "answerer")
    g.add_edge("answerer", "critic")
    g.add_conditional_edges("critic", after_critic, {"answerer": "answerer", "output_guard": "output_guard"})
    g.add_conditional_edges("output_guard", after_output_guard, {"answerer": "answerer", "finalize": "finalize"})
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
    if "--mermaid" in sys.argv:
        print(build_graph().get_graph().draw_mermaid())
    else:
        print(__doc__)
