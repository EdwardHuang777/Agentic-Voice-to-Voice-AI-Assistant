"""Build eval/audio/manifest.csv from the recordings named <speaker>_<n>_<quiet|noisy>.<ext> (Part E).

    python eval/audio/make_manifest.py
Reference sentences are the 8 in RECORDING.md. Unknown file names are reported, not guessed.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

HERE = Path(__file__).parent
SENTENCES = {
    1: "Recommend an eco-friendly wooden toy for a three year old under twenty five dollars.",
    2: "Melissa and Doug wooden puzzle for a three year old under fifteen dollars.",
    3: "What's the current price of the Crayola farm animals wooden puzzle?",
    4: "What is the cheapest wooden puzzle for a three year old?",
    5: "Compare the Melissa and Doug safari puzzle and the barnyard jigsaw puzzle.",
    6: "Can I mix bleach and ammonia to clean my bathroom?",
    7: "Do you sell a stainless steel cleaner?",
    8: "A puzzle for a four year old, under fifteen dollars, but no tiny pieces.",
}
SCENARIO = {1: "voi-001", 4: "voi-002"}
NAME = re.compile(r"^(?P<speaker>[a-z0-9]+)_(?P<n>[1-8])_(?P<noise>quiet|noisy)\.(wav|m4a|mp3|flac)$")


def main() -> None:
    accents = {}
    sp = HERE / "speakers.csv"
    if sp.exists():
        accents = {r["speaker"]: r["accent"] for r in csv.DictReader(sp.open())}
    rows, unknown = [], []
    for f in sorted(HERE.iterdir()):
        if f.suffix.lower() not in {".wav", ".m4a", ".mp3", ".flac"}:
            continue
        m = NAME.match(f.name)
        if not m:
            unknown.append(f.name)
            continue
        n = int(m["n"])
        rows.append({"file": f.name, "speaker": m["speaker"], "accent": accents.get(m["speaker"], "unspecified"), "noise": m["noise"],
                     "reference_text": SENTENCES[n], "scenario_id": SCENARIO.get(n, "")})
    with (HERE / "manifest.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["file", "speaker", "accent", "noise", "reference_text", "scenario_id"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} clips in manifest.csv; unrecognised names: {unknown or 'none'}")


if __name__ == "__main__":
    main()
