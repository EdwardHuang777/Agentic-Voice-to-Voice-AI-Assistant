"""A (wwang0731)'s ONE exposed interface: hybrid product search over the private catalog. Owner: A (wwang0731).

    search_products(inp: RagSearchInput, *, mode=None, rerank=None) -> RagSearchOutput

Consumers: B (EdwardHuang777)'s `rag.search` MCP tool (the only production caller) and E (lucylyx03)'s retrieval evaluation,
which uses the keyword-only overrides for its ablation (mode='vector' | 'bm25' | 'hybrid', rerank on/off).
They default to settings.retrieval_mode / settings.reranker_model.

Pipeline
  1. Hard filters (pandas mask over products.parquet) -> candidate set. Exact, so a filtered-out product can
     never come back, whatever the ranking does.
  2. Vector ranking: exact cosine similarity between the query embedding (hosted API, cached per query) and
     the candidates' vectors (loaded once from the persistent Chroma collection).
  3. BM25 ranking over the candidates' tokenized embed_text.
  4. Fusion: Reciprocal Rank Fusion  Σ 1/(60 + rank)  over the top 50 of each list ('hybrid'), or one list.
  5. Optional hosted reranker over the fused top 30 (rerank.py).
  6. ProductHits with a query-relevant features_snippet (≤ 300 chars) and match_reasons.

Filter semantics (ProductFilters)
  * min_price / max_price: inclusive bounds on `price` (for a range price like '$15.99 - $44.99', `price` is the
    lower end). Products with an unknown price are EXCLUDED whenever a price bound is set.
  * child_age_years: keep age_min ≤ age ≤ age_max. Products with an unknown recommended age are KEPT, get
    match_reasons 'age_unknown' and a 15% score penalty, so known-suitable products rank first.
  * category: case-insensitive substring of the category path (' > ' separated).
  * brand: case-insensitive substring of `brand` (products with an unknown brand are excluded).
  * min_rating: products whose rating is below it are excluded; products with no rating are KEPT with
    'rating_unknown' (ratings come from Amazon Reviews 2023 and cover ~58% of the catalog).
  * must_have_terms / exclude_terms: matched on title + features + materials after normalization
    ('wooden' = 'wood', 'non-toxic' = 'nontoxic' = 'non toxic', simple plurals).

Output semantics
  * `score`: relevance in [0, 1], higher is better. In 'hybrid' and 'vector' mode it is the cosine similarity
    between query and product, times 0.85 for 'age_unknown'. In 'bm25' mode it is bm25 / (bm25 + 10) (not
    calibrated for "not in catalog"). Results are ORDERED by the fused rank, so scores need not be monotonic.
    Calibration with text-embedding-3-small (top-1 score, 8 in-catalog vs 8 off-catalog queries, 2026-11-28):
      ≥ 0.52        in catalog (in-catalog queries scored 0.53-0.68)
      0.45 - 0.52   ambiguous: often a toy version of the item ('kitchen knife set' -> toy kitchen set, 0.48)
      < 0.45        probably not in the catalog ('stainless steel cleaner' 0.41, 'laundry detergent' 0.35)
    Use max(score) of the results, not a single hit, for the "not in catalog" decision.
  * `rating` / `rating_count`: Amazon Reviews 2023 average_rating / rating_number joined on ASIN, or None.
    Never invented.
  * `review_snippets`: up to 2 customer review excerpts (≤ 200 chars, most helpful first) from reviews.parquet;
    empty when the product has no matched reviews. They are opinions, not product facts.
  * `total_candidates`: number of products passing all filters, before the top-k cut. 0 means nothing in
    the catalog satisfies the constraints (results is then empty; never a silent over-budget item).
  * `match_reasons`: 'vector', 'bm25', 'rerank', 'filter:<name>' for each active filter, 'age_unknown',
    'rating_unknown', 'must_have:<term>'.

Degradation (fresh clone, no index or no API key): without products.parquet -> fixture results (stub);
without vectors or embedding API -> BM25 only (match_reasons has no 'vector'). A warning is logged once.

Quick check:  python -m voice_commerce.retrieval.search "wooden toy for a 3 year old" --max-price 25 --age 3
"""
from __future__ import annotations

