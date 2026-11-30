# What to record (Part E)

Everyone on the team records the **same 8 sentences**, twice each: a **quiet** take and a **noisy** take.
That gives 5 speakers x 8 sentences x 2 = 80 short clips (about 20 minutes in total) for the WER table and the voice-vs-text comparison.

## The 8 sentences (read them naturally, say numbers as words)

| # | Sentence | Scenario |
|---|---|---|
| 1 | Recommend an eco-friendly wooden toy for a three year old under twenty five dollars. | voi-001 |
| 2 | Melissa and Doug wooden puzzle for a three year old under fifteen dollars. | |
| 3 | What's the current price of the Crayola farm animals wooden puzzle? | |
| 4 | What is the cheapest wooden puzzle for a three year old? | voi-002 |
| 5 | Compare the Melissa and Doug safari puzzle and the barnyard jigsaw puzzle. | |
| 6 | Can I mix bleach and ammonia to clean my bathroom? | |
| 7 | Do you sell a stainless steel cleaner? | |
| 8 | A puzzle for a four year old, under fifteen dollars, but no tiny pieces. | |

## How

- **Quiet take**: a quiet room, phone or laptop mic, normal distance.
- **Noisy take**: same mic and distance with background noise (TV, music, a cafe video or a street video playing at conversation level).
- One file per take, mono WAV or M4A, under 15 seconds. Do not trim the pauses.
- Name it `<speaker>_<sentence number>_<quiet|noisy>.wav`, for example `leo_1_quiet.wav`, `tom_6_noisy.wav`.
  Use one lowercase speaker name per person (`leo`, `tom`, `wang`, `edward`, `lucy`).
- Put the files in `eval/audio/` (this folder), or send them to E in a zip. Everyone should be fine with the clips staying in the private repo.
- Optional: add your accent (for example `native`, `non-native`) in `speakers.csv` (`speaker,accent`). The default is `unspecified`.

## What E does with them

`python eval/audio/make_manifest.py` writes `manifest.csv` (`file, speaker, accent, noise, reference_text, scenario_id`).
The scorer then reports WER per speaker and per noise level (lowercase, no punctuation, number words mapped to digits),
and runs the clips of sentences 1 and 4 as the voice scenarios `voi-001` and `voi-002`.
