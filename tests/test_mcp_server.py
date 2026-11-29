"""B (EdwardHuang777): the MCP server end to end through a real MCP client session (in memory, no network).

These pin the contract C (Leo37257)'s agent relies on: exactly two tools with schemas and descriptions,
structured results, and every failure as `isError: true` + a ToolError payload.
"""
import asyncio
import dataclasses
import json
from pathlib import Path

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from voice_commerce import config
from voice_commerce.mcp_server import policy, tools, web_search
from voice_commerce.mcp_server.server import mcp
from voice_commerce.schemas import (
    ProductFilters,
    ProductHit,
    RagSearchInput,
    RagSearchOutput,
    ToolError,
    WebSearchOutput,
)

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def server(monkeypatch):
    """Mock web provider, fresh cache/limits, and a fake catalog search that records its inputs."""
    calls: list[RagSearchInput] = []

    def fake_search(inp: RagSearchInput) -> RagSearchOutput:
        calls.append(inp)
        if inp.query == "explode":
            raise RuntimeError("index corrupted")
        hit = ProductHit(doc_id="amz-e757234fce03", sku="B07PL1C15D", title="Crayola Farm Animals Wooden Puzzle", price=19.99, score=0.6)
        return RagSearchOutput(query=inp.query, filters_applied=inp.filters, results=[hit][: inp.k], total_candidates=1)

    monkeypatch.setattr(tools, "search_products", fake_search)

    def configure(**overrides):
        s = dataclasses.replace(config.settings, **{"web_search_provider": "mock",
                                                    "web_mock_fixtures": FIXTURES / "web_mock.json", **overrides})
        for mod in (tools, web_search, policy):
            monkeypatch.setattr(mod, "settings", s)
        tools.reset_state()
        return s

    configure()
    yield configure, calls
    tools.reset_state()


def call(name: str, args: dict):
    async def go():
        async with create_connected_server_and_client_session(mcp._mcp_server) as s:
            await s.list_tools()                       # the client caches output schemas and validates results
            return await s.call_tool(name, args)
    return asyncio.run(go())


def assert_tool_error(result, error: str) -> ToolError:
    assert result.isError, result
    err = ToolError.model_validate(result.structuredContent)
    assert err.error == error
    assert ToolError.model_validate_json(result.content[0].text) == err   # same payload as JSON text
    return err


def log_lines() -> list[dict]:
    path = Path(config.settings.log_dir) / "mcp_tool_calls.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


# ── discovery ─────────────────────────────────────────────────────────────────────────────────

def test_discovery_two_tools_with_schemas_descriptions_annotations():
    tools_ = {t.name: t for t in asyncio.run(mcp.list_tools())}
    assert set(tools_) == {"rag.search", "web.search"}
    rag, web = tools_["rag.search"], tools_["web.search"]
    assert "private product catalog" in rag.description and "doc_id" in rag.description
    assert "live web" in web.description and "after rag.search" in web.description
    assert rag.inputSchema["properties"]["k"]["maximum"] == 20 and web.inputSchema["properties"]["max_results"]["maximum"] == 10
    assert set(rag.outputSchema["properties"]) >= set(RagSearchOutput.model_fields)
    assert set(web.outputSchema["properties"]) >= set(WebSearchOutput.model_fields)
    assert rag.annotations.readOnlyHint and not rag.annotations.openWorldHint and web.annotations.openWorldHint
    assert all(p.get("description") for p in rag.inputSchema["properties"].values())


# ── rag.search ────────────────────────────────────────────────────────────────────────────────

def test_rag_search_success_logged(server):
    _, calls = server
    r = call("rag.search", {"query": "  wooden   puzzle ", "filters": {"max_price": 25, "child_age_years": 3}, "k": 3})
    assert not r.isError
    out = RagSearchOutput.model_validate(r.structuredContent)
    assert out.results[0].doc_id == "amz-e757234fce03" and out.latency_ms >= 0
    assert calls[-1].query == "wooden puzzle" and calls[-1].filters == ProductFilters(max_price=25, child_age_years=3)
    line = log_lines()[-1]
    assert line["tool"] == "rag.search" and line["ok"] and line["sources"] == ["amz-e757234fce03"] and "ts" in line


def test_rag_search_failures(server):
    _, calls = server
    assert_tool_error(call("rag.search", {"query": "explode"}), "provider_error")
    n = len(calls)
    assert_tool_error(call("rag.search", {"query": "gift for kid, email me at a@b.co"}), "blocked_by_policy")
    assert len(calls) == n                              # the blocked query never reached the catalog / embedding API
    assert_tool_error(call("rag.search", {"query": "x", "k": 99}), "invalid_arguments")
    assert_tool_error(call("rag.search", {"query": "x", "filters": {"max_price": -1}}), "invalid_arguments")
    assert log_lines()[-1]["ok"] is False and log_lines()[-1]["error"]["error"] == "blocked_by_policy"


