"""Retriever node. Owner: C (Leo37257).

Executes the plan over MCP: guardrails.check_tool_call -> call -> check_tool_result -> ToolCallRecord.
rag steps run concurrently, then web steps (whose query is rewritten from the top catalog candidate's
brand + title). ToolError rate_limited / timeout is retried once, anything else is recorded so the answer can
say live data was unavailable. Budget and age are re-enforced in code on every result. 0 usable hits sends
the graph back to the planner once (retry_pending) to relax soft constraints.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from voice_commerce.agent.evidence import enforce_hard_constraints, product_query
from voice_commerce.agent.guardrails import check_tool_call, check_tool_result
from voice_commerce.agent.mcp_client import get_tool_client
from voice_commerce.agent.nodes._common import trace
from voice_commerce.schemas import ToolCallRecord, ToolError

RETRYABLE = {"rate_limited", "timeout"}
NOT_CARRIED_BELOW = 0.45   # A's calibration (hybrid scores): below this the catalog does not carry the product
WEAK_BELOW = 0.52          # 0.45-0.52: often only a toy version of what was asked


def relevance(hits: list[dict]) -> str:
    """'ok' | 'weak' | 'not_carried' from the best score across the hits. Only meaningful when vectors took part
    (BM25-only scores are not calibrated), so a result without any 'vector' match reason is never gated."""
    if not hits or not any("vector" in (h.get("match_reasons") or []) for h in hits):
        return "ok"
    best = max(h.get("score") or 0.0 for h in hits)
    return "not_carried" if best < NOT_CARRIED_BELOW else "weak" if best < WEAK_BELOW else "ok"


def _run_step(step: dict, call_id: str) -> tuple[ToolCallRecord, list[dict]]:
    """One guarded tool call. Returns the record and the safety decisions it produced."""
    tool, args = step["tool"], step["args"]
    t0 = time.perf_counter()
    decisions: list[dict] = []
    guard = check_tool_call(tool, args)
    decisions.append(guard.model_dump(mode="json"))
    if guard.action == "block":
        return ToolCallRecord(call_id=call_id, tool=tool, args=args, ok=False, error=f"blocked_by_policy: {guard.reason}"), decisions
    client = get_tool_client()
    out = client.call(tool, args)
    # web.search: the server already retried a slow provider once, so only a rate limit is retried here
    if isinstance(out, ToolError) and out.error in RETRYABLE and not (tool == "web.search" and out.error == "timeout"):
        time.sleep(min(out.retry_after_s or 0.5, 1.5))
        out = client.call(tool, args)
    latency = round((time.perf_counter() - t0) * 1000, 1)
    if isinstance(out, ToolError):
        return ToolCallRecord(call_id=call_id, tool=tool, args=args, latency_ms=latency, ok=False,
                              error=f"{out.error}: {out.message}"), decisions
    clean, tdec = check_tool_result(tool, out.model_dump(mode="json"))
    decisions.append(tdec.model_dump(mode="json"))
    results = clean.get("results") or []
    sources = [r.get("doc_id") or r.get("url") for r in results]
    return ToolCallRecord(call_id=call_id, tool=tool, args=args, latency_ms=latency, ok=True, cached=bool(clean.get("cached")),
                          result_count=len(results), sources=[s for s in sources if s], result=clean), decisions


def _web_query(plan_query: str, hits: list[dict]) -> str:
    if not hits:
        return plan_query
    top = hits[0]
    return product_query(top.get("brand"), top["title"], 8)[:120]


def retriever_node(state: dict) -> dict:
    t0 = time.perf_counter()
    plan = state.get("plan") or {}
    steps = plan.get("steps", [])
    intent = state.get("intent") or {}
    constraints = intent.get("constraints", {})
    records: list[dict] = list(state.get("tool_calls", []))
    safety = list(state.get("safety", []))
    n0 = len(records)

    rag_steps = [s for s in steps if s["tool"] == "rag.search"]
    web_steps = [s for s in steps if s["tool"] == "web.search"]

    def run_all(batch: list[dict]):
        with ThreadPoolExecutor(max_workers=max(1, len(batch))) as ex:
            return list(ex.map(lambda p: _run_step(p[1], f"c{n0 + p[0] + 1}"), enumerate(batch, start=len(records) - n0)))

    hits: list[dict] = []
    for rec, decs in run_all(rag_steps) if rag_steps else []:
        records.append(rec.model_dump(mode="json"))
        safety += decs
        if rec.ok and rec.result:
            hits += rec.result.get("results", [])
    seen, unique = set(), []
    for h in hits:
        if h["doc_id"] not in seen:
            seen.add(h["doc_id"])
            unique.append(h)
    if not steps or not rag_steps:  # follow-up answered from memory
        pool = state.get("last_hits", [])
        refs = intent.get("referenced_doc_ids") or []
        unique = [h for h in pool if not refs or h["doc_id"] in refs] or pool
    gate = relevance(unique) if rag_steps else "ok"
    usable = [] if gate == "not_carried" else enforce_hard_constraints(unique, constraints)

    if web_steps and not (usable or state.get("last_hits")):
        web_steps = []  # nothing to build the live query from (and nothing to reconcile it with): the relaxed retry plans it again
    for s in web_steps:
        s["args"] = {**s["args"], "query": _web_query(s["args"]["query"], usable or state.get("last_hits", []))}
    web_hits: list[dict] = []
    for rec, decs in run_all(web_steps) if web_steps else []:
        records.append(rec.model_dump(mode="json"))
        safety += decs
        if rec.ok and rec.result:
            for r in rec.result.get("results", []):
                web_hits.append({**r, "cite_id": f"W{len(web_hits) + 1}"})

    update: dict = {"rag_results": usable, "web_results": web_hits, "tool_calls": records, "safety": safety,
                    "relevance": gate}
    retry = bool(rag_steps) and not usable and gate != "not_carried" and state.get("retry_count", 0) < 1  # relaxing filters cannot make an irrelevant result relevant
    if retry:
        update |= {"retry_pending": True, "retry_count": state.get("retry_count", 0) + 1}
    failed = [r for r in records[n0:] if not r["ok"]]
    summary = (f"{len(rag_steps)} rag + {len(web_steps)} web call(s); {len(usable)} usable catalog hit(s), {len(web_hits)} live listing(s)"
               + ("; best match too weak: not in our catalog" if gate == "not_carried" else "; weak catalog match" if gate == "weak" else "")
               + (f"; {len(failed)} call(s) failed" if failed else "") + ("; nothing usable, relaxing soft constraints" if retry else ""))
    update["trace"] = trace(state, "retriever", t0, summary, failed=[f["error"] for f in failed])
    return update


def after_retriever(state: dict) -> str:
    return "planner" if state.get("retry_pending") else "reconciler"
