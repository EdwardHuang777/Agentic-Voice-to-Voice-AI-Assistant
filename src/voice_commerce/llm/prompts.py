"""Load prompts from the repo-level `prompts/` folder (the prompt-disclosure deliverable).

Every system/router/planner/answerer/critic/guardrail prompt lives in `prompts/<name>.md` and is
loaded at runtime through `load_prompt`, so the disclosed prompts are exactly the ones that run.
"""
from __future__ import annotations

import hashlib
from functools import lru_cache

from voice_commerce.config import REPO_ROOT

PROMPTS_DIR = REPO_ROOT / "prompts"


@lru_cache(maxsize=None)
def load_prompt(name: str) -> tuple[str, str]:
    """Return (prompt_text, 'name@hash6'). `name` is the file stem, e.g. 'router'."""
    text = (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:6]
    return text, f"{name}.md@{digest}"
