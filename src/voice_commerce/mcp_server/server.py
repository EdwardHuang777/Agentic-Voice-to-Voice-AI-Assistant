"""B (EdwardHuang777)'s ONE exposed interface: the project's MCP server with exactly two tools. Owner: B (EdwardHuang777).

Run:  make mcp                                   (streamable HTTP at settings.mcp_url, default http://127.0.0.1:8765/mcp)
      MCP_TRANSPORT=stdio python -m voice_commerce.mcp_server.server       (stdio, e.g. for MCP Inspector)

Tools (names, input and output models are the contract C (Leo37257)'s agent codes against):
  rag.search (query, filters: ProductFilters, k)  -> RagSearchOutput   A (wwang0731)'s search_products over the private catalog
  web.search (query, max_results, mode)           -> WebSearchOutput   live web/shopping search (Serper or the mock provider)

Discovery: `tools/list` returns each tool's LLM-facing description (descriptions.py), input JSON schema (with
parameter descriptions and bounds), output JSON schema, and annotations (read-only; web.search is open-world).

Failures: every failure is returned as an MCP tool result with `isError: true`, carrying a `ToolError`
{error, message, retry_after_s} as structured content and as JSON text. Error codes: rate_limited,
provider_error, invalid_arguments, timeout, blocked_by_policy. A tool never raises into the session.

What happens inside each call (tools.py): tool-level policy (no personal data or secrets sent to external APIs),
rate limiting, a TTL cache for web.search, result filtering (http(s) only, optional domain allowlist), and one
audit-log line per call in logs/mcp_tool_calls.jsonl.
"""
from __future__ import annotations

import time
from typing import Annotated, Any, Literal

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError as McpToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field, ValidationError

from voice_commerce.config import settings
from voice_commerce.logging_utils import get_logger
from voice_commerce.mcp_server import descriptions as d
from voice_commerce.mcp_server import tools
from voice_commerce.mcp_server.errors import ToolFailure
from voice_commerce.schemas import (
    ProductFilters,
    RagSearchInput,
    RagSearchOutput,
    ToolError,
    WebSearchInput,
    WebSearchOutput,
)

log = get_logger("voice_commerce.mcp_server")


def _error_result(err: ToolError) -> CallToolResult:
    return CallToolResult(
        isError=True,
        content=[TextContent(type="text", text=err.model_dump_json())],
        structuredContent=err.model_dump(mode="json"),
    )


def _validation_message(e: ValidationError) -> str:
    parts = []
    for item in e.errors()[:5]:
        loc = ".".join(str(x) for x in item.get("loc", ()) if x not in ("query", "body")) or "arguments"
        parts.append(f"{loc}: {item.get('msg', 'invalid')}")
    return "; ".join(parts)[:300]


class VoiceCommerceMCP(FastMCP):
    """FastMCP whose tool failures come back as spec-compliant `isError: true` results with a typed ToolError."""

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        try:
            return await super().call_tool(name, arguments)
        except McpToolError as e:
            cause = e.__cause__
            if isinstance(cause, ToolFailure):
                return _error_result(cause.tool_error)
            if isinstance(cause, ValidationError):
                return _error_result(ToolError(error="invalid_arguments", message=_validation_message(cause)))
            raise


mcp = VoiceCommerceMCP(
    "voice-commerce-tools",
    instructions=d.SERVER_INSTRUCTIONS,
    host=settings.mcp_host,
    port=settings.mcp_port,
)


@mcp.tool(
    name="rag.search",
    title="Private catalog search",
    description=d.RAG_SEARCH,
    annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False),
)
async def rag_search(
    query: Annotated[str, Field(min_length=1, max_length=300, description=d.QUERY_RAG)],
    filters: Annotated[ProductFilters | None, Field(description=d.FILTERS)] = None,
    k: Annotated[int, Field(ge=1, le=20, description=d.K)] = 5,
) -> RagSearchOutput:
    inp = RagSearchInput(query=query, filters=filters or ProductFilters(), k=k)
    return await anyio.to_thread.run_sync(tools.run_rag_search, inp)


@mcp.tool(
    name="web.search",
    title="Live web and shopping search",
    description=d.WEB_SEARCH.format(ttl=settings.web_cache_ttl_s),
    annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=False, openWorldHint=True),
)
async def web_search(
    query: Annotated[str, Field(min_length=1, max_length=300, description=d.QUERY_WEB)],
    max_results: Annotated[int, Field(ge=1, le=10, description=d.MAX_RESULTS)] = 5,
    mode: Annotated[Literal["shopping", "web"], Field(description=d.MODE)] = "shopping",
) -> WebSearchOutput:
    inp = WebSearchInput(query=query, max_results=max_results, mode=mode)
    return await anyio.to_thread.run_sync(tools.run_web_search, inp)


def warm_up() -> None:
    """Load A's index (and make one embedding call) before the first client connects."""
    started = time.perf_counter()
    try:
        out = tools.search_products(RagSearchInput(query="wooden toy", k=1))
        log.info("catalog warm-up: %d candidates in %.1f s", out.total_candidates, time.perf_counter() - started)
    except Exception as e:  # the server still starts; rag.search will report the problem per call
        log.warning("catalog warm-up failed: %s", e, exc_info=True)


def main() -> None:
    warm_up()
    names = [t.name for t in anyio.run(mcp.list_tools)]
    where = settings.mcp_url if settings.mcp_transport != "stdio" else "stdio"
    log.info("MCP server 'voice-commerce-tools' on %s | tools: %s | web provider: %s", where, ", ".join(names),
             settings.web_search_provider)
    if settings.web_search_provider == "serper" and not settings.serper_api_key:
        log.warning("WEB_SEARCH_PROVIDER=serper but SERPER_API_KEY is empty: web.search will return provider_error")
    mcp.run(transport=settings.mcp_transport)


if __name__ == "__main__":
    main()

