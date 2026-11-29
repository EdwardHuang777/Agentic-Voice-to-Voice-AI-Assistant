# Data preprocessing and indexing

> Owner: **A** (wwang0731). Code: `src/voice_commerce/data/` (enrichment + cleaning) and `src/voice_commerce/retrieval/`
> (index + search). Walkthrough with outputs: `notebooks/01_data_ingestion.ipynb`. Data card: `data/README.md`.

## Dataset and selected slice (with counts)

| Source | Role | Size |
|---|---|---|
| **Amazon Product Dataset 2020** (Kaggle, PromptCloud crawl, Jan 2020), `data/raw/…10k_data.csv` | primary catalog: titles, prices, features, recommended age | 10,002 rows × 28 columns |
| **Amazon Reviews 2023** (McAuley Lab, Hugging Face), `Toys_and_Games` + `Baby_Products` | enrichment joined on ASIN: ratings, brand, review snippets | 1.1 M products / 22 M reviews streamed, 4,769 linked |

The course announcement allows alternative datasets and enrichment from reliable external sources. We keep the
2020 catalog (its prices and recommended ages drive our hard filters) and add what it lacks from 2023.

**Slice (`--slice kids`, default):** `category_top ∈ {Toys & Games, Baby Products}` (6,662 + 214) plus 623
uncategorized rows that state a recommended age → **7,499 rows → 7,495 products** after deduplicating identical
(title, price). `--slice all` keeps all 10,002 rows.

## Data quality findings (empty columns, messy prices, boilerplate)

* 13 columns are 100% empty, including *Brand Name*, *Asin*, *Ingredients*. **No rating or review column.**
* The file is 67% Toys & Games and has almost no household-cleaning products, the assignment's example slice.
  A "stainless-steel cleaner" request is therefore our *not in catalog* edge case.
* 385 non-standard prices: ranges (`$15.99 - $44.99`), duplicated renderings (`$6.94 $ 6 . 94`), deal markup
  with CSS (`$ 19 99 $39.95 #listPrice… Save $19.96`, where $19.99 is the selling price, $39.95 the list price),
  and `Total price:` with no number.
* 7,357 feature lists start with the boilerplate "Make sure this fits by entering your model number."
* `Product Specification` is `key:value|…` with **all spaces stripped** (`Manufacturerrecommendedage:3yearsandup`,
  `Manufacturer:JayFrancoandSons,Inc.`). Recommended age is present in 5,972 rows, Manufacturer in 738.
* The ASIN is only recoverable from `Product Url` (`/dp/<ASIN>`): 10,002/10,002 rows, one duplicate.

## Cleaning and normalization rules (price, age, materials, unit price)

| Field | Rule |
|---|---|
| `doc_id` | `"amz-" + Uniq Id[:12]`, verified unique, stable across rebuilds |
| `price` | single → value; range → `price = price_min`, `price_max` kept, `price_display` keeps the range; deal markup → selling price; nothing parseable → null |
| age | `3yearsandup` → (3, 99, "3 years and up"); `4-12years` → (4, 12); `36months-15years` → (3, 15); `18months-8years` → (1.5, 8); all 100+ spellings in the file parse. 2023 age fills gaps |
| `features` | split on ` \| `, boilerplate removed, whitespace normalized, deduplicated |
| `brand` | 1) Amazon Reviews 2023 brand/store, 2) spec Manufacturer with spaces restored from the title or camelCase, 3) `… by <Brand>` in the title (artist credits rejected), 4) title prefix matching the brand vocabulary built from 1–2. `brand_source` records which; null if none |
| `materials` | lexicon over title + features: wood, bamboo, plastic, silicone, cotton, organic cotton, plush, polyester, metal, felt, cardboard; claims BPA-free, non-toxic, phthalate-free, lead-free, sustainable, recycled, eco-friendly, water-based paint |
| `ingredients` | only an explicit "Ingredients: …" statement (1 product); otherwise null |
| `size_oz` / `price_per_oz` | **consumables only** (paint, dough, putty, slime, clay, glue, sand, bubbles, …): oz, fl oz, lb ×16, g ÷28.35, ml ÷29.57, multipacks `4 x 5 oz` → 20, fractions `3 1/3 pounds`. Containers (cups, bottles: capacity) and weight statements are excluded; > 10 lb is rejected. In a toy catalog "oz/g/lb" is usually a weight, model number (`3036-G`) or rating (`3KG servo`) |
| `unit_count` / `price_per_piece` | title only: `500 pc`, `12Piece`, `3,600 Pieces`, `8 Count`, `pack of 3`; counts < 2 ignored |
| `rating`, `rating_count` | Amazon Reviews 2023 `average_rating` / `rating_number` through the ASIN join; otherwise null, never invented |

