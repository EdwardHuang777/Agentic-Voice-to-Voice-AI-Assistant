"""Enrich the 2020 catalog with Amazon Reviews 2023 (McAuley Lab, Hugging Face). Owner: A (wwang0731).

Run:  python -m voice_commerce.data.enrich_amazon2023        (or `make enrich`)

Why: the 2020 CSV has no ratings, no reviews and an empty brand column. The course announcement allows
enriching missing attributes from a reliable external source. Amazon Reviews 2023 has, per product,
`average_rating`, `rating_number`, `store`/brand and the individual reviews, keyed by ASIN.

How (single pass over each remote file, nothing large is stored):
  1. Stream `raw/review_categories/<Cat>.jsonl` line by line. A review matches one of our products if its
     `asin` (child/variant ASIN) or its `parent_asin` equals our ASIN. This also gives us the mapping
     our ASIN -> parent_asin. Keep the top reviews per product (most helpful votes first).
  2. Stream `raw/meta_categories/meta_<Cat>.jsonl`, keep rows whose `parent_asin` we need.
  3. Write small cached outputs under `settings.enrich_dir` (gitignored):
       links.parquet     our sku -> parent_asin, match_method ('parent_asin' | 'child_asin'), review_count_seen
       meta.parquet      one row per matched parent_asin: title, average_rating, rating_number, brand, ...
       reviews.parquet   up to `settings.enrich_max_reviews` reviews per our sku
     Each category is cached separately, so a re-run skips categories that are already done.

Nothing here invents data: products that do not match keep rating/brand null in preprocess.
Join quality is checked downstream (title similarity between the 2020 and 2023 titles).
"""
from __future__ import annotations

import heapq
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx
import pandas as pd

from voice_commerce.config import settings

HF_BASE = "https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023/resolve/main/raw"
ASIN_RE = re.compile(r'"asin":\s*"([A-Z0-9]{10})"')
PARENT_RE = re.compile(r'"parent_asin":\s*"([A-Z0-9]{10})"')
REVIEW_TEXT_MAX = 600


def our_asins(raw_csv: Path) -> set[str]:
    df = pd.read_csv(raw_csv, usecols=["Product Url"])
    return set(df["Product Url"].str.extract(r"/dp/([A-Z0-9]{10})")[0].dropna())


def stream_lines(url: str):
    """Yield decoded lines of a remote JSONL file without saving it."""
    with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(60.0, read=300.0)) as r:
        r.raise_for_status()
        yield from r.iter_lines()


