"""Web-search provider adapters, normalized to WebSearchOutput. Owner: B.

web_search(inp: WebSearchInput) -> WebSearchOutput

Providers chosen by settings.web_search_provider: 'serper' (/shopping has price + rating),
'tavily', 'brave', and 'mock' (voice_commerce.mocks.mock_web_search over WEB_MOCK_FIXTURES:
offline dev, tests, and E's fault-injection scenarios). Parse price/availability out of
snippets when the provider does not return them as fields. Apply settings.web_allowed_domain_list.
"""
from __future__ import annotations

from voice_commerce.schemas import WebSearchInput, WebSearchOutput


def web_search(inp: WebSearchInput) -> WebSearchOutput:
    raise NotImplementedError("TODO(B)")
