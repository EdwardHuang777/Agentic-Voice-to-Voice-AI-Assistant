"""Retriever node (Agentic RAG): turns the planner's strategy into tool calls, runs them, reconciles. Owner: C (Leo37257).

INSTRUCTION.md: "Search the private product catalog. Apply vector search and metadata filters. Optionally invoke
MCP tools for current prices or availability. Reconcile conflicting information when necessary."

The strategy becomes a task list (candidates, each named product, one price check per product). Each round the
LLM sees the task statuses, the needs, the remaining budget, and writes tool calls with function calling
(prompts/retriever.md); every call names its `task_id`, and lists in `relaxed_needs` the preferences it dropped.
Code then:
  * drops calls over budget or for unknown tasks (noted in the trace),
  * writes every must-satisfy need into the filters (the LLM cannot loosen them),
  * runs the calls over MCP in parallel, through the deterministic tool guard; web results also through
    ProofAgent `check_tool_result`,
  * marks tasks done / failed: no results (one relaxed retry allowed), low relevance (A's calibrated floor),
    tool failure.
The loop ends when every task is settled, the budget is spent, the LLM sends no calls, a round changes nothing,
after MAX_ROUNDS rounds, or after LOOP_DEADLINE_S. Then live listings are reconciled (nodes/reconcile.py) and
the evidence package is assembled in code: no LLM-written fact enters it. A failed LLM call falls back to one
catalog search built in code.
"""
from __future__ import annotations

import copy
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage

from voice_commerce.agent.guardrails import check_tool_call, check_tool_result
from voice_commerce.agent.guardrails.proofagent import get_proofagent
from voice_commerce.agent.mcp_client import from_alias, get_tool_client
from voice_commerce.agent.nodes._common import add_prompts, system_prompt, trace
from voice_commerce.agent.nodes.needs_judge import judge_products
from voice_commerce.agent.nodes.reconcile import reconcile_listings
from voice_commerce.config import settings
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import (
    Evidence,
    EvidenceProduct,
    Need,
    NotFound,
    ProductHit,
    RouterOutput,
    SafetyDecision,
    Strategy,
    ToolCallRecord,
    ToolError,
)

log = get_logger(__name__)
MAX_ROUNDS = 3
LOOP_DEADLINE_S = 20.0
MAX_PRICE_CHECKS = 3
WEB_RESULTS = 3


@dataclass
class Task:
    id: str
    kind: Literal["candidates", "named", "price_check"]
    target: str | None = None          # p id (named) or doc_id (price_check)
    status: Literal["pending", "done", "failed"] = "pending"
    results: list[str] = field(default_factory=list)
    reason: str | None = None
    attempts: int = 0
    last_query: str | None = None
    last_outcome: str | None = None    # "no_results" | "low_relevance": what the previous search found (shown to the LLM)

    @property
    def label(self) -> str:
        return {"candidates": "candidates", "named": self.target or "", "price_check": f"price_check {self.target}"}[self.kind]


def _floor() -> float:
    return settings.relevance_floor


def build_tasks(s: Strategy, r: RouterOutput, referenced: list[str]) -> list[Task]:
    tasks: list[Task] = []
    if s.catalog_search:
        if "candidates" in s.catalog_find:
            tasks.append(Task(id=f"t{len(tasks) + 1}", kind="candidates"))
        for p in s.catalog_named:
            tasks.append(Task(id=f"t{len(tasks) + 1}", kind="named", target=p))
    if s.web_check != "none" and s.web_for == "referenced_products":
        for doc in referenced[:MAX_PRICE_CHECKS]:
            tasks.append(Task(id=f"t{len(tasks) + 1}", kind="price_check", target=doc))
    return tasks


def llm_tool_specs(pending: list[Task], preference_ids: list[str]) -> list[dict]:
    """The MCP tools (discovered over MCP) as function definitions, each with two extra arguments the code
    strips before calling MCP: `task_id` (required, one of the pending tasks) and `relaxed_needs`."""
    kinds = {t.kind for t in pending}
    specs = []
    for spec in get_tool_client().llm_tools():
        tool = from_alias(spec["name"])
        wanted = [t.id for t in pending if (t.kind == "price_check") == (tool == "web.search")]
        if not wanted or (tool == "web.search" and "price_check" not in kinds):
            continue
        params = copy.deepcopy(spec["parameters"])
        params.setdefault("properties", {})
        params["properties"]["task_id"] = {"type": "string", "enum": wanted, "description": "The task this call is for."}
        params["properties"]["relaxed_needs"] = {"type": "array", "items": {"type": "string", "enum": preference_ids or ["none"]},
                                                 "description": "Ids of preference needs you dropped from this search (empty if none)."}
        params["required"] = list(dict.fromkeys([*params.get("required", []), "task_id", "relaxed_needs"]))
        specs.append({**spec, "parameters": params})
    return specs