def scan_reviews(category: str, ours: set[str], max_reviews: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    url = f"{HF_BASE}/review_categories/{category}.jsonl"
    links: dict[str, dict] = {}                       # our sku -> {parent_asin, match_method, n}
    heaps: dict[str, list] = defaultdict(list)        # our sku -> min-heap of (helpful, len, i, review)
    n, t0 = 0, time.time()
    for line in stream_lines(url):
        n += 1
        if n % 2_000_000 == 0:
            print(f"  {category} reviews: {n:,} lines, {len(links):,} products matched ({time.time()-t0:.0f}s)", flush=True)
        a = ASIN_RE.search(line)
        p = PARENT_RE.search(line)
        asin, parent = (a.group(1) if a else None), (p.group(1) if p else None)
        if parent in ours:
            sku, method = parent, "parent_asin"
        elif asin in ours:
            sku, method = asin, "child_asin"
        else:
            continue
        link = links.setdefault(sku, {"sku": sku, "parent_asin": parent, "match_method": method, "review_count_seen": 0})
        link["review_count_seen"] += 1
        d = json.loads(line)
        text = (d.get("text") or "").replace("<br />", " ").strip()
        if len(text) < 20:
            continue
        rec = {
            "sku": sku,
            "parent_asin": parent,
            "stars": d.get("rating"),
            "review_title": (d.get("title") or "").strip(),
            "text": text[:REVIEW_TEXT_MAX],
            "helpful_vote": int(d.get("helpful_vote") or 0),
            "verified_purchase": bool(d.get("verified_purchase")),
            "timestamp_ms": d.get("timestamp"),
            "source": f"amazon-reviews-2023/{category}",
        }
        item = (rec["helpful_vote"], len(text), n, rec)
        h = heaps[sku]
        if len(h) < max_reviews:
            heapq.heappush(h, item)
        elif item[:3] > h[0][:3]:
            heapq.heapreplace(h, item)
    print(f"  {category} reviews done: {n:,} lines, {len(links):,} products matched ({time.time()-t0:.0f}s)", flush=True)
    reviews = [it[3] for h in heaps.values() for it in sorted(h, reverse=True)]
    return pd.DataFrame(list(links.values())), pd.DataFrame(reviews)


def scan_meta(category: str, wanted: set[str]) -> pd.DataFrame:
    url = f"{HF_BASE}/meta_categories/meta_{category}.jsonl"
    rows, n, t0 = [], 0, time.time()
    for line in stream_lines(url):
        n += 1
        p = PARENT_RE.search(line)
        if not p or p.group(1) not in wanted:
            continue
        d = json.loads(line)
        details = d.get("details") or {}
        price = d.get("price")
        rows.append({
            "parent_asin": d["parent_asin"],
            "title_2023": d.get("title"),
            "average_rating": d.get("average_rating"),
            "rating_number": d.get("rating_number"),
            "store": d.get("store"),
            "brand_2023": details.get("Brand") or details.get("Manufacturer"),
            "age_2023": details.get("Manufacturer recommended age"),
            "price_2023": float(price) if isinstance(price, (int, float)) else None,
            "main_category_2023": d.get("main_category"),
            "categories_2023": " > ".join(d.get("categories") or []),
            "features_2023": " | ".join(d.get("features") or []),
            "description_2023": " ".join(d.get("description") or [])[:2000],
            "source": f"amazon-reviews-2023/meta_{category}",
        })
    print(f"  {category} meta done: {n:,} lines, {len(rows):,} matched ({time.time()-t0:.0f}s)", flush=True)
    return pd.DataFrame(rows)


def build_enrichment(categories: list[str] | None = None) -> None:
    categories = categories or settings.enrich_categories
    out = settings.enrich_dir
    (out / "cache").mkdir(parents=True, exist_ok=True)
    if not settings.raw_csv.exists():
        sys.exit(f"Raw CSV not found: {settings.raw_csv}")
    ours = our_asins(settings.raw_csv)
    print(f"Our catalog: {len(ours):,} unique ASINs. Categories: {categories}", flush=True)

    all_links, all_meta, all_reviews = [], [], []
    for cat in categories:
        f_links, f_meta, f_rev = (out / "cache" / f"{cat}_{k}.parquet" for k in ("links", "meta", "reviews"))
        if f_links.exists() and f_meta.exists() and f_rev.exists():
            print(f"[{cat}] cached, skipping download", flush=True)
        else:
            print(f"[{cat}] streaming reviews ...", flush=True)
            links, reviews = scan_reviews(cat, ours, settings.enrich_max_reviews)
            wanted = set(links["parent_asin"].dropna()) | ours if len(links) else ours
            print(f"[{cat}] streaming meta ...", flush=True)
            meta = scan_meta(cat, wanted)
            links.to_parquet(f_links, index=False)
            meta.to_parquet(f_meta, index=False)
            reviews.to_parquet(f_rev, index=False)
        all_links.append(pd.read_parquet(f_links))
        all_meta.append(pd.read_parquet(f_meta))
        all_reviews.append(pd.read_parquet(f_rev))

    links = pd.concat(all_links, ignore_index=True)
    meta = pd.concat(all_meta, ignore_index=True).drop_duplicates("parent_asin")
    reviews = pd.concat(all_reviews, ignore_index=True)
    # Products whose parent appears directly in meta (no reviews seen) still count as parent_asin matches.
    direct = meta[meta["parent_asin"].isin(ours) & ~meta["parent_asin"].isin(links["sku"])]
    if len(direct):
        links = pd.concat([links, pd.DataFrame({
            "sku": direct["parent_asin"], "parent_asin": direct["parent_asin"],
            "match_method": "parent_asin", "review_count_seen": 0})], ignore_index=True)
    # One sku could match in two categories; keep the link with most reviews.
    links = links.sort_values("review_count_seen", ascending=False).drop_duplicates("sku")
    links = links[links["parent_asin"].isin(meta["parent_asin"])]

    links.to_parquet(out / "links.parquet", index=False)
    meta.to_parquet(out / "meta.parquet", index=False)
    reviews.to_parquet(out / "reviews_raw.parquet", index=False)
    print(
        f"\nEnrichment summary: {len(links):,}/{len(ours):,} products linked "
        f"({links['match_method'].value_counts().to_dict()}), "
        f"{meta['average_rating'].notna().sum():,} parents with a rating, "
        f"{len(reviews):,} review snippets kept -> {out}",
        flush=True,
    )


if __name__ == "__main__":
    build_enrichment(sys.argv[1:] or None)
