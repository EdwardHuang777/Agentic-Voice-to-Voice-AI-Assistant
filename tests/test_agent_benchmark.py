"""The benchmark's automatic checks (scripts/agent_benchmark.py) flag exactly the rules a turn breaks."""
import importlib.util
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location("agent_benchmark", Path(__file__).resolve().parents[1] / "scripts" / "agent_benchmark.py")
bench = importlib.util.module_from_spec(_spec)
sys.modules["agent_benchmark"] = bench
_spec.loader.exec_module(bench)


def _rec(**kw):
    base = dict(conv="c", turn=1, text="t", latency_s=1.0, display="products", rec_ids=[], tools=[], llm_calls=[],
                critic_verdict="pass", revisions=0, fallback=False, caveats=[], lead="", spoken="", router_input="",
                prices=[], ratings=[], blocked=False, failed_checks=[])
    return bench.TurnRecord(**{**base, **kw})


def test_check_turn_flags_each_rule():
    rec = _rec(rec_ids=["a"], router_input="for Jake", fallback=True)
    assert bench.check_turn(rec, {"rec_ids_include": ["b"], "router_input_excludes": ["Jake"], "no_fallback": True}) == [
        "rec_ids_include", "router_input_excludes", "no_fallback"]


def test_check_turn_passes_a_good_turn():
    rec = _rec(rec_ids=["a", "b"], router_input="a Melissa and Doug puzzle", display="products", prices=[9.99], blocked=False)
    assert bench.check_turn(rec, {"rec_ids_include": ["a"], "router_input_includes": ["Melissa"], "display": "products", "max_price": 15}) == []


def test_web_for_all_referenced():
    rec = _rec(tools=[("web.search", "Safari puzzle"), ("web.search", "Barnyard puzzle")])
    assert bench.check_turn(rec, {"web_calls_at_least": 3}) == ["web_calls_at_least"]
    assert bench.check_turn(rec, {"web_calls_at_least": 2}) == []
