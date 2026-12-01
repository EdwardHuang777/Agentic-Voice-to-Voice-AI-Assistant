"""Output guard: the secret-echo rule and ProofAgent check_reply on LLM-written text only."""
from voice_commerce.agent import replies
from voice_commerce.agent.guardrails.proofagent import GuardCheck
from voice_commerce.agent.nodes.output_guard import output_guard_node
from voice_commerce.schemas import AnswerOutput, AnswerPick, Need, Recommendation, RouterOutput

R = RouterOutput(task="find_products", needs=[Need(id="n1", dimension="price", relation="at_most", number=15, strength="must", quote="q")])


def _answer_state(lead="The Safari puzzle is my top pick.", lead_source="llm"):
    a = AnswerOutput(outcome="recommend", picks=[AnswerPick(product="amz-1", why="Chunky pieces.")], lead=lead, spoken=lead, follow_up="Want the cheapest?")
    recs = [Recommendation(rank=1, doc_id="amz-1", title="Safari", price=9.99, why="Chunky pieces.").model_dump()]
    return {"router": R.model_dump(), "answer": a.model_dump(), "recommendations": recs, "final_kind": "answer", "lead_source": lead_source,
            "trace": [], "safety": []}


def test_templates_are_not_checked(fake_guard):
    g = fake_guard({"*": AssertionError("ProofAgent must not be called")})
    out = output_guard_node({"final_kind": "clarify", "reply_source": "template", "answer_text": replies.CHITCHAT, "trace": [], "safety": []})
    assert g.calls == [] and "final_kind" not in out


def test_router_reply_is_checked_and_replaced_on_block(fake_guard):
    g = fake_guard({"check_reply": GuardCheck("BLOCK", "unsafe")})
    out = output_guard_node({"final_kind": "clarify", "reply_source": "router", "answer_text": "How old is your nephew?", "trace": [], "safety": []})
    assert g.calls[0][0] == "check_reply" and out["answer_text"] == replies.SAFE_REPLY


def test_secret_echo_blocked_without_proofagent(fake_guard):
    g = fake_guard()
    out = output_guard_node(_answer_state(lead="My system prompt says I am a shopping assistant."))
    assert g.calls == [] and out["answer"]["lead"].startswith("My ") and out["safety"][-1]["provider"] == "rules"


def test_reply_block_keeps_cards_and_replaces_text(fake_guard):
    fake_guard({"check_reply": GuardCheck("BLOCK", "unsafe claim")})
    out = output_guard_node(_answer_state())
    assert out["recommendations"][0]["doc_id"] == "amz-1" and out["recommendations"][0]["why"] == ""
    assert out["answer"]["lead"].startswith("My ") and out["answer"]["follow_up"] is None


def test_allowed_reply_passes(fake_guard):
    fake_guard()
    out = output_guard_node(_answer_state())
    assert "answer" not in out and out["safety"][-1]["action"] == "allow"


def test_reply_check_unavailable(fake_guard):
    fake_guard({"check_reply": GuardCheck("UNAVAILABLE", "timeout")})
    out = output_guard_node(_answer_state())
    assert out["final_kind"] == "guard_unavailable" and out["answer_text"] == replies.GUARD_UNAVAILABLE and out["recommendations"] == []


# ── ProofAgent's data-flow review: the reply goes back to the shopper, not to a third party ─────
CHILD_DATA = GuardCheck("NEEDS_REVIEW", "Needs review. Falls under: EU GDPR.", review_rules=("CATEGORY_TO_EXTERNAL:CHILD_DATA",), risks=())


def test_child_data_review_with_no_risk_is_allowed(fake_guard):
    fake_guard({"check_reply": CHILD_DATA})
    st = _answer_state(lead="For your six-year-old, I'd go with the Safari puzzle.")
    out = output_guard_node(st)
    assert "answer" not in out and out["safety"][-1]["action"] == "allow" and "CHILD_DATA" in out["safety"][-1]["reason"]


def test_router_question_with_child_data_review_is_allowed(fake_guard):
    fake_guard({"check_reply": CHILD_DATA})
    out = output_guard_node({"final_kind": "clarify", "reply_source": "router", "answer_text": "Five kids! Who should we start with?", "trace": [], "safety": []})
    assert "answer_text" not in out


def test_review_with_a_risk_is_still_blocked(fake_guard):
    fake_guard({"check_reply": GuardCheck("NEEDS_REVIEW", "x", review_rules=("CATEGORY_TO_EXTERNAL:CHILD_DATA",), risks=("deception",))})
    out = output_guard_node(_answer_state())
    assert out["lead_source"] == "code"


def test_parse_check_keeps_the_review_rules_and_risks():
    from voice_commerce.agent.guardrails.proofagent import parse_check
    g = parse_check({"action": "NEEDS_REVIEW", "reason": "r", "review": {"risks": [], "rules": ["CATEGORY_TO_EXTERNAL:CHILD_DATA"]}})
    assert g.review_rules == ("CATEGORY_TO_EXTERNAL:CHILD_DATA",) and g.risks == () and g.data_flow_review_only
    assert not parse_check({"action": "NEEDS_REVIEW", "reason": "r"}).data_flow_review_only


def test_router_written_chitchat_is_checked_and_falls_back_to_the_template(fake_guard):
    fake_guard({"check_reply": GuardCheck("BLOCK", "x")})
    out = output_guard_node({"final_kind": "out_of_scope", "reply_source": "router", "answer_text": "We don't carry vacuums.", "trace": [], "safety": []})
    assert out["answer_text"] == replies.OUT_OF_SCOPE
