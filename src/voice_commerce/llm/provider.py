"""Shared LLM and embedding factory (hosted APIs only). Maintained by C, usable by everyone.

It ships working so that nobody waits on anybody: A uses `get_embeddings()` (and optionally
`get_chat_model("fast")` for attribute extraction), C uses `get_chat_model()` in every node, and E
may use it for LLM-judge scoring.

    get_chat_model(role="default" | "fast") -> BaseChatModel   # settings.llm_model / llm_model_fast
    get_embeddings() -> Embeddings                            # settings.embedding_model

Both take LangChain "provider:model" strings, so changing provider is an `.env` edit:
    LLM_MODEL=anthropic:claude-opus-5-5 | openai:<model> | google_genai:<model>
    EMBEDDING_MODEL=openai:text-embedding-3-small | google_genai:<model> | cohere:<model>

Never import a provider SDK anywhere else. C adds a `structured()` helper here for schema-constrained
output. Note: Claude Opus 5.5 / Sonnet 5.5 reject forced tool_choice, so use
`with_structured_output(..., method="json_schema")` for anthropic models.
"""
from __future__ import annotations

from functools import lru_cache

from voice_commerce.config import settings


@lru_cache(maxsize=None)
def get_chat_model(role: str = "default"):
    from langchain.chat_models import init_chat_model

    model = settings.llm_model_fast if role == "fast" and settings.llm_model_fast else settings.llm_model
    kwargs = {"max_tokens": settings.llm_max_tokens}
    if settings.llm_base_url:
        kwargs["base_url"] = settings.llm_base_url
    return init_chat_model(model, **kwargs)


@lru_cache(maxsize=None)
def get_embeddings():
    from langchain.embeddings import init_embeddings

    return init_embeddings(settings.embedding_model)
