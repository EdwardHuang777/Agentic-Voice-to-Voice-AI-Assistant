"""Router: structured needs, code validation of what the LLM wrote, early exits, the legacy Intent view."""
from voice_commerce.agent import replies
from voice_commerce.agent.nodes.router import legacy_intent, router_node, validate_router
from voice_commerce.schemas import AskFor, NamedProduct, Need, RouterOutput, RouterSafety


def _s(text, history=(), shown=()):
    return {"masked": text, "history": list(history), "shown_products": list(shown), "trace": [], "safety": []}


def _need(**kw):
    return Need(**{"dimension": "price", "relation": "at_most", "number": 15, "strength": "must", "quote": "x", **kw})


def test_quote_validation_case_and_space_only():
    out = RouterOutput(task="find_products", needs=[_need(quote="Under  FIFTEEN dollars"),
                                                     _need(dimension="material", relation="must_have", value="wood", strength="preference", quote="made of oak")])
    clean, notes = validate_router(out, ["a wooden puzzle under fifteen dollars"])
    assert [n.dimension for n in clean.needs] == ["price"] and clean.needs[0].id == "n1" and len(notes) == 1


def test_quotes_may_come_from_earlier_turns_and_ids_are_assigned():
    out = RouterOutput(task="find_products", relation_to_previous="modifies_previous_request",
                       needs=[_need(quote="under $15"), _need(dimension="price", relation="lower_is_better", number=None, strength="preference", quote="cheaper")],
                       named_products=[NamedProduct(name="Safari puzzle", quote="the safari puzzle")])
    clean, notes = validate_router(out, ["wooden puzzle under $15", "show me cheaper ones like the Safari puzzle"])
    assert [n.id for n in clean.needs] == ["n1", "n2"] and clean.named_products[0].id == "p1" and notes == []


def test_label_only_for_other_and_long_text_truncated():
    out = RouterOutput(task="find_products", needs=[_need(label="theme", quote="x")], clarification_question="q" * 400)
    clean, notes = validate_router(out, ["x"])
    assert clean.needs[0].label is None and len(clean.clarification_question) == 300 and len(notes) == 2


def test_referenced_ids_are_limited_to_shown_products(fake_llm):
    fake_llm["RouterOutput"] = RouterOutput(task="product_question", relation_to_previous="about_shown_products", referenced_products=["amz-2", "amz-9"])
    out = router_node(_s("what about these?", shown=[{"doc_id": "amz-1", "title": "a"}, {"doc_id": "amz-2", "title": "b"}]))
    assert out["router"]["referenced_products"] == ["amz-2"] and out["trace"][-1]["data"]["dropped"]


def test_reference_with_nothing_shown(fake_llm):
    fake_llm["RouterOutput"] = RouterOutput(task="product_question", relation_to_previous="about_shown_products", referenced_products=["amz-9"])
    out = router_node(_s("what about the second one?"))
    assert out["router"]["referenced_products"] == []


def test_router_sees_masked_text_conversation_and_shown_products(fake_llm):
    fake_llm["RouterOutput"] = RouterOutput(task="find_products")
    shown = [{"doc_id": "amz-1", "title": "Melissa & Doug Safari Wooden Chunky Puzzle (8 pcs)", "shown_turn": 1, "shown_rank": 1}]
    out = router_node(_s("which one is cheapest?", history=[{"user": "a puzzle", "assistant": "Here are three."}], shown=shown))
    user = fake_llm["_seen"][-1][1]
    assert "which one is cheapest?" in user and "Here are three." in user and "amz-1" in user
    assert out["trace"][-1]["data"]["input"] == "which one is cheapest?"


