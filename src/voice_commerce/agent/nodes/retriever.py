"""Retriever node. Owner: C.

Execute the plan through agent.mcp_client (validate args, run rag/web in parallel, retry once, relax non-budget constraints once if nothing matched), with guardrails.check_tool_call / check_tool_result around each call. Output: ToolCallRecords + results.
"""
