"""Fixtures for the agent tests: a scripted LLM, a scripted tool-calling model and a scripted ProofAgent."""
from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage

from voice_commerce.agent.guardrails.proofagent import GuardCheck
from voice_commerce.llm import provider


@pytest.fixture
def fake_llm(monkeypatch):
    """provider.structured scripted by schema name: handlers[name] = object | callable(user) | Exception.
    Dynamic schemas (subclasses built per turn) match by their first base class's name. Calls are recorded in
    handlers["_seen"] as (schema name, user message)."""
    handlers: dict = {"_seen": [], "_schemas": []}

    def structured(schema, system, user, role="default", *, node="", prompt_id=""):
        handlers["_schemas"].append(schema.__name__)
        names = [schema.__name__] + [b.__name__ for b in schema.__mro__[1:]]
        name = next((n for n in names if n in handlers), schema.__name__)
        handlers["_seen"].append((name, user))
        if name not in handlers:
            raise RuntimeError(f"no scripted output for {name}")
        h = handlers[name]
        out = h(user) if callable(h) and not isinstance(h, type) else h
        if isinstance(out, Exception):
            raise out
        return schema.model_validate(out.model_dump()) if hasattr(out, "model_dump") else out

    monkeypatch.setattr(provider, "structured", structured)
    return handlers


class _Guard:
    def __init__(self, results):
        self.results, self.calls = results, []

    def check(self, tool, text):
        self.calls.append((tool, text))
        r = self.results.get(tool, self.results.get("*"))
        if isinstance(r, Exception):
            raise r
        return r(text) if callable(r) else r


@pytest.fixture
def fake_guard(monkeypatch):
    """fake_guard({"check_user_message": GuardCheck(...), "*": GuardCheck(...)}) patches every get_proofagent()."""
    def install(results=None):
        g = _Guard(results or {"*": GuardCheck("ALLOW", "test")})
        import voice_commerce.agent.guardrails.proofagent as pa
        monkeypatch.setattr(pa, "get_proofagent", lambda: g)
        for mod in ("guard", "retriever", "output_guard"):
            try:
                m = __import__(f"voice_commerce.agent.nodes.{mod}", fromlist=["x"])
                if hasattr(m, "get_proofagent"):
                    monkeypatch.setattr(m, "get_proofagent", lambda: g)
            except ImportError:
                pass
        return g
    return install


class FakeChat:
    """get_chat_model() stand-in: bind_tools(specs) returns itself; invoke pops the next scripted list of
    (tool name, args) and returns them as AIMessage.tool_calls. An Exception in the script is raised."""
    def __init__(self):
        self.calls: list = []
        self.invocations = 0
        self.specs = None
        self.messages = []

    def bind_tools(self, specs):
        self.specs = specs
        return self

    def invoke(self, messages):
        self.invocations += 1
        self.messages.append(messages)
        step = self.calls.pop(0) if self.calls else []
        if isinstance(step, Exception):
            raise step
        return AIMessage(content="", tool_calls=[{"name": n, "args": a, "id": f"c{self.invocations}_{i}", "type": "tool_call"}
                                                 for i, (n, a) in enumerate(step)])


@pytest.fixture
def fake_chat(monkeypatch):
    chat = FakeChat()
    monkeypatch.setattr(provider, "get_chat_model", lambda role="default": chat)
    return chat
