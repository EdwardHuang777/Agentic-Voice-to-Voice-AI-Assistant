# Handoff A (wwang0731): Retrieval (private catalog → `search_products()`)

> **Status:** the original work package, kept as written. Part A is done and merged: see `docs/data_and_indexing.md`; the interfaces it calls are real now, not stubs.

## 0. Read first, in this order

1. **`INSTRUCTION.md`, the whole file.** Not just §3 "Agentic RAG" and "Data": the grader scores the
   end-to-end system, and your retrieval quality shows up in every other section.
2. `README.md`: the five interfaces (§2), team split, git workflow.
3. `CLAUDE.md`: repo rules (Claude Code loads it automatically).
4. `data/README.md`: profile of the raw CSV. **It changes the plan; don't skip it.**
5. `src/voice_commerce/schemas.py`: `RagSearchInput`, `ProductFilters`, `ProductHit`, `RagSearchOutput`.
6. This file.

> **Note for Claude Code:** you are working for member A (wwang0731). Everything you build is internal to
> `search_products()`. Nobody calls your other functions, and you call nobody else's code except the
> shared `voice_commerce.llm` / `config` / `schemas`. Stay inside the paths in §3.

## 1. Mission

Turn the raw Amazon CSV into a clean product table and a **hybrid (vector + lexical) index with
metadata filters**, all behind one function, `search_products()`, that returns the right products
with evidence snippets and stable `doc_id`s for citations. It must **never** return a product that
violates a hard filter such as the budget. This is "Agentic RAG Quality: 20 pts" (retrieval
accuracy, grounding, hybrid retrieval, recommendation quality). **All models are hosted APIs**:
embeddings through `get_embeddings()`, an optional reranker API, and optional LLM extraction through `get_chat_model("fast")`.

## 2. Your ONE interface

```python
from voice_commerce.retrieval.search import search_products
out: RagSearchOutput = search_products(
    RagSearchInput(query="eco-friendly wooden toy", filters=ProductFilters(max_price=25, child_age_years=3), k=5),
    mode=None,     # keyword-only override for evaluation: "hybrid" | "vector" | "bm25" (default settings.retrieval_mode)
    rerank=None,   # keyword-only override: True/False (default: on iff settings.reranker_model is set)
)
```
- **Stub status:** it already exists and returns the fixture products, so B (EdwardHuang777, inside `rag.search`) and
  E (lucylyx03, retrieval eval) are unblocked. You replace the body; the signature and the output model stay.
- Consumers rely only on what is written in `schemas.py` and in this function's docstring. So
  **document the semantics in the docstring and in `docs/data_and_indexing.md`**: inclusive price bounds,
  how unknown ages are treated, what `score` means (and its range), what `total_candidates = 0` means. Then
  nobody needs to ask you.
- Requirements: importable without side effects; loads the index once per process (module-level cache);
  thread-safe reads; p95 < 300 ms after warm-up, excluding the embedding API call for the query.

## 3. What you own

| Path | What |
|---|---|
| `src/voice_commerce/data/preprocess.py` | CSV → `data/processed/products.parquet` (`make data`) |
| `src/voice_commerce/retrieval/index.py` | Embeddings + vector store + BM25 corpus (`make index`) |
| `src/voice_commerce/retrieval/search.py` | `search_products()`, your interface |
| `src/voice_commerce/retrieval/rerank.py` | Optional reranker over a hosted API |
| `notebooks/01_data_ingestion.ipynb` | Data preprocessing notebook (final deliverable) |
| `Makefile` targets `data`, `index` | **The index build scripts INSTRUCTION.md requires** |
| `data/README.md`, `docs/data_and_indexing.md` | Data card + documentation |
| `tests/test_preprocess.py`, `tests/test_search.py` (new) | Your tests (`tests/test_interfaces.py::test_A_*` must keep passing) |
| your section of `config.py` + `.env.example` | `RAW_CSV`, `PRODUCTS_PATH`, `INDEX_DIR`, `RETRIEVAL_MODE`, `RERANKER_MODEL`, … |

## 4. Tasks, step by step

### 4.1 Profile + data preprocessing notebook
`notebooks/01_data_ingestion.ipynb`: load the CSV, show fill rates, category distribution, price
formats, and examples of every messy case, then call `voice_commerce.data.preprocess` (don't duplicate
logic in the notebook) and show before/after, including unit-price and extraction coverage. It
documents the selected data slice and every cleaning decision for the grader, so markdown cells explain each one.

