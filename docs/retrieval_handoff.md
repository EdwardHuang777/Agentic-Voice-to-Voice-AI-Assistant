# Retrieval (A): handoff notes for the team

> From **A** (retrieval). What landed in branch `A/retrieval`, what changed for you, and the decisions that
> need your agreement. Details: `docs/data_and_indexing.md`, `data/README.md`, `notebooks/01_data_ingestion.ipynb`.

## TL;DR

* `search_products()` is **real** now: hard filters → vector (OpenAI embeddings, Chroma) + BM25 → RRF fusion →
  optional Cohere rerank. **Signature and output model unchanged**; your code keeps working.
* **Data decision:** the 2020 catalog is **enriched with Amazon Reviews 2023** (Hugging Face, McAuley Lab), joined
  on ASIN, as the course announcement allows. Result: **58% of products have a real rating** (was 0%), brand
  coverage 17% → 82%, and a `reviews.parquet` with 18k review snippets. Unmatched products keep `rating = None`.
* Hard filters are exact (applied before ranking): **0 violations** in tests. Warm latency p95 ≈ 6 ms (excluding
  the query-embedding API call).
* Two **schema changes need agreement** (section 4). Nothing in `schemas.py` was edited.

## 1. Rebuild locally (everyone who runs the real pipeline)

```bash
git pull && pip install -e ".[dev]"
make enrich   # one-time, ~5 min: streams Amazon Reviews 2023 (~14 GB, not stored) -> data/processed/amazon2023 (15 MB)
make data     # ~2 s: products.parquet (7,495 products) + reviews.parquet
make index    # ~45 s first time, needs OPENAI_API_KEY in .env (~$0.03); later runs reuse cached vectors
python -m voice_commerce.retrieval.search "wooden toy for a 3 year old" --max-price 25 --age 3
```

Without these steps `search_products()` still works: no `products.parquet` → the old fixture stub; no vectors or
no API key → BM25 only. A warning is logged once. `tests/test_interfaces.py` passes either way.

## 2. What each member should know

### B (MCP server, `rag.search`)
* Nothing to change: keep calling `search_products(RagSearchInput)`.
* First call per process loads the index (~1-2 s); later calls are milliseconds plus one embedding API call per
  new query (cached per process). Consider calling `search_products` once at server start-up to warm it.
* The server process needs `OPENAI_API_KEY` (query embeddings). Without it, search silently degrades to BM25.

### C (agent)
* **"Not in catalog" threshold** (top-1 `score`, hybrid/vector mode, calibrated on 16 queries):
  `max(score) ≥ 0.52` → answer from catalog; `0.45–0.52` → probably only a toy version ("kitchen knife set" → toy
  kitchen set); `< 0.45` → the catalog doesn't carry it (e.g. "stainless steel cleaner" 0.41). Results are ordered
  by fused rank, so use the max over results, not the first hit.
* **Use `must_have_terms` for hard material requirements.** "eco-friendly wooden toy" without it can return an
  eco-friendly *plastic* toy (semantic match). With `must_have_terms=["wood"]` every hit mentions wood.
  Normalization handles `wooden`/`wood`, `non-toxic`/`nontoxic`, simple plurals.
* **`rating` is now filled for 58% of hits** (Amazon Reviews 2023 `average_rating`; never invented, `None`
  otherwise). The schema description still says "keep None" (see 4a). Prices are a Jan 2020 snapshot and ratings
  are from 2023: the answerer should not present them as the same moment. Ratings are a fine citation as
  "Amazon rating 4.6 (dataset, 2023)".
* **Prompts to update when you adopt ratings** (they currently forbid any rating, so nothing breaks, but the new
  data goes unused): `prompts/system.md:13` ("the catalog has NO customer ratings, NO reviews"),
  `prompts/answerer.md:17` ("Ratings: the catalog has none… Never mention a star rating"), `prompts/tool_use.md:13`
  ("There are no ratings, reviews or ingredients"), and the fallback sentence in `agent/nodes/answerer.py:82`.
  `agent/nodes/critic.py:77` is already compatible: it only flags a rating when no evidence hit carries one.
