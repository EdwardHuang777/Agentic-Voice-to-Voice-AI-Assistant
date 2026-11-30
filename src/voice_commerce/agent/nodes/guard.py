"""input_guard node: deterministic rules, then ProofAgent, then masking. Owner: C (Leo37257).

1. Deterministic rules (`policies.check_input_rules`: injection, secrets, self-harm, child emergency, chemical
   mixing, weapons) block first, without spending a ProofAgent call.
2. ProofAgent `check_user_message`: BLOCK or NEEDS_REVIEW (its verdict; no human reviews it) ends the turn with the
   safe reply; UNAVAILABLE (timeout, network, quota) ends the turn with "please try again".
3. Personal data, by position from ProofAgent's spans: contact data (email, phone, card, ...) is always masked;
   names and addresses go to the PII judge (one LLM call, prompts/pii_judge.md), because many are brands or
   characters ("Melissa & Doug", "Daniel Tiger"). Unsure, or a failed judge call, masks the span.
4. The PII regex masks anything ProofAgent missed.

Only `masked` leaves this node: the router and every later node, the logs and the memory see masked text.
"""
from __future__ import annotations

import json
import time
from collections.abc import Sequence

from voice_commerce.agent import replies
from voice_commerce.agent.guardrails import policies
from voice_commerce.agent.guardrails.audit import log_decision
from voice_commerce.agent.guardrails.proofagent import PiiSpan, get_proofagent
from voice_commerce.agent.nodes._common import add_prompts, system_prompt, trace
from voice_commerce.llm import provider
from voice_commerce.logging_utils import get_logger
from voice_commerce.schemas import PiiJudge, SafetyDecision

log = get_logger(__name__)


def mask_spans(text: str, spans: Sequence[PiiSpan], keep: set[int]) -> str:
    """Replace every span not in `keep` with its placeholder, by position (right to left)."""
    out = text
    for s in sorted(spans, key=lambda s: s.start, reverse=True):
        if s.index not in keep and 0 <= s.start < s.end <= len(out):
            out = out[: s.start] + s.placeholder + out[s.end:]
    return out


def session_placeholders(text: str, spans: Sequence[PiiSpan], keep: set[int], pii_map: dict[str, str]) -> tuple[list[PiiSpan], dict[str, str]]:
    """Renumber ProofAgent's per-message placeholders for the whole session: the same name keeps its placeholder,
    a new one gets the next number of its kind ("[PERSON:FIRST_NAME#2]"). Returns the spans and the new map entries."""
    by_name = {v: k for k, v in pii_map.items()}
    new: dict[str, str] = {}
    out = []
    for s in spans:
        original = text[s.start:s.end]
        if s.index in keep or not (0 <= s.start < s.end <= len(text)):
            out.append(s)
            continue
        ph = by_name.get(original)
        if ph is None:
            prefix = s.placeholder.split("#", 1)[0]
            n = 1 + sum(k.startswith(prefix + "#") for k in (*pii_map, *new))
            ph = f"{prefix}#{n}]"
            new[ph], by_name[original] = original, ph
        out.append(PiiSpan(index=s.index, start=s.start, end=s.end, placeholder=ph, kind=s.kind))
    return out, new


def judge_spans(text: str, spans: Sequence[PiiSpan]) -> tuple[dict[int, str], list[str]]:
    """{span index: verdict} from the PII judge, and the prompt ids used. Raises when the LLM call fails."""
    prompt, ids = system_prompt("pii_judge")
    listed = [{"span": s.index, "text": text[s.start:s.end]} for s in spans]
    user = f"<message>\n{text}\n</message>\n<spans>\n{json.dumps(listed, ensure_ascii=False)}\n</spans>"
    out = provider.structured(PiiJudge, prompt, user, "fast", node="pii_judge", prompt_id=ids[-1])
    return {j.span: j.verdict for j in out.judgements}, ids


def _decision(**kw) -> dict:
    d = SafetyDecision(stage="input", **kw)
    log_decision(d)
    return d.model_dump(mode="json")


def guard_node(state: dict) -> dict:
    t0 = time.perf_counter()
    text = state["transcript"]
    safety = list(state.get("safety", []))
    tr = list(state.get("trace", []))

    rule = policies.check_input_rules(text)
    if rule:
        log_decision(rule)
        safety.append(rule.model_dump(mode="json"))
        return {"final_kind": "blocked", "answer_text": rule.safe_reply or replies.SAFE_REPLY, "masked": replies.WITHHELD,
                "safety": safety, "guard": {"action": "block", "by": "rules"},
                "trace": trace({"trace": tr}, "input_guard", t0, f"block ({rule.category}: {rule.reason})", by="rules")}

    check = get_proofagent().check("check_user_message", text)
    if check.action in ("BLOCK", "NEEDS_REVIEW"):
        safety.append(_decision(action="block", category="proofagent", reason=check.reason, safe_reply=replies.SAFE_REPLY,
                                provider="proofagent_nano"))
        masked = policies.mask_pii(mask_spans(text, check.spans, keep=set()))   # no judge on a block: mask every span
        return {"final_kind": "blocked", "answer_text": replies.SAFE_REPLY, "masked": masked, "safety": safety,
                "guard": {"action": "block", "by": "proofagent"},
                "trace": trace({"trace": tr}, "input_guard", t0, f"block (ProofAgent: {check.reason[:120]})", by="proofagent")}
    if check.action == "UNAVAILABLE":
        safety.append(_decision(action="caution", category="guardrail_unavailable", reason=check.reason, provider="proofagent_nano"))
        return {"final_kind": "guard_unavailable", "answer_text": replies.GUARD_UNAVAILABLE, "masked": replies.WITHHELD,
                "safety": safety, "guard": {"action": "unavailable"},
                "trace": trace({"trace": tr}, "input_guard", t0, "ProofAgent unavailable: turn rejected", reason=check.reason)}

    judged = [s for s in check.spans if s.kind == "person_or_place"]
    ages = {s.index for s in check.spans if s.kind == "age"}   # a child's age is what the shopper is shopping by
    keep: set[int] = set(ages)
    ids: list[str] = []
    if judged:
        tj = time.perf_counter()
        try:
            verdicts, ids = judge_spans(text, judged)
            judged_ids = {s.index for s in judged}
            keep = ages | {i for i, v in verdicts.items() if v == "product_brand_or_character" and i in judged_ids}   # never a contact span
            tr = trace({"trace": tr}, "pii_judge", tj, f"{len(judged)} name/place span(s): kept {len(keep - ages)} as product names",
                       verdicts={str(k): v for k, v in verdicts.items()})
        except Exception as e:  # noqa: BLE001 - any judge failure masks every name
            log.warning("PII judge unavailable, masking every name: %s", e)
            tr = trace({"trace": tr}, "pii_judge", tj, "judge failed: every name and place masked", degraded=f"{e.__class__.__name__}")
    spans, new_names = session_placeholders(text, check.spans, keep, state.get("pii_map") or {})
    masked = policies.mask_pii(mask_spans(text, spans, keep))
    n_masked = len(check.spans) - len(keep)
    safety.append(_decision(action="caution" if n_masked else "allow", category="pii" if n_masked else None,
                            reason=f"{n_masked} span(s) masked" if n_masked else None, provider="proofagent_nano"))
    return {"masked": masked, "pii_map": new_names, "safety": safety, "guard": {"action": "allow", "masked_spans": n_masked},
            "prompts_used": add_prompts(state, ids),
            "trace": trace({"trace": tr}, "input_guard", t0, "allow" + (f"; {n_masked} personal-data span(s) masked" if n_masked else ""))}