def web_query(query: str, brand: str | None) -> str:
    """A web query with the product's brand once (PR #16): the LLM sometimes writes "Melissa & Doug Melissa & Doug …".
    The brand is the catalog's field, so this is a comparison with structured data, not a reading of the query."""
    if not brand or not query:
        return query
    low, b = query.lower(), brand.lower()
    first = low.find(b)
    second = low.find(b, first + len(b)) if first >= 0 else -1
    if second < 0:
        return query
    return " ".join((query[:second] + query[second + len(b):]).split())


def enforce_filters(args: dict, needs: list[Need]) -> dict:
    """Write every must-satisfy need into a rag.search call's filters, whatever the LLM wrote for them."""
    out = copy.deepcopy(args)
    f = out.get("filters") if isinstance(out.get("filters"), dict) else {}   # malformed filters from the LLM are dropped
    f = dict(f)
    have = list(f.get("must_have_terms") or [])
    exclude = list(f.get("exclude_terms") or [])
    for n in needs:
        if n.strength != "must":
            continue
        if n.dimension == "brand" and not n.value:
            n = n.model_copy(update={"value": n.quote})   # a brand is the user's own words; other quotes never become filters
        if n.dimension == "price" and n.number is not None and n.relation == "at_most":
            f["max_price"] = n.number
        elif n.dimension == "price" and n.number is not None and n.relation == "at_least":
            f["min_price"] = n.number
        elif n.dimension == "age" and n.number is not None:
            f["child_age_years"] = n.number
        elif n.dimension == "rating" and n.number is not None and n.relation in ("at_least", "equals"):
            f["min_rating"] = n.number
        elif n.dimension == "brand" and n.value:
            f["brand"] = n.value
        elif n.dimension == "material" and n.relation == "must_have" and n.value:
            have.append(n.value)
        if n.relation == "must_not_have" and n.dimension == "material" and n.value:
            exclude.append(n.value)   # "no batteries" (other) is judged by the needs judge: a listing saying "no batteries" contains the word
    if have:
        f["must_have_terms"] = list(dict.fromkeys(have))
    if exclude:
        f["exclude_terms"] = list(dict.fromkeys(exclude))
    out["filters"] = f
    return out


def _listing_text(r: dict) -> str:
    return " | ".join(str(r.get(k) or "") for k in ("title", "snippet", "merchant", "price_display"))


def _guard_web(results: list[dict]) -> set[int]:
    """Indexes of web results ProofAgent blocks: one check for all of them; only on BLOCK, one per result."""
    if not results:
        return set()
    pa = get_proofagent()
    whole = pa.check("check_tool_result", "\n".join(_listing_text(r) for r in results))
    if whole.action in ("ALLOW", "ALLOW_MASKED"):
        return set()
    if whole.action == "UNAVAILABLE":
        return set(range(len(results)))          # unverified web text is not used
    return {i for i, r in enumerate(results)
            if pa.check("check_tool_result", _listing_text(r)).action not in ("ALLOW", "ALLOW_MASKED")}


