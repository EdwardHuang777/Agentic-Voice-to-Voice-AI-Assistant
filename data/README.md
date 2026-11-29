# Data card

## Source
`raw/marketing_sample_for_amazon_com-ecommerce__20200101_20200131__10k_data.csv`: the
"Amazon Product Dataset 2020" on Kaggle (a PromptCloud crawl of amazon.com, January 2020).
10,002 rows × 28 columns, 19 MB. Committed to this private repo so every member has the same file.
Check the Kaggle page's license before making the repo public.

## What is actually in it (profiled 2026-11-28)
| Column | Fill | Notes |
|---|---|---|
| Uniq Id | 100% | 32-hex, unique → `doc_id = "amz-" + id[:12]` (prefix verified unique) |
| Product Name | 100% | title |
| Category | 91.7% | pipe-separated path; **Toys & Games 6,662**, Home & Kitchen 708, Clothing 630, Sports 540, Baby 214, missing 830. Health & Household only 23, **almost no cleaning products** |
| Selling Price | 98.9% | mostly `$12.79`; 385 messy values: ranges (`$15.99 - $44.99`), duplicated (`$6.94 $ 6 . 94`), CSS junk, `Total price:` |
| About Product | 97.3% | feature bullets, pipe-separated; 7,357 start with boilerplate "Make sure this fits by entering your model number." |
| Product Specification | 83.7% | `key:value|...` with inconsistent spacing (`ShippingWeight` vs `Shipping Weight`); contains ASIN, **Manufacturer recommended age (5,972 rows)**, Manufacturer (738) |
| Technical Details | 92.1% | free text, sometimes junk ("show up to 2 reviews by default") |
| Shipping Weight, Model Number, Image, Product Url, Is Amazon Seller, Variants | mostly filled | ASIN parsable from every Product Url (`/dp/<ASIN>`; one duplicate ASIN) |
| **Brand Name, Asin, List Price, Quantity, Sku, Stock, Product Details, Dimensions, Color, Ingredients, Direction To Use, Size Quantity Variant, Product Description** | **0%** | entirely empty |

There are **no ratings and no reviews** in this file. We enrich it (next section).

## Enrichment: Amazon Reviews 2023 (joined on ASIN)
The course announcement allows alternative datasets and enriching missing attributes from reliable external
sources. We keep the 2020 CSV as the primary catalog (prices, features, recommended age) and add ratings, brand
and review snippets from **Amazon Reviews 2023** (McAuley Lab, Hugging Face `McAuley-Lab/Amazon-Reviews-2023`,
categories `Toys_and_Games` + `Baby_Products`, `raw/meta_categories` and `raw/review_categories`).

- **Join key:** ASIN, parsed from the 2020 `Product Url`. A 2023 review matches if its `parent_asin` equals our
  ASIN (`parent_asin` match) or its variant `asin` does (`child_asin` match, which also yields the parent).
  Amazon shows one rating per product family, so a variant inherits its family's `average_rating`.
- **Sanity check:** 2020 vs 2023 title `token_set_ratio` ≥ 40, otherwise the match is rejected (22 rejected).
- **How it runs:** `make enrich` streams ~14 GB once (≈5 min on a fast connection), keeps only matching rows,
  and caches ~15 MB under `processed/amazon2023/`. No API key needed.
- **What is NOT taken from 2023:** price (2023 prices differ from the 2020 snapshot) and features.

Results (kids slice, 7,495 products, built 2026-11-28):

| Field | Without enrichment | With enrichment |
|---|---|---|
| rating (`average_rating`) + `rating_count` | 0% | **4,344 (58%)**: 3,296 parent / 1,048 child matches |
| brand | 1,268 (17%) | **6,153 (82%)**: 4,189 from 2023, rest from spec / title / brand vocabulary |
| recommended age | 5,412 (72%) | 5,655 (75%) (2023 age fills gaps only) |
| review snippets (`reviews.parquet`) | none | **18,016 snippets for 4,284 products** (≤5 each, most helpful first) |

Unmatched products keep `rating = null`; nothing is ever invented. Ratings are as of the 2023 crawl while prices
are January 2020: answers should say so when they quote both.

## Selected slice
`--slice kids` (default): `category_top ∈ {Toys & Games, Baby Products}` plus rows with a missing category but a
recommended age → 7,499 rows, 7,495 after deduplicating identical (title, price). `--slice all` keeps every row.

## Processed outputs (gitignored, rebuild with `make enrich data index`)
- `processed/amazon2023/`: enrichment cache (links, meta, raw reviews)
- `processed/products.parquet`: schema in `src/voice_commerce/data/preprocess.py`
- `processed/reviews.parquet`: `product_id` (= doc_id), sku, stars, summary, snippet, helpful_vote, verified_purchase, source
- `index/`: vector store + BM25 corpus
