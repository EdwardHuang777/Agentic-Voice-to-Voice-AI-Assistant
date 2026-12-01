"""Redesign models are additive: old fixtures still load, new fields round-trip."""
from pathlib import Path

from voice_commerce.config import settings
from voice_commerce.schemas import AgentResult, ProductHit, Reconciliation, RouterOutput, Strategy

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_agent_result_accepts_redesign_fields_and_stays_backward_compatible():
    old = AgentResult.model_validate_json((FIXTURES / "sample_agent_result.json").read_text())
    assert old.router is None and old.evidence is None and old.critic_output is None
    r = old.model_copy(update={"router": RouterOutput(task="find_products"), "strategy": Strategy(catalog_search=True)})
    assert AgentResult.model_validate_json(r.model_dump_json()).router.task == "find_products"


def test_reconciliation_accepts_llm_method():
    assert Reconciliation(doc_id="amz-1", match_method="llm").match_method == "llm"


def test_product_hit_has_optional_age_bounds():
    h = ProductHit(doc_id="amz-1", title="t")
    assert h.age_min_years is None and h.age_max_years is None


def test_settings_defaults():
    assert settings.tool_budget_cap == 8 and settings.relevance_floor == 0.45
    assert settings.proofagent_mcp_url.startswith("https://") and not hasattr(settings, "guardrail_provider")
