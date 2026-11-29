"""Router node. Owner: C (Leo37257).

Intent classification + constraint extraction (budget, age, materials, brand, category...) + basic safety flag.
Prompt: prompts/router.md. Output: Intent.

The LLM does the understanding; `rules_intent` is a deterministic extractor that (a) fills anything the LLM
missed (spoken numbers like "fifteen bucks", ages like "my 5-year-old niece") and (b) is the complete
fallback when the LLM is unavailable, so the agent never fails to route.
"""
from __future__ import annotations

import json
import re
import time

from voice_commerce.agent.guardrails import policies
from voice_commerce.agent.nodes._common import add_prompts, constraints_summary, system_prompt, trace
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import Constraints, Intent, SafetyDecision

log = get_logger(__name__)

_UNITS = {w: i for i, w in enumerate(["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"])}
_TENS = {w: 10 * i for i, w in enumerate(["_", "_", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]) if w != "_"}
_NUMWORD = r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?"
_NUM = rf"(?:\d+(?:\.\d+)?|{_NUMWORD}|a hundred|one hundred)"


def to_number(s: str) -> float | None:
    s = s.strip().lower().replace(",", "")
    try:
        return float(s)
    except ValueError:
        pass
    if s in ("a hundred", "one hundred"):
        return 100.0
    parts = re.split(r"[- ]", s)
    total = 0
    for p in parts:
        if p in _TENS:
            total += _TENS[p]
        elif p in _UNITS:
            total += _UNITS[p]
        else:
            return None
    return float(total)


_MONEY_UNIT = r"(?:dollars?|bucks?|usd)"
_BUDGET_MAX = re.compile(rf"(?:under|below|less than|up to|at most|within|no more than|max(?:imum)?(?: of)?|not (?:over|more than)|around|about|budget (?:of|is))\s*\$?\s*({_NUM})(?:\s*{_MONEY_UNIT})?", re.IGNORECASE)
_BUDGET_BETWEEN = re.compile(rf"between\s*\$?\s*({_NUM})\s*(?:and|-|to)\s*\$?\s*({_NUM})", re.IGNORECASE)
_BUDGET_PLAIN = re.compile(rf"\$\s*({_NUM})|\b({_NUM})\s*{_MONEY_UNIT}\b", re.IGNORECASE)
_AGE_YEARS = re.compile(rf"\b({_NUM})[- ]?(?:year|yr)s?[- ]?olds?\b|\bage[sd]?\s*({_NUM})\b|\bfor (?:a |an )?({_NUM})[- ]year", re.IGNORECASE)
_AGE_MONTHS = re.compile(rf"\b({_NUM})[- ]?months?[- ]?olds?\b", re.IGNORECASE)
_MATERIALS = {"wood": r"\bwood(?:en)?\b", "plastic": r"\bplastic\b", "metal": r"\bmetal\b", "plush": r"\b(?:plush|stuffed)\b",
              "silicone": r"\bsilicone\b", "cotton": r"\bcotton\b", "bamboo": r"\bbamboo\b", "fabric": r"\bfabric\b"}
_FEATURES = {"eco-friendly": r"\b(?:eco[- ]?friendly|sustainable|green)\b", "non-toxic": r"\bnon[- ]?toxic\b", "STEM": r"\bstem\b",
             "educational": r"\beducational\b", "BPA-free": r"\bbpa[- ]?free\b"}
