# Pilot review reconciliation (2026-11-10)

These are **unaltered reviewer exports** from the shared *CrossTune Catalog Review* Google Sheet (tabs `Pilot - Ashka` and `Pilot - Humberto`). The [original shared sheet](https://docs.google.com/spreadsheets/d/1m8anc4i4Ax3wdQRtSvwfgvnX4CnrjvI65a2gIff-Zrc/edit) remains the source of truth.

Run from the repository root:

```bash
python scripts/reconcile_pilot.py \
  --catalog data/curation-v2/catalog_review.csv \
  --ashka data/pilot-review-v1/ashka.csv \
  --humberto data/pilot-review-v1/humberto.csv \
  --out data/pilot-review-v1/generated
python -m unittest discover -s tests
```

The reconciliation is **non-destructive**. It does not rewrite the original 800-row curated catalog, modify either reviewer's vote, or turn AI title-language proposals into human gold labels. It requires a **new output directory** and refuses existing paths or symbolic links. Use a new versioned `--out` path when rerunning; existing results are never overwritten.

Outputs are `reconciliation.csv` (800 rows), `provisional_pilot.csv`, `adjudication_queue.csv`, `reconciliation_report.json`, and `manifest.json`. CSVs and the report are deterministic for the same three input snapshots. Each input is read once; hashes identify the exact catalog and reviewer bytes parsed, before any output is written. The manifest adds execution metadata and output checksums. Files are staged together using the existing pipeline bundle writer, so a failed write does not leave a partial result directory.

## Explicit version confirmation (protocol v2)

A provisional pass requires:

- Two nonblank, distinct reviewer IDs after Unicode, case and whitespace normalization. Passing the same reviewer file twice cannot establish two reviews. Raw reviewer IDs, votes and notes remain visible in the output.
- Both votes `approved`, the same EN/ES title-language label, and no catalog identity/group conflict.
- Existing corroborated metadata and eligible source status.
- **Each reviewer explicitly setting `version_status=confirmed`.** This declares that the exact recording/version or edition evidence was checked; it must not be inferred automatically from an `approved` vote, an AI proposal, or a note that happens not to contain a warning.

The optional `version_status` column accepts `confirmed`, `pending`, or `incompatible`. Missing/blank values remain unconfirmed, with a visible flag and an adjudication hold. Invalid nonblank values cause an input error. Free-text notes remain supplementary warnings; the phrase detector is not a comprehensive natural-language reviewer and never supplies confirmation.

**Current result: 0 provisional passes, 10 held for adjudication, 790 not in this pilot.** The immutable exports do not contain `version_status`. Both reviewers' ten `approved` votes remain unchanged: the additional gate is incomplete, not a reversal of those votes. This replaces the earlier heuristic-only result of 7 / 3 / 790.

Ashka additionally documented unresolved evidence for *Hometown Glory (High Contrast remix)*, *intro (end of the world)*, and *Aunque estés con él* (version mismatch). Those three warnings remain visible. Humberto's stale AI-generated note placeholder is flagged, not silently repaired or treated as a new reviewer decision.

To clear holds, each actual reviewer must record `version_status` in the shared sheet or a new dated export, supported by their evidence check. Keep these original exports intact and pass the new files via `--ashka` and `--humberto`. Do not bulk-fill `confirmed` merely to restore seven passes. Software can check declared IDs and states, not prove human independence, expertise or factual correctness. `split_group_id` values remain grouping suggestions pending adjudication.

**Cross-lingual focus:** test EN command / ES title (e.g., `Play Callaíta by Bad Bunny`) distinctly from EN/EN and ES/ES conditions. `Callaíta` is missing from the 800-row source catalog and requires an independently corroborated addition—not a fabricated recording MBID. Hold out entire song families across train/dev/test. Synthetic templates are not independent human evaluation data.

**Scope:** This PR reconciles review provenance and version uncertainty; it does not pretend that 800 songs are human-validated, assign real popularity counts, or create a final benchmark.