def test_early_exits(fake_llm):
    fake_llm["RouterOutput"] = RouterOutput(task="chitchat")
    o = router_node(_s("hi"))
    assert (o["final_kind"], o["answer_text"], o["reply_source"]) == ("chitchat", replies.CHITCHAT, "template")
    fake_llm["RouterOutput"] = RouterOutput(task="out_of_scope")
    assert router_node(_s("a stainless cleaner"))["answer_text"] == replies.OUT_OF_SCOPE
    fake_llm["RouterOutput"] = RouterOutput(task="find_products", clarification_question="How old is your nephew?")
    o = router_node(_s("something for my nephew"))
    assert (o["final_kind"], o["reply_source"]) == ("clarify", "router")
    fake_llm["RouterOutput"] = RouterOutput(task="find_products", safety=RouterSafety(verdict="block", category="other_harm", reply="Acid is corrosive."))
    o = router_node(_s("acid on a toy?"))
    assert (o["final_kind"], o["answer_text"], o["reply_source"]) == ("blocked", "Acid is corrosive.", "router")
    assert o["safety"][-1]["action"] == "block" and o["safety"][-1]["provider"] == "llm"


def test_router_failure_apologizes(fake_llm):
    fake_llm["RouterOutput"] = RuntimeError("timeout")
    o = router_node(_s("a puzzle"))
    assert (o["final_kind"], o["answer_text"]) == ("apology", replies.APOLOGY)


def test_legacy_intent_mapping():
    r = RouterOutput(task="find_products", needs=[_need(id="n1", number=25),
                                                  _need(id="n2", dimension="age", relation="equals", number=3),
                                                  _need(id="n3", dimension="material", relation="must_have", value="wood", strength="preference"),
                                                  _need(id="n4", dimension="material", relation="must_not_have", value="plastic"),
                                                  _need(id="n5", dimension="price", relation="lower_is_better", number=None, strength="preference")],
                     asks_for=[AskFor(info="current_price", quote="x")])
    i = legacy_intent(r)
    c = i.constraints
    assert (i.task, c.budget_max, c.child_age_years, c.materials, c.exclude, c.sort_preference, i.needs_live_data) == (
        "product_search", 25, 3, ["wood"], ["plastic"], "cheapest", True)
    assert legacy_intent(RouterOutput(task="product_question", relation_to_previous="about_shown_products")).task == "follow_up"
    assert legacy_intent(RouterOutput(task="find_products", safety=RouterSafety(verdict="block"))).task == "unsafe"


def test_questions_about_the_assistant_get_the_fixed_explanation(fake_llm, fake_guard):
    from voice_commerce.agent import replies
    fake_guard()
    fake_llm["RouterOutput"] = RouterOutput(task="about_assistant")
    out = router_node({"masked": "How did you find those things?", "trace": [], "safety": [], "history": [], "shown_products": []})
    assert out["final_kind"] == "chitchat" and out["answer_text"] == replies.HOW_IT_WORKS and out["reply_source"] == "template"   # no reply written: template


def test_early_exits_use_the_routers_own_words(fake_llm, fake_guard):
    fake_guard()
    fake_llm["RouterOutput"] = RouterOutput(task="out_of_scope", reply="We don't carry vacuums; our catalog is kids' toys and baby products.")
    out = router_node({"masked": "a vacuum cleaner?", "trace": [], "safety": [], "history": [], "shown_products": []})
    assert out["answer_text"].startswith("We don't carry vacuums") and out["reply_source"] == "router"


def test_early_exit_without_a_reply_uses_the_template(fake_llm, fake_guard):
    fake_guard()
    fake_llm["RouterOutput"] = RouterOutput(task="chitchat")
    out = router_node({"masked": "hi", "trace": [], "safety": [], "history": [], "shown_products": []})
    assert out["answer_text"] == replies.CHITCHAT and out["reply_source"] == "template"


def test_legacy_intent_keeps_a_material_with_an_empty_value():
    r = RouterOutput(task="find_products", needs=[Need(id="n1", dimension="material", relation="must_have", value="", strength="preference", quote="Wooden")])
    assert legacy_intent(r).constraints.materials == ["Wooden"]


def test_prompt_compares_kinds_instead_of_asking():
    """cmp-001: "Compare wooden puzzles and jigsaw puzzles for a 4 year old" must be a search (one named product per
    kind), not the several-kinds clarification."""
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "prompts" / "router.md").read_text()
    assert "A comparison of kinds is not a question" in text and "Compare wooden puzzles and jigsaw puzzles" in text
