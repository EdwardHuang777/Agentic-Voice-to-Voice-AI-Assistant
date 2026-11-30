"""ProofAgent Nano guardrail over MCP (https://nano.proofagent.ai/mcp). Owner: C (Leo37257, internal to the agent).

Our code calls the checks at fixed checkpoints (ProofAgent's docs: a model that is only told to call them can be
talked out of it):

    check_user_message   the user's message, before the router
    check_tool_result    a web.search result, before the retriever uses it
    check_reply          LLM-written text, before the user sees it

    get_proofagent().check(tool, text) -> GuardCheck(action, reason, spans)

One MCP session per process, kept open on a private event-loop thread (connecting costs about 1.2 s; a check
about 0.2-0.9 s). Any failure (no key, timeout, protocol error, quota) is UNAVAILABLE, never an allow, and its
reason never contains the key. NEEDS_REVIEW is ProofAgent's own verdict (it answered, and flagged the text); with no
human reviewer, callers treat it like BLOCK. An unknown action is NEEDS_REVIEW. TOOLS_MOCK=1 allows everything (offline tests).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import threading
from dataclasses import dataclass
from typing import Literal

from voice_commerce.config import settings
from voice_commerce.logging_utils import get_logger

log = get_logger(__name__)

Action = Literal["ALLOW", "ALLOW_MASKED", "NEEDS_REVIEW", "BLOCK", "UNAVAILABLE"]   # UNAVAILABLE: ours, not ProofAgent's
CheckTool = Literal["check_user_message", "check_tool_result", "check_reply"]
ACTIONS = ("ALLOW", "ALLOW_MASKED", "NEEDS_REVIEW", "BLOCK")
# ProofAgent `family` codes of personal data that can also be part of a product, brand or character name
# ("Melissa & Doug", "Daniel Tiger", "Sesame Street"): these go to the PII judge. Others (CONTACT, PAYMENT_CARD,
# ID numbers, ...) are always masked.
PERSON_OR_PLACE_FAMILIES = frozenset({"PERSON", "ADDRESS_LOCATION"})
TIMEOUT_S = 15.0


@dataclass(frozen=True)
class PiiSpan:
    index: int                     # 1-based position among the masked spans of this check
    start: int
    end: int
    placeholder: str
    kind: Literal["contact", "person_or_place", "age"]   # age: kept (shopping data, not identifying on its own)


@dataclass(frozen=True)
class GuardCheck:
    action: Action
    reason: str
    spans: tuple[PiiSpan, ...] = ()
    review_rules: tuple[str, ...] = ()   # review.rules on NEEDS_REVIEW, e.g. "CATEGORY_TO_EXTERNAL:CHILD_DATA"
    risks: tuple[str, ...] = ()          # review.risks: what ProofAgent actually found wrong

    @property
    def data_flow_review_only(self) -> bool:
        """NEEDS_REVIEW only because a data category (child data, ...) would go to an external destination, with no
        risk found. ProofAgent assumes the text goes to an external tool; a reply goes back to the shopper."""
        return (self.action == "NEEDS_REVIEW" and not self.risks and bool(self.review_rules)
                and all(r.startswith("CATEGORY_TO_EXTERNAL:") for r in self.review_rules))


def parse_check(body: dict) -> GuardCheck:
    """A check_* tool result -> GuardCheck. Only spans ProofAgent masks are kept; an unknown action is NEEDS_REVIEW."""
    action = body.get("action") if body.get("action") in ACTIONS else "NEEDS_REVIEW"
    findings = ((body.get("result") or {}).get("findings")) or []
    spans, i = [], 0
    for f in findings:
        if f.get("kind") != "span" or f.get("action") != "MASK":
            continue
        i += 1
        placeholder = str(f.get("placeholder") or "")
        if f.get("family") == "PERSONAL_DATE" and placeholder.startswith("[PERSONAL_DATE:AGE"):
            kind = "age"                    # "14 years old"; a date of birth stays personal data
        elif f.get("family") in PERSON_OR_PLACE_FAMILIES:
            kind = "person_or_place"
        else:
            kind = "contact"
        spans.append(PiiSpan(index=i, start=int(f["start"]), end=int(f["end"]),
                             placeholder=str(f.get("placeholder") or "[REDACTED]"), kind=kind))
    review = body.get("review") if isinstance(body.get("review"), dict) else {}
    return GuardCheck(action=action, reason=str(body.get("reason") or ""), spans=tuple(spans),
                      review_rules=tuple(str(r) for r in review.get("rules") or []), risks=tuple(str(r) for r in review.get("risks") or []))


class _LoopThread:
    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True, name="proofagent-loop").start()

    def run(self, coro, timeout: float):
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            return fut.result(timeout)
        except BaseException:
            fut.cancel()                  # a stalled call must not keep the connect lock for the next check
            raise


class ProofAgentClient:
    def __init__(self, mock: bool | None = None):
        self.mock = settings.tools_mock if mock is None else mock
        self._loop: _LoopThread | None = None
        self._session = None
        self._stack = None
        self._open_lock: asyncio.Lock | None = None   # created on the loop thread; one connect at a time
        self._lock = threading.Lock()

    def _from_exception(self, e: Exception) -> GuardCheck:
        msg = str(e) or e.__class__.__name__
        key = settings.proofagent_api_key
        if key:
            msg = msg.replace(key, "[key]")
        return GuardCheck("UNAVAILABLE", f"ProofAgent unavailable: {msg}"[:300])

    async def _open(self):
        from contextlib import AsyncExitStack

        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        stack = AsyncExitStack()
        try:
            read, write, _ = await stack.enter_async_context(streamablehttp_client(
                settings.proofagent_mcp_url, headers={"Authorization": f"Bearer {settings.proofagent_api_key}"}))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
        except BaseException:
            with contextlib.suppress(BaseException):
                await stack.aclose()
            raise
        self._stack, self._session = stack, session

    async def _reset(self) -> None:
        """Forget a broken session and close its connection; the next check reconnects."""
        stack, self._stack, self._session = self._stack, None, None
        if stack is not None:
            with contextlib.suppress(BaseException):
                await stack.aclose()

    async def _call(self, tool: str, text: str) -> dict:
        if self._open_lock is None:
            self._open_lock = asyncio.Lock()
        async with self._open_lock:
            if self._session is None:
                await asyncio.wait_for(self._open(), TIMEOUT_S)
        try:
            res = await asyncio.wait_for(self._session.call_tool(tool, {"text": text}), TIMEOUT_S)
        except BaseException:
            await self._reset()
            raise
        if res.structuredContent:
            return res.structuredContent
        return json.loads(" ".join(getattr(c, "text", "") for c in res.content or []) or "{}")

    def check(self, tool: CheckTool, text: str) -> GuardCheck:
        if self.mock:
            return GuardCheck("ALLOW", "mock")
        if not settings.proofagent_api_key:
            return GuardCheck("UNAVAILABLE", "ProofAgent unavailable: PROOFAGENT_API_KEY is not set")
        with self._lock:
            if self._loop is None:
                self._loop = _LoopThread()
        try:
            return parse_check(self._loop.run(self._call(tool, text), TIMEOUT_S))
        except Exception as e:  # noqa: BLE001 - timeout, network, protocol, quota: never an allow
            log.warning("ProofAgent %s failed: %s", tool, self._from_exception(e).reason)
            return self._from_exception(e)


_CLIENT: ProofAgentClient | None = None
_CLIENT_LOCK = threading.Lock()


def get_proofagent() -> ProofAgentClient:
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is None:
            _CLIENT = ProofAgentClient()
        return _CLIENT