def test_rag_search_rate_limited(server):
    configure, _ = server
    configure(rag_rate_limit_per_min=1)
    assert not call("rag.search", {"query": "puzzle"}).isError
    err = assert_tool_error(call("rag.search", {"query": "puzzle"}), "rate_limited")
    assert err.retry_after_s and err.retry_after_s > 0


# ── web.search ────────────────────────────────────────────────────────────────────────────────

def test_web_search_mock_and_cache(server):
    r1 = call("web.search", {"query": "Crayola Farm Animals Wooden Puzzle price", "max_results": 3})
    out1 = WebSearchOutput.model_validate(r1.structuredContent)
    assert not r1.isError and out1.provider == "mock" and not out1.cached and out1.results[0].price == 22.99
    out2 = WebSearchOutput.model_validate(call("web.search", {"query": "crayola  farm animals WOODEN puzzle price", "max_results": 3}).structuredContent)
    assert out2.cached and out2.results == out1.results and out2.fetched_at == out1.fetched_at
    assert [line["cached"] for line in log_lines()[-2:]] == [False, True]


def test_web_search_rate_limit_counts_upstream_calls_only(server):
    configure, _ = server
    configure(web_rate_limit_per_min=1)
    assert not call("web.search", {"query": "crayola farm puzzle one"}).isError
    assert not call("web.search", {"query": "crayola farm puzzle one"}).isError        # cache hit: free
    assert_tool_error(call("web.search", {"query": "crayola farm puzzle two"}), "rate_limited")


@pytest.mark.parametrize("query, error", [
    ("fault-timeout toy", "timeout"), ("fault-error toy", "provider_error"), ("fault-ratelimit toy", "rate_limited"),
])
def test_web_search_fault_modes(server, query, error):
    configure, _ = server
    configure(web_mock_fixtures=FIXTURES / "web_mock_faults.json")
    assert_tool_error(call("web.search", {"query": query}), error)
    assert_tool_error(call("web.search", {"query": query}), error)    # errors are never cached


def test_web_search_fault_fixture_results(server):
    configure, _ = server
    configure(web_mock_fixtures=FIXTURES / "web_mock_faults.json")
    assert WebSearchOutput.model_validate(call("web.search", {"query": "fault-empty toy"}).structuredContent).results == []
    conflict = WebSearchOutput.model_validate(call("web.search", {"query": "crayola puzzle conflict"}).structuredContent)
    assert conflict.results[0].price == 34.99
    kept = WebSearchOutput.model_validate(call("web.search", {"query": "badurl toy"}).structuredContent)
    assert [r.title for r in kept.results] == ["Kept"]
    assert log_lines()[-1]["dropped_by_policy"] == 1


def test_web_search_allowlist_and_policy(server):
    configure, _ = server
    configure(web_allowed_domains="toys.example.com")
    out = WebSearchOutput.model_validate(call("web.search", {"query": "Crayola Farm Animals Wooden Puzzle"}).structuredContent)
    assert out.results == []                            # shop.example.com is not on the allowlist
    assert_tool_error(call("web.search", {"query": "puzzle sk-abcdefghijklmnopqrstuv"}), "blocked_by_policy")
    assert_tool_error(call("web.search", {"query": "x", "mode": "images"}), "invalid_arguments")


def test_unconfigured_serper_is_a_tool_error_not_a_crash(server):
    configure, _ = server
    configure(web_search_provider="serper", serper_api_key="")
    err = assert_tool_error(call("web.search", {"query": "puzzle"}), "provider_error")
    assert "SERPER_API_KEY" in err.message


def test_exported_schemas_are_up_to_date():
    """docs/schemas/ is the disclosed copy of discovery; regenerate with `make mcp-schemas` when this fails."""
    from voice_commerce.mcp_server.export_schemas import OUT, render

    for name, content in render().items():
        assert (OUT / name).read_text(encoding="utf-8") == content, f"docs/schemas/{name} is stale: run `make mcp-schemas`"


@pytest.mark.parametrize("reasons, exists, expected", [
    (["vector", "bm25"], True, "full"), (["bm25"], True, "bm25_only"), (["bm25"], False, "fixtures"),
])
def test_warm_up_reports_degraded_catalog_search(monkeypatch, tmp_path, reasons, exists, expected):
    """A's search_products silently falls back to fixtures / BM25; the server must say so at start-up."""
    from voice_commerce.mcp_server import server as srv

    products = tmp_path / "products.parquet"
    if exists:
        products.write_bytes(b"")
    monkeypatch.setattr(srv, "settings", dataclasses.replace(config.settings, products_path=products, retrieval_mode="hybrid"))
    hit = ProductHit(doc_id="amz-x", title="t", match_reasons=reasons)
    monkeypatch.setattr(tools, "search_products",
                        lambda inp: RagSearchOutput(query=inp.query, filters_applied=inp.filters, results=[hit], total_candidates=1))
    assert srv.warm_up() == expected