_LIVE = re.compile(r"\b(current(?:ly)?|right now|in stock|available now|available|today'?s?|latest|live price|price now|at the moment|online)\b", re.IGNORECASE)
_FOLLOW = re.compile(r"\b(which|what) (one|of (?:them|these))\b|\bthe (first|second|third|last|other|cheaper|cheapest|top) one\b|\b(cheapest|cheaper|most expensive|priciest)\b|\bthat one\b|\bthis one\b|\bthose\b|\bthem\b|^\s*(and|what about|how about)\b|\bcurrent price\b|\bwhat'?s the (?:current )?price\b", re.IGNORECASE)
_CHITCHAT = re.compile(r"^\s*(hi|hello|hey|thanks|thank you|good (morning|afternoon|evening)|bye|goodbye)\b[\s!.?,]*$", re.IGNORECASE)
_NOT_CATALOG = re.compile(r"\b(cleaner|cleaning|detergent|disinfectant|bleach|laptops?|phones?|televisions?|tvs?|shampoo|vitamins?|medicine|groceries|grocery|furniture|mattress)\b", re.IGNORECASE)
_TOYISH = re.compile(r"\b(toys?|games?|puzzles?|blocks?|baby|kids?|child(ren)?|toddler|doll|plush|lego|stroller|crib|bottle|pacifier)\b", re.IGNORECASE)
_COMPARE = re.compile(r"\b(compare|versus|vs\.?|difference between)\b", re.IGNORECASE)
_QUESTION = re.compile(r"\b(what age|how many pieces|what is it made|made of|does it (?:come|have|need)|is it (?:washable|battery))\b", re.IGNORECASE)


def _first(m: re.Match | None) -> str | None:
    return next((g for g in m.groups() if g), None) if m else None


def rules_intent(text: str, last_recs: list[dict]) -> Intent:
    t = text or ""
    c = Constraints()
    m = _BUDGET_BETWEEN.search(t)
    if m:
        c.budget_min, c.budget_max = to_number(m.group(1)), to_number(m.group(2))
    else:
        v = _first(_BUDGET_MAX.search(t)) or _first(_BUDGET_PLAIN.search(t))
        c.budget_max = to_number(v) if v else None
    m = _AGE_MONTHS.search(t)
    if m and to_number(m.group(1)) is not None:
        c.child_age_years = round(to_number(m.group(1)) / 12, 2)
    else:
        v = _first(_AGE_YEARS.search(t))
        if v and to_number(v) is not None:
            c.child_age_years = to_number(v)
        elif re.search(r"\btoddler\b", t, re.IGNORECASE):
            c.child_age_years = 2.0
        elif re.search(r"\b(baby|infant)\b", t, re.IGNORECASE):
            c.child_age_years = 0.5
        elif re.search(r"\bnewborn\b", t, re.IGNORECASE):
            c.child_age_years = 0.0
        elif re.search(r"\bpreschool(er)?\b", t, re.IGNORECASE):
            c.child_age_years = 4.0
    excluded = {mat for mat, rx in _MATERIALS.items() if re.search(rf"\b(?:no|not|without|non|avoid)[- ]{rx[2:]}", t, re.IGNORECASE)}
    c.exclude = sorted(excluded)
    c.materials = [mat for mat, rx in _MATERIALS.items() if mat not in excluded and re.search(rx, t, re.IGNORECASE)]
    c.features = [f for f, rx in _FEATURES.items() if re.search(rx, t, re.IGNORECASE)]
    if re.search(r"\b(cheapest|cheaper|lowest price|least expensive|most affordable)\b", t, re.IGNORECASE):
        c.sort_preference = "cheapest"
    elif re.search(r"\b(best|highest)[- ]rated\b", t, re.IGNORECASE):
        c.sort_preference = "highest_rated"
    if re.search(r"\b(toys?|games?|puzzles?|blocks?)\b", t, re.IGNORECASE):
        c.category = None  # leave category to the retriever; the catalog is mostly Toys & Games anyway
    needs_live = bool(_LIVE.search(t))

    if _CHITCHAT.match(t):
        task = "chitchat"
    elif _NOT_CATALOG.search(t) and not _TOYISH.search(t):
        task = "out_of_scope"  # the catalog is kids' toys and baby products; honest "not in our catalog" (the LLM router refines this)
    elif last_recs and _FOLLOW.search(t) and c.budget_max is None and c.child_age_years is None and not c.materials:
        task = "follow_up"
    elif _COMPARE.search(t):
        task = "product_comparison"
    elif _QUESTION.search(t):
        task = "product_question"
    else:
        task = "product_search"
    refs = [r["doc_id"] for r in last_recs] if task == "follow_up" else []
    return Intent(task=task, constraints=c, needs_live_data=needs_live, referenced_doc_ids=refs)


