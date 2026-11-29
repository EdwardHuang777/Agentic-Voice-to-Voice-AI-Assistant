"""What each MCP tool does, independent of the MCP transport. Owner: B (EdwardHuang777).

    run_rag_search(inp) -> RagSearchOutput        policy -> rate limit -> A's search_products -> audit log
    run_web_search(inp) -> WebSearchOutput        policy -> cache -> rate limit -> provider -> filter -> cache -> audit log

Both raise ToolFailure (never anything else) so the server can report `isError: true` with a typed ToolError.
They are synchronous and thread-safe; server.py runs them on worker threads so a slow upstream API never blocks
other clients (the UI and ProofAgent can call at the same time).
"""
from __future__ import annotations

import time
import uuid
from functools import cache

from voice_commerce.config import settings
from voice_commerce.logging_utils import get_logger
from voice_commerce.mcp_server import web_search as providers
from voice_commerce.mcp_server.audit import log_call
from voice_commerce.mcp_server.cache import TTLCache, normalize_query
from voice_commerce.mcp_server.errors import ToolFailure
from voice_commerce.mcp_server.policy import check_query, filter_results
from voice_commerce.mcp_server.rate_limit import TokenBucket
from voice_commerce.retrieval.search import search_products
from voice_commerce.schemas import RagSearchInput, RagSearchOutput, WebSearchInput, WebSearchOutput

log = get_logger(__name__)


@cache
def web_cache() -> TTLCache[WebSearchOutput]:
    return TTLCache(ttl_s=settings.web_cache_ttl_s)


@cache
def limiter(tool: str) -> TokenBucket:
    per_min = settings.web_rate_limit_per_min if tool == "web.search" else settings.rag_rate_limit_per_min
    return TokenBucket(per_min)


def _take_token(tool: str) -> None:
    ok, retry_after = limiter(tool).try_acquire()
    if not ok:
        raise ToolFailure("rate_limited", f"{tool} rate limit reached; retry in {retry_after:g} s", retry_after_s=retry_after)


def reset_state() -> None:
    """Forget cached results and refill rate limits (tests; settings changes)."""
    web_cache.cache_clear()
    limiter.cache_clear()


def run_rag_search(inp: RagSearchInput) -> RagSearchOutput:
    request_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()
    args = inp.model_dump(mode="json", exclude_none=True)
    try:
        query = check_query(inp.query)
        _take_token("rag.search")
        try:
            out = search_products(inp.model_copy(update={"query": query}))
        except Exception as e:  # anything inside the catalog search becomes a typed tool error
            log.exception("rag.search failed")
            raise ToolFailure("provider_error", f"catalog search failed: {type(e).__name__}: {e}"[:300]) from None
        latency = (time.perf_counter() - started) * 1000
        out = out.model_copy(update={"latency_ms": round(latency, 1)})
        log_call(request_id=request_id, tool="rag.search", args=args, latency_ms=latency, provider="catalog", out=out,
                 extra={"total_candidates": out.total_candidates})
        return out
    except ToolFailure as f:
        log_call(request_id=request_id, tool="rag.search", args=args, provider="catalog",
                 latency_ms=(time.perf_counter() - started) * 1000, error=f.tool_error)
        raise


def run_web_search(inp: WebSearchInput) -> WebSearchOutput:
    request_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()
    args = inp.model_dump(mode="json")
    provider = settings.web_search_provider
    try:
        query = check_query(inp.query)
        key = (provider, inp.mode, normalize_query(query), inp.max_results, settings.web_allowed_domains)
        hit = web_cache().get(key)
        if hit is not None:
            latency = (time.perf_counter() - started) * 1000
            out = hit.model_copy(update={"query": inp.query, "cached": True, "latency_ms": round(latency, 1)})
            log_call(request_id=request_id, tool="web.search", args=args, latency_ms=latency, provider=provider, out=out)
            return out
        _take_token("web.search")
        try:
            raw = providers.fetch(inp.model_copy(update={"query": query}))
        except ToolFailure:
            raise
        except Exception as e:  # a provider bug must still come back as a typed tool error
            log.exception("web.search provider failed")
            raise ToolFailure("provider_error", f"web search failed: {type(e).__name__}: {e}"[:300]) from None
        kept, dropped = filter_results(raw.results)
        latency = (time.perf_counter() - started) * 1000
        out = raw.model_copy(update={"query": inp.query, "results": kept, "cached": False, "latency_ms": round(latency, 1)})
        web_cache().put(key, out)
        log_call(request_id=request_id, tool="web.search", args=args, latency_ms=latency, provider=provider, out=out,
                 extra={"dropped_by_policy": dropped} if dropped else None)
        return out
    except ToolFailure as f:
        log_call(request_id=request_id, tool="web.search", args=args, provider=provider,
                 latency_ms=(time.perf_counter() - started) * 1000, error=f.tool_error)
        raise
