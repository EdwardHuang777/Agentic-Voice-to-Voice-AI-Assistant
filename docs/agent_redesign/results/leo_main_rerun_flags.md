# C's critic on `main` (with PR #16), re-run 2026-11-30: every flag checked against the evidence

Same 22 turns as `redesign.md`, Claude Haiku 5.5, live tools, `main` at `3b3dc4b` (contains PR #16, `d00e5ae`).
Summary: `leo_main_rerun.md` (10 of 22 answers replaced by the template, 12 rewrites, product-turn median 15.6 s).
The critic raised 51 problems (`unsupported_claims` of the `revise` and `fail` rounds). Each was checked by hand
against the catalog record or live listing the turn retrieved.

| Verdict | Count | Examples |
|---|---|---|
| Supported by the evidence (false positive) | **43** | "Rated 4.9 stars from 6,299 Amazon ratings (2023)" (the record says 4.9 / 6,299); "A reviewer says the paint started chipping after about 3 months" (review text); "The Barnyard is cheaper per piece" ($7.99 / 24 vs $9.99 / 8); "It is partly plastic and takes AAA batteries" (materials and features say so); "I couldn't find a current US listing" (no listing was returned); "Lola llama has the highest rating here" (4.8 vs 4.6, 4.7 among the picks) |
| Real error | 4 (2 distinct) | "The Safari Wooden Chunky Puzzle is the cheapest option under your $15 budget" (the Barnyard is $7.99); one answer calls the Safari puzzle the cheapest and the Jumbo ABC "the cheapest at $13.46" (raised 3 times) |
| Not in the evidence, probably true | 2 | "needs no batteries" (bean bags; the record does not mention batteries); "so she stands properly" |
| Citation attribution only (the price is right) | 2 | "$10.87 today … cites amz-…, not W1" |

The two real errors are superlatives ("cheapest"). In this PR, "which one is cheapest?" is decided in code over
every product asked about; a superlative inside a recommendation's prose is not checked (see `docs/agent_redesign/README.md`, §4).