### 4.2 Slice (confirm at kickoff)
Recommended: `category_top ∈ {Toys & Games, Baby Products}` plus rows with a missing category that
have a manufacturer-recommended age (7,499 rows). Make it a parameter (`--slice kids|all`) and record
final counts in `data/README.md`.

### 4.3 Cleaning rules (`preprocess.py`)
Small pure functions with unit tests on the real ugly inputs from the file:

| Field | Rule |
|---|---|
| `doc_id` | `"amz-" + Uniq Id[:12]` (prefix verified unique). Never the row index: ids must survive rebuilds |
| `sku` | ASIN from `Product Url` `/dp/([A-Z0-9]{10})`; one duplicate ASIN exists, so keep both rows and log it |
| `price` | Single `$12.79` → 12.79. Range `$15.99 - $44.99` → `price_min`/`price_max`, `price = price_min`, keep `price_display` (the answer can say "from $15.99"). Duplicated `$6.94 $ 6 . 94` / CSS junk → first `\$\d[\d,]*\.\d{2}`. `Total price:` / empty → null |
| **unit prices** (INSTRUCTION.md: *normalize relevant units, e.g. price per ounce*) | **`price_per_oz`:** stated content size from title / features / spec (`8 oz`, `5 fl oz`, `1.5 lb` ×16, `250 g` ÷28.35, `100 ml` ÷29.57; multi-packs `4 x 5 oz` → 20) → `size_oz`, `price_per_oz`. Never use shipping/item weight. **`price_per_piece`:** count from the title (`10Piece`, `24-count`, `100 pcs`, `pack of 3`) → `unit_count`, `price_per_piece`. Report coverage honestly: in a toy catalog mostly consumables (play-dough, slime, paint, bubbles) carry an ounce size |
| `features` | `About Product` split on ` \| `; drop the boilerplate "Make sure this fits by entering your model number." (7,357 rows); strip, dedupe |
| spec fields | `Product Specification` is `key:value\|…`; normalize keys (lowercase, remove spaces) so `ShippingWeight` = `Shipping Weight`. Extract recommended age, manufacturer, shipping weight, model number |
| age | `3yearsandup` → (3, 99); `4-12years` → (4, 12); `36months-15years` → (3, 15); `18months-8years` → (1.5, 8) → `age_min_years`, `age_max_years`, readable `age_range`. Unknown → null |
| `brand` | 1) spec Manufacturer (738 rows); 2) title pattern `… by <Brand>`; 3) title prefix matching the brand vocabulary from step 1; 4) optional LLM extraction (below). Record `brand_source`. Null is fine, invention is not |
| `materials` / `ingredients` | Lexicon match over title + features (wood, bamboo, plastic, silicone, cotton, organic cotton, plush, polyester, metal, felt, cardboard; claims: BPA-free, non-toxic, phthalate-free, lead-free, sustainable, recycled, eco-friendly, water-based paint). For consumables (play-dough, slime, paints, bath toys), extract a stated ingredient list into `ingredients` when the text has one. The answerer may only claim what is here or in the snippet |
| optional LLM extraction | For rows the rules miss, one batched pass with `get_chat_model("fast")` (hosted API) → brand / materials / ingredients as structured JSON, cached in `data/processed/extraction_cache.jsonl` so it runs once. Validate the output; keep `*_source` columns |
| `rating` | stays **null** (the data has none), column kept for the target schema |
| other | `shipping_weight_lb`, first `image_url`, `is_amazon_seller`, `category` (` > `), `category_top`, `category_leaf` |
| `embed_text` | title + category leaf + top ~8 feature bullets (≤ ~250 words) + age range + materials |
| quality | Drop rows without a title; keep rows without price (`price=null`, they never pass a budget filter); dedupe identical (title, price) |

### 4.4 Index (`index.py`)
- **Embeddings via `voice_commerce.llm.get_embeddings()`** (hosted API, `settings.embedding_model`,
  default `openai:text-embedding-3-small`; Anthropic has no embedding API). Batch requests, retry with backoff
  on rate limits, and **cache vectors on disk** keyed by `(doc_id, sha1(embed_text), model)` so rebuilds and
  re-runs cost nothing. Cost for ~7.5k short documents is small; log the token count.
