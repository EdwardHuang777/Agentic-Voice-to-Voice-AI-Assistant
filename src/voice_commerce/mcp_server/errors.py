"""How a tool reports failure. Owner: B (EdwardHuang777).

Tool implementations raise `ToolFailure(ToolError(...))`. The server turns it into an MCP result with
`isError: true` and the `ToolError` as structured content (and as JSON text), which is what the MCP spec
asks for and what C (Leo37257)'s client parses into a typed `ToolError`. Tools never crash the session.
"""
from __future__ import annotations

from voice_commerce.schemas import ToolError


class ToolFailure(Exception):
    def __init__(self, error: str, message: str, retry_after_s: float | None = None):
        self.tool_error = ToolError(error=error, message=message, retry_after_s=retry_after_s)
        super().__init__(f"{error}: {message}")
