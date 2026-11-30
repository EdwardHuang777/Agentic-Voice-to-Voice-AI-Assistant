"""output_guard node. Owner: C (Leo37257). Skeleton: replaced by the real implementation in its own task."""
from __future__ import annotations

import time

from voice_commerce.agent.nodes._common import trace


def output_guard_node(state: dict) -> dict:
    return {"trace": trace(state, "output_guard", time.perf_counter(), "not implemented yet")}
