"""The fixtures every member develops against must stay valid against the shared contracts."""
import json
from pathlib import Path

from voice_commerce.mocks import mock_rag_search, mock_run_agent, mock_web_search
from voice_commerce.schemas import (
    AgentResult,
    ProductFilters,
    RagSearchInput,
    RagSearchOutput,
    WebSearchInput,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_rag_fixture_matches_contract():
    out = RagSearchOutput.model_validate_json((FIXTURES / "sample_rag_results.json").read_text())
    assert all(h.doc_id.startswith("amz-") for h in out.results)


def test_agent_result_fixture_matches_contract():
    result = AgentResult.model_validate_json((FIXTURES / "sample_agent_result.json").read_text())
    cite_ids = {c.cite_id for c in result.citations}
    for rec in result.recommendations:
        assert set(rec.citations) <= cite_ids, "every recommendation must cite a known citation"
    assert len(result.spoken_summary.split()) <= 45, "spoken summary must fit in ~15 s of speech"


def test_web_mock_cases_match_contract():
    data = json.loads((FIXTURES / "web_mock.json").read_text())
    for case in data["cases"]:
        out = mock_web_search(WebSearchInput(query=" ".join(case["match"])))
        assert out.results, case["match"]


def test_mocks_respect_inputs():
    out = mock_rag_search(RagSearchInput(query="wooden toy", filters=ProductFilters(max_price=15), k=5))
    assert all(h.price <= 15 for h in out.results)
    assert mock_run_agent("hello", session_id="s1").session_id == "s1"
