"""LLM factory. Owner: C.

Contract
--------
get_chat_model(role="default") -> langchain_core.language_models.BaseChatModel

* Reads `settings.llm_model`, a LangChain "provider:model" string, and builds it with
  `langchain.chat_models.init_chat_model`. Examples:
      anthropic:claude-opus-5-5    openai:gpt-5-mini    ollama:qwen3:4b    google_genai:gemini-2.5-flash
* `role` lets cheap nodes (router, critic) use `settings.llm_model_fast` when it is set.
* Never import a provider SDK anywhere else in the codebase. Swapping providers = editing `.env`.
* Structured output: provide a helper `structured(model_cls, system, user)` that picks the right
  `with_structured_output(method=...)` per provider. Claude Opus 5.5 / Sonnet 5.5 reject forced
  tool_choice, so use method="json_schema" for Anthropic. Smoke-test with at least two providers.
* Log every call (prompt name + hash, model, latency) via `logging_utils.append_jsonl("prompts", ...)`.
"""
from __future__ import annotations


def get_chat_model(role: str = "default"):
    raise NotImplementedError("TODO(C): init_chat_model(settings.llm_model or settings.llm_model_fast)")
