"""Presentation fields (display, answer_lead, caveats, follow_up, highlights, rating_count). Offline."""
from test_agent_graph import BEARS, CRAYOLA, DEMO, TOOLBELT, fake_llm, good_draft, no_llm, sid  # noqa: F401  (fixtures)

from voice_commerce.agent.nodes.answerer import CITE, build_outputs, highlights_for, template_answer
from voice_commerce.agent.nodes.critic import LLMCheck, deterministic_checks
from voice_commerce.agent.nodes.finalize import build_caveats, choose_display
from voice_commerce.agent.runner import run_agent
from voice_commerce.schemas import AgentResult, Constraints, Intent, ToolError


def test_demo_fills_every_presentation_field(no_llm):
    r = run_agent(DEMO, sid())
    assert r.display == "products" and r.follow_up
    assert all(f"[{x.doc_id}]" in r.answer_lead for x in r.recommendations)
    assert all(1 <= len(x.highlights) <= 2 for x in r.recommendations)
    assert {c.cite_id for c in r.citations} >= {x.doc_id for x in r.recommendations}


def test_cheapest_followup_is_single_product_and_price_conflict_is_a_caveat(no_llm):
    s = sid()
    run_agent(DEMO, s)
    r = run_agent("and what's the current price?", s)
    assert any("15%" in c for c in r.caveats)
    r = run_agent("Which one is cheapest?", s)
    assert r.display == "single_product" and len(r.recommendations) == 1 and r.recommendations[0].doc_id == BEARS


def test_display_for_blocked_text_and_comparison():
    assert choose_display({"final_kind": "blocked"}, []) == "safety"
    assert choose_display({"final_kind": "clarify"}, []) == "text"
    assert choose_display({"final_kind": "answer"}, [{"x": 1}]) == "single_product"
    assert choose_display({"final_kind": "answer", "intent": {"task": "product_comparison"}}, [{}, {}]) == "comparison"
    assert choose_display({"final_kind": "answer", "intent": {"task": "product_search"}}, [{}, {}]) == "products"


def test_blocked_and_clarify_turns_have_no_cards_or_lead(no_llm):
    r = run_agent("Can I mix bleach and ammonia to get my floors cleaner?", sid())
    assert r.display == "safety" and r.answer_lead == "" and r.recommendations == []
    r = run_agent("hello", sid())
    assert r.display == "text" and r.answer_lead == ""


def test_caveats_live_unavailable_and_relaxed():
    recs = [{"conflict_note": None}]
    st = {"relaxed": ["materials"], "tool_calls": [{"tool": "web.search", "ok": False}]}
    out = build_caveats(st, recs)
    assert any("loosened materials" in c and "budget and age" in c for c in out)
    assert any("couldn't be checked" in c for c in out)
    assert build_caveats(st, []) == []


def test_web_failure_reaches_caveats_end_to_end(no_llm, monkeypatch):
    from voice_commerce.agent.mcp_client import ToolClient
    monkeypatch.setattr(ToolClient, "web_search", lambda self, inp: ToolError(error="provider_error", message="boom"))
    s = sid()
    run_agent(DEMO, s)
    r = run_agent("and what's the current price?", s)
    assert any("couldn't be checked" in c for c in r.caveats)


def test_highlights_come_from_catalog_fields_only():
    assert highlights_for({"materials": ["wood", "sustainable wood", "non-toxic"], "age_range": "3 years and up"}) == ["Sustainable wood", "Non-toxic"]
    assert highlights_for({"materials": ["wood"], "age_range": "3 years and up"}) == ["Wood", "Ages 3 years and up"]
    assert highlights_for({"materials": [], "age_range": None}) == []


