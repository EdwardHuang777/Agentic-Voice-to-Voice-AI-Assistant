"""All runtime configuration, read from environment variables (and `.env` at the repo root).

Nothing in the codebase should read `os.environ` directly or hard-code a model/provider: import
`settings` from here instead. Swapping the LLM, embedding model, reranker, ASR/TTS backend, or
web-search provider must only ever need an `.env` change (INSTRUCTION.md "Model-Agnostic Requirement").

**Every model runs behind a hosted API.** Nothing is loaded locally (no local LLM, Whisper, embedding
model, or TTS model), so the project runs the same on every member's laptop.

Each member edits only their own section below. Add a new setting with a default, and add it to
`.env.example` in the same PR.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env", override=False)


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _env_bool(name: str, default: bool = False) -> bool:
    return _env(name, str(default)).lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    return float(_env(name, str(default)))


def _env_int(name: str, default: int) -> int:
    return int(_env(name, str(default)))


def _path(name: str, default: str) -> Path:
    p = Path(_env(name, default))
    return p if p.is_absolute() else REPO_ROOT / p


@dataclass(frozen=True)
class Settings:
    # ── Shared LLM / embedding APIs (used through voice_commerce.llm) ─────────────────────────
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "anthropic:claude-opus-5-5"))
    llm_model_fast: str = field(default_factory=lambda: _env("LLM_MODEL_FAST", ""))  # optional cheaper model
    llm_thinking: str = field(default_factory=lambda: _env("LLM_THINKING", "disabled"))  # anthropic:* only: disabled | adaptive (adaptive thinking tokens count against LLM_MAX_TOKENS)
    llm_max_tokens: int = field(default_factory=lambda: _env_int("LLM_MAX_TOKENS", 8000))
    # OpenAI reasoning models (gpt-5/6 families) reject function calling unless this is "none"; empty = not sent
    llm_reasoning_effort: str = field(default_factory=lambda: _env("LLM_REASONING_EFFORT", ""))
    llm_base_url: str = field(default_factory=lambda: _env("LLM_BASE_URL", ""))  # OpenAI-compatible hosted gateway
    embedding_model: str = field(default_factory=lambda: _env("EMBEDDING_MODEL", "openai:text-embedding-3-small"))

    # ── A (wwang0731) · retrieval ─────────────────────────────────────────────────────────────────────────
    raw_csv: Path = field(default_factory=lambda: _path(
        "RAW_CSV", "data/raw/marketing_sample_for_amazon_com-ecommerce__20200101_20200131__10k_data.csv"))
    products_path: Path = field(default_factory=lambda: _path("PRODUCTS_PATH", "data/processed/products.parquet"))
    index_dir: Path = field(default_factory=lambda: _path("INDEX_DIR", "data/index"))
    retrieval_mode: str = field(default_factory=lambda: _env("RETRIEVAL_MODE", "hybrid"))  # hybrid | vector | bm25
    reranker_model: str = field(default_factory=lambda: _env("RERANKER_MODEL", ""))  # e.g. cohere:rerank-v3.5; empty = off
    cohere_api_key: str = field(default_factory=lambda: _env("COHERE_API_KEY"), repr=False)
    # Enrichment from Amazon Reviews 2023 (HF McAuley-Lab), joined on ASIN: ratings, brand, review snippets
    enrich_dir: Path = field(default_factory=lambda: _path("ENRICH_DIR", "data/processed/amazon2023"))
    enrich_categories_raw: str = field(default_factory=lambda: _env("ENRICH_CATEGORIES", "Toys_and_Games,Baby_Products"))
    enrich_max_reviews: int = field(default_factory=lambda: _env_int("ENRICH_MAX_REVIEWS", 5))  # kept per product
    reviews_path: Path = field(default_factory=lambda: _path("REVIEWS_PATH", "data/processed/reviews.parquet"))

    # ── B (EdwardHuang777) · MCP server ────────────────────────────────────────────────────────────────────────
    mcp_transport: str = field(default_factory=lambda: _env("MCP_TRANSPORT", "streamable-http"))  # streamable-http | stdio
    mcp_host: str = field(default_factory=lambda: _env("MCP_HOST", "127.0.0.1"))
    mcp_port: int = field(default_factory=lambda: _env_int("MCP_PORT", 8765))
    web_search_provider: str = field(default_factory=lambda: _env("WEB_SEARCH_PROVIDER", "mock"))  # serper | mock
    web_cache_ttl_s: int = field(default_factory=lambda: _env_int("WEB_CACHE_TTL_S", 180))  # spec: 60-300 s
    web_rate_limit_per_min: int = field(default_factory=lambda: _env_int("WEB_RATE_LIMIT_PER_MIN", 30))  # upstream API calls
    rag_rate_limit_per_min: int = field(default_factory=lambda: _env_int("RAG_RATE_LIMIT_PER_MIN", 300))
    # Per attempt; one retry on 5xx. Keep 2 x timeout + backoff under the agent's 20 s per-call budget.
    web_timeout_s: float = field(default_factory=lambda: _env_float("WEB_TIMEOUT_S", 6.0))
    web_country: str = field(default_factory=lambda: _env("WEB_COUNTRY", "us"))  # search market (Serper gl)
    web_allowed_domains: str = field(default_factory=lambda: _env("WEB_ALLOWED_DOMAINS", ""))  # comma list; empty = any
    web_mock_fixtures: Path = field(default_factory=lambda: _path("WEB_MOCK_FIXTURES", "tests/fixtures/web_mock.json"))
    serper_api_key: str = field(default_factory=lambda: _env("SERPER_API_KEY"), repr=False)

    # ── C (Leo37257) · agent ─────────────────────────────────────────────────────────────────────────────
    tools_mock: bool = field(default_factory=lambda: _env_bool("TOOLS_MOCK", False))  # C (Leo37257)'s client serves fixtures, no MCP
    # Guardrails: deterministic rules always run; ProofAgent Nano (MCP) checks input, web results and replies.
    proofagent_mcp_url: str = field(default_factory=lambda: _env("PROOFAGENT_MCP_URL", "https://nano.proofagent.ai/mcp"))
    # Agent: tool calls per turn (ceiling over the planner's budget) and A's calibrated "not in the catalog" score.
    tool_budget_cap: int = field(default_factory=lambda: _env_int("TOOL_BUDGET_CAP", 8))
    relevance_floor: float = field(default_factory=lambda: _env_float("RELEVANCE_FLOOR", 0.45))
    # A matched live price outside [low, high] x the catalog price is not used (used / resale / part, bundle / other pack).
    live_price_low: float = field(default_factory=lambda: _env_float("LIVE_PRICE_LOW", 0.40))
    live_price_high: float = field(default_factory=lambda: _env_float("LIVE_PRICE_HIGH", 3.0))
    proofagent_api_key: str = field(default_factory=lambda: _env("PROOFAGENT_API_KEY"), repr=False)

    # ── D (T0MYYY) · voice + UI ────────────────────────────────────────────────────────────────────────
    # One ElevenLabs key serves ASR (Scribe) and TTS. Empty model/voice = the provider's default.
    elevenlabs_api_key: str = field(default_factory=lambda: _env("ELEVENLABS_API_KEY"), repr=False)
    asr_provider: str = field(default_factory=lambda: _env("ASR_PROVIDER", "elevenlabs"))  # elevenlabs | openai | mock
    asr_model: str = field(default_factory=lambda: _env("ASR_MODEL", ""))
    tts_provider: str = field(default_factory=lambda: _env("TTS_PROVIDER", "elevenlabs"))  # elevenlabs | openai | mock
    tts_model: str = field(default_factory=lambda: _env("TTS_MODEL", ""))
    tts_voice: str = field(default_factory=lambda: _env("TTS_VOICE", ""))
    tts_max_seconds: float = field(default_factory=lambda: _env_float("TTS_MAX_SECONDS", 15.0))

    # ── Consumers' switches: force an upstream interface to return fixture data ───────────────
    agent_mock: bool = field(default_factory=lambda: _env_bool("AGENT_MOCK", False))  # run_agent -> fixture
    log_dir: Path = field(default_factory=lambda: _path("LOG_DIR", "logs"))

    @property
    def web_allowed_domain_list(self) -> list[str]:
        return [d.strip().lower() for d in self.web_allowed_domains.split(",") if d.strip()]

    @property
    def enrich_categories(self) -> list[str]:
        return [c.strip() for c in self.enrich_categories_raw.split(",") if c.strip()]

    @property
    def mcp_url(self) -> str:
        return f"http://{self.mcp_host}:{self.mcp_port}/mcp"


settings = Settings()
