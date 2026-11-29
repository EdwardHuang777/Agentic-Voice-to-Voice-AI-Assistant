"""Regression tests for the audit D ran on Claude Haiku 5.5 (handoff D to C, items 2.1 to 2.8)."""
import dataclasses

from voice_commerce.agent.evidence import product_query
from voice_commerce.agent.nodes import answerer
from voice_commerce.agent.nodes.critic import really_unsupported
from voice_commerce.config import settings
from voice_commerce.llm import provider

_real_get_chat_model = provider.get_chat_model  # captured before the autouse fixture disables it


def _hit(doc_id, title, price=10.0, brand="Melissa & Doug", **kw):
    return {"doc_id": doc_id, "title": title, "brand": brand, "price": price, "age_range": "3 years and up", "materials": ["wood"], **kw}


def test_anthropic_models_get_thinking_disabled_and_openai_models_do_not(monkeypatch):
    seen = {}
    import langchain.chat_models as cm

    monkeypatch.setattr(cm, "init_chat_model", lambda model, **kw: seen.update(model=model, **kw))

    def configure(model, thinking="disabled"):
        seen.clear()
        monkeypatch.setattr(provider, "settings", dataclasses.replace(settings, llm_model=model, llm_model_fast="", llm_thinking=thinking))
        _real_get_chat_model("default")

    configure("anthropic:claude-haiku-5-5")
    assert seen["thinking"] == {"type": "disabled"}
    from pathlib import Path

    assert "LLM_MAX_TOKENS=8000" in (Path(__file__).resolve().parent.parent / ".env.example").read_text()  # the shipped default; a local .env may override
    configure("openai:gpt-5-mini")
    assert "thinking" not in seen
    configure("anthropic:claude-haiku-5-5", thinking="adaptive")
    assert "thinking" not in seen


def test_critic_ignores_claims_the_model_itself_called_supported():
    claims = ['"It has 4.3 stars from 173 Amazon ratings (2023)" — the rating is in the evidence, so this is supported; not unsupported',
              '"Another online listing from eBay shows $10.00 [W2]" is cited to W2, but W2 is in evidence, so this is supported',
              "The Safari puzzle is the most highly rated (rating 4.9 is highest, supported, no unsupported fact)"]
    assert really_unsupported(claims) == []


def test_critic_keeps_real_unsupported_claims():
    claims = ["It is certified lead-free: not in the evidence", "Made in Germany is unsupported", "Its price per piece is the lowest among the three options"]
    assert really_unsupported(claims) == claims


def test_rating_source_is_in_the_evidence_only_when_there_is_a_rating():
    state = {"display": {}}
    rows = answerer.evidence_blob(state, [_hit("amz-a1", "A", rating=4.6, rating_count=100), _hit("amz-b2", "B")])
    assert rows[0]["rating_source"] == "Amazon Reviews 2023" and rows[1]["rating_source"] is None


def test_comparison_keeps_the_top_hit_of_each_search():
    safari = [_hit(f"amz-s{i}", f"Safari {i}") for i in range(3)]
    barnyard = _hit("amz-barn", "Barnyard Jigsaw")
    state = {"rag_results": safari + [barnyard],
             "tool_calls": [{"tool": "rag.search", "ok": True, "result": {"results": [{"doc_id": h["doc_id"]} for h in safari]}},
                            {"tool": "rag.search", "ok": True, "result": {"results": [{"doc_id": "amz-barn"}]}}]}
    ids = [h["doc_id"] for h in answerer.select_evidence(state)]
    assert ids == ["amz-s0", "amz-barn", "amz-s1"]


def test_single_search_keeps_its_order_and_cheapest_still_sorts():
    hits = [_hit("amz-a", "A", price=9), _hit("amz-b", "B", price=5), _hit("amz-c", "C", price=7)]
    state = {"rag_results": hits, "tool_calls": [{"tool": "rag.search", "ok": True, "result": {"results": [{"doc_id": h["doc_id"]} for h in hits]}}]}
    assert [h["doc_id"] for h in answerer.select_evidence(state)] == ["amz-a", "amz-b", "amz-c"]
    state["intent"] = {"constraints": {"sort_preference": "cheapest"}}
    assert [h["doc_id"] for h in answerer.select_evidence(state)] == ["amz-b", "amz-c", "amz-a"]


def test_only_matched_live_listings_reach_the_answerer():
    state = {"web_results": [{"cite_id": "W1", "title": "the product"}, {"cite_id": "W2", "title": "a similar puzzle"}],
             "display": {"amz-a": {"web_cite": "W1"}}, "tool_calls": [{"tool": "web.search", "ok": True}]}
    assert [w["cite_id"] for w in answerer.live_listings(state)] == ["W1"]
    assert not answerer.no_listing_found(state)
    state["display"] = {}
    assert answerer.live_listings(state) == [] and answerer.no_listing_found(state)
    state["tool_calls"] = [{"tool": "web.search", "ok": False}]
    assert not answerer.no_listing_found(state)  # "could not be checked" is a different situation


def test_short_title_and_template_follow_up():
    long = _hit("amz-x", "Melissa & Doug Safari Wooden Chunky Puzzle (Preschool, Chunky Wooden Pieces, Full-Color Pictures, 8 Pieces, Great Gift)")
    assert answerer.short_title(long) == "Melissa & Doug Safari Wooden Chunky Puzzle"
    no_brand = _hit("amz-y", "Safari Chunky Puzzle, 8 pieces")
    assert answerer.short_title(no_brand) == "Melissa & Doug Safari Chunky Puzzle"
    assert answerer.template_follow_up({"intent": {"task": "product_comparison"}}, [long, long]) != answerer.template_follow_up({}, [long, long])
    assert answerer.template_follow_up({}, [long]) == "Want me to check the current price?"
    d = answerer.template_answer({"intent": {"constraints": {}}, "display": {}}, [long, no_brand])
    assert "(Preschool" not in d.answer_lead and d.spoken_summary.endswith(d.follow_up)


def test_web_query_does_not_repeat_the_brand():
    assert product_query("Melissa & Doug", "Melissa & Doug Safari Wooden Chunky Puzzle") == "Melissa & Doug Safari Wooden Chunky Puzzle"
    assert product_query("Crayola", "Crayola Sea Animals Puzzle", 8) == "Crayola Sea Animals Puzzle"
    assert product_query("Hape", "DIY Flower Press Art Kit") == "Hape DIY Flower Press Art Kit"
    assert product_query(None, "Safari Puzzle") == "Safari Puzzle"
