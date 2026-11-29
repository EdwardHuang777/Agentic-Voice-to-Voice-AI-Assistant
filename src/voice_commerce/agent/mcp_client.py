"""C (Leo37257)'s MCP client: how the agent reaches B (EdwardHuang777)'s server. Owner: C (Leo37257, internal to the agent).

The boundary with B (EdwardHuang777) is the MCP protocol itself: `tools/list` for discovery, `tools/call` for calls
(streamable HTTP at settings.mcp_url). Nothing of B (EdwardHuang777)'s is imported here.

* Tool names are aliased for LLM function calling, because OpenAI and Anthropic reject '.' in function
  names: rag.search -> rag_search, web.search -> web_search (`to_alias` / `from_alias`).
* Results are parsed into RagSearchOutput / WebSearchOutput / ToolError.
* One ToolClient per process (`get_tool_client()`); the sync API wraps async MCP calls on a private
  event-loop thread, because Streamlit and ProofAgent both call the agent synchronously.
* TOOLS_MOCK=1 serves fixtures without any server, for offline graph tests.
"""
from __future__ import annotations

import asyncio
import json
import threading
from typing import Any

from voice_commerce.config import settings
from voice_commerce.logging_utils import get_logger
from voice_commerce.mocks import mock_rag_search, mock_web_search
from voice_commerce.schemas import RagSearchInput, RagSearchOutput, ToolError, WebSearchInput, WebSearchOutput

log = get_logger(__name__)

TOOL_NAMES = ("rag.search", "web.search")
CALL_TIMEOUT_S = 20.0


def to_alias(name: str) -> str:
    return name.replace(".", "_")


def from_alias(name: str) -> str:
    return {to_alias(n): n for n in TOOL_NAMES}.get(name, name)


class _LoopThread:
    """A private asyncio loop on a daemon thread, so sync callers can run coroutines."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True, name="mcp-client-loop").start()

    def run(self, coro, timeout: float):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)


def _parse_error(payload: Any, fallback: str) -> ToolError:
    if isinstance(payload, dict) and "error" in payload:
        try:
            return ToolError.model_validate(payload)
        except Exception:
            pass
    return ToolError(error="provider_error", message=fallback[:300])


class ToolClient:
    def __init__(self, mock: bool | None = None, url: str | None = None):
        self.mock = settings.tools_mock if mock is None else mock
        self.url = url or settings.mcp_url
        self._loop: _LoopThread | None = None
        self._tools: list[dict] | None = None
        self._lock = threading.Lock()

    # ── transport ─────────────────────────────────────────────────────────────────────────────
    def _runner(self) -> _LoopThread:
        with self._lock:
            if self._loop is None:
                self._loop = _LoopThread()
            return self._loop

    async def _session_call(self, op: str, name: str = "", args: dict | None = None):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        async with streamablehttp_client(self.url) as (read, write, _), ClientSession(read, write) as session:
            await session.initialize()
            if op == "list":
                return await session.list_tools()
            return await session.call_tool(name, args or {})

    # ── discovery ─────────────────────────────────────────────────────────────────────────────
    def list_tools(self) -> list[dict]:
        """MCP tool definitions as {"name", "description", "inputSchema"} (original dotted names)."""
        if self._tools is not None:
            return self._tools
        if self.mock:
            tools = [
                {"name": "rag.search", "description": "Search the private product catalog.",
                 "inputSchema": RagSearchInput.model_json_schema()},
                {"name": "web.search", "description": "Live web / shopping search.",
                 "inputSchema": WebSearchInput.model_json_schema()},
            ]
        else:
            res = self._runner().run(self._session_call("list"), CALL_TIMEOUT_S)
            tools = [{"name": t.name, "description": t.description or "", "inputSchema": t.inputSchema}
                     for t in res.tools if t.name in TOOL_NAMES]
        self._tools = tools
        return tools

    def llm_tools(self) -> list[dict]:
        """Discovered tools as function-calling definitions with aliased names (for `bind_tools`)."""
        out = []
        for t in self.list_tools():
            schema = dict(t["inputSchema"])
            out.append({"name": to_alias(t["name"]), "description": t["description"] or t["name"],
                        "parameters": schema})
        return out

    # ── calls ─────────────────────────────────────────────────────────────────────────────────
    def _call(self, tool: str, args: dict) -> dict | ToolError:
        try:
            res = self._runner().run(self._session_call("call", tool, args), CALL_TIMEOUT_S)
        except TimeoutError:
            return ToolError(error="timeout", message=f"{tool} timed out after {CALL_TIMEOUT_S:.0f}s")
        except Exception as e:  # connection refused, protocol error ...
            log.warning("MCP call %s failed: %s", tool, e)
            return ToolError(error="provider_error", message=f"MCP server unreachable or failed: {e}"[:300])
        text = " ".join(getattr(c, "text", "") for c in (res.content or []))
        payload = res.structuredContent
        if payload is None and text:
            try:
                payload = json.loads(text)
            except ValueError:
                payload = None
        if res.isError:
            return _parse_error(payload, text or "tool error")
        if isinstance(payload, dict) and set(payload) == {"result"} and isinstance(payload["result"], dict):
            payload = payload["result"]
        if not isinstance(payload, dict):
            return ToolError(error="provider_error", message="tool returned no structured result")
        if "error" in payload and "results" not in payload:
            return _parse_error(payload, text)
        return payload

    def rag_search(self, inp: RagSearchInput) -> RagSearchOutput | ToolError:
        if self.mock:
            return mock_rag_search(inp)
        out = self._call("rag.search", inp.model_dump(mode="json", exclude_none=True))
        if isinstance(out, ToolError):
            return out
        try:
            return RagSearchOutput.model_validate(out)
        except Exception as e:
            return ToolError(error="provider_error", message=f"unparseable rag.search result: {e}"[:300])

    def web_search(self, inp: WebSearchInput) -> WebSearchOutput | ToolError:
        if self.mock:
            return mock_web_search(inp)
        out = self._call("web.search", inp.model_dump(mode="json"))
        if isinstance(out, ToolError):
            return out
        try:
            return WebSearchOutput.model_validate(out)
        except Exception as e:
            return ToolError(error="provider_error", message=f"unparseable web.search result: {e}"[:300])

    def call(self, tool: str, args: dict) -> RagSearchOutput | WebSearchOutput | ToolError:
        """Validate `args` against the tool's input model, then call it. `tool` may be dotted or aliased."""
        tool = from_alias(tool)
        try:
            if tool == "rag.search":
                return self.rag_search(RagSearchInput.model_validate(args))
            if tool == "web.search":
                return self.web_search(WebSearchInput.model_validate(args))
        except ValueError as e:  # pydantic ValidationError
            return ToolError(error="invalid_arguments", message=str(e)[:300])
        return ToolError(error="invalid_arguments", message=f"unknown tool {tool}")


_CLIENT: ToolClient | None = None
_CLIENT_LOCK = threading.Lock()


def get_tool_client() -> ToolClient:
    """One client per process."""
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is None:
            _CLIENT = ToolClient()
        return _CLIENT
