"""The project's single MCP server, exposing exactly two tools. Owner: B.

Run:  python -m voice_commerce.mcp_server.server          (streamable HTTP on settings.mcp_url)
      MCP_TRANSPORT=stdio python -m voice_commerce.mcp_server.server

Tools (names are part of the assignment spec, keep them exactly):
  rag.search  (RagSearchInput  -> RagSearchOutput)   wraps retrieval.search.search_products
  web.search  (WebSearchInput  -> WebSearchOutput)   wraps mcp_server.web_search.web_search

Requirements (INSTRUCTION.md §4): tool discovery (tools/list) with JSON schemas generated from the
Pydantic models, rate limiting, TTL cache (60–300 s) on web.search, source URLs/doc_ids in every
result, request/response logging with timestamps -> logs/mcp_tool_calls.jsonl, errors returned as
ToolError instead of exceptions. Use `mcp.server.fastmcp.FastMCP`.
"""
from __future__ import annotations


def main():
    raise NotImplementedError("TODO(B)")


if __name__ == "__main__":
    main()
