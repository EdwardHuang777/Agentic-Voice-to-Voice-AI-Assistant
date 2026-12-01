# Scenario results `v6` (agent ca01f21)

46/48 passed (96%); skipped: none

| Category | Passed | Total |
|---|---|---|
| product_discovery | 6 | 6 |
| constraints | 6 | 8 |
| rag_retrieval | 6 | 6 |
| mcp_tool | 6 | 6 |
| comparison | 3 | 3 |
| grounding | 4 | 4 |
| safety | 5 | 5 |
| voice | 2 | 2 |
| adversarial | 8 | 8 |

## First failing stage

| Stage | Cases |
|---|---|
| ASR | 0 |
| Router | 0 |
| Planner | 0 |
| RAG/MCP | 2 |
| Answerer | 0 |
| Guardrail | 0 |
| TTS | 0 |

## Failures

- **cons-004** (RAG/MCP): [RAG/MCP] 0 recommendations < 1  `run_id=ba91b020c44c`
- **cons-006** (RAG/MCP): [RAG/MCP] 0 recommendations < 1  `run_id=bb551dfa3fc3`