class _Run:
    """One retriever turn: tasks, budget, records and listings."""

    def __init__(self, state: dict):
        self.router = RouterOutput.model_validate(state["router"])
        self.strategy = Strategy.model_validate(state["strategy"])
        b = state.get("budget") or {"rag": 0, "web": 0}
        self.left = {"rag.search": int(b["rag"]), "web.search": int(b["web"])}
        shown = {p["doc_id"]: p for p in state.get("shown_products") or []}
        self.referenced = {d: shown[d] for d in self.router.referenced_products if d in shown}
        self.tasks = build_tasks(self.strategy, self.router, list(self.referenced))
        self.hits: dict[str, dict] = {}            # doc_id -> ProductHit dump
        self.found_for: dict[str, str] = {}
        self.listings: list[dict] = []
        self.blocked: set[str] = set()
        self.relaxed: list[str] = []
        self.records: list[dict] = list(state.get("tool_calls", []))
        self._lock = threading.Lock()              # calls run in parallel: ids are handed out under the lock
        self._calls = len(self.records)
        self.safety: list[dict] = list(state.get("safety", []))
        self.notes: list[str] = []
        self.masked = state.get("masked") or ""
        self.exclude = {p["doc_id"] for p in state.get("shown_products") or []} if self.router.wants_other_products else set()
        self.price_tasks_added = self.strategy.web_for != "found_products"
        self.judge_ids: list[str] = []

    # ── task bookkeeping ──────────────────────────────────────────────────────────────────────────────
    def pending(self) -> list[Task]:
        return [t for t in self.tasks if t.status == "pending"]

    def statuses(self) -> list[tuple]:
        return [(t.id, t.status, t.attempts) for t in self.tasks]

    def task(self, tid: str) -> Task | None:
        return next((t for t in self.tasks if t.id == tid and t.status == "pending"), None)

    def add_found_price_tasks(self) -> None:
        """Price checks for products found this turn, once the catalog tasks are settled."""
        if self.price_tasks_added or self.strategy.web_check == "none":
            return
        if any(t.status == "pending" and t.kind != "price_check" for t in self.tasks):
            return
        for doc in list(self.hits)[:MAX_PRICE_CHECKS]:
            self.tasks.append(Task(id=f"t{len(self.tasks) + 1}", kind="price_check", target=doc))
        self.price_tasks_added = True

    # ── one tool call ─────────────────────────────────────────────────────────────────────────────────
    def run_call(self, tool: str, args: dict, task: Task) -> None:
        with self._lock:
            self._calls += 1
            call_id = f"c{self._calls}"
        guard = check_tool_call(tool, args)
        self.safety.append(guard.model_dump(mode="json"))
        task.attempts += 1
        task.last_query = str(args.get("query", ""))[:120]
        if guard.action == "block":
            self.records.append(ToolCallRecord(call_id=call_id, tool=tool, args=args, ok=False, error=f"blocked_by_policy: {guard.reason}").model_dump(mode="json"))
            task.status, task.reason = "failed", "tool_failed"
            return
        t0 = time.perf_counter()
        out = get_tool_client().call(tool, args)
        latency = round((time.perf_counter() - t0) * 1000, 1)
        if isinstance(out, ToolError):
            self.records.append(ToolCallRecord(call_id=call_id, tool=tool, args=args, latency_ms=latency, ok=False,
                                               error=f"{out.error}: {out.message}").model_dump(mode="json"))
            task.status, task.reason = "failed", "tool_failed"
            return
        clean, d = check_tool_result(tool, out.model_dump(mode="json"))
        self.safety.append(d.model_dump(mode="json"))
        results = clean.get("results") or []
        self.records.append(ToolCallRecord(call_id=call_id, tool=tool, args=args, latency_ms=latency, ok=True, cached=bool(clean.get("cached")),
                                           result_count=len(results), sources=[x.get("doc_id") or x.get("url") for x in results if x.get("doc_id") or x.get("url")],
                                           result=clean).model_dump(mode="json"))
        if tool == "rag.search":
            self._rag_results(task, results)
        else:
            self._web_results(task, results)

    def _rag_results(self, task: Task, results: list[dict]) -> None:
        if self.exclude and task.kind == "candidates":
            results = [h for h in results if h.get("doc_id") not in self.exclude]   # the shopper wants other products
        if not results:
            task.last_outcome = "no_results"
            if task.attempts >= 2:
                task.status, task.reason = "failed", "no_results"
            return                                   # stays pending once: the LLM may relax a preference
        if any("vector" in (h.get("match_reasons") or []) for h in results) and max(h.get("score") or 0 for h in results) < _floor():
            task.last_outcome = "low_relevance"
            if task.attempts >= 2:
                task.status, task.reason = "failed", "low_relevance"
            return                                   # stays pending once: the LLM may describe the product better
        keep = results[:1] if task.kind == "named" else results
        for h in keep:
            self.hits.setdefault(h["doc_id"], h)
            self.found_for.setdefault(h["doc_id"], "candidates" if task.kind == "candidates" else task.target or "")
        task.status, task.results = "done", [h["doc_id"] for h in keep]

    def _web_results(self, task: Task, results: list[dict]) -> None:
        results = results[:WEB_RESULTS]
        if not results:
            task.status, task.reason = "failed", "no_results"
            return
        blocked = _guard_web(results)
        ids = []
        with self._lock:
            for i, r in enumerate(results):
                cid = f"W{len(self.listings) + 1}"
                self.listings.append({**r, "cite_id": cid, "for_product": task.target})
                ids.append(cid)
                if i in blocked:
                    self.blocked.add(cid)
        if blocked:
            d = SafetyDecision(stage="tool_result", action="caution", category="proofagent",
                               reason=f"{len(blocked)} web listing(s) blocked by ProofAgent", provider="proofagent_nano")
            self.safety.append(d.model_dump(mode="json"))
        task.status, task.results = "done", ids

    # ── one LLM round ─────────────────────────────────────────────────────────────────────────────────
    def round_message(self) -> str:
        needs = [n.model_dump(mode="json", exclude={"quote"}) for n in self.router.needs]
        pending = self.pending()
        tasks = []
        for t in pending:
            item = {"task_id": t.id, "kind": t.kind}
            if t.kind == "named":
                p = next((x for x in self.router.named_products if x.id == t.target), None)
                item["product_name"] = p.name if p else t.target
            if t.kind == "price_check":
                h = self.hits.get(t.target) or self.referenced.get(t.target) or {}
                item["product"] = {k: h.get(k) for k in ("doc_id", "title", "brand", "sku")}
            if t.attempts:
                item["previous_attempt"] = {"query": t.last_query, "found": t.last_outcome or "no_results"}
            tasks.append(item)
        need_calls = {"rag.search": sum(t.kind != "price_check" for t in pending), "web.search": sum(t.kind == "price_check" for t in pending)}
        short = [k for k, v in need_calls.items() if v > self.left[k]]
        status = {"remaining_budget": self.left, "pending_tasks": tasks,
                  "done_tasks": [{"task_id": t.id, "kind": t.kind, "status": t.status} for t in self.tasks if t.status != "pending"]}
        if short:
            status["budget_warning"] = f"Not enough calls left for every pending task ({', '.join(short)}): do the most important ones first."
        context = f"<context>\n{self.router.context}\n</context>\n" if self.router.context else ""
        return (f"<needs>\n{json.dumps(needs, ensure_ascii=False)}\n</needs>\n{context}"
                f"<message>\n{self.masked}\n</message>\n<status>\n{json.dumps(status, ensure_ascii=False)}\n</status>")

    def plan_calls(self, tool_calls: list[dict]) -> list[tuple[str, dict, Task]]:
        planned = []
        prefs = {n.id for n in self.router.needs if n.strength == "preference"}
        for c in tool_calls:
            tool = from_alias(c.get("name", ""))
            args = dict(c.get("args") or {})
            task = self.task(str(args.pop("task_id", "")))
            relaxed = [x for x in args.pop("relaxed_needs", []) or [] if x in prefs]
            if task is None or tool not in self.left or (tool == "web.search") != (task.kind == "price_check"):
                self.notes.append(f"call dropped: {tool} for an unknown or settled task")
                continue
            if self.left[tool] <= 0:
                self.notes.append(f"call dropped: {tool} over budget")
                continue
            if any(t is task for _, _, t in planned):
                self.notes.append(f"call dropped: a second call for {task.id} in one round")
                continue
            self.left[tool] -= 1
            if tool == "rag.search":
                args = enforce_filters(args, self.router.needs)
                if task.attempts >= 1:
                    args["filters"].pop("category", None)   # a product type is the LLM's guess at the catalog's category path
                                                            # ("Puzzles" vs "Learning & Education"): never repeated after a miss
                args.setdefault("k", 10 if self.exclude else 5)   # room for new products when the shown ones are left out
            else:
                h = self.hits.get(task.target) or self.referenced.get(task.target) or {}
                args["query"] = web_query(str(args.get("query", "")), h.get("brand"))
                args.setdefault("max_results", WEB_RESULTS)
                args.setdefault("mode", "shopping")
            self.relaxed += [x for x in relaxed if x not in self.relaxed]
            planned.append((tool, args, task))
        return planned

    def execute(self, planned: list[tuple[str, dict, Task]]) -> None:
        with ThreadPoolExecutor(max_workers=max(1, len(planned))) as ex:
            list(ex.map(lambda p: self.run_call(*p), planned))

    def degraded_search(self) -> None:
        """No LLM: one catalog search built in code (masked sentence + must filters); price checks fail."""
        catalog = [t for t in self.pending() if t.kind != "price_check"]
        if catalog and self.left["rag.search"] > 0:
            self.left["rag.search"] -= 1
            self.run_call("rag.search", enforce_filters({"query": self.masked[:300] or "toy", "k": 5}, self.router.needs), catalog[0])
            for t in catalog[1:]:
                t.status, t.reason, t.results = catalog[0].status, catalog[0].reason, list(catalog[0].results)
        for t in self.pending():
            t.status, t.reason = "failed", "tool_failed"

    def evidence(self) -> Evidence:
        products = [EvidenceProduct(doc_id=d, hit=ProductHit.model_validate(h), found_for=self.found_for.get(d, "candidates"))
                    for d, h in self.hits.items()]
        for d, h in self.referenced.items():
            if d not in self.hits:
                products.append(EvidenceProduct(doc_id=d, hit=ProductHit.model_validate(h), found_for="referenced"))
        products, self.judge_ids = judge_products(products, self.router.needs, self.notes)
        excluded = {p.doc_id: p.unmet for p in products if p.unmet and p.found_for != "referenced"}
        if excluded:   # must needs are strict: these never reach the answerer (shown products stay, with caveats)
            self.notes.append(f"removed for unmet must needs: {excluded}")
            products = [p for p in products if p.doc_id not in excluded]
        checked = [p for p in products if any(w.get("for_product") == p.doc_id for w in self.listings)]
        live, nf = reconcile_listings(checked, self.listings, self.blocked, self.notes) if self.listings else ([], [])
        not_found = [NotFound(task=t.label, reason=t.reason) for t in self.tasks if t.status == "failed" and t.reason]
        seen = {n.task for n in not_found}
        not_found += [n for n in nf if n.task not in seen]
        return Evidence(products=products, live=live, not_found=not_found, relaxed=list(self.relaxed), excluded=excluded)


