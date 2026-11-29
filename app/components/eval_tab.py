"""Evaluation tab: renders E (lucylyx03)'s eval/results/summary.json (EvalSummary). Owner: D (T0MYYY).

Until E publishes (or if the file is broken), the sample fixture is shown under a "sample data" banner.
"""
from __future__ import annotations

from pathlib import Path

from voice_commerce.config import REPO_ROOT
from voice_commerce.schemas import EvalSummary

RESULTS_DIR = REPO_ROOT / "eval" / "results"
SAMPLE = REPO_ROOT / "tests" / "fixtures" / "sample_eval_summary.json"


def load_summary(results_dir: Path, fixture: Path) -> tuple[EvalSummary, bool, str | None]:
    """(summary, is_sample, warning)."""
    path = results_dir / "summary.json"
    if path.exists():
        try:
            return EvalSummary.model_validate_json(path.read_text(encoding="utf-8")), False, None
        except ValueError as e:
            warning = f"eval/results/summary.json could not be read ({e.__class__.__name__}); showing sample data instead."
            return EvalSummary.model_validate_json(fixture.read_text(encoding="utf-8")), True, warning
    return EvalSummary.model_validate_json(fixture.read_text(encoding="utf-8")), True, None


def _value(score) -> str:
    if score.scale == "0-1":
        return f"{score.value:.0%}"
    if score.scale == "0-100":
        return f"{score.value:.0f}"
    return f"{score.value:.3g}"


def render_eval_tab(results_dir: Path = RESULTS_DIR, fixture: Path = SAMPLE) -> None:
    import pandas as pd
    import streamlit as st

    summary, is_sample, warning = load_summary(results_dir, fixture)
    if warning:
        st.warning(warning)
    if is_sample:
        st.info("Sample data: the evaluation results (eval/results/summary.json) have not been published yet.")
    st.caption(f"Round {summary.version} · agent {summary.agent_version or 'n/a'} · "
               f"generated {summary.generated_at:%Y-%m-%d %H:%M} UTC")

    by_source: dict[str, list] = {}
    for m in summary.metrics:
        by_source.setdefault(m.source, []).append(m)
    for source, metrics in by_source.items():
        st.markdown(f"**{source.capitalize()}**")
        cols = st.columns(min(len(metrics), 4))
        for i, m in enumerate(metrics):
            cols[i % len(cols)].metric(m.name.replace("_", " "), _value(m))

    left, right = st.columns(2)
    for col, title, data in [(left, "Pass rate by category", summary.pass_rate_by_category),
                             (right, "Pass rate by stage", summary.pass_rate_by_stage)]:
        with col:
            st.markdown(f"**{title}**")
            if data:
                st.bar_chart(pd.DataFrame({"pass rate": data}), horizontal=True)
            else:
                st.caption("No data.")

    st.markdown("**Failure cases**")
    if summary.failures:
        st.dataframe(pd.DataFrame([{
            "Case": f.case_id, "Stage": f.stage, "Summary": f.summary, "Fixed in": f.fixed_in or "open",
            "Run log": f"logs/runs/{f.run_id}.json" if f.run_id else "",
        } for f in summary.failures]), hide_index=True, use_container_width=True)
    else:
        st.caption("No failure cases recorded.")
    if summary.reports:
        st.markdown("**Reports**  \n" + "  \n".join(f"- {label}: `{path}`" for label, path in summary.reports.items()))

    from voice_commerce import config

    cfg = config.settings   # model and provider names only, never keys
    st.markdown("**System**")
    st.caption("  \n".join([
        f"LLM: {cfg.llm_model}" + (f" (fast: {cfg.llm_model_fast})" if cfg.llm_model_fast else ""),
        f"Embeddings: {cfg.embedding_model}",
        f"Web search: {cfg.web_search_provider}",
        f"ASR: {cfg.asr_provider} · {cfg.asr_model or 'provider default'}",
        f"TTS: {cfg.tts_provider} · {cfg.tts_model or 'provider default'} · voice {cfg.tts_voice or 'provider default'}",
    ]))
