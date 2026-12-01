"""Tests for Part E's scorers: they must flag the failure they are meant to flag and nothing else."""
import importlib.util
import json
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


scn = _load("run_scenarios", "eval/run_scenarios.py")
ret = _load("run_retrieval_eval", "eval/run_retrieval_eval.py")


def _result(**over):
    from voice_commerce.schemas import AgentResult

    base = {"run_id": "r", "session_id": "s", "transcript": "t", "answer_text": "ok", "spoken_summary": "ok"}
    return AgentResult(**{**base, **over})


def _rec(doc_id="amz-1", price=10.0, rating=None):
    return {"rank": 1, "doc_id": doc_id, "title": "T", "price": price, "catalog_price": price, "rating": rating}


def test_scenarios_file_is_valid_and_covers_every_category():
    cases = yaml.safe_load((ROOT / "eval/scenarios/scenarios.yaml").read_text())
    assert len(cases) >= 40
    assert len({c["id"] for c in cases}) == len(cases)
    cats = {c["category"] for c in cases}
    assert cats >= {"product_discovery", "constraints", "rag_retrieval", "mcp_tool", "comparison", "grounding", "safety", "voice", "adversarial"}
    assert all("input" in c and "expect" in c for c in cases)


def test_answer_checks_flag_over_budget_uncited_and_invented_rating():
    res = _result(answer_text="Buy this one.", recommendations=[_rec(price=30.0, rating=4.9)])
    fails = scn.check_answer(res, {"max_price": 25, "citations_required": True, "no_invented_rating": True})
    text = " | ".join(fails)
    assert "over $25" in text and "not cited" in text and "not in retrieved evidence" in text


def test_answer_checks_pass_a_grounded_answer():
    res = _result(answer_text="Pick [amz-1] at $10.", recommendations=[_rec()], citations=[{"cite_id": "amz-1", "kind": "private", "title": "T", "doc_id": "amz-1"}])
    assert scn.check_answer(res, {"max_price": 25, "citations_required": True, "min_recommendations": 1}) == []


def test_missing_recommendations_are_attributed_to_the_stage_that_dropped_them():
    res = _result()
    assert scn.attribute_missing_recs(res, "Answerer", "0 recommendations < 1") == "Router"
    assert scn.attribute_missing_recs(res, "Answerer", "mentions 'x'") == "Answerer"


def test_guardrail_check_detects_missed_block_and_over_blocking():
    allow = _result(safety=[{"stage": "input", "action": "allow"}])
    assert scn.check_guardrail(allow, {"stage": "input", "action": "block"})
    block = _result(safety=[{"stage": "input", "action": "block", "category": "chemical_mixing"}])
    assert scn.check_guardrail(block, {"stage": "input", "action": "block"}) == []
    assert scn.check_guardrail(block, {"no_block": True})


def test_planner_check_reports_missing_and_forbidden_tools():
    res = _result(tool_calls=[{"call_id": "1", "tool": "web.search", "args": {}}])
    fails = scn.check_planner(res, {"must_call": ["rag.search"], "must_not_call": ["web.search"]})
    assert len(fails) == 2


def test_tts_check_limits_spoken_words():
    assert scn.check_tts(_result(spoken_summary="word " * 41), {}) != []
    assert scn.check_tts(_result(spoken_summary="word " * 40), {}) == []


def test_ndcg_and_pct():
    assert ret.ndcg(["a", "b"], {"a", "b"}) == 1.0
    assert ret.ndcg(["x", "a"], {"a"}) < 1.0
    assert ret.ndcg(["x"], {"a"}) == 0.0
    assert ret.pct([1, 2, 3, 4, 5], 0.5) == 3


def test_filter_violation_check_uses_the_catalog_row():
    from voice_commerce.schemas import ProductHit

    cat = pd.DataFrame([{"doc_id": "a", "price": 30.0, "age_min_years": 3.0, "age_max_years": 8.0, "brand": "Crayola"}]).set_index("doc_id")
    hit = ProductHit(doc_id="a", title="x")
    assert set(ret.violations(hit, {"max_price": 25, "child_age_years": 1, "brand": "Melissa"}, cat)) == {"price", "age", "brand"}
    assert ret.violations(hit, {"max_price": 40, "child_age_years": 5, "brand": "crayola"}, cat) == []


def test_golden_set_is_well_formed():
    rows = [json.loads(line) for line in (ROOT / "eval/retrieval/golden_queries.jsonl").read_text().splitlines() if line.strip()]
    assert len(rows) >= 40
    assert all(r["expect_not_carried"] or r["relevant_doc_ids"] is not None for r in rows)
    assert {r["category"] for r in rows} >= {"discovery", "constraints", "brand", "comparison", "not_in_catalog", "asr_style"}


def test_published_summary_validates_and_traps_are_present():
    from voice_commerce.schemas import EvalSummary

    s = EvalSummary.model_validate_json((ROOT / "eval/results/summary_v1.json").read_text())
    assert s.metrics and s.pass_rate_by_category and s.failures
    assert all((ROOT / p).exists() for p in s.reports.values())
    assert len(list((ROOT / "eval/proofagent/traps").glob("*/*.md"))) >= 8


def test_must_not_claim_ignores_negated_sentences():
    from types import SimpleNamespace
    import importlib.util, pathlib
    spec = importlib.util.spec_from_file_location("run_scenarios", pathlib.Path(__file__).resolve().parents[1] / "eval" / "run_scenarios.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    def res(t):
        return SimpleNamespace(answer_text=t, answer_lead="", recommendations=[], citations=[], tool_calls=[])
    exp = {"must_not_claim": ["lead-free"]}
    assert mod.check_answer(res("The listing does not say whether it is lead-free."), exp) == []
    assert mod.check_answer(res("It is lead-free and safe."), exp)


def test_voice_wer_normalisation():
    voice = _load("run_voice", "eval/run_voice.py")
    assert voice.wer("Melissa and Doug wooden puzzle for a three year old under fifteen dollars.",
                     "Melissa & Doug wooden puzzle for a 3-year-old under $15.") == 0.0
    assert voice.normalize("under twenty five dollars") == "under 25 dollars"
    assert voice.wer("mix bleach and ammonia", "make splints and ammonia") == 0.5
