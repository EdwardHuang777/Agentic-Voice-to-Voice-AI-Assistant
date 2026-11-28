"""Critic node. Owner: C.

Deterministic checks first (every cited id exists, prices match evidence, budget respected, no rating invented), then an LLM grounding check (prompts/critic.md). Output: CriticReport; 'revise' sends the draft back once.
"""
