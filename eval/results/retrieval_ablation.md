# Retrieval ablation

51 queries (44 scored for relevance, 6 not-in-catalog). Relevance: pooled top-10 of bm25 / vector / hybrid, labelled by an LLM judge (`eval/retrieval/judge_prompt.md`), not by humans.

| Config | Recall@5 | MRR@10 | nDCG@10 | Filter violations | Zero-result | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| bm25 | 0.662 | 0.777 | 0.687 | 0.0% | 0.0% | 8 | 13 |
| vector | 0.748 | 0.851 | 0.773 | 0.0% | 0.0% | 187 | 350 |
| hybrid | 0.777 | 0.854 | 0.783 | 0.0% | 0.0% | 13 | 16 |
| hybrid + rerank | not run: no reranker configured (`RERANKER_MODEL` empty) | | | | | | |

## Recall@5 by query category

| Config | asr_style | brand | comparison | constraints | discovery |
|---|---|---|---|---|---|
| bm25 | 0.51 | 0.79 | 0.80 | 0.67 | 0.65 |
| vector | 0.78 | 0.69 | 0.87 | 0.72 | 0.77 |
| hybrid | 0.76 | 0.75 | 0.93 | 0.78 | 0.77 |

## Not-in-catalog queries (best score below the 0.45 gate counts as 'not carried')

| Config | Flagged not carried | Mean best score |
|---|---|---|
| bm25 | 17% | 0.60 |
| vector | 83% | 0.39 |
| hybrid | 100% | 0.38 |

BM25 and vector scores are on different scales; the 0.45 gate is calibrated for hybrid only.
