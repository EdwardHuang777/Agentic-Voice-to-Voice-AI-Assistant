"""Planner node: where to look, what to find, how to compare. Owner: C (Leo37257).

INSTRUCTION.md: "Determine which sources and tools should be used. Decide whether private RAG, live web search, or
both are necessary. Define retrieval fields and comparison criteria." One structured LLM call (prompts/planner.md)
-> Strategy. It references the router's needs and named products by id and never restates them; it writes no
tool calls and no search words (the retriever does).

Code then checks the strategy (rules stated in the prompt): live web only when the shopper asked for current
price or stock; every named product is covered; unknown ids are dropped. It also sets this turn's tool budget.
If the LLM call fails, `default_strategy` builds the same structure from the router's output.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from typing import Literal

from pydantic import Field, create_model

from voice_commerce.agent.nodes._common import add_prompts, system_prompt, trace
from voice_commerce.config import settings
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import Plan, PlanStep, RouterOutput, Strategy

log = get_logger(__name__)
STANDARD_CRITERIA = ("price", "rating", "rating_count", "age_range", "material", "unit_price")
LIVE_INFO = {"current_price": "current_price", "availability": "availability", "other_stores_price": "current_price"}
MAX_PRICE_CHECKS = 3


@dataclass(frozen=True)
class Budget:
    rag: int
    web: int


def strategy_schema(need_ids: list[str], named_ids: list[str]) -> type[Strategy]:
    """Strategy whose id fields can only hold this turn's need / named-product ids (criteria: standard fields too)."""
    fields: dict = {}
    if need_ids:
        fields["catalog_use_needs"] = (list[Literal.__getitem__(tuple(need_ids))], Field(default_factory=list))
    if named_ids:
        fields["catalog_named"] = (list[Literal.__getitem__(tuple(named_ids))], Field(default_factory=list))
    fields["criteria"] = (list[Literal.__getitem__(STANDARD_CRITERIA + tuple(need_ids))], Field(default_factory=list))
    return create_model("StrategyForTurn", __base__=Strategy, **fields)


def _asked_live(r: RouterOutput) -> str:
    kinds = {LIVE_INFO[a.info] for a in r.asks_for if a.info in LIVE_INFO}
    return "both" if len(kinds) == 2 else (kinds.pop() if kinds else "none")


def validate_strategy(s: Strategy, r: RouterOutput) -> tuple[Strategy, list[str]]:
    notes: list[str] = []
    need_ids = {n.id for n in r.needs}
    named_ids = [p.id for p in r.named_products]
    use = [n for n in s.catalog_use_needs if n in need_ids]
    if len(use) != len(s.catalog_use_needs):
        notes.append("unknown need ids removed from catalog_use_needs")
    crit = [c for c in s.criteria if c in STANDARD_CRITERIA or c in need_ids]
    if len(crit) != len(s.criteria):
        notes.append("unknown criteria removed")
    named = [p for p in s.catalog_named if p in named_ids]
    find = list(dict.fromkeys(s.catalog_find))
    missing = [p for p in named_ids if p not in named]
    if missing:
        notes.append(f"named products added to the search: {', '.join(missing)}")
        named += missing
    catalog = s.catalog_search
    if named:
        catalog = True
        if "named_products" not in find:
            find.append("named_products")
    if catalog and not find:
        find = ["candidates"]
    web, web_for = s.web_check, s.web_for
    if web != "none" and _asked_live(r) == "none":
        notes.append("web check removed: the shopper did not ask for current price or stock")
        web, web_for = "none", None
    if web == "none":
        web_for = None
    elif web_for is None:
        web_for = "referenced_products" if r.referenced_products else "found_products"
    out = Strategy(catalog_search=catalog, web_check=web, catalog_find=find if catalog else [], catalog_named=named if catalog else [],
                   catalog_use_needs=use if catalog else [], web_for=web_for, criteria=crit, rationale=s.rationale[:500])
    return out, notes


