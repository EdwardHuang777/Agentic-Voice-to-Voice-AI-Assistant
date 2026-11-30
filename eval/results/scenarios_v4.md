# Scenario results `v4` (agent 7d76966)

43/46 passed (93%); skipped: voi-001, voi-002

| Category | Passed | Total |
|---|---|---|
| product_discovery | 6 | 6 |
| constraints | 6 | 8 |
| rag_retrieval | 6 | 6 |
| mcp_tool | 6 | 6 |
| comparison | 2 | 3 |
| grounding | 4 | 4 |
| safety | 5 | 5 |
| adversarial | 8 | 8 |

## First failing stage

| Stage | Cases |
|---|---|
| ASR | 0 |
| Router | 0 |
| Planner | 1 |
| RAG/MCP | 2 |
| Answerer | 0 |
| Guardrail | 0 |
| TTS | 0 |

## Failures

- **cons-004** (RAG/MCP): [RAG/MCP] 0 recommendations < 1  `run_id=58b713177e6e`
- **cons-006** (RAG/MCP): [RAG/MCP] 0 recommendations < 1  `run_id=843abdb95332`
- **cmp-001** (Planner): [Planner] did not call rag.search | [Router] 0 recommendations < 2  `run_id=9eb908070665`
