"""Answer / Critic without an LLM critic: must needs in code, the needs judge in the retriever, verify() in the answerer."""
from voice_commerce.agent import replies
from voice_commerce.agent.nodes.answerer import answerer_node, plain_lead
from voice_commerce.agent.nodes.checks import check_must_needs, choking_note
from voice_commerce.agent.nodes.needs_judge import judge_products
from voice_commerce.schemas import (
    AnswerOutput,
    AnswerPick,
    Evidence,
    EvidenceProduct,
    Need,
    NeedsJudge,
    NeedStatus,
    ProductHit,
    ProductJudgement,
    Recommendation,
    RouterOutput,
)


def _hit(doc="amz-1", **kw):
    base = {"doc_id": doc, "title": "Melissa & Doug Safari Wooden Chunky Puzzle", "brand": "Melissa & Doug", "price": 9.99, "rating": 4.9,
            "materials": ["wood"], "age_range": "2-4 years", "age_min_years": 2, "age_max_years": 4, "category": "Toys & Games > Puzzles > Pegged Puzzles"}
    return ProductHit(**{**base, **kw})


def _need(i, dim, rel, value="", number=None, strength="must", label=None, quote="q"):
    return Need(id=i, dimension=dim, relation=rel, value=value, number=number, strength=strength, quote=quote, label=label)


def _ep(h, found_for="candidates", **kw):
    return EvidenceProduct(doc_id=h.doc_id, hit=h, found_for=found_for, **kw)


# ── code checks ──────────────────────────────────────────────────────────────────────────────────
def test_structured_must_needs_are_checked_in_code():
    needs = [_need("n1", "price", "at_most", number=15), _need("n2", "age", "equals", number=3), _need("n3", "brand", "equals", "Melissa and Doug"),
             _need("n4", "material", "must_have", "wood"), _need("n5", "product_type", "equals", "puzzle"), _need("n6", "rating", "at_least", number=4.5)]
    assert check_must_needs(_hit(), needs) == {f"n{i}": "met" for i in range(1, 7)}
    bad = check_must_needs(_hit(age_min_years=5, age_max_years=8, brand="LEGO", rating=3.9), needs, price=19.99)
    assert [bad[k] for k in ("n1", "n2", "n3", "n6")] == ["not_met"] * 4


def test_unknown_field_is_unknown_and_must_not_have_material():
    st = check_must_needs(_hit(materials=[], age_min_years=None, age_max_years=None, rating=None),
                          [_need("n1", "material", "must_have", "wood"), _need("n2", "age", "equals", number=3), _need("n3", "rating", "at_least", number=4)])
    assert st == {"n1": "unknown", "n2": "unknown", "n3": "unknown"}
    assert check_must_needs(_hit(materials=["wood", "plastic"]), [_need("n1", "material", "must_not_have", "plastic")]) == {"n1": "not_met"}


def test_brand_matches_whole_words_and_ranking_is_not_a_requirement():
    assert check_must_needs(_hit(brand="LEGO City"), [_need("n1", "brand", "equals", "Ty")]) == {"n1": "not_met"}
    assert check_must_needs(_hit(), [_need("n1", "price", "lower_is_better")]) == {}


def test_brand_falls_back_to_the_quote_but_product_type_does_not():
    assert check_must_needs(_hit(), [_need("n1", "brand", "equals", quote="Melissa and Doug")]) == {"n1": "met"}
    assert check_must_needs(_hit(), [_need("n2", "product_type", "equals", quote="puzzle")]) == {"n2": "defer"}


def test_choking_note_for_under_three():
    r = RouterOutput(task="find_products", needs=[_need("n1", "age", "equals", number=2)])
    assert choking_note(r, [_hit(age_min_years=3, age_max_years=6)]) == replies.CHOKING_NOTE and choking_note(r, [_hit()]) is None


# ── needs judge (retriever) ─────────────────────────────────────────────────────────────────────
def test_judge_decides_other_needs_and_hazards(fake_llm):
    no_batt = _need("n1", "other", "must_not_have", "batteries", label="batteries")
    fake_llm["NeedsJudge"] = NeedsJudge(judgements=[ProductJudgement(product="amz-1", needs=[NeedStatus(need="n1", status="met")], hazards=["magnets"]),
                                                    ProductJudgement(product="amz-2", needs=[NeedStatus(need="n1", status="unknown")])])
    out, _ = judge_products([_ep(_hit()), _ep(_hit("amz-2"))], [no_batt], [])
    assert out[0].unmet == [] and out[0].hazards == ["magnets"] and out[1].unmet == ["n1"] and out[1].unconfirmed == ["n1"]
    assert "Melissa" in fake_llm["_seen"][-1][1] and "batteries" in fake_llm["_seen"][-1][1]


