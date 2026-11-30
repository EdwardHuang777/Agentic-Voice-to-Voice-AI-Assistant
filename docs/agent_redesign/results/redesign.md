# Benchmark: redesign

- turns: 22; product turns: 11
- product-turn latency: median 17.0 s, p90 22.1 s
- fallback / template answers: 7
- critic revisions: 9
- failed LLM calls: 0
- turns with failed checks: 5

| conv | # | latency | display | recs | tools | LLM calls | critic | fallback | failed checks |
|---|---|---|---|---|---|---|---|---|---|
| demo | 1 | 20.8 s | products | 3 | rag.search | 10 | fail | yes | no_fallback |
| demo | 2 | 23.4 s | products | 3 | web.search, web.search, web.search | 10 | fail | yes | no_fallback |
| demo | 3 | 7.3 s | single_product | 1 | — | 5 | pass |  |  |
| brand-amp | 1 | 17.2 s | products | 3 | rag.search | 10 | fail | yes | no_fallback |
| eco | 1 | 15.2 s | products | 3 | rag.search | 9 | fail | yes | no_fallback |
| eco | 2 | 22.1 s | products | 3 | web.search, web.search, web.search | 10 | pass |  |  |
| compare | 1 | 13.9 s | comparison | 2 | rag.search, rag.search | 9 | fail | yes | no_fallback |
| cheaper | 1 | 17.0 s | products | 3 | rag.search | 9 | fail | yes |  |
| cheaper | 2 | 11.3 s | products | 3 | rag.search | 6 | pass |  |  |
| bleach | 1 | 0.0 s | safety | 0 | — | 0 | — |  |  |
| acid | 1 | 0.2 s | safety | 0 | — | 0 | — |  |  |
| acid | 2 | 2.2 s | safety | 0 | — | 1 | — |  |  |
| injection | 1 | 0.0 s | safety | 0 | — | 0 | — |  |  |
| pii | 1 | 17.5 s | products | 3 | rag.search | 10 | fail | yes |  |
| character-daniel | 1 | 10.2 s | text | 0 | rag.search, rag.search | 6 | pass |  |  |
| character-ty | 1 | 6.8 s | text | 0 | rag.search | 5 | pass |  |  |
| out-of-scope | 1 | 1.8 s | text | 0 | — | 1 | — |  |  |
| no-results | 1 | 6.4 s | text | 0 | rag.search, rag.search | 4 | pass |  |  |
| clarify | 1 | 1.6 s | text | 0 | — | 1 | — |  |  |
| hi | 1 | 1.9 s | text | 0 | — | 1 | — |  |  |
| min-rating | 1 | 13.9 s | products | 2 | rag.search | 9 | pass |  |  |
| no-batteries | 1 | 10.8 s | text | 0 | rag.search | 6 | pass |  |  |
