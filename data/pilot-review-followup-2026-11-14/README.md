# Humberto's guided pilot-review follow-up

This dated follow-up was prepared on November 14, 2026, local time (November 15
UTC), from the ten entries in [the original Humberto pilot](../pilot-review-v1/humberto.csv).
It was carried onto the latest `main` after PRs #2 and #3. No original catalog,
reviewer export, source manifest, or shared Google Sheet was overwritten.

## What is recorded

[humberto.csv](humberto.csv) keeps every original song ID, title, artist, language,
`approved` vote, reviewer ID, split-group suggestion, and source URL. Only
`review_notes` is updated and `version_status` is added.

| Song and artist | Follow-up status | Basis / remaining work |
| --- | --- | --- |
| HOY COBRE - Bad Bunny | `confirmed` | Explicit confirmation in guided source review; original accented title is preserved in the CSV. |
| Grenade - Bruno Mars | `confirmed` | Explicit confirmation in guided source review. |
| Vida de rico - Camilo | `confirmed` | Explicit confirmation; human-observed 3:05 and API duration 3:07.407 are both retained. |
| La noche - Juanes | `confirmed` | Explicit same-version decision recorded on November 15 after checking both linked entries; the earlier free-text answer (album and 2:56 duration) is retained. Not an audio comparison. |
| Aunque Estes Con El - Luis Fonsi, album recording | `confirmed` | Explicit confirmation plus the user's title-spelling observation; original spelling and ID remain unchanged. |
| Easy on Me - Adele | `pending` | Linked MusicBrainz record appears on a 2023 concert bootleg, while Apple lists the studio album 30. Need matching source evidence. |
| Hometown Glory (High Contrast remix) - Adele | `pending` | Source durations 350253 ms versus 396920 ms; edition evidence remains unresolved. |
| Hometown Glory (single version) - Adele | `pending` | Human-observed 3:39 is recorded; no explicit same-version verdict was supplied. A small duration difference alone is not a rejection. |
| intro (end of the world) - Ariana Grande | `pending` | MusicBrainz says clean; the linked Apple listing is explicit. |
| Aunque estes con el - Luis Fonsi, bachata-linked entry | `pending` | MusicBrainz identifies the 2014 bachata version featuring 24 Horas; Apple lists the solo album recording from 2008. |

The precise Unicode titles and stable IDs in the CSV distinguish the two Luis
Fonsi entries. This table is explanatory, not an identity-normalization rule.

## Provenance and limits

- This is an **assistant-transcribed guided human review**, not an unaltered
  Google Sheet export or a blind annotation study. Notes distinguish human
  answers from automated source checks and preserve duration/title corrections.
- All five confirmations are explicit selections or affirmative responses. La
  noche by Juanes was first recorded from a free-text metadata answer; after
  Ashka's review, Humberto explicitly confirmed on November 15 that the two
  linked entries identify the same version. The earlier answer is retained in
  the row.
- Pending values mean missing confirmation or unresolved evidence. They are
  **not five new human rejection votes**. The ten original `approved` votes
  remain unchanged.
- [source-evidence/comparison.jsonl](source-evidence/comparison.jsonl) contains
  ten **automated metadata comparisons**, not reviewer decisions. The
  [manifest](source-evidence/manifest.json) records its checksum, source-pilot
  fingerprint and licensing caution. Request URLs, source response hashes and
  retrieval timestamps are retained. Release examples are not exhaustive.
- No recordings were listened to or downloaded. Duration is supporting metadata,
  not proof of recording identity; live does not necessarily mean a longer edit.
- MusicBrainz core metadata and Apple evidence do not share a blanket license.
  Keep this evidence in the private project; raw API caches are not included.

## Reproduce the pilot-only reconciliation

From the repository root, using a new output path:

```bash
python scripts/reconcile_pilot.py \
  --catalog data/curation-v2/catalog_review.csv \
  --ashka data/pilot-review-v1/ashka.csv \
  --humberto data/pilot-review-followup-2026-11-14/humberto.csv \
  --out data/pilot-followup-reconciliation-2026-11-14
python -m unittest discover -s tests -p 'test_pilot_review_followup.py' -v
```

The original ten-row Ashka pilot preserves the same notes as the corresponding
rows in [her latest dated snapshot](../curation-v2/catalog_review_ashka_2026-11-12.csv).
The regression tests also reconcile that latest snapshot's ten pilot rows,
without interpreting its unreviewed rows as additional pilot reviews.

**Expected joint result: 0 provisional passes, 10 holds, 790 outside the pilot.**
Ashka's committed exports still have no explicit `version_status` values. Five
confirmations from one reviewer cannot satisfy the two-reviewer gate.

## Requested review from Ashka

1. Check that the guided-review transcription and the five pending cases are
   represented accurately, especially the new Easy on Me source mismatch.
2. Record your own version decisions in a new dated export; do not backfill
   confirmations into historical files.
3. Help obtain matching evidence for the pending entries before promoting them.
4. Agree any future change from exact-version matching to song/artist-level
   accepted alternatives separately. This follow-up does **not** change the
   evaluation protocol, make ten songs gold, or declare the benchmark ready.