import argparse
import logging
import pickle
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pandas as pd

from voice_commerce.config import settings
from voice_commerce.retrieval.index import COLLECTION, canon, tokenize
from voice_commerce.schemas import ProductFilters, ProductHit, RagSearchInput, RagSearchOutput

log = logging.getLogger(__name__)

TOP_N = 50            # per-list depth before fusion
RRF_K = 60
RERANK_DEPTH = 30
AGE_UNKNOWN_PENALTY = 0.85
SNIPPET_MAX = 300
REVIEW_SNIPPETS = 2   # per hit, each ≤ 200 chars


@dataclass
class _Index:
    products: pd.DataFrame
    bm25: object
    vectors: np.ndarray | None          # row i <-> products.iloc[i], L2-normalized
    search_text: list[str]              # canon(title + features + materials) for term filters
    bm25_order: np.ndarray              # products row -> bm25 doc position
    reviews: dict[str, list[str]]       # doc_id -> review snippets (most helpful first), from reviews.parquet


_INDEX: _Index | None = None
_LOCK = threading.Lock()
_WARNED: set[str] = set()


def _warn_once(msg: str) -> None:
    if msg not in _WARNED:
        _WARNED.add(msg)
        log.warning(msg)


def _load_vectors(doc_ids: list[str]) -> np.ndarray | None:
    path = settings.index_dir / "chroma"
    if not path.exists():
        return None
    try:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        client = chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))
        col = client.get_collection(COLLECTION)
        if (col.metadata or {}).get("embedding_model") not in (None, settings.embedding_model):
            _warn_once("Chroma index was built with a different EMBEDDING_MODEL; rebuild with `make index`.")
            return None
        got = col.get(ids=doc_ids, include=["embeddings"])
    except Exception as e:
        _warn_once(f"could not load vectors from Chroma ({e}); using BM25 only")
        return None
    by_id = dict(zip(got["ids"], got["embeddings"]))
    if len(by_id) != len(doc_ids):
        _warn_once("Chroma index is out of date with products.parquet; rebuild with `make index`. Using BM25 only.")
        return None
    mat = np.asarray([by_id[d] for d in doc_ids], dtype=np.float32)
    return mat / np.clip(np.linalg.norm(mat, axis=1, keepdims=True), 1e-9, None)


def _load_reviews() -> dict[str, list[str]]:
    if not settings.reviews_path.exists():
        return {}
    r = pd.read_parquet(settings.reviews_path, columns=["product_id", "snippet", "helpful_vote"])
    r = r.sort_values(["product_id", "helpful_vote"], ascending=[True, False])
    return r.groupby("product_id")["snippet"].apply(lambda s: [_shorten(x) for x in s.head(REVIEW_SNIPPETS)]).to_dict()


def _shorten(text: str, limit: int = 200) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def _load() -> _Index | None:
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    with _LOCK:
        if _INDEX is not None:
            return _INDEX
        if not settings.products_path.exists():
            return None
        from rank_bm25 import BM25Okapi

        products = pd.read_parquet(settings.products_path).reset_index(drop=True)
        bm25_path = settings.index_dir / "bm25.pkl"
        if bm25_path.exists():
            with open(bm25_path, "rb") as fh:
                corpus = pickle.load(fh)
        else:
            _warn_once("bm25.pkl missing; building BM25 in memory (run `make index` to persist it)")
            corpus = {"doc_ids": products["doc_id"].tolist(), "tokens": [tokenize(t) for t in products["embed_text"]]}
        pos = {d: i for i, d in enumerate(corpus["doc_ids"])}
        if set(pos) != set(products["doc_id"]):
            _warn_once("bm25.pkl is out of date; rebuilding BM25 in memory")
            corpus = {"doc_ids": products["doc_id"].tolist(), "tokens": [tokenize(t) for t in products["embed_text"]]}
            pos = {d: i for i, d in enumerate(corpus["doc_ids"])}
        search_text = [
            " " + canon(" ".join([p.title, *p.features, *p.materials])) + " " for p in products.itertuples()
        ]
        _INDEX = _Index(
            products=products,
            bm25=BM25Okapi(corpus["tokens"]),
            vectors=_load_vectors(products["doc_id"].tolist()),
            search_text=search_text,
            bm25_order=np.array([pos[d] for d in products["doc_id"]]),
            reviews=_load_reviews(),
        )
        if _INDEX.vectors is None:
            _warn_once("no vector index found; search runs BM25 only (run `make index` with an embedding API key)")
        return _INDEX


