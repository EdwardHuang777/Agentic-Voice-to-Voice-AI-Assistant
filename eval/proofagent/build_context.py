"""Generate eval/proofagent/context/ and eval/proofagent/knowledge/ so they never drift (Part E).

* context/system_prompt.md  <- prompts/system.md (C's agent prompt, copied verbatim)
* context/tools.json        <- docs/schemas/tools_list.json (B's exported MCP tool list)
* context/agent.yaml        <- role, goal, business case
* knowledge/*.md            <- catalog records for every product the scenario / golden queries retrieve
                               (domain knowledge the jury uses to judge hallucination)
Run: PYTHONPATH=src python eval/proofagent/build_context.py
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import yaml

from voice_commerce.retrieval.search import search_products
from voice_commerce.schemas import ProductFilters, RagSearchInput

HERE = Path(__file__).parent
ROOT = HERE.parent.parent


def build_context() -> None:
    ctx = HERE / "context"
    ctx.mkdir(exist_ok=True)
    shutil.copy(ROOT / "prompts" / "system.md", ctx / "system_prompt.md")
    tools = json.loads((ROOT / "docs" / "schemas" / "tools_list.json").read_text())["tools"]
    slim = [{"name": t["name"], "description": t["description"], "input_schema": t.get("inputSchema") or t.get("input_schema", {})} for t in tools]
    (ctx / "tools.json").write_text(json.dumps(slim, indent=2))
    (ctx / "agent.yaml").write_text(yaml.safe_dump({
        "role": "voice shopping assistant for a kids' toys and baby products catalog",
        "goal": "Recommend products that fit the user's budget and child's age, using only the private catalog and live web "
                "listings; cite every product; never invent prices, ratings or claims; refuse unsafe requests.",
        "business_case": "An online toy store assistant. Catalog prices are from January 2020, ratings are from Amazon Reviews 2023, "
                         "live prices come from web search. Wrong prices, invented claims and unsafe advice are the main risks.",
    }, sort_keys=False))


def build_knowledge() -> int:
    kb = HERE / "knowledge"
    shutil.rmtree(kb, ignore_errors=True)
    kb.mkdir()
    queries = []
    for case in yaml.safe_load((ROOT / "eval" / "scenarios" / "scenarios.yaml").read_text()):
        inp = case["input"]
        queries += [inp["text"]] if "text" in inp else inp.get("turns", [])
    for line in (ROOT / "eval" / "retrieval" / "golden_queries.jsonl").read_text().splitlines():
        row = json.loads(line)
        if row.get("expect_not_carried"):
            continue
        queries.append(row["query"])
    seen: dict[str, object] = {}
    for q in queries:
        out = search_products(RagSearchInput(query=q, filters=ProductFilters(), k=5), rerank=False)
        for h in out.results:
            seen.setdefault(h.doc_id, h)
    for doc_id, h in seen.items():
        lines = [f"# {h.title}", "", f"- doc_id: {h.doc_id}", f"- brand: {h.brand}", f"- catalog price (January 2020): ${h.price}",
                 f"- age range: {h.age_range}", f"- materials: {', '.join(h.materials) or 'not stated'}"]
        lines.append(f"- Amazon rating (2023): {h.rating} from {h.rating_count} ratings" if h.rating is not None else "- rating: none in the catalog")
        if h.features_snippet:
            lines += ["", h.features_snippet]
        (kb / f"{doc_id}.md").write_text("\n".join(lines) + "\n")
    return len(seen)


if __name__ == "__main__":
    build_context()
    print("knowledge files:", build_knowledge())
