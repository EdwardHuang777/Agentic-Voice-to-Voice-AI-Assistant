"""Each member exposes ONE interface. These tests pin the five signatures and must keep passing
when the stubs are replaced by real implementations (with mock providers / fixtures in CI)."""
import asyncio
import os
from pathlib import Path

from voice_commerce.schemas import (
    AgentResult,
    EvalSummary,
    ProductFilters,
    RagSearchInput,
    RagSearchOutput,
    VoiceTurn,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_A_search_products():
    from voice_commerce.retrieval.search import search_products

    out = search_products(RagSearchInput(query="wooden toy", filters=ProductFilters(max_price=25), k=3))
    assert isinstance(out, RagSearchOutput)
    assert all(h.price is None or h.price <= 25 for h in out.results)


def test_B_mcp_server_exposes_exactly_two_tools():
    os.environ.setdefault("WEB_SEARCH_PROVIDER", "mock")
    from voice_commerce.mcp_server.server import mcp

    tools = asyncio.run(mcp.list_tools())
    assert sorted(t.name for t in tools) == ["rag.search", "web.search"]
    assert all(t.inputSchema and t.outputSchema for t in tools)


def test_C_run_agent():
    from voice_commerce.agent.runner import run_agent

    result = run_agent("wooden toy for a 3 year old under $25", session_id="t1")
    assert isinstance(result, AgentResult) and result.session_id == "t1"


def test_D_run_voice_turn(tmp_path):
    from voice_commerce.pipeline import run_voice_turn

    turn = run_voice_turn(b"fake-audio-bytes", session_id="t2")
    assert isinstance(turn, VoiceTurn) and turn.transcript.text and turn.result.session_id == "t2"
    assert turn.speech is not None and Path(turn.speech.path).exists()


def test_E_eval_summary_format():
    EvalSummary.model_validate_json((FIXTURES / "sample_eval_summary.json").read_text())
