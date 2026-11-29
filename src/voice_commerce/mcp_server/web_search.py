"""Web-search provider adapters, normalized to WebSearchOutput. Owner: B (EdwardHuang777, internal to the MCP server).

web_search(inp: WebSearchInput) -> WebSearchOutput

Providers chosen by settings.web_search_provider: 'serper' (/shopping has price + rating),
'tavily', 'brave', and 'mock' (fixtures in settings.web_mock_fixtures: offline dev, tests, and the
fault-injection cases E (lucylyx03) writes in the same documented format). Parse price/availability out of
snippets when the provider does not return them as fields. Apply settings.web_allowed_domain_list.
"""
from __future__ import annotations

from voice_commerce.config import settings
from voice_commerce.mocks import mock_web_search
from voice_commerce.schemas import WebSearchInput, WebSearchOutput


def web_search(inp: WebSearchInput) -> WebSearchOutput:
    if settings.web_search_provider == "mock":
        return mock_web_search(inp)
    raise NotImplementedError(f"TODO(B · EdwardHuang777): provider {settings.web_search_provider!r}")