def test_judge_failure_is_strict(fake_llm):
    fake_llm["NeedsJudge"] = RuntimeError("timeout")
    notes: list[str] = []
    out, _ = judge_products([_ep(_hit())], [_need("n1", "other", "must_not_have", "batteries")], notes)
    assert out[0].unmet == ["n1"] and "failed" in notes[0]


def test_code_settles_structured_needs_without_the_judge(fake_llm):
    fake_llm["NeedsJudge"] = NeedsJudge()
    out, _ = judge_products([_ep(_hit(price=19.99))], [_need("n1", "price", "at_most", number=15)], [])
    assert out[0].unmet == ["n1"] and out[0].unconfirmed == []


def test_shown_products_without_llm_needs_skip_the_judge(fake_llm):
    out, ids = judge_products([_ep(_hit(), "referenced")], [_need("n1", "price", "at_most", number=5)], [])
    assert out[0].unmet == ["n1"] and ids == [] and fake_llm["_seen"] == []


# ── answer + verify ─────────────────────────────────────────────────────────────────────────────
def _state(needs=(), hits=None, picks=None, relation="new_request", task="find_products", lead="I'd go with the Safari puzzle."):
    hits = hits or [_hit()]
    found = "referenced" if relation == "about_shown_products" else "candidates"
    r = RouterOutput(task=task, relation_to_previous=relation, needs=list(needs),
                     referenced_products=[h.doc_id for h in hits] if found == "referenced" else [])
    ev = Evidence(products=[_ep(h, found) for h in hits])
    return {"router": r.model_dump(), "evidence": ev.model_dump(), "masked": "a puzzle", "trace": [], "strategy": {"catalog_search": True},
            "_answer": AnswerOutput(outcome="answer_question" if found == "referenced" else "recommend",
                                    picks=[AnswerPick(product=p) for p in (picks or [h.doc_id for h in hits])], lead=lead, spoken=lead)}


def _run(fake_llm, st):
    fake_llm["AnswerOutput"] = st.pop("_answer")
    return answerer_node(st)


def test_clean_answer_keeps_the_llm_text(fake_llm):
    out = _run(fake_llm, _state())
    assert out["answer"]["lead"] == "I'd go with the Safari puzzle." and out["lead_source"] == "llm" and out["critic"]["report"]["verdict"] == "pass"


def test_a_pick_over_budget_is_removed_and_the_text_names_the_top_card(fake_llm):
    out = _run(fake_llm, _state(needs=[_need("n1", "price", "at_most", number=15)], hits=[_hit(), _hit("amz-2", price=19.99)], picks=["amz-2", "amz-1"]))
    assert [x["doc_id"] for x in out["recommendations"]] == ["amz-1"] and out["lead_source"] == "code"
    assert out["answer"]["lead"].startswith("My pick is Melissa & Doug Safari") and "$9.99" in out["answer"]["lead"]


def test_wrong_cheapest_is_replaced_by_the_real_one(fake_llm):
    cheap = _need("n2", "price", "lower_is_better", strength="preference")
    out = _run(fake_llm, _state([cheap], [_hit("amz-1", price=9.99), _hit("amz-2", price=7.99)], ["amz-1"], "about_shown_products", "compare_products"))
    assert [x["doc_id"] for x in out["recommendations"]] == ["amz-2"] and out["answer"]["lead"].startswith("The cheapest one is")


def test_right_cheapest_keeps_one_card_and_the_llm_text(fake_llm):
    cheap = _need("n2", "price", "lower_is_better", strength="preference")
    out = _run(fake_llm, _state([cheap], [_hit("amz-1", price=9.99), _hit("amz-2", price=7.99)], ["amz-2", "amz-1"], "about_shown_products", "compare_products"))
    assert [x["doc_id"] for x in out["recommendations"]] == ["amz-2"] and out["lead_source"] == "llm"


def test_questions_about_shown_products_keep_them(fake_llm):
    out = _run(fake_llm, _state([_need("n1", "price", "at_most", number=5)], [_hit()], relation="about_shown_products", task="product_question"))
    assert [x["doc_id"] for x in out["recommendations"]] == ["amz-1"] and out["lead_source"] == "llm"


