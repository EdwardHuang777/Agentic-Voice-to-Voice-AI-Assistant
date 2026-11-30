"""Critic: strict must needs (code for structured fields, LLM for 'other'), validated problems, one revision, fallback D."""
from voice_commerce.agent import replies
from voice_commerce.agent.nodes.critic import (
    check_must_needs,
    choking_note,
    critic_node,
    legacy_critic,
    validate_problems,
)
from voice_commerce.schemas import (
    AnswerOutput,
    AnswerPick,
    CriticOutput,
    CriticProblem,
    Evidence,
    EvidenceProduct,
    Need,
    NeedCheck,
    ProductHit,
    Recommendation,
    RouterOutput,
)


def _hit(doc="amz-1", **kw):
    base = {"doc_id": doc, "title": "Melissa & Doug Safari Wooden Chunky Puzzle", "brand": "Melissa & Doug", "price": 9.99, "rating": 4.9,
                "materials": ["wood"], "age_range": "2-4 years", "age_min_years": 2, "age_max_years": 4, "category": "Toys & Games > Puzzles > Pegged Puzzles"}
    return ProductHit(**{**base, **kw})


def _rec(doc="amz-1", price=9.99, **kw):
    return Recommendation(rank=1, doc_id=doc, title="Safari puzzle", price=price, **kw)


def _need(i, dim, rel, value="", number=None, strength="must", label=None):
    return Need(id=i, dimension=dim, relation=rel, value=value, number=number, strength=strength, quote="q", label=label)


def test_structured_must_needs_are_checked_in_code():
    h = _hit()
    needs = [_need("n1", "price", "at_most", number=15), _need("n2", "age", "equals", number=3), _need("n3", "brand", "equals", "Melissa and Doug"),
             _need("n4", "material", "must_have", "wood"), _need("n5", "product_type", "equals", "puzzle"), _need("n6", "rating", "at_least", number=4.5)]
    assert check_must_needs(_rec(), h, needs) == {f"n{i}": "met" for i in range(1, 7)}
    bad = check_must_needs(_rec(price=19.99), _hit(age_min_years=5, age_max_years=8, brand="LEGO", rating=3.9), needs)
    assert [bad[k] for k in ("n1", "n2", "n3", "n6")] == ["not_met"] * 4


def test_unknown_structured_field_counts_as_unknown():
    st = check_must_needs(_rec(), _hit(materials=[], age_min_years=None, age_max_years=None, rating=None),
                          [_need("n1", "material", "must_have", "wood"), _need("n2", "age", "equals", number=3), _need("n3", "rating", "at_least", number=4)])
    assert st == {"n1": "unknown", "n2": "unknown", "n3": "unknown"}


def test_must_not_have_material():
    assert check_must_needs(_rec(), _hit(materials=["wood", "plastic"]), [_need("n1", "material", "must_not_have", "plastic")]) == {"n1": "not_met"}


def _state(needs=(), lead="The Safari puzzle is my top pick.", why="Chunky wooden pieces.", revise_count=0, masked="a puzzle", hits=None, **extra):
    hits = hits or [_hit()]
    r = RouterOutput(task="find_products", needs=list(needs))
    ev = Evidence(products=[EvidenceProduct(doc_id=h.doc_id, hit=h, found_for="candidates") for h in hits])
    a = AnswerOutput(outcome="recommend", picks=[AnswerPick(product=h.doc_id, why=why) for h in hits], lead=lead, spoken=lead)
    recs = [Recommendation(rank=i + 1, doc_id=h.doc_id, title=h.title, price=h.price, rating=h.rating, why=why).model_dump() for i, h in enumerate(hits)]
    return {"router": r.model_dump(), "evidence": ev.model_dump(), "answer": a.model_dump(), "recommendations": recs, "masked": masked,
            "revise_count": revise_count, "trace": [], "strategy": {"catalog_search": True, "rationale": extra.get("rationale", "")}, **extra}


def test_must_violation_removes_the_pick_and_asks_for_a_revision(fake_llm):
    fake_llm["CriticOutput"] = CriticOutput()
    out = critic_node(_state(needs=[_need("n1", "price", "at_most", number=15)], hits=[_hit(), _hit("amz-2", price=19.99)]))
    assert [x["doc_id"] for x in out["recommendations"]] == ["amz-1"] and out["critic"]["verdict"] == "revise"
    assert {"type": "must_need_not_met", "product": "amz-2", "need": "n1"} in out["feedback"]


def test_other_must_unknown_removes_pick_and_says_why(fake_llm):
    fake_llm["CriticOutput"] = CriticOutput(needs_check=[NeedCheck(product="amz-1", need="n3", status="unknown")])
    out = critic_node(_state(needs=[_need("n3", "other", "must_not_have", "batteries", label="batteries")]))
    assert out["recommendations"] == [] and out["answer"]["outcome"] == "none_fit" and "q" in out["answer"]["lead"]


