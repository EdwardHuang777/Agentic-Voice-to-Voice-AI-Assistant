"""Retriever: task list, a bounded tool-calling loop, must-need filters enforced in code, the evidence package.
TOOLS_MOCK=1 serves tests/fixtures (three catalog hits; max_price filters them)."""
import json

from voice_commerce.agent.guardrails.proofagent import GuardCheck
from voice_commerce.agent.nodes import retriever
from voice_commerce.agent.nodes.planner import Budget
from voice_commerce.agent.nodes.retriever import MAX_ROUNDS, Task, enforce_filters, llm_tool_specs, retriever_node
from voice_commerce.schemas import NamedProduct, Need, RouterOutput, Strategy

PRICE15 = Need(id="n1", dimension="price", relation="at_most", number=15, strength="must", quote="x")
WOOD = Need(id="n2", dimension="material", relation="must_have", value="wood", strength="preference", quote="y")


B2 = Budget(2, 0)


def _state(strategy=None, budget=B2, needs=(WOOD,), named=(), referenced=(), shown=(), asks=()):
    r = RouterOutput(task="find_products", needs=list(needs), named_products=[NamedProduct(id=p, name=f"{p} puzzle", quote="q") for p in named],
                     referenced_products=list(referenced))
    s = strategy or Strategy(catalog_search=True, catalog_find=["candidates"], catalog_use_needs=[n.id for n in needs])
    return {"router": r.model_dump(), "strategy": s.model_dump(), "budget": {"rag": budget.rag, "web": budget.web},
            "masked": "a wooden toy", "shown_products": list(shown), "trace": [], "tool_calls": [], "safety": []}


def _rag(task="t1", relaxed=(), **args):
    return ("rag_search", {"task_id": task, "relaxed_needs": list(relaxed), "query": "wooden toy", "k": 5, **args})


def test_must_filters_are_enforced():
    needs = [PRICE15, Need(id="n3", dimension="material", relation="must_not_have", value="plastic", strength="must", quote="z"),
             Need(id="n4", dimension="age", relation="equals", number=3, strength="must", quote="w"), WOOD]
    f = enforce_filters({"query": "puzzle", "filters": {"max_price": 40, "must_have_terms": ["wood"]}}, needs)["filters"]
    assert f["max_price"] == 15 and f["exclude_terms"] == ["plastic"] and f["child_age_years"] == 3
    assert f["must_have_terms"] == ["wood"]          # a preference the LLM chose to filter on stays


def test_tool_specs_carry_task_and_relaxed_needs():
    specs = llm_tool_specs([Task(id="t1", kind="candidates")], ["n2"])
    rag = next(s for s in specs if s["name"] == "rag_search")
    assert rag["parameters"]["properties"]["task_id"]["enum"] == ["t1"] and "task_id" in rag["parameters"]["required"]
    assert rag["parameters"]["properties"]["relaxed_needs"]["items"]["enum"] == ["n2"]


def test_one_round_when_the_search_succeeds(fake_chat, fake_guard):
    fake_guard()
    fake_chat.calls = [[_rag()]]
    out = retriever_node(_state())
    assert fake_chat.invocations == 1 and out["tasks"][0]["status"] == "done"
    assert [p["doc_id"] for p in out["evidence"]["products"]] and out["tool_calls"][0]["tool"] == "rag.search"
    assert "task_id" not in out["tool_calls"][0]["args"]


def test_calls_over_budget_are_dropped(fake_chat, fake_guard):
    fake_guard()
    fake_chat.calls = [[_rag(query="a"), _rag(query="b")]]
    out = retriever_node(_state(budget=Budget(1, 0)))
    assert len(out["tool_calls"]) == 1 and "over budget" in json.dumps(out["trace"])


def test_no_calls_means_no_results(fake_chat, fake_guard):
    fake_guard()
    fake_chat.calls = [[]]
    out = retriever_node(_state())
    assert out["evidence"]["not_found"] == [{"task": "candidates", "reason": "no_results"}]


