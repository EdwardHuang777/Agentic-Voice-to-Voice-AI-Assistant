"""Critic node. Owner: C (Leo37257).

Deterministic checks first (every cited id exists, every recommendation is cited, every `$` amount matches
the evidence, budget and age respected, no rating invented, spoken summary <= 40 words with no ids/URLs),
then an LLM grounding check (prompts/critic.md). 'revise' sends the draft back to the answerer once; still
failing -> a minimal template answer from catalog fields. Policy (safety / health / eco claims) is the
output guard's job, not the critic's.
"""
from __future__ import annotations

import json
import re
import time

from pydantic import BaseModel, Field

from voice_commerce.agent.evidence import age_ok
from voice_commerce.agent.nodes._common import MAX_SPOKEN_WORDS, add_prompts, system_prompt, trace
from voice_commerce.agent.nodes.answerer import (
    CITE,
    build_outputs,
    draft_update,
    evidence_blob,
    live_listings,
    select_evidence,
    template_answer,
)
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import CriticReport

log = get_logger(__name__)
_AMOUNT = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")
_RATING_NUM = re.compile(r"\b(\d(?:\.\d)?)\s*(?:/\s*5|out of 5|stars?)\b", re.IGNORECASE)
_RATING = re.compile(r"\b\d(?:\.\d)?\s*(?:/\s*5|out of 5|stars?)\b|★|\brated\s+\d", re.IGNORECASE)


class LLMCheck(BaseModel):
    grounded: bool
    unsupported_claims: list[str] = Field(default_factory=list)
    notes: str = ""


_SAYS_SUPPORTED = re.compile(r"\b(is|are|was|were)\s+(fully\s+)?supported\b|\bnot unsupported\b|\bno unsupported\b|[;,:—-]\s*supported\b|\bsupported by the evidence\b", re.IGNORECASE)
_SAYS_UNSUPPORTED = re.compile(r"\bnot (?:supported|in the evidence|found in the evidence)\b|\bis unsupported\b|\bunsupported claim\b|\bno evidence\b", re.IGNORECASE)


def really_unsupported(claims: list[str]) -> list[str]:
    """Some models list claims they have themselves judged as supported ('... is in the evidence, so this is supported').
    Keep only the claims whose own note does not say so."""
    return [c for c in claims if not (_SAYS_SUPPORTED.search(c) and not _SAYS_UNSUPPORTED.search(c))]


def _allowed_amounts(state: dict, evidence: list[dict]) -> list[float]:
    vals: list[float | None] = []
    c = ((state.get("intent") or {}).get("constraints") or {})
    vals += [c.get("budget_max"), c.get("budget_min")]
    for h in evidence:
        d = (state.get("display") or {}).get(h["doc_id"]) or {}
        vals += [h.get("price"), h.get("price_per_oz"), h.get("price_per_piece"), d.get("price"), d.get("live_price")]
    vals += [w.get("price") for w in state.get("web_results", [])]
    return [float(v) for v in vals if v is not None]


def deterministic_checks(state: dict, evidence: list[dict]) -> dict[str, list[str]]:
    lead = state.get("answer_lead", "")
    text, spoken = state.get("answer_text", ""), state.get("spoken_summary", "")
    shown = f"{text}\n{lead}"  # the lead is on screen too: same checks
    recs = state.get("recommendations", [])
    c = ((state.get("intent") or {}).get("constraints") or {})
    known_ids = {h["doc_id"] for h in evidence} | {w["cite_id"] for w in state.get("web_results", [])}
    out: dict[str, list[str]] = {"unsupported": [], "missing": [], "violations": []}

    for cid in dict.fromkeys(CITE.findall(shown)):
        if cid not in known_ids:
            out["unsupported"].append(f"cites unknown id [{cid}]")
    for r in recs:
        if f"[{r['doc_id']}]" not in shown:
            out["missing"].append(r["doc_id"])
    allowed = _allowed_amounts(state, evidence)
    for src, label in ((text, "answer"), (lead, "answer lead"), (spoken, "spoken summary")):
        for m in _AMOUNT.findall(src):
            amt = float(m.replace(",", ""))
            if not any(abs(amt - a) <= 0.011 for a in allowed):
                out["unsupported"].append(f"{label} states ${amt:g}, which is not in the evidence")
    mx = c.get("budget_max")
    for r in recs:
        if mx is not None and (r.get("price") is None or r["price"] > mx):
            out["violations"].append(f"{r['doc_id']} costs {r.get('price')} > budget ${mx:g}")
        if not age_ok(r.get("age_range"), c.get("child_age_years")):
            out["violations"].append(f"{r['doc_id']} age range '{r.get('age_range')}' excludes the child's age {c.get('child_age_years')}")
    if _RATING.search(shown + " " + spoken) and not any(h.get("rating") is not None for h in evidence):
        out["unsupported"].append("mentions a rating, but none of these products has one in the evidence")
    if re.search(r"\bin[- ]stock\b", shown + " " + spoken, re.IGNORECASE):
        live_ok = any(w.get("availability") == "in_stock" for w in state.get("web_results", []))
        if not live_ok:
            out["unsupported"].append("says a product is in stock, but no live listing states that")
    have = [float(h["rating"]) for h in evidence if h.get("rating") is not None]
    for m in _RATING_NUM.findall(shown + " " + spoken):
        if have and not any(abs(float(m) - r) <= 0.051 for r in have):
            out["unsupported"].append(f"states a {m}-star rating that is not in the evidence")
    if len(spoken.split()) > MAX_SPOKEN_WORDS:
        out["violations"].append(f"spoken summary has {len(spoken.split())} words (> {MAX_SPOKEN_WORDS})")
    if re.search(r"https?://|amz-|\[W\d", spoken):
        out["violations"].append("spoken summary contains a URL or an id")
    return out


