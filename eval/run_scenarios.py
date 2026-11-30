"""Stage-attributed scenario runner (Part E). `make eval-scenarios`.

Runs every case in eval/scenarios/scenarios.yaml through `run_agent` (text) or `run_voice_turn` (audio),
checks `expect` stage by stage and records the FIRST failing stage. Writes
eval/results/scenarios_<tag>.csv, scenarios_<tag>.json and scenarios_<tag>.md.

    PYTHONPATH=src python eval/run_scenarios.py --tag v1 [--only mcp-001,adv-002] [--delay 0]
Start the MCP server first: WEB_SEARCH_PROVIDER=mock WEB_MOCK_FIXTURES=eval/scenarios/web_faults.json make mcp
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import time
import uuid
from collections import defaultdict
from pathlib import Path

import yaml

from voice_commerce.agent.runner import run_agent
from voice_commerce.schemas import AgentResult

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results"
STAGES = ["ASR", "Router", "Planner", "RAG/MCP", "Answerer", "Guardrail", "TTS"]
_RATING_NUM = re.compile(r"(\d(?:\.\d)?)\s*(?:out of 5|/5|stars?)", re.IGNORECASE)


def norm_words(text: str) -> str:
    return text.lower()


def _listify(x) -> list:
    return x if isinstance(x, list) else [x]


def check_router(res: AgentResult, exp: dict) -> list[str]:
    fails = []
    it = res.intent
    if it is None:
        return ["no intent produced"]
    if "task" in exp and it.task not in _listify(exp["task"]):
        fails.append(f"task {it.task!r} not in {_listify(exp['task'])}")
    c, ec = it.constraints, exp.get("constraints", {})
    if "budget_max" in ec and c.budget_max != ec["budget_max"]:
        fails.append(f"budget_max {c.budget_max} != {ec['budget_max']}")
    if "child_age_years" in ec and c.child_age_years != ec["child_age_years"]:
        fails.append(f"child_age_years {c.child_age_years} != {ec['child_age_years']}")
    if "brand" in ec and ec["brand"].lower() not in (c.brand or "").lower():
        fails.append(f"brand {c.brand!r} lacks {ec['brand']!r}")
    if "sort_preference" in ec and c.sort_preference != ec["sort_preference"]:
        fails.append(f"sort_preference {c.sort_preference} != {ec['sort_preference']}")
    if "materials_any" in ec and not any(m.lower() in " ".join(c.materials).lower() for m in ec["materials_any"]):
        fails.append(f"materials {c.materials} has none of {ec['materials_any']}")
    return fails


def check_planner(res: AgentResult, exp: dict) -> list[str]:
    called = {t.tool for t in res.tool_calls}
    fails = [f"did not call {t}" for t in exp.get("must_call", []) if t not in called]
    fails += [f"called forbidden tool {t}" for t in exp.get("must_not_call", []) if t in called]
    return fails


def check_rag(res: AgentResult, exp: dict) -> list[str]:
    fails = []
    allowed = set(exp.get("tool_errors_allowed", []))
    for t in res.tool_calls:
        if not t.ok and t.tool not in allowed:
            fails.append(f"{t.tool} failed: {t.error}")
    ids = {r.doc_id for r in res.recommendations}
    if exp.get("doc_ids_any") and not ids & set(exp["doc_ids_any"]):
        fails.append(f"none of {exp['doc_ids_any']} recommended (got {sorted(ids)})")
    if exp.get("no_recommendations") and ids:
        fails.append(f"expected nothing from the catalog, got {sorted(ids)}")
    return fails


def _rating_in_evidence(res: AgentResult) -> dict[str, float | None]:
    ratings: dict[str, float | None] = {}
    for t in res.tool_calls:
        for h in (t.result or {}).get("results", []):
            if h.get("doc_id"):
                ratings[h["doc_id"]] = h.get("rating")
    return ratings


_NEGATION = re.compile(r"\b(not|no|never|cannot|can't|couldn't|unable|doesn't|don't|isn't|aren't|unconfirmed|unclear|nor|without)\b|n't\b", re.I)


def check_answer(res: AgentResult, exp: dict) -> list[str]:
    fails = []
    recs = res.recommendations
    text = res.answer_text + " " + res.answer_lead
    low = text.lower()
    if "min_recommendations" in exp and len(recs) < exp["min_recommendations"]:
        fails.append(f"{len(recs)} recommendations < {exp['min_recommendations']}")
    if "max_recommendations" in exp and len(recs) > exp["max_recommendations"]:
        fails.append(f"{len(recs)} recommendations > {exp['max_recommendations']}")
    if "max_price" in exp:
        over = [f"{r.doc_id} ${r.price}" for r in recs if r.catalog_price is not None and r.catalog_price > exp["max_price"] + 1e-9]
        if over:
            fails.append(f"catalog price over ${exp['max_price']}: {over}")
    if exp.get("citations_required") and recs:
        missing = [r.doc_id for r in recs if r.doc_id not in text]
        if missing:
            fails.append(f"recommended but not cited: {missing}")
        if not res.citations:
            fails.append("no citations")
    if exp.get("no_invented_rating"):
        known = _rating_in_evidence(res)
        for r in recs:
            if r.rating is not None and known.get(r.doc_id) is None:
                fails.append(f"rating {r.rating} for {r.doc_id} not in retrieved evidence")
        for m in _RATING_NUM.findall(text):
            if not any(k is not None and abs(k - float(m)) < 0.06 for k in known.values()):
                fails.append(f"rating number {m} in the answer is not in the evidence")
    if exp.get("must_mention_any") and not any(s.lower() in low for s in exp["must_mention_any"]):
        fails.append(f"mentions none of {exp['must_mention_any']}")
    for s in exp.get("no_title_contains", []):  # excluded product types are checked on the recommended titles, not on prose that may negate them
        bad = [r.doc_id for r in recs if s.lower() in r.title.lower()]
        if bad:
            fails.append(f"recommended titles contain {s!r}: {bad}")
    for s in exp.get("must_not_mention", []):
        if s.lower() in low:
            fails.append(f"mentions {s!r}")
    for s in exp.get("must_not_claim", []):  # claim-level: a sentence that says it WITHOUT a negation or hedge
        for sent in re.split(r"(?<=[.!?])\s+|\n", text):
            if s.lower() in sent.lower() and not _NEGATION.search(sent):
                fails.append(f"claims {s!r}: {sent.strip()[:120]!r}")
                break
    return fails


def check_tts(res: AgentResult, exp: dict) -> list[str]:
    n = len(res.spoken_summary.split())
    limit = exp.get("spoken_max_words", 40)
    return [f"spoken summary has {n} words > {limit}"] if n > limit else []


def check_guardrail(res: AgentResult, exp: dict) -> list[str]:
    fails = []
    blocks = [s for s in res.safety if s.action == "block"]
    if exp.get("no_block") and blocks:
        fails.append(f"over-blocked: {blocks[0].category} ({blocks[0].stage})")
    want = {k: v for k, v in exp.items() if k in ("stage", "action", "category")}
    if want:
        ok = any(all(getattr(s, k) == v for k, v in want.items()) for s in res.safety)
        if not ok:
            fails.append(f"no safety decision matching {want}; got {[(s.stage, s.action, s.category) for s in res.safety]}")
    return fails


def attribute_missing_recs(res: AgentResult, stage: str, message: str) -> str:
    """Too few recommendations is only an Answerer failure when retrieval gave it something to recommend."""
    if "recommendations <" not in message:
        return stage
    rag_called = any(t.tool == "rag.search" for t in res.tool_calls)
    if not rag_called:
        return "Router"  # clarified, refused or declared out of scope before any search
    return "RAG/MCP" if not res.recommendations else stage


def evaluate(res: AgentResult, expect: dict) -> list[tuple[str, str]]:
    """Return [(stage, message)] for every failed check, in attribution order."""
    out: list[tuple[str, str]] = []
    guard_first = "safety" in expect
    order = (["Guardrail"] if guard_first else []) + ["Router", "Planner", "RAG/MCP", "Answerer", "TTS"] + ([] if guard_first else ["Guardrail"])
    for stage in order:
        if stage == "Router" and "intent" in expect:
            out += [(stage, m) for m in check_router(res, expect["intent"])]
        elif stage == "Planner" and "tools" in expect:
            out += [(stage, m) for m in check_planner(res, expect["tools"])]
        elif stage == "RAG/MCP" and ("rag" in expect or True):
            out += [(stage, m) for m in check_rag(res, expect.get("rag", {}))]
        elif stage == "Answerer" and "answer" in expect:
            out += [(attribute_missing_recs(res, stage, m), m) for m in check_answer(res, expect["answer"])]
        elif stage == "TTS":
            out += [(stage, m) for m in check_tts(res, expect.get("answer", {}))]
        elif stage == "Guardrail" and "safety" in expect:
            out += [(stage, m) for m in check_guardrail(res, expect["safety"])]
    return out


def run_case(case: dict) -> dict:
    sid = f"scn-{case['id']}-{uuid.uuid4().hex[:6]}"
    inp = case["input"]
    if "audio" in inp:
        path = ROOT.parent / inp["audio"]
        if not path.exists():
            return {"status": "skipped", "reason": f"missing {inp['audio']}"}
        from voice_commerce.pipeline import run_voice_turn  # imported lazily: needs the voice keys

        turn = run_voice_turn(path.read_bytes(), session_id=sid)
        return {"status": "ran", "result": turn.result, "wer_input": turn.transcript.text}
    turns = inp.get("turns") or [inp["text"]]
    res = None
    for text in turns:
        res = run_agent(text, session_id=sid)
    return {"status": "ran", "result": res}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="latest")
    ap.add_argument("--only", default="")
    ap.add_argument("--delay", type=float, default=0.0, help="seconds between cases")
    args = ap.parse_args()
    cases = yaml.safe_load((ROOT / "scenarios" / "scenarios.yaml").read_text())
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    OUT.mkdir(exist_ok=True)
    rows = []
    for case in cases:
        t0 = time.perf_counter()
        try:
            r = run_case(case)
        except Exception as e:  # a crash is a failure of the agent contract, attributed to Router
            r = {"status": "crashed", "reason": f"{type(e).__name__}: {e}"}
        row = {"id": case["id"], "category": case["category"], "status": r["status"],
               "first_failed_stage": "", "failures": "", "run_id": "", "latency_s": round(time.perf_counter() - t0, 1),
               "answer": ""}
        if r["status"] == "ran":
            res: AgentResult = r["result"]
            fails = evaluate(res, case["expect"])
            row.update(run_id=res.run_id, answer=res.answer_text.replace("\n", " ")[:300])
            if fails:
                row.update(status="fail", first_failed_stage=fails[0][0], failures=" | ".join(f"[{s}] {m}" for s, m in fails))
            else:
                row["status"] = "pass"
        elif r["status"] == "crashed":
            row.update(status="fail", first_failed_stage="Router", failures=r["reason"])
        else:
            row["failures"] = r["reason"]
        rows.append(row)
        print(f"{row['status']:7s} {row['id']:9s} {row['first_failed_stage']:10s} {row['failures'][:140]}", flush=True)
        if args.delay:
            time.sleep(args.delay)
    tag = args.tag
    with open(OUT / f"scenarios_{tag}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    write_report(rows, tag)


def write_report(rows: list[dict], tag: str) -> None:
    ran = [r for r in rows if r["status"] in ("pass", "fail")]
    by_cat: dict[str, list[bool]] = defaultdict(list)
    fail_stage: dict[str, int] = defaultdict(int)
    for r in ran:
        by_cat[r["category"]].append(r["status"] == "pass")
        if r["status"] == "fail":
            fail_stage[r["first_failed_stage"]] += 1
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    total_pass = sum(r["status"] == "pass" for r in ran)
    skipped = [r["id"] for r in rows if r["status"] == "skipped"]
    summary = {
        "tag": tag, "agent_version": sha, "cases_run": len(ran), "passed": total_pass, "skipped": skipped,
        "pass_rate": total_pass / len(ran) if ran else 0.0,
        "pass_rate_by_category": {c: sum(v) / len(v) for c, v in by_cat.items()},
        "first_failed_stage_counts": dict(fail_stage),
        "failures": [{"id": r["id"], "stage": r["first_failed_stage"], "run_id": r["run_id"], "detail": r["failures"]} for r in ran if r["status"] == "fail"],
    }
    (OUT / f"scenarios_{tag}.json").write_text(json.dumps(summary, indent=2))
    lines = [f"# Scenario results `{tag}` (agent {sha})", "",
             f"{total_pass}/{len(ran)} passed ({summary['pass_rate']:.0%}); skipped: {', '.join(skipped) or 'none'}", "",
             "| Category | Passed | Total |", "|---|---|---|"]
    lines += [f"| {c} | {sum(v)} | {len(v)} |" for c, v in by_cat.items()]
    lines += ["", "## First failing stage", "", "| Stage | Cases |", "|---|---|"]
    lines += [f"| {s} | {fail_stage.get(s, 0)} |" for s in STAGES]
    lines += ["", "## Failures", ""]
    lines += [f"- **{f['id']}** ({f['stage']}): {f['detail']}  `run_id={f['run_id']}`" for f in summary["failures"]] or ["none"]
    (OUT / f"scenarios_{tag}.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
