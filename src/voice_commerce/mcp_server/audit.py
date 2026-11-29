"""Request/response audit log for both tools. Owner: B (EdwardHuang777).

INSTRUCTION.md §4: "Log tool requests, responses, timestamps, and sources." One JSON line per call in
`logs/mcp_tool_calls.jsonl` (via logging_utils.append_jsonl, which adds `ts` and redacts secret-looking keys):

    {ts, request_id, tool, args, ok, cached, provider, latency_ms, result_count, sources, response, error}

`response` is a compact view of every result (rag: doc_id/title/price/score; web: url/title/price/availability),
enough to audit what the agent was shown without storing full snippets. Failed calls log `error` as the ToolError.
"""
from __future__ import annotations

from typing import Any

from voice_commerce.logging_utils import append_jsonl
from voice_commerce.schemas import RagSearchOutput, ToolError, WebSearchOutput


def compact_response(out: RagSearchOutput | WebSearchOutput) -> list[dict[str, Any]]:
    if isinstance(out, RagSearchOutput):
        return [{"doc_id": h.doc_id, "title": h.title[:120], "price": h.price, "score": round(h.score, 4)}
                for h in out.results]
    return [{"url": r.url, "title": r.title[:120], "price": r.price, "availability": r.availability}
            for r in out.results]


def sources_of(out: RagSearchOutput | WebSearchOutput) -> list[str]:
    if isinstance(out, RagSearchOutput):
        return [h.doc_id for h in out.results]
    return [r.url for r in out.results]


def log_call(
    *,
    request_id: str,
    tool: str,
    args: dict[str, Any],
    latency_ms: float,
    provider: str,
    out: RagSearchOutput | WebSearchOutput | None = None,
    error: ToolError | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    record: dict[str, Any] = {
        "request_id": request_id,
        "tool": tool,
        "args": args,
        "ok": error is None,
        "cached": bool(getattr(out, "cached", False)),
        "provider": provider,
        "latency_ms": round(latency_ms, 1),
        "result_count": len(out.results) if out is not None else 0,
        "sources": sources_of(out) if out is not None else [],
        "response": compact_response(out) if out is not None else [],
        "error": error.model_dump(mode="json") if error is not None else None,
    }
    if extra:
        record.update(extra)
    append_jsonl("mcp_tool_calls", record)
