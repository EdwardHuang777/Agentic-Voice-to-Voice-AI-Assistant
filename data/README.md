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

There are **no ratings and no reviews** in this file, so `rating` stays null in the catalog (never
invented) and `reviews.parquet` (optional in the spec) is skipped. Ratings can come only from live web results.

## Processed outputs (gitignored, rebuild with `make data index`)
- `processed/products.parquet`: schema in `src/voice_commerce/data/preprocess.py`
- `index/`: vector store + BM25 corpus
