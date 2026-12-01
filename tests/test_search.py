"""A (wwang0731)'s self-check queries for search_products(). Run against the real catalog when it has been built
(`make enrich data index`); skipped on a fresh clone. Uses mode='bm25' unless vectors are available, so it
needs no API key. The judged golden set and the ablation are E (lucylyx03)'s job."""
import time

import numpy as np
import pytest

from voice_commerce.config import settings
from voice_commerce.schemas import ProductFilters, RagSearchInput

pytestmark = pytest.mark.skipif(not settings.products_path.exists(), reason="run `make data` first")


def _search(query, k=5, mode="bm25", **filters):
    from voice_commerce.retrieval.search import search_products

    return search_products(RagSearchInput(query=query, filters=ProductFilters(**filters), k=k), mode=mode, rerank=False)


HARD_FILTER_CASES = [
    ("wooden toy for a 3 year old", dict(max_price=25, child_age_years=3)),
    ("um, like a puzzle thing for my niece who's five", dict(child_age_years=5)),
    ("lego set", dict(min_price=20, max_price=60)),
    ("stuffed animal", dict(max_price=15, category="Toys & Games")),
    ("board game for family night", dict(child_age_years=8, min_rating=4.0)),
    ("baby teether", dict(category="baby", max_price=12)),
    ("bath toys", dict(child_age_years=1, max_price=20)),
    ("craft kit", dict(max_price=30, must_have_terms=["non-toxic"])),
    ("toy car", dict(exclude_terms=["remote", "rc"], max_price=40)),
    ("Melissa & Doug puzzle", dict(brand="melissa")),
]


@pytest.mark.parametrize("query, f", HARD_FILTER_CASES)
def test_hard_filters_never_violated(query, f):
    out = _search(query, k=10, **f)
    assert out.total_candidates >= len(out.results)
    for h in out.results:
        if "max_price" in f:
            assert h.price is not None and h.price <= f["max_price"]
        if "min_price" in f:
            assert h.price is not None and h.price >= f["min_price"]
        if "category" in f:
            assert f["category"].lower() in (h.category or "").lower()
        if "brand" in f:
            assert f["brand"].lower() in (h.brand or "").lower()
        if "min_rating" in f:
            assert h.rating is None or h.rating >= f["min_rating"]
            assert h.rating is not None or "rating_unknown" in h.match_reasons
        if "child_age_years" in f:
            assert h.age_range is not None or "age_unknown" in h.match_reasons


def test_age_range_respected_exactly():
    import pandas as pd

    p = pd.read_parquet(settings.products_path).set_index("doc_id")
    out = _search("toy", k=20, child_age_years=3)
    for h in out.results:
        lo, hi = p.at[h.doc_id, "age_min_years"], p.at[h.doc_id, "age_max_years"]
        assert np.isnan(lo) or lo <= 3 <= hi


def test_must_have_term_present():
    out = _search("toy", k=10, must_have_terms=["wooden"])
    assert out.results
    for h in out.results:
        text = (h.title + " " + " ".join(h.materials) + " " + h.features_snippet).lower()
        assert "wood" in text or "must_have:wooden" in h.match_reasons


def test_exclude_terms_absent_from_title():
    out = _search("toy car", k=10, exclude_terms=["remote"])
    assert all("remote" not in h.title.lower() for h in out.results)


def test_impossible_budget_returns_empty():
    out = _search("lego millennium falcon", max_price=0.001)  # the cheapest real item is $0.01
    assert out.total_candidates == 0 and out.results == []


def test_brand_query_found_by_lexical_search():
    out = _search("LEGO Star Wars", k=5)
    assert any("lego" in (h.brand or h.title).lower() for h in out.results[:3])


def test_hit_fields_and_snippet():
    out = _search("wooden puzzle", k=5)
    assert out.results
    for h in out.results:
        assert h.doc_id.startswith("amz-") and len(h.doc_id) == 16
        assert len(h.features_snippet) <= 300
        assert 0.0 <= h.score <= 1.0
        assert h.rating is None or 1.0 <= h.rating <= 5.0


def test_ratings_only_from_enrichment():
    import pandas as pd

    p = pd.read_parquet(settings.products_path)
    assert (p["rating"].isna() | (p["rating_source"] == "amazon-reviews-2023")).all()


def test_warm_latency_bm25():
    _search("warm up")
    times = []
    for q in ["wooden blocks", "doll house", "science kit for 10 year old", "plush unicorn", "card game"] * 4:
        t = time.perf_counter()
        _search(q, max_price=50, child_age_years=6)
        times.append(time.perf_counter() - t)
    assert np.percentile(times, 95) < 0.3


def test_mode_override_validated():
    with pytest.raises(ValueError):
        _search("toy", mode="magic")


def test_rating_count_and_review_snippets():
    out = _search("LEGO Star Wars", k=10)
    rated = [h for h in out.results if h.rating is not None]
    assert rated, "expected some enriched products for a LEGO query"
    for h in out.results:
        assert (h.rating is None) == (h.rating_count is None)
        assert len(h.review_snippets) <= 2 and all(len(s) <= 200 for s in h.review_snippets)
        if h.rating is None:
            assert h.review_snippets == []
    assert any(h.review_snippets for h in rated)


def test_brand_filter_treats_and_and_ampersand_alike():
    """ASR writes "Melissa and Doug" or "Melissa & Doug"; the catalog has both spellings."""
    spoken = {h.doc_id for h in _search("wooden puzzle", k=20, brand="Melissa and Doug").results}
    written = {h.doc_id for h in _search("wooden puzzle", k=20, brand="Melissa & Doug").results}
    assert spoken == written and len(spoken) >= 10


def test_hits_carry_numeric_age_bounds():
    hits = _search("puzzle for a 3 year old", k=5, child_age_years=3).results
    assert any(h.age_min_years is not None for h in hits)
    assert all(h.age_min_years is None or h.age_min_years <= 3 for h in hits)