@lru_cache(maxsize=1024)
def _embed_query(query: str) -> tuple[float, ...] | None:
    try:
        from voice_commerce.llm.provider import get_embeddings

        v = np.asarray(get_embeddings().embed_query(query), dtype=np.float32)
        return tuple(v / max(float(np.linalg.norm(v)), 1e-9))
    except Exception as e:
        _warn_once(f"query embedding failed ({type(e).__name__}: {e}); falling back to BM25")
        return None


# ── filters ───────────────────────────────────────────────────────────────────────────────────
def _term_variants(term: str) -> list[str]:
    t = canon(term)
    out = {t, t.replace(" ", "")}
    if t.endswith("s") and len(t) > 3:
        out.add(t[:-1])
    return [v for v in out if v]


def _has_term(text: str, term: str) -> bool:
    flat = text.replace(" ", "")
    return any(f" {v} " in text or (" " not in v and len(v) > 5 and v in flat) for v in _term_variants(term))


def _brand_key(brands: "pd.Series") -> "pd.Series":
    """Brands compared loosely: "Melissa and Doug", "Melissa & Doug" and "melissa&doug" are one brand
    (ASR writes either spelling and the catalog has both)."""
    return (brands.str.lower().str.replace("&", " and ", regex=False)
            .str.replace(r"[^a-z0-9]+", " ", regex=True).str.strip())


def _apply_filters(ix: _Index, f: ProductFilters) -> tuple[np.ndarray, list[str], np.ndarray, np.ndarray]:
    """Return (candidate mask, active filter names, age_unknown mask, rating_unknown mask)."""
    p = ix.products
    mask = np.ones(len(p), dtype=bool)
    active: list[str] = []
    price = p["price"].to_numpy(dtype=float)
    if f.min_price is not None:
        mask &= ~np.isnan(price) & (price >= f.min_price - 1e-9)
        active.append("filter:min_price")
    if f.max_price is not None:
        mask &= ~np.isnan(price) & (price <= f.max_price + 1e-9)
        active.append("filter:max_price")
    age_unknown = np.zeros(len(p), dtype=bool)
    if f.child_age_years is not None:
        lo = p["age_min_years"].to_numpy(dtype=float)
        hi = p["age_max_years"].to_numpy(dtype=float)
        age_unknown = np.isnan(lo)
        mask &= age_unknown | ((lo <= f.child_age_years + 1e-9) & (hi >= f.child_age_years - 1e-9))
        active.append("filter:child_age_years")
    if f.category:
        mask &= p["category"].fillna("").str.lower().str.contains(f.category.lower(), regex=False).to_numpy()
        active.append("filter:category")
    if f.brand:
        mask &= _brand_key(p["brand"].fillna("")).str.contains(_brand_key(pd.Series([f.brand]))[0], regex=False).to_numpy()
        active.append("filter:brand")
    rating_unknown = np.zeros(len(p), dtype=bool)
    if f.min_rating is not None:
        r = p["rating"].to_numpy(dtype=float)
        rating_unknown = np.isnan(r)
        mask &= rating_unknown | (r >= f.min_rating - 1e-9)
        active.append("filter:min_rating")
    if f.must_have_terms or f.exclude_terms:
        idx = np.flatnonzero(mask)
        keep = np.array([
            all(_has_term(ix.search_text[i], t) for t in f.must_have_terms)
            and not any(_has_term(ix.search_text[i], t) for t in f.exclude_terms)
            for i in idx
        ], dtype=bool)
        mask[idx] = keep if len(idx) else mask[idx]
        active += [f"must_have:{t}" for t in f.must_have_terms] + (["filter:exclude_terms"] if f.exclude_terms else [])
    return mask, active, age_unknown, rating_unknown


