""".env.example stays in sync with config.py (D (T0MYYY)): every setting config.py reads is listed, and every
listed setting is read somewhere, so the file can never drift."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Read by provider SDKs (LangChain / OpenAI) straight from the environment, not through config.py.
SDK_KEYS = {"ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY"}


def config_settings(text: str) -> set[str]:
    return set(re.findall(r'_(?:env|env_bool|env_float|env_int|path)\(\s*"([A-Z][A-Z0-9_]*)"', text))


def example_settings(text: str) -> set[str]:
    return set(re.findall(r"^\s*#?\s*([A-Z][A-Z0-9_]*)=", text, re.MULTILINE))


def test_parsers_see_multiline_calls_and_commented_entries():
    assert config_settings('x = _path(\n        "RAW_CSV", "data/x.csv")\ny = _env_bool("TOOLS_MOCK", False)') == \
        {"RAW_CSV", "TOOLS_MOCK"}
    assert example_settings("# comment\nA_B=1\n# OPTIONAL_X=\nlower=1\n") == {"A_B", "OPTIONAL_X"}


def test_every_setting_config_reads_is_in_env_example():
    read = config_settings((ROOT / "src/voice_commerce/config.py").read_text(encoding="utf-8"))
    listed = example_settings((ROOT / ".env.example").read_text(encoding="utf-8"))
    assert read, "parser found no settings in config.py"
    assert sorted(read - listed) == [], "add these to .env.example"


def test_every_setting_in_env_example_is_used():
    read = config_settings((ROOT / "src/voice_commerce/config.py").read_text(encoding="utf-8"))
    listed = example_settings((ROOT / ".env.example").read_text(encoding="utf-8"))
    assert sorted(listed - read - SDK_KEYS) == [], "stale entries in .env.example (nothing reads them)"
