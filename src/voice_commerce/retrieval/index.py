"""Build the vector index (+ BM25 corpus) from products.parquet. Owner: A (wwang0731).

Run:  python -m voice_commerce.retrieval.index        (or `make index`; writes to settings.index_dir)

Outputs under settings.index_dir:
  bm25.pkl              {'doc_ids': [...], 'tokens': [[...], ...]}: lexical half of hybrid search
  chroma/               persistent Chroma collection 'products' (cosine): embeddings + filterable metadata
  emb_cache.parquet     (key, model, vector). key = sha1(model + embed_text). Rebuilds only embed new/changed text.

* Embeds `embed_text` with voice_commerce.llm.get_embeddings() (hosted API; settings.embedding_model).
* Batches requests with retry + exponential backoff on rate limits / transient errors.
* Idempotent: re-running with unchanged products makes 0 API calls.
* BM25 is written first and needs no API key; the embedding step fails loudly if the API key is missing.
"""
from __future__ import annotations

import hashlib
import pickle
import re
import sys
import time

import numpy as np
import pandas as pd

from voice_commerce.config import settings

COLLECTION = "products"
BATCH = 128

# ── tokenization (shared with search.py, so query and corpus are normalized identically) ────────
_STOP = set(["a", "an", "and", "the", "of", "for", "to", "in", "on", "with", "by", "or", "at", "from", "is", "are", "be", "this", "that", "it", "its", "as", "your", "you", "our", "kids", "kid", "child", "children"])
_SYNONYMS = {
    "wooden": "wood", "woods": "wood", "nontoxic": "non toxic", "bpafree": "bpa free",
    "legos": "lego", "puzzles": "puzzle", "dolls": "doll", "blocks": "block", "cars": "car",
    "trucks": "truck", "games": "game", "books": "book", "balls": "ball", "dinosaurs": "dinosaur",
    "stuffed": "plush", "plushie": "plush",
}
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def canon(text: str) -> str:
    """Lowercase, alnum tokens, synonym map: 'Non-Toxic WOODEN' -> 'non toxic wood'."""
    toks = _TOKEN_RE.findall(text.lower())
    return " ".join(_SYNONYMS.get(t, t) for t in toks)


def tokenize(text: str) -> list[str]:
    return [t for t in canon(text).split() if t not in _STOP]


# ── embeddings ────────────────────────────────────────────────────────────────────────────────
def emb_key(text: str, model: str) -> str:
    return hashlib.sha1(f"{model}\n{text}".encode()).hexdigest()


