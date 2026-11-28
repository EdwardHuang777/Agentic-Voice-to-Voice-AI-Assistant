# Handoff A: Data & Retrieval (private catalog + Agentic RAG backend)

## 0. Read first, in this order

1. **`INSTRUCTION.md`, the whole file.** Not just §3 "Agentic RAG" and "Data": the grader scores the
   end-to-end system, and your retrieval quality shows up in every other section.
2. `README.md`: architecture, team split, git workflow, kickoff decisions.
3. `CLAUDE.md`: repo rules (Claude Code loads it automatically).
4. `data/README.md`: profile of the raw CSV. **It changes the plan; don't skip it.**
5. `src/voice_commerce/schemas.py`: you produce `RagSearchOutput` / `ProductHit` and honour `ProductFilters`.
6. This file. Then skim the "What you need from A" parts of `handoff_B.md` (MCP wraps your search),
   `handoff_C.md` (agent uses your fields), and `handoff_E.md` (golden set, knowledge export).

> **Note for Claude Code:** you are working for member A. Stay inside the paths in §2. If you think a
> contract in `schemas.py` must change, stop and tell your human: that needs B's and C's approval.

## 1. Mission

Turn the raw Amazon CSV into a clean product table and a **hybrid (vector + lexical) index with
metadata filters**, and expose one function, `search_products()`, that returns the right products,
with evidence snippets and stable `doc_id`s for citations. It must **never** return a product that
violates a hard filter such as the budget. This is the "Agentic RAG Quality: 20 pts" part of the
grade (retrieval accuracy, grounding, hybrid retrieval, recommendation quality).

## 2. What you own

| Path | What |
|---|---|
| `src/voice_commerce/data/preprocess.py` | CSV → `data/processed/products.parquet` (`make data`) |
| `src/voice_commerce/data/export_knowledge.py` (new) | Export catalog records as markdown for ProofAgent's hallucination scoring (§4.8) |
| `src/voice_commerce/retrieval/index.py` | Build the vector store + BM25 corpus (`make index`) |
| `src/voice_commerce/retrieval/search.py` | `search_products(RagSearchInput) -> RagSearchOutput` |
| `src/voice_commerce/retrieval/rerank.py` | Optional cross-encoder reranker |
| `notebooks/01_data_ingestion.ipynb` | Data preprocessing notebook (final deliverable) |
| `Makefile` targets `data`, `index`, `eval-retrieval` | **The index build scripts INSTRUCTION.md requires**: one command each, from a fresh clone |
| `eval/retrieval/golden_queries.jsonl`, `eval/run_retrieval_eval.py` | Retrieval evaluation (`make eval-retrieval`) |
| `data/README.md`, `docs/data_and_indexing.md` | Data card + documentation section |
| "Retrieval evaluation" section of `docs/evaluation.md` | Your golden set, metrics, ablation table (E owns the rest of the file) |
| `tests/test_preprocess.py`, `tests/test_search.py` (new) | Your tests |

## 3. Interfaces

**You provide:**

```python
# products.parquet: column contract is in the docstring of data/preprocess.py
from voice_commerce.retrieval.search import search_products
from voice_commerce.schemas import RagSearchInput, ProductFilters
out = search_products(RagSearchInput(query="eco-friendly wooden toy",
                                     filters=ProductFilters(max_price=25, child_age_years=3), k=5))
# -> RagSearchOutput(results=[ProductHit(doc_id="amz-e757234fce03", sku="B07PL1C15D", ...)], total_candidates=..., latency_ms=...)
```

- **B** calls `search_products` inside the `rag.search` MCP tool. It must be importable without side
  effects, load the index once per process (module-level cache), and be thread-safe for reads.
- **C** builds `ProductFilters` from the user's constraints and cites `doc_id`s. Document exactly how each
  filter behaves (inclusive bounds, unknown-age handling, substring vs exact) in `docs/data_and_indexing.md`.
- **D** shows `title, price/price_display, price_per_oz / price_per_piece, rating, materials, age_range, doc_id, product_url, image_url`.
- **E** needs the golden set and a knowledge export (§4.7–4.8).

