# Retrieval (A · wwang0731): handoff to the team

> **Status: A (wwang0731) is done.** Merged in PR #5 (retrieval) and PR #7 (schema fields). This file is everything you
> need from A (wwang0731); there is no separate announcement. Details: `docs/data_and_indexing.md`, `data/README.md`,
> `notebooks/01_data_ingestion.ipynb`.

## Action items by member

| Who | Action | Required? |
|---|---|---|
| **C** (Leo37257) | Update 3 prompts + 1 fallback sentence that still say "the catalog has no ratings" (section 3, C (Leo37257)) | **Yes**: otherwise ratings and reviews are never used |
| **C** (Leo37257) | Pass `must_have_terms` for hard material requests; use the score thresholds for "not in catalog" | Recommended |
| **B** (EdwardHuang777) | Make sure the MCP server process sees `OPENAI_API_KEY`; warm up `search_products` at start-up | Recommended |
| **D** (T0MYYY) | Copy the build commands (section 1) into the README; slide material in section 3, D (T0MYYY) | Yes (README) |
| **E** (lucylyx03) | Build the golden set (pooling, section 3, E (lucylyx03)) and run the ablation with `mode=` / `rerank=` | Yes (E (lucylyx03)'s deliverable) |
| Everyone | `git pull`; run section 1 if you want real search results locally | Optional |

## 1. Build the data locally

```bash
git pull
make enrich   # one-time, ~5 min: streams Amazon Reviews 2023 (~14 GB, not stored) -> data/processed/amazon2023 (15 MB)
make data     # ~2 s: products.parquet (7,495 products) + reviews.parquet
make index    # ~45 s first time, needs OPENAI_API_KEY in .env (~$0.03); later runs reuse cached vectors
python -m voice_commerce.retrieval.search "wooden toy for a 3 year old" --max-price 25 --age 3
```

Without these steps `search_products()` still works: no `products.parquet` → the fixture stub; no vectors or no
API key → BM25 only (a warning is logged once). All tests pass either way.

## 2. What A (wwang0731) delivered

* **`search_products()` is real.** Hard filters → vector (OpenAI `text-embedding-3-small`, Chroma) + BM25 → RRF
  fusion → optional Cohere rerank. The signature is unchanged; the output model only gained optional fields (below).
  Hard filters are exact: **0 violations** in tests. Warm latency p95 ≈ 6 ms (excluding the query-embedding call).
* **Data decision: the 2020 catalog is enriched with Amazon Reviews 2023** (Hugging Face, McAuley Lab), joined
  on ASIN, as the course announcement allows. Kids slice of 7,495 products: **58% have a real Amazon rating**
  (was 0%), brand coverage 82% (was 17%), and `reviews.parquet` holds 18k review snippets. Products without a
  match keep `rating = None`; nothing is invented. Prices are the Jan 2020 snapshot; ratings and reviews are from 2023.
* **Deliverables:** `notebooks/01_data_ingestion.ipynb` (executed), `docs/data_and_indexing.md`, `data/README.md`
  (data card), `make enrich` / `make data` / `make index`, tests in `tests/test_preprocess.py` and `tests/test_search.py`.

### Changes to shared files (already merged)

| File | Change | Effect on you |
|---|---|---|
| `src/voice_commerce/schemas.py` (PR #7) | `ProductHit.rating` description: now "Amazon Reviews 2023 average_rating…; None when no match" (was "keep None"). `ProductFilters.min_rating`: products without a rating are kept and marked `rating_unknown`. **New optional fields** `ProductHit.rating_count: int \| None` and `ProductHit.review_snippets: list[str]` (≤ 2 excerpts, ≤ 200 chars each) | Backward compatible. Existing code and tests pass unchanged (196 passed) |
| `tests/fixtures/sample_rag_results.json` (PR #7) | the two new fields added with empty values | none |
| `src/voice_commerce/config.py`, `.env.example` (A · wwang0731 section) | `ENRICH_DIR`, `ENRICH_CATEGORIES`, `ENRICH_MAX_REVIEWS`, `REVIEWS_PATH` | none |
| `Makefile` | new target `enrich` | none |

## 3. Notes per member

> Historical hand-off (A's data enrichment, merged). Since the agent redesign (PR #18) `prompts/tool_use.md` and `agent/nodes/critic.py`, named below, no longer exist; the current prompts are listed in `prompts/README.md`.

### C (Leo37257, agent): please update these prompts
They still tell the model the catalog has no ratings or reviews, so the new data is never used.
`agent/nodes/critic.py:77` is already compatible: it only flags a rating when no evidence hit carries one.

| File | Current text | Suggested direction |
|---|---|---|
| `prompts/system.md:13` | "the catalog has NO customer ratings, NO reviews and NO ingredients. Never state, estimate or imply a rating." | Ratings and review snippets come from Amazon Reviews 2023 when a hit has them; quote them only from the hit (`rating`, `rating_count`, `review_snippets`), never estimate one; still no ingredients |
| `prompts/answerer.md:17` | "Ratings: the catalog has none… Never mention a star rating or a rating number." | Mention `rating` (+ `rating_count`) when present, e.g. "4.6★ from 1,203 Amazon ratings"; say "no rating available" when `None`; review snippets are opinions ("a reviewer says…"), not facts |
| `prompts/tool_use.md:13` | "There are no ratings, reviews or ingredients." | `rag_search` hits may include `rating`, `rating_count`, `review_snippets` (2023); prices are 2020 |
| `agent/nodes/answerer.py:82` | "The catalog has no customer ratings, so I can't rank these by rating." | Only say this when none of the hits has a rating |

Other things for C (Leo37257):
* **"Not in catalog" threshold** (max `score` over the results, hybrid/vector mode): **≥ 0.52** in catalog;
  **0.45–0.52** probably only a toy version ("kitchen knife set" → toy kitchen set); **< 0.45** the catalog doesn't
  carry it ("stainless steel cleaner" 0.41). Results are ordered by fused rank, so use the max, not the first hit.
* **Hard material requests need `must_have_terms`.** "eco-friendly wooden toy" alone can return an eco-friendly
  *plastic* toy (semantic match); with `must_have_terms=["wood"]` every hit mentions wood. `wooden`/`wood`,
  `non-toxic`/`nontoxic` and simple plurals are normalized.
* Don't present the 2020 price and the 2023 rating as the same moment.
* Filter semantics: `min_rating` keeps unrated products (`rating_unknown`); `child_age_years` keeps unknown-age
  products (`age_unknown`, ranked lower); `total_candidates == 0` means nothing fits (results empty, never an
  over-budget item). Full semantics: the docstring of `src/voice_commerce/retrieval/search.py`.

### B (EdwardHuang777, MCP server)
* No code change needed; `rag.search` keeps calling `search_products(RagSearchInput)`. The new `ProductHit` fields
  appear in the tool output automatically if you return the model as-is.
* The server process needs `OPENAI_API_KEY` for query embeddings; without it search silently degrades to BM25.
* The first call loads the index (~1-2 s). Calling `search_products` once at start-up avoids a slow first request.

### D (T0MYYY, voice + UI, README, slides)
* README: copy section 1.
* Slides: `docs/data_and_indexing.md` (data reality vs. INSTRUCTION.md, enrichment join, hybrid search,
  calibration table) and the charts in `notebooks/01_data_ingestion.ipynb`.
* The UI can show `rating` / `rating_count` when present (always label them as Amazon ratings from 2023).

### E (lucylyx03, evaluation)
* Ablation: `search_products(inp, mode="bm25" | "vector" | "hybrid", rerank=True | False)`. Rerank needs
  `RERANKER_MODEL=cohere:rerank-v3.5`, `COHERE_API_KEY` and `uv sync --extra rerank`.
* Golden set (`eval/retrieval/golden_queries.jsonl` has 1 example row). Suggested method, **pooling**: for each of
  40–60 queries take the top 10 from bm25, vector and hybrid, merge, and judge the pool (LLM-as-judge plus a human
  spot check). Cover: plain discovery, constraint-heavy (budget + age), brand ("LEGO", "Melissa & Doug"), spoken
  style ("um, like a puzzle thing for my niece who's five"), not in catalog, impossible budget.
* Measure filter violations against `products.parquet` columns (`price`, `age_min_years`, `age_max_years`,
  `rating`), not against hit text.
* The score thresholds above were calibrated on 16 queries; the golden set should confirm or adjust them.
* **Voice recordings from A are in `eval/audio/`** (PR "A: voice recordings for E"): `wang_<1-8>_<quiet|noisy>.wav`,
  16 clips, mono 16 kHz WAV, 2-12 s each. Recorded as one quiet and one noisy take of all 8 sentences, then
  split at the pauses (cut points are the quietest moment between sentences, so the natural pauses are kept).
  Every clip was re-transcribed on its own to check it holds exactly one full sentence. `speakers.csv` has
  `wang,non-native`; `manifest.csv` was regenerated with `make_manifest.py` (16 clips, no unrecognised names).
  Note: sentence 3 was read as "What **is** the current price…" (reference says "What's"); this adds one
  word error to that clip's WER.

## 4. Known limitations

* 42% of products have no rating; `ingredients` is essentially empty (toys rarely list them).
* `price_per_oz` only for consumables (~1%); `price_per_piece` ~15%.
* Brand comes from 2023 data, the spec, the title or a brand vocabulary (`brand_source` says which); a few are
  company names ("Kids II - (Carson, CA)") rather than consumer brands.