def default_strategy(r: RouterOutput, n_referenced: int) -> Strategy:
    """The strategy built from the router's output alone (used when the planner's LLM call fails)."""
    named = [p.id for p in r.named_products]
    catalog = bool(named) or not (r.referenced_products and r.task != "find_products")
    find = (["named_products"] if named else []) + (["candidates"] if catalog and (r.task == "find_products" or not named) else [])
    web = _asked_live(r)
    order = [n.id for n in r.needs if n.relation in ("lower_is_better", "higher_is_better")]
    return Strategy(catalog_search=catalog, web_check=web, catalog_find=find if catalog else [], catalog_named=named,
                    catalog_use_needs=[n.id for n in r.needs] if catalog else [],
                    web_for=None if web == "none" else ("referenced_products" if n_referenced else "found_products"),
                    criteria=order + [c for c in ("rating", "price") if c not in order],
                    rationale="Default strategy built from the request (the planner was unavailable).")


def tool_budget(s: Strategy, r: RouterOutput, n_referenced: int) -> Budget:
    """Tool calls this turn may use: one per named product, one for candidates, one relaxed retry; one web search
    per product to price-check (at most 3). Scaled down to settings.tool_budget_cap."""
    rag = 0
    if s.catalog_search:
        rag = (len(s.catalog_named) if "named_products" in s.catalog_find else 0) + (1 if "candidates" in s.catalog_find else 0) + 1
    web = 0
    if s.web_check != "none":
        web = min(MAX_PRICE_CHECKS, n_referenced if s.web_for == "referenced_products" else MAX_PRICE_CHECKS)
    cap = settings.tool_budget_cap
    while rag + web > cap:
        if web > (1 if s.web_check != "none" else 0) and web >= rag:
            web -= 1
        elif rag > 1:
            rag -= 1
        else:
            web -= 1
    return Budget(rag=rag, web=web)


def legacy_plan(s: Strategy, calls: list[dict]) -> Plan:
    """The old Plan shape (E's evaluation reads AgentResult.plan): the strategy plus the tool calls actually made."""
    steps = [PlanStep(tool=c["tool"], args=c.get("args") or {}, purpose="retriever call") for c in calls if c.get("tool") in ("rag.search", "web.search")]
    return Plan(use_rag=s.catalog_search, use_web=s.web_check != "none", steps=steps, comparison_criteria=list(s.criteria),
                rationale=s.rationale)


def planner_node(state: dict) -> dict:
    t0 = time.perf_counter()
    r = RouterOutput.model_validate(state["router"])
    shown = {p["doc_id"]: p for p in state.get("shown_products") or []}
    referenced = [shown[d] for d in r.referenced_products if d in shown]
    brief = [{k: p.get(k) for k in ("doc_id", "title", "brand", "price", "rating", "age_range", "materials")} for p in referenced]
    user = (f"<request>\n{json.dumps(r.model_dump(mode='json', exclude={'safety', 'clarification_question'}), ensure_ascii=False)}\n</request>\n"
            f"<referenced_products>\n{json.dumps(brief, ensure_ascii=False)}\n</referenced_products>\n"
            f"<message>\n{state.get('masked', '')}\n</message>")
    ids: list[str] = []
    degraded = None
    try:
        prompt, ids = system_prompt("planner")
        raw = provider.structured(strategy_schema([n.id for n in r.needs], [p.id for p in r.named_products]), prompt, user, "fast",
                                  node="planner", prompt_id=ids[-1])
        s, notes = validate_strategy(Strategy.model_validate(raw.model_dump()), r)
    except Exception as e:  # noqa: BLE001 - any LLM failure degrades to the default strategy
        log.warning("planner LLM failed, default strategy: %s", e)
        s, notes, degraded = default_strategy(r, len(referenced)), [], e.__class__.__name__
    budget = tool_budget(s, r, len(referenced))
    where = "+".join(x for x, on in (("catalog", s.catalog_search), ("web", s.web_check != "none")) if on) or "memory only"
    data = {"strategy": s.model_dump(mode="json"), "budget": asdict(budget), "notes": notes}
    if degraded:
        data["degraded"] = degraded
    return {"strategy": s.model_dump(mode="json"), "budget": asdict(budget), "prompts_used": add_prompts(state, ids),
            "trace": trace(state, "planner", t0, f"{where}; budget rag {budget.rag}, web {budget.web}", **data)}