**You consume:** only `config.settings` (paths, embedding model, reranker model, device).

## 4. Tasks, step by step

### 4.1 Profile + data preprocessing notebook
- `notebooks/01_data_ingestion.ipynb`: load the CSV, show fill rates, category distribution, price
  formats, and examples of every messy case, then call `voice_commerce.data.preprocess` (don't
  duplicate logic in the notebook) and show before/after, including unit-price coverage. It documents the
  selected data slice and every cleaning decision for the grader, so markdown cells explain each one.

### 4.2 Choose the slice (confirm at kickoff)
- Recommended: `category_top ∈ {Toys & Games, Baby Products}` **plus** rows with a missing category that
  have a manufacturer-recommended age (7,499 rows). Make it a parameter (`--slice kids|all`).
- Record the final row counts after cleaning in `data/README.md`.

### 4.3 Cleaning rules (`preprocess.py`)
Implement as small pure functions with unit tests; each has real ugly inputs from the file:

| Field | Rule |
|---|---|
| `doc_id` | `"amz-" + Uniq Id[:12]` (prefix verified unique). Never use the row index: ids must be stable across rebuilds |
| `sku` | ASIN from `Product Url` `/dp/([A-Z0-9]{10})`. There is one duplicate ASIN; keep both rows but log it |
| `price` | Single `$12.79` → 12.79. Range `$15.99 - $44.99` → `price_min`/`price_max`, `price = price_min`, and keep `price_display` so the answer can say "from $15.99". Duplicated `$6.94 $ 6 . 94` / CSS junk → first `\$\d[\d,]*\.\d{2}`. `Total price:` or empty → null |
| `features` | `About Product` split on ` \| `, drop the boilerplate "Make sure this fits by entering your model number." (7,357 rows), strip, dedupe bullets |
| spec fields | `Product Specification` is `key:value\|key:value`; normalize keys by lowercasing and removing spaces (`ShippingWeight` and `Shipping Weight` collapse to one key). Extract `manufacturerrecommendedage`, `manufacturer`, `shippingweight`, `itemmodelnumber`, `asin` |
| age | `3yearsandup` → (3, 99); `4-12years` → (4, 12); `36months-15years` → (3, 15); `18months-8years` → (1.5, 8). Write `age_min_years`, `age_max_years`, and readable `age_range`. Unknown → nulls (§4.5 says how filters treat them) |
| `brand` | 1) spec `Manufacturer` (738 rows); 2) title pattern `... by <Brand>`; 3) title prefix that matches the brand vocabulary built from step 1; 4) optional: a cached LLM extraction for the rest (`data/processed/brand_cache.json`, cheap model, budget a few dollars at most). Record `brand_source`. Null is acceptable, invention is not |
| `materials` | Lexicon match over title + features: wood/wooden, bamboo, plastic, silicone, cotton, organic cotton, plush, polyester, metal, stainless steel, felt, paper/cardboard; claims: BPA-free, non-toxic/nontoxic, phthalate-free, lead-free, sustainable, recycled, eco-friendly, water-based paint. Store a list of normalized terms. The answerer may only claim what is in this list or the snippet |
| **unit-price normalization** (INSTRUCTION.md "Data": *normalize relevant units, for example price per ounce*) | Two normalized prices, both required columns. **Price per ounce:** parse the stated content size from title / features / spec (`8 oz`, `5 fl oz`, `1.5 lb` ×16, `250 g` ÷28.35, `100 ml` ÷29.57, multi-packs like `4 x 5 oz` or `pack of 4, 5 oz each` → 20 oz) → `size_oz`, `price_per_oz = price / size_oz`. Use only a *stated content size*: never shipping or item weight, which would make "price per ounce" of a wooden toy meaningless. **Price per piece:** count from the title (`10Piece`, `24-count`, `100 pcs`, `pack of 3`) → `unit_count`, `price_per_piece`. Unit-test each pattern on real titles, and report coverage honestly in `data/README.md`: in a toy catalog only consumables (play-dough, slime, paint, bubbles, craft glue) carry an ounce size. C's answerer compares on these when two products of the same type differ in size or count |
| `rating`, `ingredients` | Columns exist for the target schema but stay **null** (the data has none). Don't fill them |
| other | `shipping_weight_lb` (convert ounces), first `image_url`, `is_amazon_seller` bool, `category` with ` > ` separators, `category_top`, `category_leaf` |
| `embed_text` | `title` + `category_leaf` + top ~8 feature bullets (cap ~250 words) + `age_range` + materials. No reviews exist; say so in the docs |
| quality | Drop rows without a title. Keep rows without a price (mark `price=null`): they can never pass a budget filter. Dedupe identical (title, price) pairs |