- Vector store: persistent Chroma at `settings.index_dir / "chroma"` (a database, not a model, so it is fine
  locally), cosine space, `anonymized_telemetry=False`, adding precomputed embeddings. Metadata: the
  scalars you filter or display on (`price`, `price_per_oz`, `price_per_piece`, `age_min_years`,
  `age_max_years`, `category_top`, `brand`, `has_price`, `age_known`). Chroma rejects `None` values, so use
  sentinels (`age_min=0, age_max=99, age_known=False`) or omit the key; store lists as comma-joined strings.
- BM25: `rank_bm25.BM25Okapi` over tokenized `embed_text`, pickled with the doc-id order to `settings.index_dir / "bm25.pkl"`.

### 4.5 `search_products()`, the core of your grade
1. **Hard filters → candidate set:** price bounds (null price excluded when a price filter is set);
   age `age_min ≤ age ≤ age_max` (unknown age passes with `match_reasons += ["age_unknown"]` and a small
   penalty); category/brand case-insensitive substring. Chroma `where` for numeric fields + a pandas mask, or all in pandas/numpy.
2. **Vector top-N** (N≈50) within candidates: one embedding API call for the query (cache repeated queries).
3. **BM25 top-N** within candidates.
4. **Fuse** with Reciprocal Rank Fusion (`Σ 1/(60 + rank)`), or a single method when `mode` says so.
5. **Term filters:** `must_have_terms` in title/features/materials (normalize "wooden"→"wood", "nontoxic"→"non-toxic"); `exclude_terms` absent.
6. **Optional rerank** of the top ~30 over a hosted API (`rerank.py`): `cohere:rerank-v3.5` (needs
   `COHERE_API_KEY`, `pip install -e ".[rerank]"`) or `llm` (score with `get_chat_model("fast")`). Honour the `rerank` override.
7. **`ProductHit`s:** `features_snippet` = the 1–2 bullets most relevant to the query (BM25 per bullet is
   enough), ≤ 300 chars, so the evidence contains the facts the answer will quote. Fill `score`, `match_reasons`, unit prices.
8. `total_candidates` = size after filters, before the top-k cut.

CLI: `python -m voice_commerce.retrieval.search "wooden toy for a 3 year old" --max-price 25 --age 3 -k 5 [--mode vector] [--no-rerank]`.

### 4.6 Edge cases (E (lucylyx03)'s scenarios will test them)
Nothing within budget → empty + `total_candidates=0` (never a silent over-budget item). Product type not
in the catalog ("stainless-steel cleaner") → low scores; document the score scale so C (Leo37257) can threshold it.
Spoken-style queries ("um, like a puzzle thing for my niece who's five"). Brand queries (LEGO, Melissa &
Doug), which BM25 should carry.

### 4.7 Self-check while developing
Keep a small private list of ~15 queries in `tests/test_search.py` (budget respected, age respected,
brand found, empty when impossible). The full judged golden set and the ablation table are E (lucylyx03)'s job; E (lucylyx03)
runs them through your `mode` / `rerank` overrides.

### 4.8 Build scripts (required deliverable) + docs
- `make data` and `make index`: one command each from a fresh clone, safe to re-run, print rows /
  coverage / API calls / timings, fail loudly if input or API key is missing. Put the commands and expected
  runtimes in `docs/data_and_indexing.md`; D (T0MYYY) copies them into the README.
- `docs/data_and_indexing.md`: all sections. Give D (T0MYYY) 1–2 slides (data reality vs. INSTRUCTION.md assumptions; how hybrid search works).

## 5. Order of work

1. Cleaning functions + tests → `products.parquet` → notebook.
2. Index with cached API embeddings → vector-only `search_products` with hard filters → swap into the stub.
3. BM25 + RRF, term filters, snippets, unit prices in hits.
4. Reranker (optional), overrides for E (lucylyx03), CLI, docs, slides.

## 6. Definition of done

- [ ] `make data` and `make index` work from a fresh clone and print summaries; embeddings cached.
- [ ] `products.parquet` has `doc_id` unique/stable, `price_per_oz` / `price_per_piece` wherever a size or count is stated (coverage reported), materials/ingredients with sources.
- [ ] `search_products` returns valid `RagSearchOutput`, **0 hard-filter violations**, honours `mode` / `rerank`.
- [ ] Semantics documented (docstring + docs); `tests/test_interfaces.py` and your tests pass.
- [ ] No local model anywhere in your code.

## 7. Pitfalls

- Don't commit `data/processed/` or `data/index/`. Others rebuild with `make`.
- Embedding APIs rate-limit: batch, back off, cache. Never re-embed unchanged text.
- `rating` is always null here. If anything shows a rating for a catalog-only product, it's a bug.
