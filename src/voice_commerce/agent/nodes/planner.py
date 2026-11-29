"""Planner node. Owner: C (Leo37257).

Function calling stays ON (a course requirement): the aliased MCP tools are bound to the chat model, the LLM
emits tool calls, and code policy then validates them into PlanSteps:
  * rag.search for every product-fact question; budget / age / exclusions are always taken from the
    router's constraints (the LLM cannot loosen them);
  * web.search only when needs_live_data or a cross-store comparison is asked, at most one, always after rag
    (the retriever rewrites its query from the top catalog candidate's brand + title);
  * at most 3 tool calls per turn.
After an empty retrieval the planner is re-entered once and builds a RELAXED plan: soft constraints
(materials, category) are dropped, budget and age never are.
Prompts: prompts/planner.md + prompts/tool_use.md. Output: Plan.
"""
from __future__ import annotations

import json
import re
import time

from voice_commerce.agent.evidence import product_query
from voice_commerce.agent.mcp_client import from_alias, get_tool_client
from voice_commerce.agent.nodes._common import add_prompts, constraints_summary, system_prompt, trace
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import Plan, PlanStep, ProductFilters, RagSearchInput, WebSearchInput

log = get_logger(__name__)
MAX_TOOL_CALLS = 3
_OTHER_STORES = re.compile(r"\b(other stores?|elsewhere|other sites?|amazon|walmart|target|online|compare prices?)\b", re.IGNORECASE)


def _filters(c: dict, relaxed: bool) -> ProductFilters:
    return ProductFilters(
        min_price=c.get("budget_min"), max_price=c.get("budget_max"),          # never relaxed
        child_age_years=c.get("child_age_years"),                               # never relaxed
        category=None if relaxed else c.get("category"), brand=c.get("brand"),
        must_have_terms=[] if relaxed else list(c.get("materials", [])),
        exclude_terms=list(c.get("exclude", [])),
    )


def _default_query(state: dict, relaxed: bool) -> str:
    if relaxed and state.get("query"):
        return state["query"][:300]  # keep the user's own words: shrinking to the category noun scores below the relevance gate
    c = (state.get("intent") or {}).get("constraints", {})
    words = ([] if relaxed else c.get("materials", []) + c.get("features", [])) + [c.get("category") or "toy"]
    q = " ".join(dict.fromkeys(w for w in words if w))
    return q if relaxed else (q if len(q) > 3 and state["query"].lower().count(" ") < 2 else state["query"])


def _web_query_from_last(state: dict) -> str:
    hits = state.get("last_hits") or []
    refs = (state.get("intent") or {}).get("referenced_doc_ids") or []
    pick = next((h for h in hits if h["doc_id"] in refs), hits[0] if hits else None)
    return product_query(pick.get("brand"), pick["title"])[:120] if pick else state["query"]


def validate_steps(raw_calls: list[dict], state: dict, relaxed: bool) -> list[PlanStep]:
    """Code policy over the LLM's tool calls (see module docstring)."""
    intent = state.get("intent") or {}
    c = intent.get("constraints", {})
    wants_web = bool(intent.get("needs_live_data")) or bool(_OTHER_STORES.search(state["query"]))
    follow_up_memory = intent.get("task") == "follow_up" and bool(state.get("last_hits"))
    rag: list[PlanStep] = []
    web: list[PlanStep] = []
    for call in raw_calls:
        tool, args = from_alias(call.get("name", "")), dict(call.get("args") or {})
        try:
            if tool == "rag.search" and not follow_up_memory:
                inp = RagSearchInput(query=str(args.get("query") or _default_query(state, relaxed)),
                                     filters=_filters(c, relaxed), k=min(int(args.get("k", 5) or 5), 8))
                step = PlanStep(tool="rag.search", args=inp.model_dump(mode="json", exclude_none=True),
                                purpose="Find catalog candidates that meet budget, age and materials.")
                if all(s.args != step.args for s in rag):
                    rag.append(step)
            elif tool == "web.search" and wants_web and not web:
                inp = WebSearchInput(query=str(args.get("query") or state["query"]), max_results=3, mode="shopping")
                web.append(PlanStep(tool="web.search", args=inp.model_dump(mode="json"),
                                    purpose="User asked for current / live data; query is rewritten from the top catalog candidate."))
        except ValueError as e:
            log.info("dropping invalid planner tool call %s: %s", tool, e)
    if not rag and not follow_up_memory:
        inp = RagSearchInput(query=_default_query(state, relaxed), filters=_filters(c, relaxed), k=5)
        rag.append(PlanStep(tool="rag.search", args=inp.model_dump(mode="json", exclude_none=True),
                            purpose="Find catalog candidates that meet budget, age and materials."))
    if wants_web and not web:
        q = _web_query_from_last(state) if follow_up_memory else state["query"]
        web.append(PlanStep(tool="web.search", args=WebSearchInput(query=q, max_results=3, mode="shopping").model_dump(mode="json"),
                            purpose="User asked for current / live data."))
    return (rag[:2] + web[:1])[:MAX_TOOL_CALLS]