def test_critic_sees_the_masked_user_message_but_not_explanations(fake_llm):
    fake_llm["CriticOutput"] = CriticOutput()
    critic_node(_state(masked="a puzzle for [PERSON:FIRST_NAME#1]", rationale="SECRET-RATIONALE"))
    user = fake_llm["_seen"][-1][1]
    assert "a puzzle for [PERSON:FIRST_NAME#1]" in user and "SECRET-RATIONALE" not in user


def test_invalid_quotes_and_pointers_are_dropped():
    out = CriticOutput(problems=[CriticProblem(quote="not in the text", where="lead", type="unsupported"),
                                 CriticProblem(quote="rated 5 stars", where="lead", type="wrong_number", evidence="amz-1.color"),
                                 CriticProblem(quote="rated 5 stars", where="lead", type="wrong_number", evidence="amz-1.rating", evidence_value="4.9")])
    a = AnswerOutput(outcome="recommend", lead="It is Rated 5  stars.")
    clean, notes = validate_problems(out, a, Evidence(products=[EvidenceProduct(doc_id="amz-1", hit=_hit(), found_for="candidates")]), [])
    assert [p.evidence for p in clean.problems] == ["amz-1.rating"] and len(notes) == 2


def test_clean_answer_passes(fake_llm):
    fake_llm["CriticOutput"] = CriticOutput()
    out = critic_node(_state())
    assert out["critic"]["verdict"] == "pass" and out["recommendations"][0]["doc_id"] == "amz-1"


def test_safety_note_does_not_trigger_revision(fake_llm):
    fake_llm["CriticOutput"] = CriticOutput(problems=[CriticProblem(quote="magnetic", where="lead", type="missing_safety_note", hazard="magnets")])
    out = critic_node(_state(lead="A magnetic dress-up set."))
    assert out["critic"]["verdict"] == "pass" and replies.MAGNET_NOTE in out["caveats_extra"]


def test_problem_triggers_one_revision_then_fallback(fake_llm):
    fake_llm["CriticOutput"] = CriticOutput(problems=[CriticProblem(quote="glows", where="lead", type="unsupported")])
    first = critic_node(_state(lead="It glows in the dark."))
    assert first["critic"]["verdict"] == "revise" and first["revise_count"] == 1 and first["feedback"][0]["quote"] == "glows"
    second = critic_node(_state(lead="It glows in the dark.", revise_count=1))
    assert second["critic"]["verdict"] == "fail" and second["answer"]["lead"].startswith("Here is") and second["lead_source"] == "code"


def test_critic_degrades_to_code_checks(fake_llm):
    fake_llm["CriticOutput"] = RuntimeError("timeout")
    out = critic_node(_state())
    assert out["answer"]["lead"].startswith("Here is") and out["trace"][-1]["data"]["degraded"] and out["recommendations"]


def test_choking_note_for_under_three():
    r = RouterOutput(task="find_products", needs=[_need("n1", "age", "equals", number=2)])
    assert choking_note(r, [_hit(age_min_years=3, age_max_years=6)]) == replies.CHOKING_NOTE
    assert choking_note(r, [_hit()]) is None


def test_legacy_critic():
    rep = legacy_critic("revise", CriticOutput(problems=[CriticProblem(quote="glows", where="lead", type="unsupported")]), ["amz-2 fails n1"])
    assert rep.verdict == "revise" and rep.unsupported_claims == ["glows"] and rep.constraint_violations == ["amz-2 fails n1"] and not rep.grounded


def _shown_state(needs, hits, picks, relation="about_shown_products", task="product_question", prices=None):
    st = _state(needs=needs, hits=hits)
    r = RouterOutput(task=task, relation_to_previous=relation, needs=list(needs), referenced_products=[h.doc_id for h in hits])
    st["router"] = r.model_dump()
    st["answer"] = AnswerOutput(outcome="answer_question" if task == "product_question" else "recommend",
                                picks=[AnswerPick(product=p) for p in picks], lead="Here they are.", spoken="Here they are.").model_dump()
    prices = prices or {h.doc_id: h.price for h in hits}
    st["recommendations"] = [Recommendation(rank=i + 1, doc_id=p, title=f"Puzzle {p}", price=prices[p]).model_dump() for i, p in enumerate(picks)]
    return st


def test_questions_about_shown_products_keep_them_and_note_the_budget(fake_llm):
    fake_llm["CriticOutput"] = CriticOutput()
    st = _shown_state([_need("n1", "price", "at_most", number=15)], [_hit("amz-1"), _hit("amz-2")], ["amz-1", "amz-2"], prices={"amz-1": 18.99, "amz-2": 9.99})
    out = critic_node(st)
    assert [x["doc_id"] for x in out["recommendations"]] == ["amz-1", "amz-2"] and out["critic"]["verdict"] == "pass"
    assert any("Puzzle amz-1" in c and "q" in c for c in out["caveats_extra"])


