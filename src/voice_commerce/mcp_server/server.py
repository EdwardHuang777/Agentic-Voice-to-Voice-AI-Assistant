"""B (EdwardHuang777)'s ONE exposed interface: the project's MCP server with exactly two tools. Owner: B (EdwardHuang777).

Run:  python -m voice_commerce.mcp_server.server          (streamable HTTP at settings.mcp_url)
      MCP_TRANSPORT=stdio python -m voice_commerce.mcp_server.server

Tools (names and input/output models are the contract C (Leo37257) codes against):
  rag.search  (query, filters: ProductFilters, k)      -> RagSearchOutput   wraps A (wwang0731)'s search_products
  web.search  (query, max_results, mode)               -> WebSearchOutput   wraps web_search.web_search

STUB STATUS: this skeleton already runs and serves both tools (rag.search -> A (wwang0731)'s stub, web.search ->
the mock provider), so C (Leo37257) can connect a real MCP client today. B (EdwardHuang777) adds everything INSTRUCTION.md §4
requires: tool descriptions written for the LLM, a real web-search API, rate limiting, TTL cache,
request/response logging to logs/mcp_tool_calls.jsonl, ToolError on failures, domain restrictions.
"""
from __future__ import annotations

from typing import Literal

from mcp.server.fastmcp import FastMCP

from voice_commerce.config import settings
from voice_commerce.mcp_server.web_search import web_search as _web_search
from voice_commerce.retrieval.search import search_products
from voice_commerce.schemas import ProductFilters, RagSearchInput, RagSearchOutput, WebSearchInput, WebSearchOutput

mcp = FastMCP("voice-commerce-tools", host=settings.mcp_host, port=settings.mcp_port)


@mcp.tool(name="rag.search", description="TODO(B · EdwardHuang777): LLM-facing description. Search the private product catalog.")
def rag_search(query: str, filters: ProductFilters | None = None, k: int = 5) -> RagSearchOutput:
    return search_products(RagSearchInput(query=query, filters=filters or ProductFilters(), k=k))


@mcp.tool(name="web.search", description="TODO(B · EdwardHuang777): LLM-facing description. Live web/shopping search.")
def web_search(query: str, max_results: int = 5, mode: Literal["shopping", "web"] = "shopping") -> WebSearchOutput:
    return _web_search(WebSearchInput(query=query, max_results=max_results, mode=mode))


def main() -> None:
    mcp.run(transport=settings.mcp_transport)


if __name__ == "__main__":
    main()