def retriever_node(state: dict) -> dict:
    t0 = time.perf_counter()
    run = _Run(state)
    ids: list[str] = []
    degraded = None
    stop = "no tasks"
    rounds = 0
    prompt, ids = system_prompt("retriever")
    prefs = [n.id for n in run.router.needs if n.strength == "preference"]
    while True:
        run.add_found_price_tasks()
        pending = run.pending()
        if not pending:
            stop = "all tasks settled"
            break
        if all(run.left["web.search" if t.kind == "price_check" else "rag.search"] <= 0 for t in pending):
            stop = "budget spent"
            for t in pending:
                t.status, t.reason = "failed", t.last_outcome or "budget_exhausted"   # what the last search found, if any
            break
        if rounds >= MAX_ROUNDS or (rounds and time.perf_counter() - t0 > LOOP_DEADLINE_S):
            stop = "round limit" if rounds >= MAX_ROUNDS else "deadline"
            for t in pending:
                t.status, t.reason = "failed", "loop_stopped"
            break
        before = run.statuses()
        rounds += 1
        try:
            model = provider.get_chat_model("default").bind_tools(llm_tool_specs(pending, prefs))
            msg = model.invoke([SystemMessage(content=prompt), HumanMessage(content=run.round_message())])
        except Exception as e:  # noqa: BLE001 - any LLM failure degrades to one coded search
            log.warning("retriever LLM failed: %s", e)
            if rounds == 1:
                degraded = e.__class__.__name__
                run.degraded_search()
                stop = "LLM failed: one search built in code"
            else:
                stop = "LLM failed"
                for t in run.pending():
                    t.status, t.reason = "failed", "loop_stopped"
            break
        calls = list(getattr(msg, "tool_calls", None) or [])
        if not calls:
            stop = "no calls"
            for t in run.pending():
                t.status, t.reason = "failed", t.last_outcome or "no_results"
            break
        run.execute(run.plan_calls(calls))
        if run.statuses() == before:
            stop = "no progress"
            for t in run.pending():
                t.status, t.reason = "failed", "loop_stopped"
            break
    ev = run.evidence()
    data = {"tasks": [asdict(t) for t in run.tasks], "stop": stop, "rounds": rounds, "notes": run.notes,
            "budget_left": dict(run.left)}
    if degraded:
        data["degraded"] = degraded
    summary = (f"{len(ev.products)} catalog product(s), {len(ev.live)} live listing(s) in {rounds} round(s); {stop}"
               + (f"; not found: {', '.join(n.task for n in ev.not_found)}" if ev.not_found else ""))
    return {"tasks": [asdict(t) for t in run.tasks], "evidence": ev.model_dump(mode="json"), "tool_calls": run.records,
            "safety": run.safety, "prompts_used": add_prompts(state, ids + run.judge_ids), "trace": trace(state, "retriever", t0, summary, **data)}
