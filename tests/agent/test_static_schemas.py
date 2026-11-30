"""Every LLM call uses a fixed schema: a schema built per turn (enums of this turn's ids) costs Anthropic a new
grammar compile, measured at +5 to 6 s per call. Ids are validated in code instead (stated in each prompt)."""
from voice_commerce.agent.nodes.answerer import answerer_node
from voice_commerce.agent.nodes.critic import critic_node
from voice_commerce.agent.nodes.planner import planner_node
from voice_commerce.agent.nodes.reconcile import reconcile_listings
from voice_commerce.agent.nodes.router import router_node
from voice_commerce.schemas import (
    AnswerOutput,
    AnswerPick,
    CriticOutput,
    Evidence,
    EvidenceProduct,
    Need,
    ProductHit,
    Recommendation,
    ReconcileOutput,
    RouterOutput,
    Strategy,
)

HIT = ProductHit(doc_id="amz-1", title="Safari puzzle", price=9.99)
EV = Evidence(products=[EvidenceProduct(doc_id="amz-1", hit=HIT, found_for="candidates")])
R = RouterOutput(task="find_products", needs=[Need(id="n1", dimension="price", relation="at_most", number=15, strength="must", quote="q")])


def test_router_uses_the_fixed_schema(fake_llm):
    fake_llm["RouterOutput"] = RouterOutput(task="chitchat")
    router_node({"masked": "hi", "history": [], "shown_products": [{"doc_id": "amz-1", "title": "t"}], "trace": []})
    assert fake_llm["_schemas"] == ["RouterOutput"]


def test_planner_uses_the_fixed_schema(fake_llm):
    fake_llm["Strategy"] = Strategy(catalog_search=True)
    planner_node({"router": R.model_dump(), "masked": "x", "shown_products": [], "trace": []})
    assert fake_llm["_schemas"] == ["Strategy"]


def test_answerer_uses_the_fixed_schema(fake_llm):
    fake_llm["AnswerOutput"] = AnswerOutput(outcome="recommend", picks=[AnswerPick(product="amz-1")], lead="x")
    answerer_node({"router": R.model_dump(), "strategy": Strategy(catalog_search=True).model_dump(), "evidence": EV.model_dump(), "masked": "x", "trace": []})
    assert fake_llm["_schemas"] == ["AnswerOutput"]


def test_critic_uses_the_fixed_schema(fake_llm):
    fake_llm["CriticOutput"] = CriticOutput()
    critic_node({"router": R.model_dump(), "evidence": EV.model_dump(), "answer": AnswerOutput(outcome="recommend", picks=[AnswerPick(product="amz-1")], lead="x").model_dump(),
                 "recommendations": [Recommendation(rank=1, doc_id="amz-1", title="t", price=9.99).model_dump()], "masked": "x", "trace": []})
    assert fake_llm["_schemas"] == ["CriticOutput", "CriticOutput"]   # two independent checks


def test_reconcile_uses_the_fixed_schema(fake_llm):
    fake_llm["ReconcileOutput"] = ReconcileOutput()
    reconcile_listings(EV.products, [{"cite_id": "W1", "title": "x", "url": "u", "for_product": "amz-1"}], set())
    assert fake_llm["_schemas"] == ["ReconcileOutput"]


def test_unknown_ids_from_a_fixed_schema_are_dropped_in_code(fake_llm):
    fake_llm["AnswerOutput"] = AnswerOutput(outcome="recommend", picks=[AnswerPick(product="amz-999"), AnswerPick(product="amz-1")], lead="x")
    out = answerer_node({"router": R.model_dump(), "strategy": Strategy(catalog_search=True).model_dump(), "evidence": EV.model_dump(), "masked": "x", "trace": []})
    assert [x["doc_id"] for x in out["recommendations"]] == ["amz-1"] and "amz-999" in str(out["trace"][-1]["data"])
