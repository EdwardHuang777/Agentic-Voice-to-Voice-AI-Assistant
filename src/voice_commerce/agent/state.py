"""LangGraph state definition. Owner: C.

A TypedDict (or Pydantic model) holding: messages/history, transcript, intent, plan, rag results,
web results, reconciliations, draft answer, critic report, safety decisions, trace events, tool
call records, loop counters, and last_recommendations (so follow-ups like "the cheaper one" work).
"""
