"""Evaluation tab loading (D (T0MYYY)): E (lucylyx03)'s summary.json when valid, the sample fixture otherwise."""
from __future__ import annotations

from pathlib import Path

from app.components.eval_tab import load_summary
from voice_commerce.schemas import EvalSummary

FIXTURE = Path(__file__).parent / "fixtures" / "sample_eval_summary.json"


def test_real_summary_is_used_when_present(tmp_path):
    real = EvalSummary(version="v1", metrics=[])
    (tmp_path / "summary.json").write_text(real.model_dump_json())
    summary, is_sample, warning = load_summary(tmp_path, FIXTURE)
    assert summary.version == "v1" and summary.metrics == [] and not is_sample and warning is None


def test_missing_summary_falls_back_to_sample(tmp_path):
    summary, is_sample, warning = load_summary(tmp_path, FIXTURE)
    assert is_sample and warning is None and summary.metrics


def test_invalid_summary_falls_back_with_warning(tmp_path):
    (tmp_path / "summary.json").write_text("{not json")
    summary, is_sample, warning = load_summary(tmp_path, FIXTURE)
    assert is_sample and summary.metrics and "summary.json" in warning