def test_everything_excluded_says_which_requirement(fake_llm):
    n = _need("n1", "other", "must_not_have", "batteries", quote="no batteries")
    r = RouterOutput(task="find_products", needs=[n])
    st = {"router": r.model_dump(), "evidence": Evidence(excluded={"amz-1": ["n1"]}).model_dump(), "masked": "x", "trace": []}
    out = answerer_node(st)
    assert out["answer"]["outcome"] == "none_fit" and "no batteries" in out["answer"]["lead"]


def test_plain_lead():
    recs = [Recommendation(rank=1, doc_id="a", title="Safari Wooden Chunky Puzzle", brand="Melissa & Doug", price=9.99),
            Recommendation(rank=2, doc_id="b", title="Barnyard", price=7.99)]
    assert plain_lead(recs) == "My top pick is Melissa & Doug Safari Wooden Chunky Puzzle, at $9.99. I found 1 other option too."
    assert replies._scope([_need("n1", "age", "equals", number=4), _need("n2", "age", "equals", number=6)]) == " for ages 4 and 6"


def test_nothing_found_is_explained_by_the_answerer(fake_llm):
    from voice_commerce.schemas import NotFound
    fake_llm["AnswerOutput"] = AnswerOutput(outcome="none_fit", lead="I mostly found reading games. What does your child enjoy?", spoken="What does your child enjoy?")
    r = RouterOutput(task="find_products", needs=[_need("n1", "age", "equals", number=8)])
    st = {"router": r.model_dump(), "evidence": Evidence(not_found=[NotFound(task="candidates", reason="low_relevance")]).model_dump(), "masked": "8", "trace": []}
    out = answerer_node(st)
    assert out["answer"]["lead"].startswith("I mostly found") and out["lead_source"] == "llm" and "low_relevance" in fake_llm["_seen"][-1][1]


def test_nothing_found_falls_back_to_the_template_when_the_llm_fails(fake_llm):
    fake_llm["AnswerOutput"] = RuntimeError("down")
    r = RouterOutput(task="find_products")
    out = answerer_node({"router": r.model_dump(), "evidence": Evidence().model_dump(), "masked": "x", "trace": []})
    assert out["answer"]["outcome"] == "none_fit" and out["lead_source"] == "code"


def test_material_with_an_empty_value_uses_the_shoppers_word():
    n = _need("n1", "material", "must_have", "", quote="wooden")
    assert check_must_needs(_hit(), [n]) == {"n1": "met"}
    assert check_must_needs(_hit(materials=["plastic"]), [n]) == {"n1": "not_met"}


# ── numbers in the answer text must come from the evidence (Leo's review, PR #18) ──────────────
from voice_commerce.agent.nodes.answerer import numbers_not_in_evidence  # noqa: E402


def _num_state(lead, spoken=None, why="Chunky pieces for small hands.", needs=()):
    st = _state(needs=needs, lead=lead)
    st["_answer"] = st["_answer"].model_copy(update={"spoken": spoken or lead, "picks": [AnswerPick(product="amz-1", why=why)]})
    return st


def test_numbers_from_the_evidence_and_the_request_pass():
    ev = Evidence(products=[_ep(_hit(rating_count=6299, unit_count=8))])
    text = "At $9.99, rated 4.9 from 6,299 ratings, 8 pieces for ages 2 to 4, under your $15 budget; 3 options from the 2020 catalog. About $10."
    assert numbers_not_in_evidence(text, ev, [_need("n1", "price", "at_most", number=15)]) == []


def test_a_made_up_number_is_found():
    ev = Evidence(products=[_ep(_hit())])
    assert numbers_not_in_evidence("It is $12.50 and rated 4.2.", ev, []) == ["12.50", "4.2"]


def test_a_lead_with_a_made_up_price_is_replaced(fake_llm):
    out = _run(fake_llm, _num_state("I'd go with the Safari puzzle at $12.50."))
    assert out["answer"]["lead"].startswith("My pick is") and "$9.99" in out["answer"]["lead"] and out["lead_source"] == "code"


def test_a_card_sentence_with_a_made_up_number_is_cleared_and_the_lead_kept(fake_llm):
    out = _run(fake_llm, _num_state("I'd go with the Safari puzzle at $9.99.", why="Rated 4.1 by 300 parents."))
    assert out["answer"]["lead"] == "I'd go with the Safari puzzle at $9.99." and out["recommendations"][0]["why"] == ""


def test_spoken_with_a_made_up_number_is_replaced(fake_llm):
    out = _run(fake_llm, _num_state("I'd go with the Safari puzzle at $9.99.", spoken="The Safari puzzle is $11.99."))
    assert out["answer"]["lead"] == "I'd go with the Safari puzzle at $9.99." and "$11.99" not in out["answer"]["spoken"]
