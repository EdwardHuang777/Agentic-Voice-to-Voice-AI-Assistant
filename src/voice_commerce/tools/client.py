"""Agent-side client for the MCP server. Owner: B. Used by C's retriever node and B's own tests.

Contract
--------
ToolClient.list_tools()                           -> list[dict]   (name, description, inputSchema)
ToolClient.rag_search(inp: RagSearchInput)        -> RagSearchOutput | ToolError
ToolClient.web_search(inp: WebSearchInput)        -> WebSearchOutput | ToolError
ToolClient.as_langchain_tools()                   -> tools for llm.bind_tools(); names aliased to
                                                     'rag_search' / 'web_search' because OpenAI and
                                                     Anthropic reject '.' in function names

With TOOLS_MOCK=1 it serves fixtures and never touches MCP (implemented below), so C can build
the graph before the server exists. The real path connects to settings.mcp_url (streamable HTTP)
or spawns the server over stdio, and keeps one session open per process.
"""
from __future__ import annotations

from voice_commerce.config import settings
from voice_commerce.mocks import mock_rag_search, mock_web_search
from voice_commerce.schemas import RagSearchInput, RagSearchOutput, ToolError, WebSearchInput, WebSearchOutput


class ToolClient:
    def __init__(self, mock: bool | None = None):
        self.mock = settings.tools_mock if mock is None else mock

    def list_tools(self) -> list[dict]:
        if self.mock:
            return [
                {"name": "rag.search", "inputSchema": RagSearchInput.model_json_schema()},
                {"name": "web.search", "inputSchema": WebSearchInput.model_json_schema()},
            ]
        raise NotImplementedError("TODO(B): MCP tools/list")

    def rag_search(self, inp: RagSearchInput) -> RagSearchOutput | ToolError:
        if self.mock:
            return mock_rag_search(inp)
        raise NotImplementedError("TODO(B): MCP call_tool('rag.search')")

    def web_search(self, inp: WebSearchInput) -> WebSearchOutput | ToolError:
        if self.mock:
            return mock_web_search(inp)
        raise NotImplementedError("TODO(B): MCP call_tool('web.search')")
