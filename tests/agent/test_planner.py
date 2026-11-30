"""Planner: a structured strategy (where to look, what to find, how to compare), validated in code; tool budget."""
from voice_commerce.agent.nodes.planner import (
    Budget,
    default_strategy,
    planner_node,
    strategy_schema,
    tool_budget,
    validate_strategy,
)
from voice_commerce.schemas import AskFor, NamedProduct, Need, RouterOutput, Strategy


def _router(asks=(), named=(), needs=None, task="find_products", referenced=()):
    needs = needs if needs is not None else [Need(id="n1", dimension="price", relation="at_most", number=15, strength="must", quote="x"),
                                             Need(id="n2", dimension="price", relation="lower_is_better", strength="preference", quote="y")]
    return RouterOutput(task=task, needs=needs, asks_for=[AskFor(info=a, quote="q") for a in asks],
                        named_products=[NamedProduct(id=p, name=p, quote="q") for p in named], referenced_products=list(referenced))


def test_web_check_only_when_asked():
    s, notes = validate_strategy(Strategy(catalog_search=True, web_check="current_price", catalog_find=["candidates"]), _router())
    assert s.web_check == "none" and s.web_for is None and notes


def test_named_products_are_always_covered():
    s, notes = validate_strategy(Strategy(catalog_search=True, catalog_find=["candidates"]), _router(named=["p1", "p2"]))
    assert s.catalog_named == ["p1", "p2"] and "named_products" in s.catalog_find and notes


def test_unknown_ids_are_dropped():
    s, notes = validate_strategy(Strategy(catalog_search=True, catalog_find=["candidates"], catalog_use_needs=["n1", "n9"], criteria=["n2", "n7", "price"]), _router())
    assert s.catalog_use_needs == ["n1"] and s.criteria == ["n2", "price"] and len(notes) == 2


def test_budget_counts():
    s = Strategy(catalog_search=True, web_check="current_price", catalog_find=["named_products"], catalog_named=["p1", "p2"], web_for="found_products")
    assert tool_budget(s, _router(named=["p1", "p2"], asks=["current_price"]), 0) == Budget(rag=3, web=3)
    assert tool_budget(Strategy(catalog_search=False, web_check="current_price", web_for="referenced_products"), _router(asks=["current_price"]), 2) == Budget(rag=0, web=2)
    assert tool_budget(Strategy(catalog_search=False), _router(), 3) == Budget(rag=0, web=0)


def test_budget_respects_the_cap():
    s = Strategy(catalog_search=True, web_check="current_price", catalog_find=["candidates", "named_products"], catalog_named=[f"p{i}" for i in range(1, 8)], web_for="found_products")
    b = tool_budget(s, _router(named=[f"p{i}" for i in range(1, 8)], asks=["current_price"]), 0)
    assert b.rag + b.web <= 8 and b.rag >= 1


def test_schema_limits_ids_to_the_turn():
    S = strategy_schema(["n1", "n2"], ["p1"])
    assert S(catalog_search=True, catalog_use_needs=["n1"], catalog_named=["p1"]).catalog_named == ["p1"]


def test_default_strategy():
    s = default_strategy(_router(asks=["current_price"], referenced=["amz-1", "amz-2"], task="product_question"), 2)
    assert s.catalog_search is False and s.web_check == "current_price" and s.web_for == "referenced_products"
    s = default_strategy(_router(), 0)
    assert s.catalog_search is True and s.catalog_use_needs == ["n1", "n2"] and s.web_check == "none"


def test_planner_degrades_to_default_strategy(fake_llm):
    fake_llm["Strategy"] = RuntimeError("timeout")
    out = planner_node({"router": _router().model_dump(), "masked": "a puzzle", "shown_products": [], "trace": []})
    assert out["strategy"]["catalog_search"] is True and out["trace"][-1]["data"]["degraded"]
    assert out["budget"] == {"rag": 2, "web": 0}
