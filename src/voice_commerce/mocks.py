"""Fixture-backed stand-ins so all five members can work in parallel from day 1.

    AGENT_MOCK=1  -> agent.runner.run_agent() returns tests/fixtures/sample_agent_result.json
                     (D builds the UI and E builds the eval harness before the graph exists)
    TOOLS_MOCK=1  -> tools.client returns sample_rag_results.json / web_mock.json without MCP
                     (C builds the graph before A's index and B's server exist)

The fixtures use real products from the catalog (real doc_ids/ASINs/prices). The web fixture is
synthetic: its URLs are on example.com on purpose, so nobody mistakes it for live data.
"""
from __future__ import annotations

import json
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from voice_commerce.config import REPO_ROOT, settings
from voice_commerce.schemas import (
    AgentResult,
    RagSearchInput,
    RagSearchOutput,
    WebSearchInput,
    WebSearchOutput,
)

FIXTURES = REPO_ROOT / "tests" / "fixtures"


@lru_cache(maxsize=None)
def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def mock_rag_search(inp: RagSearchInput) -> RagSearchOutput:
    out = RagSearchOutput.model_validate(load_fixture("sample_rag_results.json"))
    hits = out.results
    if inp.filters.max_price is not None:
        hits = [h for h in hits if h.price is None or h.price <= inp.filters.max_price]
    return out.model_copy(update={"query": inp.query, "filters_applied": inp.filters, "results": hits[: inp.k]})


def mock_web_search(inp: WebSearchInput, fixtures_path: Path | None = None) -> WebSearchOutput:
    """Return the first fixture whose `match` keywords all appear in the query, else the 'default' entry."""
    path = fixtures_path or settings.web_mock_fixtures
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    q = inp.query.lower()
    chosen = data["default"]
    for case in data.get("cases", []):
        if all(word.lower() in q for word in case["match"]):
            chosen = case["response"]
            break
    out = WebSearchOutput.model_validate({**chosen, "query": inp.query, "provider": "mock"})
    return out.model_copy(update={"results": out.results[: inp.max_results]})


def mock_run_agent(text: str, session_id: str = "default") -> AgentResult:
    result = AgentResult.model_validate(load_fixture("sample_agent_result.json"))
    return result.model_copy(update={"run_id": uuid.uuid4().hex[:12], "session_id": session_id, "transcript": text})