def embed_with_retry(embedder, texts: list[str], max_tries: int = 6) -> list[list[float]]:
    for attempt in range(max_tries):
        try:
            return embedder.embed_documents(texts)
        except Exception as e:  # rate limits / timeouts from any provider
            msg = str(e).lower()
            if any(s in msg for s in ("api key", "api_key", "authentication", "401", "unauthorized")):
                raise
            wait = 2 ** attempt
            print(f"  embedding batch failed ({type(e).__name__}); retry in {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError("embedding API kept failing; see messages above")


def load_cache(path) -> dict[str, list[float]]:
    if not path.exists():
        return {}
    df = pd.read_parquet(path)
    return dict(zip(df["key"], df["vector"]))


def embed_all(texts: list[str]) -> tuple[np.ndarray, int]:
    """Return (matrix, n_api_calls). Uses and updates the on-disk cache."""
    from voice_commerce.llm.provider import get_embeddings

    model = settings.embedding_model
    cache_path = settings.index_dir / "emb_cache.parquet"
    cache = load_cache(cache_path)
    keys = [emb_key(t, model) for t in texts]
    todo = sorted({(k, t) for k, t in zip(keys, texts) if k not in cache})
    print(f"Embeddings ({model}): {len(set(keys)) - len(todo):,} cached, {len(todo):,} unique texts to embed", flush=True)
    calls = 0
    if todo:
        try:
            embedder = get_embeddings()
        except Exception as e:
            sys.exit(f"\nERROR: cannot create the embedding client for '{model}': {e}\n"
                     "Put the provider key (e.g. OPENAI_API_KEY) in .env, or change EMBEDDING_MODEL.")
        words = sum(len(t.split()) for _, t in todo)
        print(f"  ~{int(words * 1.35):,} tokens to embed (estimate)", flush=True)
        for i in range(0, len(todo), BATCH):
            chunk = todo[i:i + BATCH]
            try:
                vecs = embed_with_retry(embedder, [t for _, t in chunk])
            except Exception as e:
                sys.exit(f"\nERROR: embedding API call failed: {e}\nCheck the API key in .env and EMBEDDING_MODEL.")
            calls += 1
            for (k, _), v in zip(chunk, vecs):
                cache[k] = v
            if calls % 10 == 0 or i + BATCH >= len(todo):
                print(f"  embedded {min(i + BATCH, len(todo)):,}/{len(todo):,}", flush=True)
                pd.DataFrame({"key": list(cache), "model": model, "vector": list(cache.values())}).to_parquet(cache_path)
    mat = np.asarray([cache[k] for k in keys], dtype=np.float32)
    return mat, calls


# ── Chroma ────────────────────────────────────────────────────────────────────────────────────
def chroma_metadata(p: pd.Series) -> dict:
    """Chroma rejects None: use sentinels + *_known flags; lists become comma-joined strings."""
    def f(x, default):
        return float(x) if x is not None and pd.notna(x) else default
    return {
        "doc_id": p["doc_id"],
        "price": f(p["price"], -1.0),
        "has_price": bool(pd.notna(p["price"])),
        "price_per_oz": f(p["price_per_oz"], -1.0),
        "price_per_piece": f(p["price_per_piece"], -1.0),
        "age_min_years": f(p["age_min_years"], 0.0),
        "age_max_years": f(p["age_max_years"], 99.0),
        "age_known": bool(pd.notna(p["age_min_years"])),
        "rating": f(p["rating"], -1.0),
        "category_top": p["category_top"] or "",
        "brand": p["brand"] or "",
        "materials": ",".join(p["materials"]),
    }


def write_chroma(products: pd.DataFrame, mat: np.ndarray) -> None:
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    client = chromadb.PersistentClient(path=str(settings.index_dir / "chroma"),
                                       settings=ChromaSettings(anonymized_telemetry=False))
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    col = client.create_collection(COLLECTION, metadata={"hnsw:space": "cosine", "embedding_model": settings.embedding_model})
    for i in range(0, len(products), 1000):
        part = products.iloc[i:i + 1000]
        col.add(ids=part["doc_id"].tolist(), embeddings=mat[i:i + 1000].tolist(),
                documents=part["embed_text"].tolist(), metadatas=[chroma_metadata(p) for _, p in part.iterrows()])
    print(f"Chroma: {col.count():,} vectors in {settings.index_dir / 'chroma'}", flush=True)


def build_bm25(products: pd.DataFrame) -> None:
    corpus = {"doc_ids": products["doc_id"].tolist(), "tokens": [tokenize(t) for t in products["embed_text"]]}
    with open(settings.index_dir / "bm25.pkl", "wb") as fh:
        pickle.dump(corpus, fh)
    print(f"BM25: {len(corpus['doc_ids']):,} documents -> {settings.index_dir / 'bm25.pkl'}", flush=True)


def build_index() -> None:
    t0 = time.time()
    if not settings.products_path.exists():
        sys.exit(f"ERROR: {settings.products_path} not found. Run `make data` first.")
    products = pd.read_parquet(settings.products_path)
    settings.index_dir.mkdir(parents=True, exist_ok=True)
    print(f"Products: {len(products):,}", flush=True)
    build_bm25(products)
    mat, calls = embed_all(products["embed_text"].tolist())
    write_chroma(products, mat)
    print(f"Done in {time.time() - t0:.1f}s, {calls} embedding API calls", flush=True)


if __name__ == "__main__":
    build_index()
