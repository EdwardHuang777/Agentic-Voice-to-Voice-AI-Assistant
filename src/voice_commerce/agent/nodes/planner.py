"""Planner node. Owner: C.

Choose sources/tools (rag.search, web.search, or both), write tool arguments, comparison criteria. Prefer rag.search for product facts; consider web.search when the user asks for current/latest/in-stock/price now. Prompt: prompts/planner.md. Output: Plan.
"""