**Enrichment join.** A 2023 review matches if its `parent_asin` equals our ASIN, or its variant `asin` does (which
also yields the parent). Amazon shows one rating per product family, so variants inherit the family rating
(`rating_match = child_asin`). 2020 vs 2023 titles must have `token_set_ratio ≥ 40` (22 matches rejected; median
similarity 100 for parent matches, 90 for child matches). 2023 prices and features are **not** used.

**Coverage in the kids slice (7,495 products):** price 99%, recommended age 75%, brand 82%, rating 58%
(3,296 parent + 1,048 child matches), materials 32%, unit count 15%, price per oz 1%, review snippets for 4,284
products (18,016 snippets).

## products.parquet schema

Authoritative list with types: the docstring of `src/voice_commerce/data/preprocess.py`. Main columns:
`doc_id, sku, title, brand, brand_source, category, category_top, category_leaf, price, price_min, price_max,
price_display, size_oz, price_per_oz, unit_count, price_per_piece, rating, rating_count, rating_source,
rating_match, review_count_kept, ingredients, materials (list), age_min_years, age_max_years (99 = "and up"),
age_range, features (list), tech_details, shipping_weight_lb, model_number, product_url, image_url,
is_amazon_seller, embed_text`.

`reviews.parquet` (INSTRUCTION.md's optional table): `product_id (= doc_id), sku, stars, summary, snippet,
helpful_vote, verified_purchase, source`; up to 5 per product, most helpful first, text ≤ 600 chars.

## Embedding text and model (hosted embedding API)

`embed_text` = title, `Brand:`, `Category:` leaf, up to 8 feature bullets (≤ 250 words), `Age:`, `Materials:`,
and up to 2 review snippets (≤ 60 words each), matching INSTRUCTION.md's *Title + Features + Selected Review
Snippets*. Embedded with `settings.embedding_model` (default `openai:text-embedding-3-small`) through
`voice_commerce.llm.provider.get_embeddings()`. Batches of 128 with exponential backoff; vectors cached in
`data/index/emb_cache.parquet` keyed by `sha1(model + embed_text)`, so a rebuild only embeds new or changed text.
~7.5k documents ≈ 1.6 M tokens, a few cents with text-embedding-3-small.

## Vector store and metadata filters

* **Chroma** (persistent, `data/index/chroma`, collection `products`, cosine space, telemetry off) stores vectors,
  `embed_text` and filterable metadata (`price`, `has_price`, `price_per_oz`, `price_per_piece`, `age_min_years`,
  `age_max_years`, `age_known`, `rating`, `category_top`, `brand`, `materials`). Chroma rejects `None`, so unknowns
  use sentinels (price −1, age 0–99) plus `*_known` flags.
* At query time the vectors are loaded once into memory (7.5k × 1536 floats ≈ 46 MB) and searched **exactly**
  inside the filtered candidate set. With ANN search + post-filtering, a tight budget can leave too few results;
  exact search over the candidates never misses a matching product and costs ~2 ms at this size.
* **Hard filters** (pandas mask, applied before any ranking, so a violating product can never be returned):
  inclusive price bounds (unknown price excluded when a bound is set); `age_min ≤ age ≤ age_max` (unknown age kept
  with `age_unknown` and a 15% penalty); category / brand case-insensitive substring; `min_rating` (unknown rating
  kept with `rating_unknown`); `must_have_terms` / `exclude_terms` on title + features + materials after
  normalization (`wooden` = `wood`, `non-toxic` = `nontoxic`, simple plurals). Full semantics: the module docstring
  of `retrieval/search.py`.

## Hybrid retrieval (vector + BM25 + fusion) and reranker (hosted API)

1. Hard filters → candidates (`total_candidates`).
2. Vector top 50: cosine(query embedding, candidate vectors). Query embeddings are cached per process.
3. BM25 top 50 (`rank_bm25.BM25Okapi`) over the same `embed_text`, tokenized with lowercase + synonym map
   (`data/index/bm25.pkl`). BM25 carries brand and model-number queries ("LEGO 75257", "Melissa & Doug").
4. Reciprocal Rank Fusion, `Σ 1 / (60 + rank)`. `mode='vector' | 'bm25'` uses one list (E (lucylyx03)'s ablation).
5. Optional reranker over the fused top 30: `RERANKER_MODEL=cohere:rerank-v3.5` (+ `COHERE_API_KEY`,
   `pip install -e ".[rerank]"`); `rerank=False` disables it per call.
6. `features_snippet`: the 1–2 bullets with the most query-term overlap, ≤ 300 chars.

`score` is the cosine similarity (hybrid / vector) or `bm25/(bm25+10)` (bm25 mode), in [0, 1]; results are
ordered by the fused rank.

**"Not in catalog" calibration** (top-1 cosine, text-embedding-3-small):

| Query type | Examples (top-1 score) |
|---|---|
| in catalog | wooden toy for toddler 0.62, LEGO Star Wars set 0.68, baby teether 0.63, board game for family night 0.53, play dough set 0.68 |
| toy version exists | kitchen knife set 0.48 (toy kitchen set), car tires 0.47 (RC car tires) |
| not in catalog | stainless steel cleaner 0.41, iphone charger 0.41, dog food 0.36, laundry detergent 0.35, vitamin supplements 0.26 |

Rule of thumb for C (Leo37257): max score ≥ 0.52 → answer from the catalog; 0.45–0.52 → say it may be a toy version;
< 0.45 → say the catalog doesn't carry it (and optionally use `web.search`). Warm latency (BM25 path): p50 2.4 ms, p95 3.9 ms on a laptop, excluding the query
embedding call. Without an index or an API key, search degrades to BM25 only (or to the fixture stub when
`products.parquet` is missing) and logs a warning once.

## Retrieval evaluation (results live in docs/evaluation.md § Retrieval evaluation; link here)

E (lucylyx03) owns the judged golden set and the ablation (hybrid vs vector vs bm25, rerank on/off) through the `mode` /
`rerank` overrides. A (wwang0731)'s self-checks are in `tests/test_search.py`: hard filters never violated on 10 filter
combinations, exact age ranges, must-have / exclude terms, empty result for an impossible budget, brand queries,
field validity, ratings only from the enrichment, warm p95 < 300 ms.

## How to rebuild (commands, timings)

```bash
pip install -e ".[dev]"
make enrich   # one-time: stream Amazon Reviews 2023 (~14 GB, never stored) -> data/processed/amazon2023 (~15 MB). ~5 min
make data     # raw CSV + enrichment -> data/processed/products.parquet + reviews.parquet. ~2 s
make index    # BM25 (no key needed) + embeddings (needs the embedding provider key in .env) + Chroma. ~2-3 min first time, ~5 s cached
python -m voice_commerce.retrieval.search "wooden toy for a 3 year old" --max-price 25 --age 3
```

All three are safe to re-run. `make data` works without `make enrich` (ratings / reviews then stay empty).
`make index` writes BM25 first and then fails loudly if the embedding API key is missing.