Output `data/processed/products.parquet` and print a summary (rows, % with price/age/brand/materials).

### 4.4 Index (`index.py`)
- Embeddings: `settings.embedding_model` (default `BAAI/bge-small-en-v1.5`, 384-d, fast on CPU/MPS),
  normalized. For BGE, prefix **queries only** with `"Represent this sentence for searching relevant passages: "`.
  Batch-encode (e.g. 128) and pick the device from `settings.device` (`auto` → mps/cuda/cpu).
- Vector store: persistent Chroma at `settings.index_dir / "chroma"`, collection `products`, cosine
  space, `anonymized_telemetry=False`. Metadata: scalar fields used for filtering or display (`price`,
  `price_per_oz`, `price_per_piece`, `age_min_years`, `age_max_years`, `category_top`, `brand`, `has_price`, `age_known`). Chroma rejects
  `None` metadata values, so use sentinels (`age_min=0, age_max=99, age_known=False`) or omit the key,
  and store lists as comma-joined strings. FAISS + a parquet metadata table is an acceptable
  alternative if you prefer (document why).
- BM25: `rank_bm25.BM25Okapi` over tokenized `embed_text` (lowercase, simple tokenizer, drop stopwords),
  pickled with the doc_id order to `settings.index_dir / "bm25.pkl"`.
- Idempotent full rebuild; print timings. Target: under ~3 min for 10k rows on a laptop.

### 4.5 Hybrid search (`search.py`), the core of your grade
Pipeline for `search_products(inp)`:
1. **Hard filters → candidate set.** Price: `price <= max_price` (and `>= min_price`); rows with null
   price are excluded when a price filter is set. Age: include if `age_min <= age <= age_max`. Rows with
   unknown age pass, but get `match_reasons += ["age_unknown"]` and a small score penalty (C and E decide
   whether the answer must warn about them). Category/brand: case-insensitive substring. Apply them as a
   Chroma `where` for numeric fields plus a pandas mask for substrings, or entirely in pandas/numpy (10k
   rows is tiny). Pick one and document it.
2. **Vector top-N** (N≈50) within candidates.
3. **BM25 top-N** within candidates.
4. **Fuse** with Reciprocal Rank Fusion (`1/(60+rank)` summed). Simple and robust, no score calibration.
5. **Term filters:** `must_have_terms` must appear in title/features/materials (normalize "wooden"→"wood",
   "nontoxic"→"non-toxic"); `exclude_terms` must not.
6. **Optional rerank** of the top ~30 with a cross-encoder (`settings.reranker_model`, e.g.
   `BAAI/bge-reranker-base`). Keep it switchable; the ablation (§4.7) decides whether it's on.
7. **Build `ProductHit`s:** `features_snippet` = the 1–2 bullets most relevant to the query (cosine against
   bullet embeddings, or BM25 per bullet), ≤ 300 chars. These are what the answerer quotes, so they
   must contain the facts. Set `score`, `match_reasons` (`vector`, `bm25`, `rerank`, `filter:max_price`, …).
8. `total_candidates` = size after filters (before top-k). `0` tells the agent the filters were too strict.

Add a CLI for quick checks:
`python -m voice_commerce.retrieval.search "wooden toy for a 3 year old" --max-price 25 --age 3 -k 5`.

