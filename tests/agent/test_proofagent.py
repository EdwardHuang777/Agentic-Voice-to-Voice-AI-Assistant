"""ProofAgent Nano client: response parsing, failure handling, mock mode (no network)."""
import dataclasses

from voice_commerce.agent.guardrails import proofagent
from voice_commerce.agent.guardrails.proofagent import GuardCheck, ProofAgentClient, parse_check

BODY = {"action": "ALLOW_MASKED", "reason": "Masked and allowed.", "result": {"findings": [
    {"kind": "span", "action": "MASK", "start": 19, "end": 23, "placeholder": "[PERSON:FIRST_NAME#1]", "family": "PERSON"},
    {"kind": "span", "action": "MASK", "start": 30, "end": 40, "placeholder": "[ADDRESS_LOCATION:STREET#1]", "family": "ADDRESS_LOCATION"},
    {"kind": "span", "action": "MASK", "start": 43, "end": 61, "placeholder": "[CONTACT:EMAIL#1]", "family": "CONTACT"},
    {"kind": "span", "action": "FLAG", "start": 62, "end": 70, "placeholder": "[LOCATION_COARSE:CITY#1]", "family": "LOCATION_COARSE"},
    {"kind": "risk", "action": "FLAG"}]}}


def test_parse_spans_splits_person_and_place_from_contact():
    g = parse_check(BODY)
    assert g.action == "ALLOW_MASKED" and g.reason == "Masked and allowed."
    assert [(s.index, s.kind) for s in g.spans] == [(1, "person_or_place"), (2, "person_or_place"), (3, "contact")]
    assert g.spans[2].placeholder == "[CONTACT:EMAIL#1]" and (g.spans[0].start, g.spans[0].end) == (19, 23)


def test_unknown_action_is_needs_review():
    assert parse_check({"action": "SOMETHING_NEW", "reason": "x"}).action == "NEEDS_REVIEW"


def test_failure_is_needs_review_without_secrets(monkeypatch):
    monkeypatch.setattr(proofagent, "settings", dataclasses.replace(proofagent.settings, proofagent_api_key="pa_nano_secretvalue123"))
    g = ProofAgentClient(mock=False)._from_exception(RuntimeError("401 for key pa_nano_secretvalue123"))
    assert g.action == "NEEDS_REVIEW" and "pa_nano_secretvalue123" not in g.reason


def test_missing_key_is_needs_review(monkeypatch):
    monkeypatch.setattr(proofagent, "settings", dataclasses.replace(proofagent.settings, proofagent_api_key=""))
    assert ProofAgentClient(mock=False).check("check_user_message", "hi").action == "NEEDS_REVIEW"


def test_mock_mode_allows():
    assert ProofAgentClient(mock=True).check("check_user_message", "hi") == GuardCheck("ALLOW", "mock")
