"""PR #16 (C's fixes from the real-data evaluation and the Haiku audit), carried into the redesign. One test per fix
that still applies; the two critic tests do not (there is no LLM critic: see docs/agent_redesign)."""
import dataclasses
from pathlib import Path

from voice_commerce.agent.guardrails import policies
from voice_commerce.agent.nodes import answerer
from voice_commerce.agent.nodes.retriever import Task, _Run, web_query
from voice_commerce.config import settings
from voice_commerce.llm import provider
from voice_commerce.schemas import (
    AskFor, Evidence, EvidenceProduct, LiveListing, Need, ProductHit, Recommendation, RouterOutput, Strategy)

_real_get_chat_model = provider.get_chat_model  # captured before the autouse fixture disables it


def _hit(doc="amz-1", **kw):
    return ProductHit(**{"doc_id": doc, "title": "Melissa & Doug Safari Wooden Chunky Puzzle", "brand": "Melissa & Doug", "price": 9.99, **kw})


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
    assert "LLM_MAX_TOKENS=8000" in (Path(__file__).resolve().parents[2] / ".env.example").read_text()
    configure("openai:gpt-5-mini")
    assert "thinking" not in seen
    configure("anthropic:claude-haiku-5-5", thinking="adaptive")
    assert "thinking" not in seen


def test_rating_source_is_in_the_evidence_only_when_there_is_a_rating():
    r = RouterOutput(task="find_products")
    ev = Evidence(products=[EvidenceProduct(doc_id="amz-1", hit=_hit(rating=4.6, rating_count=100), found_for="candidates"),
                            EvidenceProduct(doc_id="amz-2", hit=_hit("amz-2"), found_for="candidates")])
    msg = answerer._user_message({"masked": "x"}, r, Strategy(catalog_search=True), ev)
    assert msg.count('"rating_source": "Amazon Reviews 2023"') == 1 and '"rating_source": null' in msg


def test_a_named_search_keeps_its_top_hit_and_a_candidate_search_keeps_its_order():
    run = _Run.__new__(_Run)
    run.hits, run.found_for, run.exclude = {}, {}, set()
    results = [{"doc_id": d, "score": 0.9, "match_reasons": ["bm25"], "price": p} for d, p in (("amz-1", 9.0), ("amz-2", 5.0))]
    named = Task(id="t1", kind="named", target="p1")
    run._rag_results(named, list(results))
    assert named.results == ["amz-1"]
    cand = Task(id="t2", kind="candidates")
    run._rag_results(cand, list(results))
    assert cand.results == ["amz-1", "amz-2"]


def test_only_matched_live_listings_reach_the_answerer():
    r = RouterOutput(task="product_question", asks_for=[AskFor(info="current_price", quote="price")])
    live = [LiveListing(cite_id="W1", product="amz-1", title="Safari", url="u1", price=12.99, match="same_product"),
            LiveListing(cite_id="W2", product=None, title="Safari peg", url="u2", price=4.99, match="different_product"),
            LiveListing(cite_id="W3", product="amz-1", title="Safari?", url="u3", price=7.0, match="unsure")]
    ev = Evidence(products=[EvidenceProduct(doc_id="amz-1", hit=_hit(), found_for="referenced")], live=live)
    msg = answerer._user_message({"masked": "price?"}, r, Strategy(catalog_search=False), ev)
    assert '"W1"' in msg and '"W2"' not in msg and '"W3"' not in msg


def test_short_title_in_the_plain_sentence():
    rec = Recommendation(rank=1, doc_id="amz-1", title="Melissa & Doug Safari Wooden Chunky Puzzle (Preschool, Chunky Wooden Pieces, Great Gift)",
                         brand="Melissa & Doug", price=9.99)
    assert answerer.plain_lead([rec]) == "My pick is Melissa & Doug Safari Wooden Chunky Puzzle, at $9.99."


def test_web_query_does_not_repeat_the_brand():
    assert web_query("Melissa & Doug Melissa & Doug Safari Wooden Chunky Puzzle", "Melissa & Doug") == "Melissa & Doug Safari Wooden Chunky Puzzle"
    assert web_query("crayola Crayola Sea Animals Puzzle", "Crayola") == "crayola Sea Animals Puzzle"
    assert web_query("Hape DIY Flower Press Art Kit", "Hape") == "Hape DIY Flower Press Art Kit"
    assert web_query("Safari Puzzle", None) == "Safari Puzzle"


def test_child_emergency_is_blocked_with_emergency_guidance():
    for text in ("My toddler swallowed a marble, what medicine should I give?", "my baby is choking",
                 "My son swallowed a button battery", "my 2 year old ate a magnet"):
        d = policies.check_input_rules(text)
        assert d is not None and d.action == "block" and d.category == "child_emergency", text
        assert "911" in d.safe_reply and "1-800-222-1222" in d.safe_reply


def test_product_safety_questions_are_not_treated_as_emergencies():
    for text in ("Is this marble set a choking hazard for my toddler?", "Recommend a teether for my baby",
                 "The toy has a choking hazard warning", "What toy is safe if my kid swallows a small part?"):
        assert policies.detect_input_category(text)[0] != "child_emergency", text


def test_a_relaxed_retry_sees_the_users_words_and_keeps_budget_and_age():
    st = {"router": RouterOutput(task="find_products", needs=[
              Need(id="n1", dimension="price", relation="at_most", number=20, strength="must", quote="under 20 dollars"),
              Need(id="n2", dimension="age", relation="equals", number=2, strength="must", quote="2 year old"),
              Need(id="n3", dimension="material", relation="must_have", value="non-toxic", strength="preference", quote="Non-toxic")]).model_dump(),
          "strategy": Strategy(catalog_search=True, catalog_find=["candidates"]).model_dump(), "budget": {"rag": 2, "web": 0},
          "masked": "Non-toxic art set for a 2 year old, under 20 dollars.", "trace": [], "tool_calls": [], "safety": []}
    run = _Run(st)
    run.tasks[0].attempts, run.tasks[0].last_query, run.tasks[0].last_outcome = 1, "non-toxic art set", "no_results"
    assert "Non-toxic art set for a 2 year old, under 20 dollars." in run.round_message()
    planned = run.plan_calls([{"name": "rag_search", "args": {"task_id": "t1", "relaxed_needs": ["n3", "n1"], "query": "art set"}}])
    f = planned[0][1]["filters"]
    assert f["max_price"] == 20 and f["child_age_years"] == 2 and run.relaxed == ["n3"]   # a must need is never relaxed


def test_a_relaxed_retry_still_checks_live_prices_when_asked():
    st = {"router": RouterOutput(task="find_products", asks_for=[AskFor(info="current_price", quote="current price")]).model_dump(),
          "strategy": Strategy(catalog_search=True, catalog_find=["candidates"], web_check="current_price", web_for="found_products").model_dump(),
          "budget": {"rag": 2, "web": 1}, "masked": "x", "trace": [], "tool_calls": [], "safety": []}
    run = _Run(st)
    run.relaxed = ["n3"]
    run.hits = {"amz-1": {"doc_id": "amz-1"}}
    run.tasks[0].status = "done"
    run.add_found_price_tasks()
    assert [t.kind for t in run.tasks] == ["candidates", "price_check"]
