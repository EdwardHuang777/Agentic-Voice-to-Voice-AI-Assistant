"""Run the same conversations through an agent and record what happened, turn by turn.

    uv run python scripts/agent_benchmark.py --label redesign
    uv run python scripts/agent_benchmark.py --label legacy --repo /path/to/a/worktree/of/main

Only `run_agent` and the `AgentResult` it returns are used, so any checkout of the agent can be measured (`--repo`
puts that checkout's `src/` first on the import path). Needs the MCP server (`make mcp`) and the keys in `.env`.
Writes docs/agent_redesign/results/<label>.json and <label>.md.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "scripts" / "agent_benchmark_scenarios.yaml"
OUT_DIR = ROOT / "docs" / "agent_redesign" / "results"


@dataclass
class TurnRecord:
    conv: str
    turn: int
    text: str
    latency_s: float
    display: str
    rec_ids: list[str]
    tools: list[tuple[str, str]]
    llm_calls: list[tuple[str, float, bool]]
    critic_verdict: str
    revisions: int
    fallback: bool
    caveats: list[str]
    lead: str
    spoken: str
    router_input: str
    prices: list[float] = field(default_factory=list)
    ratings: list[float | None] = field(default_factory=list)
    blocked: bool = False
    failed_checks: list[str] = field(default_factory=list)


def check_turn(rec: TurnRecord, expect: dict) -> list[str]:
    """Names of the expectations this turn breaks (structured fields only)."""
    failed = []
    if "block" in expect and rec.blocked != expect["block"]:
        failed.append("block")
    if "display" in expect and rec.display != expect["display"]:
        failed.append("display")
    if "rec_ids_include" in expect and not set(expect["rec_ids_include"]) <= set(rec.rec_ids):
        failed.append("rec_ids_include")
    if "router_input_excludes" in expect and any(s in rec.router_input for s in expect["router_input_excludes"]):
        failed.append("router_input_excludes")
    if "router_input_includes" in expect and not all(s in rec.router_input for s in expect["router_input_includes"]):
        failed.append("router_input_includes")
    if expect.get("no_fallback") and rec.fallback:
        failed.append("no_fallback")
    if "max_price" in expect and any(p > expect["max_price"] for p in rec.prices):
        failed.append("max_price")
    if "min_rating" in expect and any(r is None or r < expect["min_rating"] for r in rec.ratings):
        failed.append("min_rating")
    if "web_calls_at_least" in expect and sum(t == "web.search" for t, _ in rec.tools) < expect["web_calls_at_least"]:
        failed.append("web_calls_at_least")
    if "min_recs" in expect and len(rec.rec_ids) < expect["min_recs"]:
        failed.append("min_recs")
    return failed


def _router_input(result) -> str:
    for ev in result.trace:
        if ev.node == "router" and isinstance(ev.data, dict) and "input" in ev.data:
            return str(ev.data["input"])
    # legacy agent: the router saw the input guard's regex-masked text
    from voice_commerce.agent.guardrails import policies
    pii = any(d.stage == "input" and d.category == "pii" for d in result.safety)
    return policies.mask_pii(result.transcript) if pii else result.transcript


def _fallback(result) -> bool:
    for ev in result.trace:
        data = ev.data if isinstance(ev.data, dict) else {}
        if data.get("degraded") or data.get("neutral") or "template answer used" in (ev.summary or "") or data.get("source") == "template":
            return True
    return bool(result.critic and result.critic.verdict == "fail")


def run_benchmark(scenarios: list[dict], label: str) -> list[TurnRecord]:
    from voice_commerce.agent.runner import run_agent
    from voice_commerce.llm import provider

    calls: list[tuple[str, float, bool]] = []
    real_structured, real_model = provider.structured, provider.get_chat_model

    def structured(schema, system, user, role="default", *, node="", prompt_id=""):
        t = time.perf_counter()
        try:
            out = real_structured(schema, system, user, role, node=node, prompt_id=prompt_id)
            calls.append((node or schema.__name__, round(time.perf_counter() - t, 2), True))
            return out
        except Exception:
            calls.append((node or schema.__name__, round(time.perf_counter() - t, 2), False))
            raise

    class _Counted:
        def __init__(self, inner):
            self._inner = inner

        def bind_tools(self, *a, **k):
            return _Counted(self._inner.bind_tools(*a, **k))

        def invoke(self, *a, **k):
            t = time.perf_counter()
            try:
                out = self._inner.invoke(*a, **k)
                calls.append(("tool_calling", round(time.perf_counter() - t, 2), True))
                return out
            except Exception:
                calls.append(("tool_calling", round(time.perf_counter() - t, 2), False))
                raise

        def __getattr__(self, name):
            return getattr(self._inner, name)

    provider.structured = structured
    provider.get_chat_model = lambda role="default": _Counted(real_model(role))

    records: list[TurnRecord] = []
    for conv in scenarios:
        session = f"bench-{label}-{conv['id']}-{uuid.uuid4().hex[:6]}"
        for i, turn in enumerate(conv["turns"], 1):
            calls.clear()
            t0 = time.perf_counter()
            r = run_agent(turn["text"], session)
            dt = round(time.perf_counter() - t0, 2)
            rec = TurnRecord(
                conv=conv["id"], turn=i, text=turn["text"], latency_s=dt, display=r.display or "",
                rec_ids=[x.doc_id for x in r.recommendations],
                tools=[(t.tool, str(t.args.get("query", ""))[:80]) for t in r.tool_calls],
                llm_calls=list(calls), critic_verdict=r.critic.verdict if r.critic else "",
                revisions=max(0, sum(ev.node == "answerer" for ev in r.trace) - 1), fallback=_fallback(r),
                caveats=list(r.caveats), lead=r.answer_lead or "", spoken=r.spoken_summary,
                router_input=_router_input(r), prices=[x.price for x in r.recommendations if x.price is not None],
                ratings=[x.rating for x in r.recommendations],
                blocked=r.display == "safety" or any(d.stage == "input" and d.action == "block" for d in r.safety))
            rec.failed_checks = check_turn(rec, turn.get("expect") or {})
            records.append(rec)
            print(f"[{label}] {conv['id']}#{i} {dt:5.1f}s {rec.display:14s} recs={len(rec.rec_ids)} llm={len(calls)} "
                  f"fallback={rec.fallback} failed={rec.failed_checks}", flush=True)
    provider.structured, provider.get_chat_model = real_structured, real_model
    return records


def summary_markdown(label: str, records: list[TurnRecord]) -> str:
    product = [r for r in records if r.rec_ids or r.display in ("products", "single_product", "comparison")]
    lat = sorted(r.latency_s for r in product)
    p90 = lat[min(len(lat) - 1, int(round(0.9 * (len(lat) - 1))))] if lat else 0
    failed_llm = sum(1 for r in records for c in r.llm_calls if not c[2])
    lines = [f"# Benchmark: {label}", "",
             f"- turns: {len(records)}; product turns: {len(product)}",
             f"- product-turn latency: median {statistics.median(lat) if lat else 0:.1f} s, p90 {p90:.1f} s",
             f"- fallback / template answers: {sum(r.fallback for r in records)}",
             f"- critic revisions: {sum(r.revisions for r in records)}",
             f"- failed LLM calls: {failed_llm}",
             f"- turns with failed checks: {sum(bool(r.failed_checks) for r in records)}", "",
             "| conv | # | latency | display | recs | tools | LLM calls | critic | fallback | failed checks |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in records:
        tools = ", ".join(t for t, _ in r.tools) or "—"
        lines.append(f"| {r.conv} | {r.turn} | {r.latency_s:.1f} s | {r.display} | {len(r.rec_ids)} | {tools} | {len(r.llm_calls)} "
                     f"| {r.critic_verdict or '—'} | {'yes' if r.fallback else ''} | {', '.join(r.failed_checks)} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--repo", help="another checkout whose agent to measure (its src/ goes first on sys.path)")
    args = ap.parse_args()
    if args.repo:
        sys.path.insert(0, str(Path(args.repo).resolve() / "src"))
    import yaml

    scenarios = yaml.safe_load(SCENARIOS.read_text())
    records = run_benchmark(scenarios, args.label)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"{args.label}.json").write_text(json.dumps([asdict(r) for r in records], indent=1, ensure_ascii=False))
    (OUT_DIR / f"{args.label}.md").write_text(summary_markdown(args.label, records))
    print(f"wrote {OUT_DIR / (args.label + '.json')}")


if __name__ == "__main__":
    main()
