"""C's MCP client: how the agent reaches B's server. Owner: C (internal to the agent).

The boundary with B is the MCP protocol itself: discover tools with `tools/list`, call them with
`tools/call`. Nothing of B's is imported here. Use `langchain_mcp_adapters.client.MultiServerMCPClient`
(streamable HTTP at settings.mcp_url, or stdio) or the raw `mcp.ClientSession`. Alias the tool names
to `rag_search` / `web_search` for LLM function calling, because OpenAI and Anthropic reject '.' in
function names.

With TOOLS_MOCK=1 it serves fixtures without any server (implemented below) for offline graph tests.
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
        raise NotImplementedError("TODO(C): MCP tools/list against settings.mcp_url")

    def rag_search(self, inp: RagSearchInput) -> RagSearchOutput | ToolError:
        if self.mock:
            return mock_rag_search(inp)
        raise NotImplementedError("TODO(C): MCP tools/call 'rag.search'")

    def web_search(self, inp: WebSearchInput) -> WebSearchOutput | ToolError:
        if self.mock:
            return mock_web_search(inp)
        raise NotImplementedError("TODO(C): MCP tools/call 'web.search'")
