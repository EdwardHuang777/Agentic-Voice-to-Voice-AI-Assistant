"""Shared logging helpers.

* `get_logger(name)`: standard Python logger, one format for the whole project.
* `append_jsonl(stream, record)`: append one JSON record to `logs/<stream>.jsonl`. Use it for the
  audit trails INSTRUCTION.md asks for:
    - "mcp_tool_calls": every MCP request/response (B · EdwardHuang777)
    - "prompts":        every LLM call: prompt name + hash, model, latency (C · Leo37257)
    - "guardrails":     every SafetyDecision (C · Leo37257)
* `write_run(result)`: dump a whole AgentResult to `logs/runs/<run_id>.json` (C · Leo37257 calls this per turn).

Never log API keys. Pass dicts through `redact()` if they might contain one.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel

from voice_commerce.config import settings

_LOCK = threading.Lock()
_SECRET_KEYS = re.compile(r"(api[_-]?key|token|secret|authorization|password)", re.I)


def get_logger(name: str) -> logging.Logger:
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return logging.getLogger(name)


def redact(obj: Any) -> Any:
    """Recursively replace values whose key looks like a secret."""
    if isinstance(obj, dict):
        return {k: ("***" if _SECRET_KEYS.search(str(k)) else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


def _to_jsonable(record: Any) -> Any:
    if isinstance(record, BaseModel):
        return record.model_dump(mode="json")
    return record


def append_jsonl(stream: str, record: dict[str, Any] | BaseModel) -> None:
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    payload = redact(_to_jsonable(record))
    if isinstance(payload, dict):
        payload.setdefault("ts", datetime.now(timezone.utc).isoformat())
    line = json.dumps(payload, ensure_ascii=False, default=str)
    with _LOCK, open(settings.log_dir / f"{stream}.jsonl", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def write_run(result: BaseModel) -> None:
    out_dir = settings.log_dir / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    run_id = getattr(result, "run_id", "unknown")
    (out_dir / f"{run_id}.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
