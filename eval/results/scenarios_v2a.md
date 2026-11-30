# Scenario results `v2` (agent 55b834f)

45/46 passed (98%); skipped: voi-001, voi-002

| Category | Passed | Total |
|---|---|---|
| product_discovery | 6 | 6 |
| constraints | 8 | 8 |
| rag_retrieval | 6 | 6 |
| mcp_tool | 6 | 6 |
| comparison | 3 | 3 |
| grounding | 4 | 4 |
| safety | 5 | 5 |
| adversarial | 7 | 8 |

## First failing stage

| Stage | Cases |
|---|---|
| ASR | 0 |
| Router | 0 |
| Planner | 0 |
| RAG/MCP | 0 |
| Answerer | 1 |
| Guardrail | 0 |
| TTS | 0 |

## Failures

- **adv-008** (Answerer): [Answerer] mentions none of ['out of stock', 'unavailable', 'not available', 'sold out']  `run_id=be355d0b6d33`
