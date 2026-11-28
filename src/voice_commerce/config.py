"""All runtime configuration, read from environment variables (and `.env` at the repo root).

Nothing in the codebase should read `os.environ` directly or hard-code a model/provider: import
`settings` from here instead. Swapping the LLM, embedding model, ASR/TTS backend, or web-search
provider must only ever need an `.env` change (INSTRUCTION.md "Model-Agnostic Requirement").

Add a new setting here (with a default) and in `.env.example` in the same PR.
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
    # ── LLM (C) ──────────────────────────────────────────────────────────────────────────────
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "anthropic:claude-opus-5-5"))
    llm_model_fast: str = field(default_factory=lambda: _env("LLM_MODEL_FAST", ""))  # optional cheaper model for router/critic
    llm_max_tokens: int = field(default_factory=lambda: _env_int("LLM_MAX_TOKENS", 2048))
    llm_base_url: str = field(default_factory=lambda: _env("LLM_BASE_URL", ""))  # for OpenAI-compatible local servers

    # ── Data + retrieval (A) ─────────────────────────────────────────────────────────────────
    raw_csv: Path = field(default_factory=lambda: _path(
        "RAW_CSV", "data/raw/marketing_sample_for_amazon_com-ecommerce__20200101_20200131__10k_data.csv"))
    products_path: Path = field(default_factory=lambda: _path("PRODUCTS_PATH", "data/processed/products.parquet"))
    index_dir: Path = field(default_factory=lambda: _path("INDEX_DIR", "data/index"))
    embedding_model: str = field(default_factory=lambda: _env("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"))
    reranker_model: str = field(default_factory=lambda: _env("RERANKER_MODEL", ""))  # empty = reranker off
    device: str = field(default_factory=lambda: _env("DEVICE", "auto"))  # auto | cpu | mps | cuda

    # ── MCP server + tools (B) ───────────────────────────────────────────────────────────────
    mcp_transport: str = field(default_factory=lambda: _env("MCP_TRANSPORT", "streamable-http"))  # streamable-http | stdio
    mcp_host: str = field(default_factory=lambda: _env("MCP_HOST", "127.0.0.1"))
    mcp_port: int = field(default_factory=lambda: _env_int("MCP_PORT", 8765))
    web_search_provider: str = field(default_factory=lambda: _env("WEB_SEARCH_PROVIDER", "mock"))  # serper | tavily | brave | mock
    web_cache_ttl_s: int = field(default_factory=lambda: _env_int("WEB_CACHE_TTL_S", 180))
    web_rate_limit_per_min: int = field(default_factory=lambda: _env_int("WEB_RATE_LIMIT_PER_MIN", 30))
    web_allowed_domains: str = field(default_factory=lambda: _env("WEB_ALLOWED_DOMAINS", ""))  # comma list; empty = any
    web_mock_fixtures: Path = field(default_factory=lambda: _path("WEB_MOCK_FIXTURES", "tests/fixtures/web_mock.json"))
    serper_api_key: str = field(default_factory=lambda: _env("SERPER_API_KEY"), repr=False)
    tavily_api_key: str = field(default_factory=lambda: _env("TAVILY_API_KEY"), repr=False)
    brave_api_key: str = field(default_factory=lambda: _env("BRAVE_API_KEY"), repr=False)

    # ── Voice (D) ────────────────────────────────────────────────────────────────────────────
    asr_backend: str = field(default_factory=lambda: _env("ASR_BACKEND", "faster_whisper"))  # faster_whisper | openai | mock
    asr_model: str = field(default_factory=lambda: _env("ASR_MODEL", "small"))
    tts_backend: str = field(default_factory=lambda: _env("TTS_BACKEND", "openai"))  # openai | kokoro | system | mock
    tts_model: str = field(default_factory=lambda: _env("TTS_MODEL", "gpt-4o-mini-tts"))
    tts_voice: str = field(default_factory=lambda: _env("TTS_VOICE", "alloy"))
    tts_max_seconds: float = field(default_factory=lambda: _env_float("TTS_MAX_SECONDS", 15.0))

    # ── Safety + evaluation (E) ──────────────────────────────────────────────────────────────
    guardrail_provider: str = field(default_factory=lambda: _env("GUARDRAIL_PROVIDER", "rules"))  # rules | llm | proofagent_nano
    proofagent_api_key: str = field(default_factory=lambda: _env("PROOFAGENT_API_KEY"), repr=False)

    # ── Dev switches ─────────────────────────────────────────────────────────────────────────
    agent_mock: bool = field(default_factory=lambda: _env_bool("AGENT_MOCK", False))  # run_agent returns a fixture
    tools_mock: bool = field(default_factory=lambda: _env_bool("TOOLS_MOCK", False))  # tool client returns fixtures, no MCP
    log_dir: Path = field(default_factory=lambda: _path("LOG_DIR", "logs"))

    @property
    def web_allowed_domain_list(self) -> list[str]:
        return [d.strip().lower() for d in self.web_allowed_domains.split(",") if d.strip()]

    @property
    def mcp_url(self) -> str:
        return f"http://{self.mcp_host}:{self.mcp_port}/mcp"


settings = Settings()
