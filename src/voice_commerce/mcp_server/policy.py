"""Tool-level restrictions enforced inside the MCP server. Owner: B (EdwardHuang777).

INSTRUCTION.md "Safety": tool/domain restrictions and protection of secrets. These checks run on every call,
whatever client is connected, so they hold even if an agent's own guardrails are bypassed.

* `check_query(query)`: both tools send the query to a hosted API (the embedding API for rag.search, the search
  API for web.search), so a query carrying personal data or a secret is refused with
  `ToolError("blocked_by_policy")` instead of being forwarded. Queries over MAX_QUERY_CHARS are refused as
  `invalid_arguments`.
* `filter_results(results)`: drops web results without an http(s) URL, duplicate URLs, and, when
  settings.web_allowed_domains is set, any result not on the allowlist: its host must be an allowed domain (or a
  subdomain), or, for Google Shopping listings (whose links all point to google.com), its merchant name must match
  an allowed domain's name ('walmart.com' allows merchant 'Walmart'; 'ebay.com' allows 'eBay - seller42').
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from voice_commerce.config import settings
from voice_commerce.mcp_server.errors import ToolFailure
from voice_commerce.schemas import WebResult

MAX_QUERY_CHARS = 300

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\d)")
_SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
_CARD_CANDIDATE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_SECRET = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|sk-ant-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|xox[abp]-[A-Za-z0-9-]{10,})\b"
)


def _luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _has_card_number(text: str) -> bool:
    for m in _CARD_CANDIDATE.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            return True
    return False


def check_query(query: str) -> str:
    """Return the whitespace-normalized query, or raise ToolFailure."""
    q = re.sub(r"\s+", " ", query).strip()
    if not q:
        raise ToolFailure("invalid_arguments", "query is empty")
    if len(q) > MAX_QUERY_CHARS:
        raise ToolFailure("invalid_arguments", f"query is longer than {MAX_QUERY_CHARS} characters")
    found = [name for name, hit in (
        ("an email address", _EMAIL.search(q)),
        ("a phone number", _PHONE.search(q)),
        ("a social security number", _SSN.search(q)),
        ("a payment card number", _has_card_number(q)),
        ("an API key or token", _SECRET.search(q)),
    ) if hit]
    if found:
        raise ToolFailure(
            "blocked_by_policy",
            f"the query contains {', '.join(found)}; personal data and secrets are never sent to external APIs. "
            "Remove it and search for the product only.",
        )
    return q


def host_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host.removeprefix("www.")


def _allowed(host: str, allow: list[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in allow)


def _merchant_allowed(merchant: str | None, allow: list[str]) -> bool:
    key = re.sub(r"[^a-z0-9]", "", (merchant or "").lower())
    names = {d.split(".")[0] for d in allow}
    return bool(key) and any(len(n) >= 3 and key.startswith(n) for n in names)


def filter_results(results: list[WebResult]) -> tuple[list[WebResult], int]:
    """Return (kept results, number dropped)."""
    allow = [d.removeprefix("www.") for d in settings.web_allowed_domain_list]
    kept, seen = [], set()
    for r in results:
        scheme = urlparse(r.url).scheme.lower()
        host = host_of(r.url)
        if scheme not in ("http", "https") or not host or r.url in seen:
            continue
        if allow and not (_allowed(host, allow) or (host.startswith("google.") and _merchant_allowed(r.merchant, allow))):
            continue
        seen.add(r.url)
        kept.append(r)
    return kept, len(results) - len(kept)
