"""Build eval/retrieval/golden_queries.jsonl by pooling (Part E).

For every query: take the top-10 of bm25, vector and hybrid (no rerank: no reranker is configured), pool the
distinct candidates, and let an LLM judge (`get_chat_model`) label each one relevant or not with
`judge_prompt.md`. Result: `relevant_doc_ids` per query. The judge is an LLM, not a human: say so in the report.
Run once; commit the output so every ablation uses the same judgements.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from pydantic import BaseModel, Field

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from queries_raw import QUERIES  # noqa: E402

from voice_commerce.llm.provider import structured  # noqa: E402
from voice_commerce.retrieval.search import search_products  # noqa: E402
from voice_commerce.schemas import ProductFilters, RagSearchInput  # noqa: E402

MODES = ("bm25", "vector", "hybrid")


class Judgement(BaseModel):
    relevant: list[int] = Field(default_factory=list, description="Numbers of the relevant products.")


def pool(query: str, filters: dict) -> dict[str, object]:
    cands: dict[str, object] = {}
    for mode in MODES:
        out = search_products(RagSearchInput(query=query, filters=ProductFilters(**filters), k=10), mode=mode, rerank=False)
        for h in out.results:
            cands.setdefault(h.doc_id, h)
    return cands


def judge(query: str, cands: dict[str, object]) -> list[str]:
    ids = list(cands)
    lines = []
    for i, d in enumerate(ids, 1):
        h = cands[d]
        lines.append(f"{i}. {h.title} | brand: {h.brand} | category: {h.category} | materials: {', '.join(h.materials)}")
    system = (HERE / "judge_prompt.md").read_text()
    res = structured(Judgement, system, f"Query: {query}\n\nProducts:\n" + "\n".join(lines), role="default", node="eval_judge")
    return [ids[n - 1] for n in sorted(set(res.relevant)) if 1 <= n <= len(ids)]


def main() -> None:
    rows = []
    for n, (cat, query, filters) in enumerate(QUERIES, 1):
        cands = pool(query, filters)
        rel = judge(query, cands) if cands else []
        rows.append({"qid": f"q{n:03d}", "category": cat, "query": query, "filters": filters,
                     "relevant_doc_ids": rel, "pool_size": len(cands),
                     "expect_not_carried": cat == "not_in_catalog"})
        print(f"{n:02d} {cat:14s} pool={len(cands):2d} relevant={len(rel):2d}  {query[:60]}", flush=True)
    (HERE / "golden_queries.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


if __name__ == "__main__":
    main()