### 4.6 Edge cases your search must handle (E will test them)
- Nothing in budget → empty results, `total_candidates=0` (never "closest over-budget" silently).
- Product type not in catalog ("stainless-steel cleaner") → low-similarity results; return the scores
  so C can apply a relevance threshold. Agree the threshold with C.
- Spoken-style queries ("um, like a puzzle thing for my niece who's five").
- Brand-specific ("LEGO", "Melissa & Doug") → BM25 should carry these.

### 4.7 Retrieval evaluation → "Retrieval evaluation" section of `docs/evaluation.md`
There is no separate plan document. Write the method (golden set, judging, metrics) and the results
straight into that section; E owns the rest of the file.
- `eval/retrieval/golden_queries.jsonl`: 40–60 queries (one example row is there), written with E: plain
  discovery, constraint-heavy (budget + age + material), brand, comparison, not-in-catalog, misspelled /
  ASR-style. Judge relevance by **pooling**: take the top-10 from every method, label each relevant or not
  (two people per query if time allows), and store `relevant_doc_ids`.
- `eval/run_retrieval_eval.py`: Recall@5, MRR@10, nDCG@10, **filter-violation rate** (must be 0),
  zero-result rate, and latency p50/p95, for **BM25-only, vector-only, hybrid (RRF), hybrid + rerank**.
  Write `eval/results/retrieval_ablation.md`. This table goes on a slide.

### 4.8 Knowledge export for ProofAgent (E's request)
`python -m voice_commerce.data.export_knowledge --doc-ids-from eval/scenarios/scenarios.yaml --out eval/proofagent/knowledge/`
writes one markdown file per product (all fields + features). ProofAgent's `--domain-knowledge-dir` uses
them to score hallucinations against the real catalog.

### 4.9 Build scripts (a required deliverable)
`make data` and `make index` are the "index build scripts" INSTRUCTION.md asks for. Each must run in
one command from a fresh clone (after `pip install -e .`), be safe to re-run, print what it did (rows,
coverage, timings), and fail loudly if the input is missing. Give D the exact commands and expected
runtimes for the README setup section.

### 4.10 Documentation
Fill `docs/data_and_indexing.md` (all sections) and keep `data/README.md` counts current. Give D 1–2
slides: the data reality vs. INSTRUCTION.md assumptions, and the retrieval ablation table.

## 5. Order of work

1. Day 1–2: notebook profiling, cleaning functions + tests, `products.parquet`. **Push early** so B and C can use real data.
2. Then: index + `search_products` (vector-only first, then BM25 + RRF, then filters, then snippets).
3. Hand B a working `search_products` as soon as vector + filters work, and improve it behind the same signature.
4. Golden set + ablation; reranker decision.
5. Knowledge export, docs, slides.

## 6. Definition of done

- [ ] `make data` and `make index` work from a fresh clone (one command each) and print summaries.
- [ ] `products.parquet` matches the documented column contract; `doc_id` unique and stable.
- [ ] `price_per_oz` and `price_per_piece` are populated wherever a size or count is stated (coverage reported), never from shipping weight.
- [ ] `search_products` returns valid `RagSearchOutput`; **0 hard-filter violations** on the golden set.
- [ ] Hybrid beats each single method on Recall@5 or MRR (or the docs explain honestly why not).
- [ ] p95 search latency < 300 ms after warm-up (excluding model load).
- [ ] `pytest` covers price/age/unit parsing with the real messy strings, and filter correctness.
- [ ] Notebook, `docs/data_and_indexing.md`, and the retrieval section of `docs/evaluation.md` (with the ablation table) committed.

## 7. Pitfalls

- Don't add the BGE query instruction to documents, only to queries.
- Don't commit `data/processed/` or `data/index/` (gitignored). Others rebuild with `make`.
- MPS can be slower than CPU for small batches of a small model; measure.
- Loading a SentenceTransformer per call kills latency: cache at module level.
- `rating` is always null here. If anything downstream shows a rating for a catalog-only product, it's a bug.
