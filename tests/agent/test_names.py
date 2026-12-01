"""Names go back to the shopper: masked for every external service (LLMs, web search) and the local logs, restored
in the reply. Placeholders are numbered per session so two children never share one."""
from voice_commerce.agent.guardrails.proofagent import GuardCheck, PiiSpan
from voice_commerce.agent.nodes._common import restore_names
from voice_commerce.agent.nodes.guard import guard_node


def _guard(fake_guard, text, spans, pii_map=None):
    fake_guard({"check_user_message": GuardCheck("ALLOW_MASKED", "m", tuple(spans))})
    import voice_commerce.agent.nodes.guard as g
    orig = g.judge_spans
    g.judge_spans = lambda text, spans: ({s.index: "real_person_or_address" for s in spans}, [])
    try:
        return guard_node({"transcript": text, "trace": [], "safety": [], "pii_map": pii_map or {}})
    finally:
        g.judge_spans = orig


def test_names_are_numbered_per_session(fake_guard):
    first = _guard(fake_guard, "My kid Tom is 14", [PiiSpan(1, 7, 10, "[PERSON:FIRST_NAME#1]", "person_or_place")])
    assert first["masked"] == "My kid [PERSON:FIRST_NAME#1] is 14" and first["pii_map"] == {"[PERSON:FIRST_NAME#1]": "Tom"}
    second = _guard(fake_guard, "Now Leo, and Tom again", [PiiSpan(1, 4, 7, "[PERSON:FIRST_NAME#1]", "person_or_place"),
                                                           PiiSpan(2, 13, 16, "[PERSON:FIRST_NAME#2]", "person_or_place")], first["pii_map"])
    assert second["masked"] == "Now [PERSON:FIRST_NAME#2], and [PERSON:FIRST_NAME#1] again"
    assert second["pii_map"] == {"[PERSON:FIRST_NAME#2]": "Leo"}


def test_restore_names_and_unknown_placeholders():
    m = {"[PERSON:FIRST_NAME#1]": "Tom"}
    assert restore_names("How old is [PERSON:FIRST_NAME#1]?", m) == "How old is Tom?"
    assert restore_names("A gift for [PERSON:FIRST_NAME#3] [PERSON:LAST_NAME#3].", m) == "A gift for your child."
    assert restore_names("No names.", m) == "No names."


def test_reply_shows_the_name_but_the_log_does_not(fake_llm, fake_guard, monkeypatch, tmp_path):
    from voice_commerce.agent.nodes import finalize
    written = []
    monkeypatch.setattr(finalize, "write_run", lambda r: written.append(r))
    st = {"run_id": "r1", "session_id": "s", "started_at": 0.0, "final_kind": "clarify", "answer_text": "How old is [PERSON:FIRST_NAME#1]?",
          "masked": "a reward for my kid [PERSON:FIRST_NAME#1]", "trace": [], "pii_map": {"[PERSON:FIRST_NAME#1]": "Tom"}}
    out = finalize.finalize_node(st)
    assert out["result"]["answer_text"] == "How old is Tom?" and out["result"]["spoken_summary"] == "How old is Tom?"
    assert written[0].answer_text == "How old is [PERSON:FIRST_NAME#1]?" and "Tom" not in out["history"][0]["assistant"]