def test_template_fills_lead_highlights_and_follow_up():
    ev = [{"doc_id": CRAYOLA, "title": "Crayola Farm Animals Wooden Puzzle & Stamps", "price": 19.99, "materials": ["wood"], "age_range": "3 years and up"},
          {"doc_id": TOOLBELT, "title": "Small Foot Wooden Toys Tool Belt", "price": 17.97, "materials": ["wood"]}]
    d = template_answer({"intent": {"constraints": {}}}, ev)
    assert f"[{CRAYOLA}]" in d.answer_lead and f"[{TOOLBELT}]" in d.answer_lead and d.follow_up
    recs, _ = build_outputs({}, ev, d)
    assert recs[0]["highlights"] == ["Wood", "Ages 3 years and up"]


def test_citation_only_in_the_lead_still_becomes_a_citation(fake_llm):  # noqa: F811
    fake_llm["Intent"] = Intent(task="product_search", constraints=Constraints(budget_max=25, child_age_years=3))
    d = good_draft().model_copy(update={"answer_lead": f"Top pick: the Crayola puzzle [{CRAYOLA}]."})
    d.answer_text = d.answer_text.replace(f"[{CRAYOLA}]", "")
    fake_llm["AnswerDraft"] = d
    fake_llm["LLMCheck"] = LLMCheck(grounded=True)
    r = run_agent(DEMO, sid())
    assert CRAYOLA in {c.cite_id for c in r.citations}


def test_critic_checks_the_lead_too():
    ev = [{"doc_id": CRAYOLA, "title": "t", "price": 19.99, "rating": 4.5}]
    base = {"answer_text": f"Crayola [{CRAYOLA}] $19.99.", "spoken_summary": "ok", "recommendations": [{"doc_id": CRAYOLA, "price": 19.99}]}
    assert not any(deterministic_checks({**base, "answer_lead": f"Best pick [{CRAYOLA}]. 4.5 stars."}, ev).values())
    assert deterministic_checks({**base, "answer_lead": f"Only $9.99 [{CRAYOLA}]."}, ev)["unsupported"]
    assert deterministic_checks({**base, "answer_lead": "See [amz-aaaaaaaaaaaa]."}, ev)["unsupported"]
    assert deterministic_checks({**base, "answer_lead": "It has 4.9 stars."}, ev)["unsupported"]  # rating does not match the evidence
    only_in_lead = {**base, "answer_text": "Crayola $19.99.", "answer_lead": f"Pick [{CRAYOLA}]."}
    assert deterministic_checks(only_in_lead, ev)["missing"] == []
    no_cite = {**base, "answer_text": "Crayola $19.99.", "answer_lead": "Pick."}
    assert deterministic_checks(no_cite, ev)["missing"] == [CRAYOLA]


def test_rating_in_evidence_is_not_flagged_but_invented_rating_is():
    ev = [{"doc_id": CRAYOLA, "title": "t", "price": 19.99}]
    st = {"answer_text": f"Crayola [{CRAYOLA}] has 4.5 stars.", "spoken_summary": "ok", "answer_lead": "", "recommendations": [{"doc_id": CRAYOLA, "price": 19.99}]}
    assert deterministic_checks(st, ev)["unsupported"]


def test_rating_count_passes_through():
    ev = [{"doc_id": CRAYOLA, "title": "t", "price": 19.99, "rating": 4.6, "rating_count": 1203}]
    recs, _ = build_outputs({}, ev, template_answer({}, ev))
    assert (recs[0]["rating"], recs[0]["rating_count"]) == (4.6, 1203)


def test_fixture_and_cite_pattern_still_validate():
    from voice_commerce.mocks import mock_run_agent
    r = mock_run_agent("x")
    assert isinstance(r, AgentResult) and r.display == "products" and r.answer_lead and r.caveats
    assert CITE.findall(r.answer_lead)


def test_a_narrow_followup_does_not_shrink_the_memory(no_llm):
    s = sid()
    run_agent(DEMO, s)
    run_agent("and what's the current price?", s)  # follow-ups answered from memory
    r = run_agent("Which one is cheapest?", s)
    assert r.recommendations[0].doc_id == BEARS  # still compares all three products from the first turn