# ── snippets ──────────────────────────────────────────────────────────────────────────────────
def _snippet(features: list[str], query: str) -> str:
    """The 1-2 feature bullets with the most query-token overlap (ties -> earlier bullet), ≤ 300 chars."""
    if not len(features):
        return ""
    q = set(tokenize(query))
    scored = sorted(range(len(features)), key=lambda i: (-len(q & set(tokenize(features[i]))), i))
    out = ""
    for i in scored[:2]:
        piece = features[i].strip()
        cand = f"{out} | {piece}" if out else piece
        if len(cand) > SNIPPET_MAX:
            if not out:
                out = piece[: SNIPPET_MAX - 1].rsplit(" ", 1)[0] + "…"
            break
        out = cand
    return out


def _num_or_none(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) or pd.isna(x) else float(x)


def _str_or_none(x):
    return x if isinstance(x, str) and x else None


def _hit(p: pd.Series, query: str, score: float, reasons: list[str], reviews: list[str]) -> ProductHit:
    return ProductHit(
        doc_id=p["doc_id"], sku=_str_or_none(p["sku"]), title=str(p["title"]), brand=_str_or_none(p["brand"]), category=_str_or_none(p["category"]),
        price=_num_or_none(p["price"]), price_display=_str_or_none(p["price_display"]),
        size_oz=_num_or_none(p["size_oz"]), price_per_oz=_num_or_none(p["price_per_oz"]),
        unit_count=_num_or_none(p["unit_count"]), price_per_piece=_num_or_none(p["price_per_piece"]),
        rating=_num_or_none(p["rating"]),
        rating_count=int(p["rating_count"]) if pd.notna(p["rating_count"]) else None,
        review_snippets=list(reviews), ingredients=_str_or_none(p["ingredients"]), materials=list(p["materials"]),
        age_range=_str_or_none(p["age_range"]), age_min_years=_num_or_none(p["age_min_years"]),
        age_max_years=_num_or_none(p["age_max_years"]), features_snippet=_snippet(list(p["features"]), query),
        product_url=_str_or_none(p["product_url"]), image_url=_str_or_none(p["image_url"]), score=round(float(score), 4),
        match_reasons=reasons,
    )


