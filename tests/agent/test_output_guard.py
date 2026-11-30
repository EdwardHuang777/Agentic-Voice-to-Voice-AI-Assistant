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
    assert g.calls == [] and out["answer"]["lead"].startswith("Here is") and out["safety"][-1]["provider"] == "rules"


def test_reply_block_keeps_cards_and_replaces_text(fake_guard):
    fake_guard({"check_reply": GuardCheck("BLOCK", "unsafe claim")})
    out = output_guard_node(_answer_state())
    assert out["recommendations"][0]["doc_id"] == "amz-1" and out["recommendations"][0]["why"] == ""
    assert out["answer"]["lead"].startswith("Here is") and out["answer"]["follow_up"] is None


def test_allowed_reply_passes(fake_guard):
    fake_guard()
    out = output_guard_node(_answer_state())
    assert "answer" not in out and out["safety"][-1]["action"] == "allow"


def test_reply_check_unavailable(fake_guard):
    fake_guard({"check_reply": GuardCheck("NEEDS_REVIEW", "timeout")})
    out = output_guard_node(_answer_state())
    assert out["final_kind"] == "guard_unavailable" and out["answer_text"] == replies.GUARD_UNAVAILABLE and out["recommendations"] == []