def _merge(llm: Intent, rules: Intent) -> Intent:
    """LLM intent is the base; the rule extractor fills numbers it missed and never loses a live-data request."""
    lc, rc = llm.constraints, rules.constraints
    for f in ("budget_max", "budget_min", "child_age_years", "sort_preference"):
        if getattr(lc, f) is None and getattr(rc, f) is not None:
            setattr(lc, f, getattr(rc, f))
    lc.exclude = sorted(set(lc.exclude) | set(rc.exclude))
    lc.materials = [m for m in dict.fromkeys(lc.materials + rc.materials) if m not in lc.exclude]
    llm.needs_live_data = llm.needs_live_data or rules.needs_live_data
    if rules.task == "follow_up" and llm.task in ("product_search", "product_question"):
        llm.task = "follow_up"
    if llm.task == "follow_up" and not llm.referenced_doc_ids:
        llm.referenced_doc_ids = rules.referenced_doc_ids
    return llm


def router_node(state: dict) -> dict:
    t0 = time.perf_counter()
    q = state["query"]
    last = state.get("last_recommendations") or []
    rules = rules_intent(q, last)
    source, ids = "llm", []
    try:
        prompt, ids = system_prompt("router")
        recent = state.get("history", [])[-3:]
        user = (f"<conversation_so_far>\n{json.dumps(recent, ensure_ascii=False)}\n</conversation_so_far>\n"
                f"<last_recommendations>\n{json.dumps([{k: r.get(k) for k in ('doc_id', 'title', 'price')} for r in last], ensure_ascii=False)}\n</last_recommendations>\n"
                f"<transcript>\n{q}\n</transcript>")
        intent = _merge(provider.structured(Intent, prompt, user, "fast", node="router", prompt_id=ids[-1]), rules)
    except Exception as e:
        log.warning("router LLM unavailable, using rules: %s", e)
        intent, source = rules, "rules"

    update: dict = {"intent": intent.model_dump(mode="json"), "prompts_used": add_prompts(state, ids)}
    safety = list(state.get("safety", []))
    if intent.safety_flag or intent.task == "unsafe":
        cat = "off_topic" if not intent.safety_reason else "router_flag"
        d = SafetyDecision(stage="input", action="block", category=cat, reason=intent.safety_reason or "router flagged the request",
                           safe_reply=policies.safe_reply(None), provider="llm")
        safety.append(d.model_dump(mode="json"))
        update |= {"safety": safety, "final_kind": "blocked", "answer_text": d.safe_reply}
    elif intent.clarification_needed:
        update |= {"final_kind": "clarify", "answer_text": intent.clarification_question or "Could you tell me what kind of toy or baby product you're looking for, and for what age?"}
    elif intent.task == "chitchat":
        update |= {"final_kind": "chitchat", "answer_text": "Hi! I can help you find and compare toys and baby products in our catalog. What are you looking for, and for what age and budget?"}
    elif intent.task == "out_of_scope":
        update |= {"final_kind": "out_of_scope", "answer_text": "That isn't something our catalog covers. We carry kids' toys and baby products, mostly from a 2020 snapshot. I can help you find one of those, and I won't guess at things we don't carry."}
    update["trace"] = trace(state, "router", t0, f"{intent.task}; {constraints_summary(intent.constraints.model_dump())}"
                            + ("; needs_live_data" if intent.needs_live_data else "") + f" [{source}]",
                            intent=update["intent"], source=source)
    return update


def after_router(state: dict) -> str:
    return "finalize" if state.get("final_kind") in {"blocked", "clarify", "chitchat", "out_of_scope"} else "planner"