def _llm_calls(state: dict) -> tuple[list[dict], str, list[str]]:
    from langchain_core.messages import HumanMessage, SystemMessage

    prompt, ids = system_prompt("planner", "tool_use")
    intent = state.get("intent") or {}
    user = (f"<intent>\n{json.dumps(intent, ensure_ascii=False)}\n</intent>\n"
            f"<previous_picks>\n{json.dumps([{k: h.get(k) for k in ('doc_id', 'title', 'brand', 'price')} for h in state.get('last_hits', [])], ensure_ascii=False)}\n</previous_picks>\n"
            f"<transcript>\n{state['query']}\n</transcript>")
    model = provider.get_chat_model("default").bind_tools(get_tool_client().llm_tools())
    started = time.perf_counter()
    try:
        msg = model.invoke([SystemMessage(content=prompt), HumanMessage(content=user)])
    except Exception:
        provider.log_llm_call("planner", ids[-1], "default", started, False)
        raise
    provider.log_llm_call("planner", ids[-1], "default", started, True, {"tool_calls": len(msg.tool_calls)})
    text = msg.content if isinstance(msg.content, str) else " ".join(b.get("text", "") for b in msg.content if isinstance(b, dict))
    return list(msg.tool_calls), text.strip(), ids


def planner_node(state: dict) -> dict:
    t0 = time.perf_counter()
    intent = state.get("intent") or {}
    c = intent.get("constraints", {})
    relaxed = bool(state.get("retry_pending"))
    ids: list[str] = []
    rationale = ""
    if relaxed:
        steps = validate_steps([], state, relaxed=True)  # deterministic: no LLM needed to drop soft constraints
        dropped = [n for n, v in (("materials", c.get("materials")), ("category", c.get("category"))) if v]
        rationale = f"Nothing matched; retrying without soft constraints ({', '.join(dropped) or 'none to drop'}). Budget and age are kept."
    else:
        try:
            raw, rationale, ids = _llm_calls(state)
        except Exception as e:
            log.warning("planner LLM unavailable, using deterministic plan: %s", e)
            raw, rationale = [], "Deterministic plan (LLM unavailable)."
        steps = validate_steps(raw, state, relaxed=False)
        if not rationale:
            rationale = "Private catalog for product facts" + ("; web search because live data was requested." if any(s.tool == "web.search" for s in steps) else ".")
    plan = Plan(use_rag=any(s.tool == "rag.search" for s in steps), use_web=any(s.tool == "web.search" for s in steps),
                steps=steps, comparison_criteria=["price", "materials", "age_range"], rationale=rationale[:500])
    tools = "+".join(s.tool for s in steps) or "memory only"
    return {"plan": plan.model_dump(mode="json"), "retry_pending": False, "prompts_used": add_prompts(state, ids),
            "relaxed": [n for n in ("materials", "category") if relaxed and c.get({"materials": "materials", "category": "category"}[n])],
            "trace": trace(state, "planner", t0, f"{tools}; {constraints_summary(c)}" + ("; relaxed" if relaxed else ""), plan=plan.model_dump(mode="json"))}
