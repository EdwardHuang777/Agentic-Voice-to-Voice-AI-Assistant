"""LangGraph workflow. Owner: C.

input_guard -> router -> planner -> retriever -> reconciler -> answerer -> critic -> output_guard -> finalize
(with conditional edges: block/clarify/out_of_scope short-circuit to finalize; empty retrieval ->
one query-relaxation retry; critic 'revise' -> one more answerer pass.)

build_graph() -> CompiledStateGraph     (compiled with a checkpointer; thread_id = session_id)
Run `python -m voice_commerce.agent.graph --mermaid` to export docs/graph.mmd for the architecture docs.
"""
from __future__ import annotations


def build_graph():
    raise NotImplementedError("TODO(C)")