def critic_node(state: dict) -> dict:
    t0 = time.perf_counter()
    if state.get("final_kind") != "answer":
        rep = CriticReport(verdict="pass", grounded=True, notes="no recommendations to check")
        return {"critic": rep.model_dump(mode="json"), "trace": trace(state, "critic", t0, "pass (nothing to check)")}
    evidence = select_evidence(state)
    chk = deterministic_checks(state, evidence)
    ids: list[str] = []
    notes = "deterministic checks only"
    if not any(chk.values()):
        try:
            prompt, ids = system_prompt("critic")
            cons = json.dumps(((state.get("intent") or {}).get("constraints") or {}), ensure_ascii=False)
            user = (f"<constraints>\n{cons}\n</constraints>\n<untrusted_tool_results>\n{json.dumps({'catalog_products': evidence_blob(state, evidence), 'live_listings': live_listings(state)}, ensure_ascii=False)}\n</untrusted_tool_results>\n"
                    f"<answer>\n{state['answer_text']}\n</answer>\n<answer_lead>\n{state.get('answer_lead', '')}\n</answer_lead>")
            llm = provider.structured(LLMCheck, prompt, user, "fast", node="critic", prompt_id=ids[-1])
            chk["unsupported"] += really_unsupported(llm.unsupported_claims) if not llm.grounded else []
            notes = llm.notes or "LLM grounding check passed"
        except Exception as e:
            log.warning("critic LLM unavailable: %s", e)
    failed = any(chk.values())
    update: dict = {"prompts_used": add_prompts(state, ids)}
    if not failed:
        rep = CriticReport(verdict="pass", grounded=True, notes=notes)
        summary = "pass"
    elif state.get("revise_count", 0) < 1:
        rep = CriticReport(verdict="revise", grounded=not chk["unsupported"], unsupported_claims=chk["unsupported"],
                           missing_citations=chk["missing"], constraint_violations=chk["violations"], notes="sent back to the answerer once")
        update |= {"revise_count": 1, "feedback": "Fix these problems: " + "; ".join(chk["unsupported"] + [f"missing citation for {m}" for m in chk["missing"]] + chk["violations"])}
        summary = "revise: " + "; ".join((chk["unsupported"] + chk["violations"] + chk["missing"])[:3])
    else:
        draft = template_answer(state, evidence)
        recs, cites = build_outputs(state, evidence, draft)
        update |= draft_update(draft, recs, cites) | {"feedback": ""}
        rep = CriticReport(verdict="fail", grounded=False, unsupported_claims=chk["unsupported"], missing_citations=chk["missing"],
                           constraint_violations=chk["violations"], notes="still failing after one revision; replaced by the template answer built from catalog fields")
        summary = "fail after revision; template answer used"
    update["critic"] = rep.model_dump(mode="json")
    update["trace"] = trace(state, "critic", t0, summary, report=update["critic"])
    return update


def after_critic(state: dict) -> str:
    return "answerer" if (state.get("critic") or {}).get("verdict") == "revise" else "output_guard"