def test_empty_search_allows_one_relaxed_retry(fake_chat, fake_guard):
    fake_guard()
    fake_chat.calls = [[_rag(filters={"max_price": 1})], [_rag(relaxed=["n2"])]]
    out = retriever_node(_state(budget=Budget(2, 0)))
    assert fake_chat.invocations == 2 and out["tasks"][0]["status"] == "done" and out["evidence"]["relaxed"] == ["n2"]


def test_no_progress_stops_the_loop(fake_chat, fake_guard):
    fake_guard()
    fake_chat.calls = [[_rag(task="t9")]] * 5
    out = retriever_node(_state(budget=Budget(5, 0)))
    assert fake_chat.invocations == 1 and out["tasks"][0]["status"] == "failed"
    assert out["evidence"]["not_found"][0]["reason"] == "loop_stopped"


def test_round_limit(fake_chat, fake_guard):
    fake_guard()
    s = Strategy(catalog_search=True, catalog_find=["named_products"], catalog_named=["p1", "p2", "p3"])
    fake_chat.calls = [[_rag(task=t, filters={"max_price": 1})] for t in ("t1", "t1", "t2", "t2", "t3", "t3")]
    out = retriever_node(_state(strategy=s, budget=Budget(8, 0), named=("p1", "p2", "p3")))
    assert fake_chat.invocations == MAX_ROUNDS and any(t["reason"] == "loop_stopped" for t in out["tasks"])


def test_deadline_stops_the_loop(fake_chat, fake_guard, monkeypatch):
    fake_guard()
    monkeypatch.setattr(retriever, "LOOP_DEADLINE_S", 0.0)
    fake_chat.calls = [[_rag(filters={"max_price": 1})], [_rag()]]
    assert retriever_node(_state())["tasks"][0]["status"] == "failed" and fake_chat.invocations == 1


def test_low_relevance_fails_the_task(fake_chat, fake_guard, monkeypatch):
    fake_guard()
    monkeypatch.setattr(retriever, "_floor", lambda: 0.95)
    fake_chat.calls = [[_rag()]]
    out = retriever_node(_state())
    assert out["evidence"]["not_found"] == [{"task": "candidates", "reason": "low_relevance"}] and out["evidence"]["products"] == []


def test_price_check_for_referenced_products(fake_chat, fake_guard):
    fake_guard()
    shown = [{"doc_id": "amz-e757234fce03", "title": "Crayola Farm Animals Wooden Puzzle", "brand": "Crayola", "sku": "B07PL1C15D", "price": 19.99}]
    s = Strategy(catalog_search=False, web_check="current_price", web_for="referenced_products")
    fake_chat.calls = [[("web_search", {"task_id": "t1", "relaxed_needs": [], "query": "Crayola Farm Animals Wooden Puzzle", "max_results": 3, "mode": "shopping"})]]
    out = retriever_node(_state(strategy=s, budget=Budget(0, 1), referenced=("amz-e757234fce03",), shown=shown))
    assert [t["tool"] for t in out["tool_calls"]] == ["web.search"]
    assert out["evidence"]["products"][0]["found_for"] == "referenced" and out["evidence"]["live"]


def test_web_results_blocked_by_proofagent_are_dropped(fake_chat, fake_guard):
    fake_guard({"check_tool_result": GuardCheck("BLOCK", "Prompt injection")})
    shown = [{"doc_id": "amz-1", "title": "Crayola Farm Animals Wooden Puzzle", "brand": "Crayola", "price": 19.99}]
    s = Strategy(catalog_search=False, web_check="current_price", web_for="referenced_products")
    fake_chat.calls = [[("web_search", {"task_id": "t1", "relaxed_needs": [], "query": "Crayola Farm Animals Wooden Puzzle"})]]
    out = retriever_node(_state(strategy=s, budget=Budget(0, 1), referenced=("amz-1",), shown=shown))
    assert out["evidence"]["live"] and all(x["match"] == "unchecked" for x in out["evidence"]["live"])
    assert {"task": "price_check amz-1", "reason": "blocked_by_guardrail"} in out["evidence"]["not_found"]