* `min_rating`: products below it are excluded; products with no rating are kept with `rating_unknown`.
* `child_age_years`: products with unknown age are kept with `age_unknown` and ranked lower (×0.85).
* `total_candidates == 0` → nothing satisfies the filters; results are empty (never an over-budget item).
* Full filter / score semantics: the module docstring of `src/voice_commerce/retrieval/search.py`.

### D (voice + UI, README, slides)
* README build steps: copy section 1 above (`make enrich data index`).
* Slide material: `docs/data_and_indexing.md` (data reality vs. INSTRUCTION.md, enrichment join, hybrid search,
  calibration table) and the charts in `notebooks/01_data_ingestion.ipynb`.

### E (evaluation)
* Ablation switches: `search_products(inp, mode="bm25" | "vector" | "hybrid", rerank=True | False)`.
  Rerank needs `RERANKER_MODEL=cohere:rerank-v3.5` + `COHERE_API_KEY` + `pip install -e ".[rerank]"`.
* Golden set (`eval/retrieval/golden_queries.jsonl` has 1 example row): suggested method is **pooling**: for each
  of 40–60 queries take the top 10 from bm25, vector and hybrid, merge, and judge the pool (LLM-as-judge with a
  human spot check). Cover: plain discovery, constraint-heavy (budget + age), brand ("LEGO", "Melissa & Doug"),
  spoken style ("um, like a puzzle thing for my niece who's five"), not-in-catalog, impossible budget.
* Check the filter-violation rate against `products.parquet` (columns `price`, `age_min_years`, `age_max_years`,
  `rating`), not against the hit text.
* A's own self-checks (not a judged set): `tests/test_search.py`.

## 3. Shared files touched (A's sections only)

| File | Change |
|---|---|
| `src/voice_commerce/config.py` (A section) | `ENRICH_DIR`, `ENRICH_CATEGORIES`, `ENRICH_MAX_REVIEWS`, `REVIEWS_PATH` + `enrich_categories` property |
| `.env.example` (A section) | the same four settings |
| `Makefile` | new target `enrich` (A) |

Not changed, suggestion only: add `ipykernel` to the `dev` extra in `pyproject.toml` so notebooks run in VS Code.

## 4. Decisions that need agreement (owner of `schemas.py` + consumers B, C, E)

**4a. Update descriptions (no type change).**
`ProductHit.rating`: "The 2020 catalog has no ratings: keep None, never invent one." →
"Amazon Reviews 2023 average_rating joined on ASIN; None when the product has no match. Never invented."
`ProductFilters.min_rating`: "The 2020 catalog has no ratings…" → "Products without a rating are kept and marked
'rating_unknown'."

**4b. Add optional fields to `ProductHit` (backward compatible).**
```python
rating_count: int | None = Field(None, description="Number of Amazon ratings behind `rating` (2023).")
review_snippets: list[str] = Field(default_factory=list,
    description="Up to 2 short customer review excerpts (Amazon Reviews 2023), most helpful first. Quote as reviews, not facts.")
```
A fills them as soon as they exist (data is ready in `reviews.parquet`); `tests/fixtures/sample_rag_results.json`
gets updated in the same PR. Until then, review text only influences ranking (it is part of `embed_text`).

## 5. Known limitations

* 42% of products have no rating; `ingredients` is essentially empty (toys rarely list them).
* `price_per_oz` only for consumables (~1% of products); `price_per_piece` ~15%.
* Brand comes from 2023 data, the spec, the title or a brand vocabulary (`brand_source` says which); some are
  company names ("Kids II - (Carson, CA)") rather than consumer brands.
* The score thresholds were calibrated on 16 queries; E's golden set should confirm or adjust them.
