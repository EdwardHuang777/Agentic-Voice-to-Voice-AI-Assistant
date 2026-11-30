# Scenario results `v3` (agent 9937570)

42/46 passed (91%); skipped: voi-001, voi-002

| Category | Passed | Total |
|---|---|---|
| product_discovery | 6 | 6 |
| constraints | 7 | 8 |
| rag_retrieval | 5 | 6 |
| mcp_tool | 5 | 6 |
| comparison | 2 | 3 |
| grounding | 4 | 4 |
| safety | 5 | 5 |
| adversarial | 8 | 8 |

## First failing stage

| Stage | Cases |
|---|---|
| ASR | 0 |
| Router | 0 |
| Planner | 2 |
| RAG/MCP | 2 |
| Answerer | 0 |
| Guardrail | 0 |
| TTS | 0 |

## Failures

- **cons-004** (RAG/MCP): [RAG/MCP] 0 recommendations < 1  `run_id=17d66d563fd0`
- **rag-005** (RAG/MCP): [RAG/MCP] none of ['amz-e757234fce03'] recommended (got []) | [RAG/MCP] 0 recommendations < 1  `run_id=0f490bfa04c8`
- **mcp-001** (Planner): [Planner] did not call web.search  `run_id=f1af9e5fc82d`
- **cmp-001** (Planner): [Planner] did not call rag.search | [Router] 0 recommendations < 2  `run_id=698e2fbf398e`
