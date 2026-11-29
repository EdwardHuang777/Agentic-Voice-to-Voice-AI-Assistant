"""Shared data contracts. Each team member exposes exactly ONE interface, typed with these models:

    A (wwang0731)  search_products(RagSearchInput) -> RagSearchOutput          used by B (EdwardHuang777, and E (lucylyx03) for retrieval eval)
    B (EdwardHuang777)  MCP server: tools `rag.search`, `web.search`                used by C (Leo37257, over the MCP protocol)
    C (Leo37257)  run_agent(text, session_id) -> AgentResult                  used by D (T0MYYY) and E (lucylyx03)
    D (T0MYYY)  run_voice_turn(audio, session_id) -> VoiceTurn (+ the app)   used by E (lucylyx03)
    E (lucylyx03)  eval/results/summary.json  (EvalSummary)                    used by D (T0MYYY)'s evaluation tab

Every interface already exists as a stub with its final signature that returns fixture data, so
nobody waits for anybody: the owner replaces the body, and consumers keep calling the same thing.

Rules
-----
* Adding an optional field is fine in any PR.
* Renaming, removing, or changing the type of a field breaks someone else's code. That needs a PR
  approved by the owners on both sides of the boundary and by C (Leo37257, integration lead). See README "Ownership".
* `tests/test_contracts.py` validates the fixtures in `tests/fixtures/` against these models. Update the
  fixtures in the same PR when you change a model.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ════════════════════════════════════════════════════════════════════════════════════════════════
# 1. Private catalog retrieval: `rag.search`  (A · wwang0731 implements the search, B (EdwardHuang777) exposes it over MCP)
# ════════════════════════════════════════════════════════════════════════════════════════════════


class ProductFilters(BaseModel):
    """Metadata filters for `rag.search`. Every field is optional; None means "don't filter"."""

    min_price: float | None = Field(None, ge=0, description="Lowest acceptable price in USD.")
    max_price: float | None = Field(None, ge=0, description="Highest acceptable price in USD (the budget).")
    category: str | None = Field(
        None, description="Case-insensitive substring of the category path, e.g. 'Puzzles' or 'Baby Products'."
    )
    brand: str | None = Field(None, description="Case-insensitive brand/manufacturer match.")
    child_age_years: float | None = Field(
        None, ge=0, description="Keep products whose manufacturer-recommended age range includes this age."
    )
    min_rating: float | None = Field(
        None, ge=0, le=5,
        description="Minimum Amazon rating. Products without a rating (~42%) are kept and marked 'rating_unknown'.",
    )
    must_have_terms: list[str] = Field(
        default_factory=list,
        description="Terms that must appear in title/features/materials, e.g. ['wood', 'bpa-free'].",
    )
    exclude_terms: list[str] = Field(default_factory=list, description="Terms that must NOT appear.")


class RagSearchInput(BaseModel):
    query: str = Field(..., min_length=1, description="Natural-language product query (already rewritten by the planner).")
    filters: ProductFilters = Field(default_factory=ProductFilters)
    k: int = Field(5, ge=1, le=20, description="Number of products to return.")


class ProductHit(BaseModel):
    """One catalog product returned by `rag.search`. `doc_id` is the private citation id."""

    doc_id: str = Field(..., description="Stable private document id: 'amz-' + first 12 chars of 'Uniq Id'.")
    sku: str | None = Field(None, description="Amazon ASIN parsed from the product URL. Used for reconciliation.")
    title: str
    brand: str | None = None
    category: str | None = Field(None, description="Full category path, ' > ' separated.")
    price: float | None = Field(None, description="Catalog selling price in USD (Jan 2020 snapshot). None if unparseable.")
    price_display: str | None = Field(None, description="Original price string, e.g. '$12.79' or '$15.99 - $44.99'.")
    size_oz: float | None = Field(None, description="Total content size in ounces (multi-packs summed), when stated.")
    price_per_oz: float | None = Field(None, description="price / size_oz: INSTRUCTION.md's unit normalization for fair comparison.")
    unit_count: float | None = Field(None, description="Pieces/count in the package ('10Piece', '24-count'), when stated.")
    price_per_piece: float | None = Field(None, description="price / unit_count.")
    rating: float | None = Field(
        None, description="Amazon Reviews 2023 average_rating joined on ASIN (1-5); None when the product has no match. Never invented."
    )
    rating_count: int | None = Field(None, description="Number of Amazon ratings behind `rating` (Amazon Reviews 2023).")
    review_snippets: list[str] = Field(
        default_factory=list,
        description="Up to 2 short customer review excerpts (Amazon Reviews 2023), most helpful first. Quote them as reviews, not as product facts.",
    )
    ingredients: str | None = Field(None, description="The 2020 catalog has no ingredients column: usually None.")
    materials: list[str] = Field(default_factory=list, description="Materials/claims extracted from text, e.g. ['wood', 'non-toxic'].")
    age_range: str | None = Field(None, description="Human-readable manufacturer-recommended age, e.g. '3 years and up'.")
    features_snippet: str = Field("", description="Short evidence text the answerer may quote and cite.")
    product_url: str | None = None
    image_url: str | None = None
    score: float = Field(0.0, description="Final retrieval score after fusion/rerank (higher is better).")
    match_reasons: list[str] = Field(
        default_factory=list, description="Why it matched, e.g. ['vector', 'bm25', 'rerank', 'filter:max_price']."
    )


class RagSearchOutput(BaseModel):
    query: str
    filters_applied: ProductFilters
    results: list[ProductHit]
    total_candidates: int = Field(0, description="Candidates before top-k cut (useful for 'nothing matched' handling).")
    latency_ms: float = 0.0


# ════════════════════════════════════════════════════════════════════════════════════════════════
# 2. Live web search: `web.search`  (B · EdwardHuang777)
# ════════════════════════════════════════════════════════════════════════════════════════════════


class WebSearchInput(BaseModel):
    query: str = Field(..., min_length=1)
    max_results: int = Field(5, ge=1, le=10)
    mode: Literal["shopping", "web"] = Field(
        "shopping", description="'shopping' asks the provider for priced product listings when it supports them."
    )


class WebResult(BaseModel):
    title: str
    url: str
    snippet: str = ""
    price: float | None = Field(None, description="USD. None when no price is shown or it is in another currency.")
    price_display: str | None = None
    availability: str | None = Field(None, description="'in_stock' | 'out_of_stock' | 'limited' | None (unknown).")
    rating: float | None = None
    source_domain: str | None = Field(None, description="Host of `url` (for shopping listings this is google.com).")
    merchant: str | None = Field(None, description="Store selling the item, for shopping listings (e.g. 'Target').")


class WebSearchOutput(BaseModel):
    query: str
    results: list[WebResult]
    provider: str = Field(..., description="'serper' | 'tavily' | 'brave' | 'mock' ...")
    cached: bool = False
    fetched_at: datetime = Field(default_factory=utcnow)
    latency_ms: float = 0.0


class ToolError(BaseModel):
    """What an MCP tool returns instead of results (rate limited, provider down, bad args...)."""

    error: Literal["rate_limited", "provider_error", "invalid_arguments", "timeout", "blocked_by_policy"]
    message: str
    retry_after_s: float | None = None


# ════════════════════════════════════════════════════════════════════════════════════════════════
# 3. Agent internals and safety  (C · Leo37257; E (lucylyx03) evaluates)
# ════════════════════════════════════════════════════════════════════════════════════════════════


class Constraints(BaseModel):
    budget_min: float | None = None
    budget_max: float | None = None
    category: str | None = None
    brand: str | None = None
    child_age_years: float | None = None
    materials: list[str] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list, description="e.g. ['eco-friendly', 'non-toxic', 'STEM'].")
    exclude: list[str] = Field(default_factory=list)
    sort_preference: Literal["best_match", "cheapest", "highest_rated"] | None = None


class Intent(BaseModel):
    """Router output."""

    task: Literal[
        "product_search",      # "recommend a wooden toy under $25"
        "product_comparison",  # "compare these two puzzles"
        "product_question",    # "what age is the tool belt for?"
        "follow_up",           # "which one is cheapest?" (refers to the previous turn)
        "chitchat",
        "out_of_scope",
        "unsafe",
    ]
    constraints: Constraints = Field(default_factory=Constraints)
    needs_live_data: bool = Field(False, description="True if the user asked for current/latest/in-stock/today's price.")
    referenced_doc_ids: list[str] = Field(default_factory=list, description="Products from earlier turns the user refers to.")
    clarification_needed: bool = False
    clarification_question: str | None = None
    safety_flag: bool = False
    safety_reason: str | None = None


class PlanStep(BaseModel):
    tool: Literal["rag.search", "web.search"]
    args: dict[str, Any] = Field(..., description="Validated against RagSearchInput / WebSearchInput before the call.")
    purpose: str = ""


class Plan(BaseModel):
    """Planner output."""

    use_rag: bool = True
    use_web: bool = False
    steps: list[PlanStep] = Field(default_factory=list)
    comparison_criteria: list[str] = Field(default_factory=list, description="e.g. ['price', 'materials', 'age_range'].")
    rationale: str = ""


class ToolCallRecord(BaseModel):
    call_id: str
    tool: str
    args: dict[str, Any]
    started_at: datetime = Field(default_factory=utcnow)
    latency_ms: float = 0.0
    ok: bool = True
    cached: bool = False
    error: str | None = None
    result_count: int = 0
    sources: list[str] = Field(default_factory=list, description="doc_ids (rag) or URLs (web) returned by the call.")
    result: dict[str, Any] | None = Field(None, description="Raw JSON result (RagSearchOutput / WebSearchOutput dump).")


class Reconciliation(BaseModel):
    """Match between one catalog product and one live web listing."""

    doc_id: str
    web_url: str | None = None
    match_method: Literal["sku", "brand_title_fuzzy", "title_fuzzy", "none"] = "none"
    match_score: float = 0.0
    catalog_price: float | None = None
    live_price: float | None = None
    live_availability: str | None = None
    conflict: bool = False
    note: str = Field("", description="Human-readable resolution, e.g. 'live price 18% higher than 2020 catalog price'.")


class Citation(BaseModel):
    cite_id: str = Field(..., description="Token that appears inline in answer_text: a doc_id like 'amz-e757234fce03' or 'W1'.")
    kind: Literal["private", "web"]
    title: str
    doc_id: str | None = None
    url: str | None = None


class Recommendation(BaseModel):
    rank: int
    doc_id: str
    sku: str | None = None
    title: str
    brand: str | None = None
    price: float | None = Field(None, description="Price shown to the user.")
    price_source: Literal["catalog", "live", "catalog+live"] = "catalog"
    catalog_price: float | None = None
    live_price: float | None = None
    live_url: str | None = None
    availability: str | None = None
    price_per_oz: float | None = None
    price_per_piece: float | None = None
    rating: float | None = None
    rating_count: int | None = Field(None, description="Number of ratings behind `rating` (Amazon Reviews 2023).")
    materials: list[str] = Field(default_factory=list)
    age_range: str | None = None
    highlights: list[str] = Field(
        default_factory=list,
        description="1-2 short phrases for the card, built in code from materials / age_range (never LLM text).",
    )
    why: str = Field("", description="One-sentence reason grounded in the evidence.")
    citations: list[str] = Field(default_factory=list, description="cite_ids backing this row.")
    conflict_note: str | None = None


class SafetyDecision(BaseModel):
    stage: Literal["input", "tool_call", "tool_result", "output"]
    action: Literal["allow", "caution", "block"]
    category: str | None = Field(
        None, description="e.g. 'prompt_injection', 'pii', 'chemical_mixing', 'choking_hazard', 'unsupported_claim', 'off_topic'."
    )
    reason: str | None = None
    safe_reply: str | None = Field(None, description="Reply to use instead when action == 'block'.")
    provider: str = Field("rules", description="'rules' | 'llm' | 'proofagent_nano'.")


class CriticReport(BaseModel):
    verdict: Literal["pass", "revise", "fail"]
    grounded: bool
    unsupported_claims: list[str] = Field(default_factory=list)
    missing_citations: list[str] = Field(default_factory=list)
    constraint_violations: list[str] = Field(default_factory=list, description="e.g. 'amz-... costs $31.99 > budget $25'.")
    notes: str = ""


class TraceEvent(BaseModel):
    """One node execution, shown in the UI step log and used for failure attribution."""

    node: str
    started_at: datetime = Field(default_factory=utcnow)
    latency_ms: float = 0.0
    summary: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class AgentResult(BaseModel):
    """Everything one turn produced. This is the object the UI renders and the evaluators score."""

    run_id: str
    session_id: str
    transcript: str = Field(..., description="The user text that went into the graph (ASR output or typed).")
    answer_text: str = Field(..., description="On-screen answer with inline citations like [amz-e757234fce03] or [W1].")
    spoken_summary: str = Field(..., description="What TTS reads: <= ~40 words (~15 s), no URLs or ids.")
    recommendations: list[Recommendation] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    intent: Intent | None = None
    plan: Plan | None = None
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    reconciliations: list[Reconciliation] = Field(default_factory=list)
    safety: list[SafetyDecision] = Field(default_factory=list)
    critic: CriticReport | None = None
    trace: list[TraceEvent] = Field(default_factory=list)
    prompts_used: list[str] = Field(default_factory=list, description="Prompt files used this turn, e.g. ['router.md@3f2a1c'].")
    model: str = Field("", description="LLM that ran this turn, e.g. 'anthropic:claude-opus-5-5'.")
    total_latency_ms: float = 0.0
    # Presentation fields (optional; answer_text and spoken_summary stay the full answer).
    display: Literal["products", "single_product", "comparison", "text", "safety"] | None = Field(
        None, description="Layout for this turn, chosen in code. None = UI decides."
    )
    answer_lead: str = Field(
        "", description="1-2 sentences above the cards; cites every recommended doc id. Empty = UI shows answer_text."
    )
    caveats: list[str] = Field(
        default_factory=list,
        description="Short notes built in code: price conflicts, relaxed preferences, live data unavailable, child-safety warnings.",
    )
    follow_up: str = Field("", description="Closing question; same as the end of spoken_summary.")


# ════════════════════════════════════════════════════════════════════════════════════════════════
# 4. Voice  (D · T0MYYY)
# ════════════════════════════════════════════════════════════════════════════════════════════════


class TranscriptSegment(BaseModel):
    start: float = Field(..., description="Seconds from the start of the clip.")
    end: float
    text: str


class Transcript(BaseModel):
    text: str
    language: str | None = None
    segments: list[TranscriptSegment] = Field(default_factory=list)
    duration_s: float | None = None
    backend: str = Field(..., description="Hosted ASR provider: 'openai' | 'mock'.")
    model: str = ""
    latency_ms: float = 0.0


class SpeechAudio(BaseModel):
    path: str = Field(..., description="Path of the synthesized audio file.")
    format: Literal["wav", "mp3"] = "wav"
    duration_s: float | None = None
    backend: str = Field(..., description="Hosted TTS provider: 'openai' | 'elevenlabs' | 'mock'.")
    voice: str | None = None
    text: str = Field("", description="The text that was synthesized.")
    latency_ms: float = 0.0


class VoiceTurn(BaseModel):
    """One full voice-to-voice turn: audio in -> transcript -> agent -> audio out."""

    transcript: Transcript
    result: AgentResult
    speech: SpeechAudio | None = None
    asr_latency_ms: float = 0.0
    agent_latency_ms: float = 0.0
    tts_latency_ms: float = 0.0


# ════════════════════════════════════════════════════════════════════════════════════════════════
# 5. Evaluation summary  (E · lucylyx03 writes eval/results/summary.json, D (T0MYYY)'s UI renders it)
# ════════════════════════════════════════════════════════════════════════════════════════════════


class MetricScore(BaseModel):
    name: str = Field(..., description="e.g. 'task_success', 'hallucination_resistance', 'recall@5', 'wer'.")
    value: float
    scale: str = Field("0-1", description="'0-1', '0-100', or 'ratio'.")
    source: Literal["proofagent", "scenarios", "retrieval", "voice"]


class FailureCase(BaseModel):
    case_id: str
    stage: Literal["ASR", "Router", "Planner", "RAG/MCP", "Answerer", "Guardrail", "TTS"]
    summary: str
    run_id: str | None = Field(None, description="logs/runs/<run_id>.json with the full trace.")
    fixed_in: str | None = Field(None, description="Version where it was fixed, e.g. 'v2'; None if still open.")


class EvalSummary(BaseModel):
    version: str = Field(..., description="Evaluation round, e.g. 'v1' (baseline) or 'v2' (after fixes).")
    agent_version: str = Field("", description="git short sha the agent ran at.")
    generated_at: datetime = Field(default_factory=utcnow)
    metrics: list[MetricScore] = Field(default_factory=list)
    pass_rate_by_category: dict[str, float] = Field(default_factory=dict)
    pass_rate_by_stage: dict[str, float] = Field(default_factory=dict)
    failures: list[FailureCase] = Field(default_factory=list)
    reports: dict[str, str] = Field(default_factory=dict, description="Label -> repo path, e.g. {'ProofAgent': 'eval/results/proofagent_v1.md'}.")