def test_retriever_degrades_to_one_coded_search(fake_chat, fake_guard):
    fake_guard()
    fake_chat.calls = [RuntimeError("timeout")]
    out = retriever_node(_state(needs=(PRICE15, WOOD)))
    assert len(out["tool_calls"]) == 1 and out["tool_calls"][0]["args"]["filters"]["max_price"] == 15
    assert out["trace"][-1]["data"]["degraded"]


def test_must_filters_use_the_users_words_when_value_is_empty():
    n = Need(id="n1", dimension="brand", relation="equals", value="", strength="must", quote="Melissa and Doug")
    assert enforce_filters({"query": "puzzle"}, [n])["filters"]["brand"] == "Melissa and Doug"


def test_low_relevance_gets_one_rewrite_before_giving_up():
    from voice_commerce.agent.nodes.retriever import Task, _Run
    run = _Run.__new__(_Run)
    run.hits, run.found_for, run.exclude = {}, {}, set()
    t = Task(id="t1", kind="candidates")
    t.attempts = 1
    low = [{"doc_id": "amz-1", "score": 0.40, "match_reasons": ["vector"]}]
    run._rag_results(t, low)
    assert t.status == "pending" and t.last_outcome == "low_relevance"
    t.attempts = 2
    run._rag_results(t, low)
    assert t.status == "failed" and t.reason == "low_relevance"


def test_shown_products_are_left_out_when_the_shopper_wants_others(fake_chat, fake_guard):
    fake_guard()
    from voice_commerce.schemas import RouterOutput
    crayola = "amz-e757234fce03"
    shown = [{"doc_id": crayola, "title": "Crayola", "price": 19.99}]
    st = _state()
    st["router"] = RouterOutput(task="find_products", relation_to_previous="modifies_previous_request", wants_other_products=True).model_dump()
    st["shown_products"] = shown
    fake_chat.calls = [[_rag()]]
    out = retriever_node(st)
    ids = [p["doc_id"] for p in out["evidence"]["products"]]
    assert ids and crayola not in ids


def test_context_reaches_the_retriever_but_is_never_a_filter(fake_chat, fake_guard):
    fake_guard()
    from voice_commerce.schemas import RouterOutput
    st = _state()
    st["router"] = RouterOutput(task="find_products", context="six years old, blind").model_dump()
    fake_chat.calls = [[_rag()]]
    out = retriever_node(st)
    assert "blind" in fake_chat.messages[0][1].content and "blind" not in json.dumps(out["tool_calls"][0]["args"])


def test_retry_after_a_miss_drops_the_category_guess(fake_chat, fake_guard, monkeypatch):
    """rag-005: the LLM's `category: Puzzles` excluded a product filed under Learning & Education, and the retry
    repeated it. After a miss the category is dropped; the must needs stay."""
    from voice_commerce.schemas import RagSearchOutput
    fake_guard()
    seen: list[dict] = []

    class Client:
        def llm_tools(self):
            from voice_commerce.agent.mcp_client import ToolClient
            return ToolClient(mock=True).llm_tools()

        def call(self, tool, args):
            seen.append(args.get("filters") or {})
            return RagSearchOutput.model_validate({"query": args["query"], "k": 5, "mode": "hybrid", "filters_applied": {}, "results": []})

    monkeypatch.setattr(retriever, "get_tool_client", lambda: Client())
    fake_chat.calls = [[_rag(filters={"category": "Puzzles"})], [_rag(filters={"category": "Puzzles"})]]
    retriever_node(_state(budget=Budget(2, 0), needs=(PRICE15,)))
    assert seen[0].get("category") == "Puzzles"
    assert "category" not in seen[1] and seen[1].get("max_price") == 15
