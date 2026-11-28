"""Retriever node. Owner: C.

Execute the plan through tools.client.ToolClient (validate args, run rag/web in parallel, retry once, relax non-budget constraints once if nothing matched). Wrap calls with E's guardrails.check_tool_call / check_tool_result. Output: ToolCallRecords + results.
"""
