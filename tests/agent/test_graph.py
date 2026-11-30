"""End to end through the graph, offline: TOOLS_MOCK fixtures, a scripted LLM, ProofAgent mocked."""
import json
import uuid

import pytest

from voice_commerce.agent.graph import get_graph
from voice_commerce.agent.guardrails.proofagent import GuardCheck, PiiSpan
from voice_commerce.agent.nodes.finalize import finalize_node
from voice_commerce.agent.runner import run_agent
from voice_commerce.config import settings
from voice_commerce.schemas import (
    AnswerOutput,
    AnswerPick,
    CriticOutput,
    Need,
    PiiJudge,
    PiiJudgement,
    RouterOutput,
    Strategy,
)

DEMO = "Recommend an eco-friendly wooden toy for a three-year-old under twenty-five dollars"
CRAYOLA, TOOLBELT, BEARS = "amz-e757234fce03", "amz-f6a84dcb920a", "amz-e2eef537deb7"


def sid():
    return "g-" + uuid.uuid4().hex[:8]


def _router(user):
    if "cheapest" in user.split("<message>")[-1]:
        return RouterOutput(task="compare_products", relation_to_previous="about_shown_products", referenced_products=[CRAYOLA, TOOLBELT, BEARS],
                            needs=[Need(dimension="price", relation="lower_is_better", strength="preference", quote="cheapest")])
    if "hello" in user.split("<message>")[-1]:
        return RouterOutput(task="chitchat")
    return RouterOutput(task="find_products", needs=[Need(dimension="price", relation="at_most", number=25, strength="must", quote="under twenty-five dollars"),
                                                     Need(dimension="material", relation="must_have", value="wood", strength="preference", quote="wooden")])


def _strategy(user):
    if "about_shown_products" in user:
        return Strategy(catalog_search=False, criteria=["n1"])
    return Strategy(catalog_search=True, catalog_find=["candidates"], catalog_use_needs=["n1", "n2"], criteria=["rating", "price"])


def _answer(user):
    if "lower_is_better" in user:
        return AnswerOutput(outcome="recommend", picks=[AnswerPick(product=BEARS, why="The lowest price of the three.")], lead="The ring stacker is the cheapest.", spoken="The ring stacker is the cheapest.")
    return AnswerOutput(outcome="recommend", picks=[AnswerPick(product=d, why="Wooden, for ages 3 and up.") for d in (CRAYOLA, TOOLBELT, BEARS)],
                        lead="The Crayola puzzle is my top pick.", spoken="My top pick is the Crayola wooden puzzle.")


@pytest.fixture
def scripted(fake_llm, fake_chat):
    fake_llm["RouterOutput"] = _router
    fake_llm["Strategy"] = _strategy
    fake_llm["AnswerOutput"] = _answer
    fake_llm["CriticOutput"] = CriticOutput()
    fake_chat.calls = [[("rag_search", {"task_id": "t1", "relaxed_needs": [], "query": "eco wooden toy", "k": 5})]]
    return fake_llm


def test_demo_turn_end_to_end(scripted):
    r = run_agent(DEMO, sid())
    nodes = [t.node for t in r.trace]
    assert nodes[:3] == ["input_guard", "router", "planner"] and nodes[-1] == "finalize" and "critic" in nodes
    assert r.display == "products" and [x.doc_id for x in r.recommendations] == [CRAYOLA, TOOLBELT, BEARS]
    assert r.router.task == "find_products" and r.intent.task == "product_search" and r.intent.constraints.budget_max == 25
    assert all(f"[{x.doc_id}]" in r.answer_text for x in r.recommendations) and r.answer_lead == "The Crayola puzzle is my top pick."
    assert {c.cite_id for c in r.citations} == {CRAYOLA, TOOLBELT, BEARS} and r.critic.verdict == "pass" and r.plan.use_rag
    assert all(x.price <= 25 for x in r.recommendations) and r.tool_calls[0].tool == "rag.search"


def test_follow_up_uses_memory_without_tools(scripted):
    s = sid()
    run_agent(DEMO, s)
    r = run_agent("Which one is cheapest?", s)
    assert r.tool_calls == [] and r.display == "single_product" and r.recommendations[0].doc_id == BEARS
    assert r.intent.task == "follow_up"


def test_chitchat_is_short(scripted):
    r = run_agent("hello there", sid())
    assert r.display == "text" and [t.node for t in r.trace] == ["input_guard", "router", "finalize"]


def test_logs_hold_only_masked_text(scripted, fake_guard):
    text = "hello, it's Jake"
    fake_guard({"check_user_message": GuardCheck("ALLOW_MASKED", "Masked", (PiiSpan(1, 12, 16, "[PERSON:FIRST_NAME#1]", "person_or_place"),))})
    scripted["PiiJudge"] = PiiJudge(judgements=[PiiJudgement(span=1, verdict="real_person_or_address")])
    s = sid()
    r = run_agent(text, s)
    logged = (settings.log_dir / "runs" / f"{r.run_id}.json").read_text()
    assert "Jake" not in logged and "Jake" not in r.transcript
    history = get_graph().get_state({"configurable": {"thread_id": s}}).values["history"]
    assert "Jake" not in json.dumps(history)


def test_memory_keeps_five_turns(scripted):
    s = sid()
    for i in range(7):
        run_agent(f"hello {i}", s)
    assert len(get_graph().get_state({"configurable": {"thread_id": s}}).values["history"]) == 5


def test_finalize_adds_only_new_products_to_memory():
    rec = {"rank": 1, "doc_id": "amz-2", "title": "B", "price": 5.0}
    state = {"run_id": "r1", "session_id": "s", "started_at": 0.0, "masked": "x", "final_kind": "answer", "trace": [],
             "router": RouterOutput(task="find_products").model_dump(), "answer": AnswerOutput(outcome="recommend", picks=[AnswerPick(product="amz-2")], lead="B.").model_dump(),
             "recommendations": [rec], "evidence": {"products": [{"doc_id": "amz-2", "hit": {"doc_id": "amz-2", "title": "B", "price": 5.0}, "found_for": "candidates"}]},
             "shown_products": [{"doc_id": "amz-1", "title": "A", "shown_turn": 1, "shown_rank": 1}]}
    out = finalize_node(state)
    assert [(p["doc_id"], p["shown_turn"], p["shown_rank"]) for p in out["shown_products"]] == [("amz-2", 2, 1)]