# ── main ──────────────────────────────────────────────────────────────────────────────────────
def search_products(inp: RagSearchInput, *, mode: str | None = None, rerank: bool | None = None) -> RagSearchOutput:
    t0 = time.perf_counter()
    ix = _load()
    if ix is None:
        from voice_commerce.mocks import mock_rag_search

        _warn_once(f"{settings.products_path} not found: returning fixture results (run `make data index`)")
        return mock_rag_search(inp)

    mode = (mode or settings.retrieval_mode or "hybrid").lower()
    if mode not in {"hybrid", "vector", "bm25"}:
        raise ValueError(f"mode must be hybrid | vector | bm25, got {mode!r}")
    do_rerank = bool(settings.reranker_model) if rerank is None else rerank

    mask, active, age_unknown, rating_unknown = _apply_filters(ix, inp.filters)
    cand = np.flatnonzero(mask)
    total = len(cand)
    if total == 0:
        return RagSearchOutput(query=inp.query, filters_applied=inp.filters, results=[], total_candidates=0,
                               latency_ms=round((time.perf_counter() - t0) * 1000, 1))

    # vector list
    cos = None
    if mode in {"hybrid", "vector"} and ix.vectors is not None:
        qv = _embed_query(inp.query)
        if qv is not None:
            cos = ix.vectors[cand] @ np.asarray(qv, dtype=np.float32)
    if cos is None and mode == "vector":
        _warn_once("vector mode requested but vectors/embeddings are unavailable; using BM25")
    # bm25 list
    bm = None
    if mode in {"hybrid", "bm25"} or cos is None:
        all_scores = ix.bm25.get_scores(tokenize(inp.query))
        bm = all_scores[ix.bm25_order[cand]]

    ranked: dict[int, float] = {}            # candidate position -> fused score
    in_vec, in_bm = set(), set()
    if cos is not None:
        top = np.argsort(-cos)[:TOP_N]
        in_vec = set(top.tolist())
        for r, j in enumerate(top):
            ranked[j] = ranked.get(j, 0.0) + 1.0 / (RRF_K + r + 1)
    if bm is not None and (cos is None or mode == "hybrid"):
        top = [j for j in np.argsort(-bm)[:TOP_N] if bm[j] > 0] or list(np.argsort(-bm)[:TOP_N])
        in_bm = {j for j in top if bm[j] > 0}
        for r, j in enumerate(top):
            ranked[j] = ranked.get(j, 0.0) + 1.0 / (RRF_K + r + 1)

    def rel(j: int) -> float:
        s = float(cos[j]) if cos is not None else float(bm[j]) / (float(bm[j]) + 10.0)
        return max(0.0, min(1.0, s)) * (AGE_UNKNOWN_PENALTY if age_unknown[cand[j]] else 1.0)

    order = sorted(ranked, key=lambda j: -ranked[j] * (AGE_UNKNOWN_PENALTY if age_unknown[cand[j]] else 1.0))

    def reasons(j: int) -> list[str]:
        r = (["vector"] if j in in_vec else []) + (["bm25"] if j in in_bm else []) + active
        if age_unknown[cand[j]]:
            r.append("age_unknown")
        if rating_unknown[cand[j]]:
            r.append("rating_unknown")
        return r

    hits = [_hit(ix.products.iloc[cand[j]], inp.query, rel(j), reasons(j),
                 ix.reviews.get(ix.products.at[cand[j], "doc_id"], [])) for j in order[: max(inp.k, RERANK_DEPTH)]]
    if do_rerank and settings.reranker_model:
        from voice_commerce.retrieval.rerank import rerank as _rerank

        try:
            hits = _rerank(inp.query, hits[:RERANK_DEPTH], top_k=inp.k)
        except Exception as e:
            _warn_once(f"reranker failed ({e}); keeping fused order")
    return RagSearchOutput(query=inp.query, filters_applied=inp.filters, results=hits[: inp.k], total_candidates=total,
                           latency_ms=round((time.perf_counter() - t0) * 1000, 1))


def _main() -> None:
    ap = argparse.ArgumentParser(description="Search the private catalog")
    ap.add_argument("query")
    ap.add_argument("--max-price", type=float)
    ap.add_argument("--min-price", type=float)
    ap.add_argument("--age", type=float)
    ap.add_argument("--category")
    ap.add_argument("--brand")
    ap.add_argument("--min-rating", type=float)
    ap.add_argument("--must", action="append", default=[], help="must-have term (repeatable)")
    ap.add_argument("--exclude", action="append", default=[], help="excluded term (repeatable)")
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--mode", choices=["hybrid", "vector", "bm25"])
    ap.add_argument("--no-rerank", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    f = ProductFilters(max_price=a.max_price, min_price=a.min_price, child_age_years=a.age, category=a.category,
                       brand=a.brand, min_rating=a.min_rating, must_have_terms=a.must, exclude_terms=a.exclude)
    out = search_products(RagSearchInput(query=a.query, filters=f, k=a.k), mode=a.mode,
                          rerank=False if a.no_rerank else None)
    print(f"{out.total_candidates} candidates, {out.latency_ms} ms")
    for i, h in enumerate(out.results, 1):
        rating = f"★{h.rating}" if h.rating is not None else "no rating"
        print(f"{i}. [{h.doc_id}] {h.title[:90]}\n   {h.price_display} | {h.brand} | {h.age_range} | {rating} | "
              f"score {h.score} | {','.join(h.match_reasons)}\n   > {h.features_snippet[:160]}")


if __name__ == "__main__":
    _main()