def test_which_one_is_cheapest_keeps_only_the_cheapest(fake_llm):
    fake_llm["CriticOutput"] = CriticOutput()
    cheap = _need("n2", "price", "lower_is_better", strength="preference")
    st = _shown_state([cheap], [_hit("amz-1", price=9.99), _hit("amz-2", price=7.99)], ["amz-2", "amz-1"], task="compare_products")
    out = critic_node(st)
    assert [x["doc_id"] for x in out["recommendations"]] == ["amz-2"] and out["critic"]["verdict"] == "pass"


def test_wrong_cheapest_pick_is_replaced_in_code(fake_llm):
    fake_llm["CriticOutput"] = CriticOutput()
    cheap = _need("n2", "price", "lower_is_better", strength="preference")
    st = _shown_state([cheap], [_hit("amz-1", price=9.99), _hit("amz-2", price=7.99)], ["amz-1", "amz-2"], task="compare_products")
    out = critic_node(st)
    assert out["critic"]["verdict"] == "pass" and [x["doc_id"] for x in out["recommendations"]] == ["amz-2"] and out["lead_source"] == "code"


def test_pointer_problems_need_the_true_evidence_value():
    ev = Evidence(products=[EvidenceProduct(doc_id="amz-1", hit=_hit(rating=4.8), found_for="candidates")])
    a = AnswerOutput(outcome="recommend", lead="It has a 4.8 rating from 370 ratings.")
    out = CriticOutput(problems=[CriticProblem(quote="a 4.8 rating", where="lead", type="wrong_number", evidence="amz-1.rating", evidence_value="4.5"),
                                 CriticProblem(quote="370 ratings", where="lead", type="wrong_number", evidence="amz-1.rating", evidence_value="4.8")])
    clean, notes = validate_problems(out, a, ev, [])
    assert [p.quote for p in clean.problems] == ["370 ratings"] and "evidence_value" in notes[0]


def test_two_samples_must_agree(fake_llm):
    one = CriticProblem(quote="glows in the dark", where="lead", type="unsupported")
    other = CriticProblem(quote="It is the best", where="lead", type="unsupported")
    calls = iter([CriticOutput(problems=[one, other]), CriticOutput(problems=[CriticProblem(quote="glows", where="lead", type="unsupported")])])
    fake_llm["CriticOutput"] = lambda user: next(calls)
    out = critic_node(_state(lead="It is the best. It glows in the dark."))
    assert [p["quote"] for p in out["critic"]["output"]["problems"]] == ["glows in the dark"] and len(fake_llm["_schemas"]) == 2


def test_other_must_is_met_only_if_both_samples_agree(fake_llm):
    calls = iter([CriticOutput(needs_check=[NeedCheck(product="amz-1", need="n3", status="met")]),
                  CriticOutput(needs_check=[NeedCheck(product="amz-1", need="n3", status="unknown")])])
    fake_llm["CriticOutput"] = lambda user: next(calls)
    out = critic_node(_state(needs=[_need("n3", "other", "must_not_have", "batteries", label="batteries")]))
    assert out["recommendations"] == []


def test_wrong_number_dropped_when_the_stated_value_is_in_the_evidence():
    from voice_commerce.schemas import LiveListing
    live = [LiveListing(cite_id=c, product="amz-1", title="t", url="u", price=p, match="sku") for c, p in (("W1", 16.99), ("W3", 8.0))]
    ev = Evidence(products=[EvidenceProduct(doc_id="amz-1", hit=_hit(), found_for="referenced")], live=live)
    a = AnswerOutput(outcome="answer_question", lead="It is listed from eight dollars on eBay.")
    out = CriticOutput(problems=[CriticProblem(quote="listed from eight dollars", where="lead", type="wrong_number", evidence="W1", evidence_value="16.99", answer_value="8", product="amz-1"),
                                 CriticProblem(quote="listed from eight dollars", where="lead", type="wrong_number", evidence="W1", evidence_value="16.99", answer_value="11")])
    clean, notes = validate_problems(out, a, ev, [])
    assert [p.answer_value for p in clean.problems] == ["11"] and any("answer_value" in n for n in notes)


def test_neutral_text_for_a_price_question():
    from voice_commerce.agent.replies import neutral_lead
    assert neutral_lead(2, [], task="product_question").startswith("Here is what I found")


def test_empty_value_falls_back_to_the_users_words():
    n = Need(id="n1", dimension="brand", relation="equals", value="", strength="must", quote="Melissa and Doug")
    assert check_must_needs(_rec(), _hit(), [n]) == {"n1": "met"}
    t = Need(id="n2", dimension="product_type", relation="equals", value="", strength="must", quote="puzzle")
    assert check_must_needs(_rec(), _hit(), [t]) == {"n2": "defer"}   # no quote fallback: the LLM checks decide
