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

The reconciliation is **non-destructive**. It does not rewrite the original 800-row curated catalog, modify either reviewer's vote, or turn AI title-language proposals into human gold labels. It generates `reconciliation.csv` (800 rows), `provisional_pilot.csv`, `adjudication_queue.csv`, and `reconciliation_report.json` with the source SHA-256 fingerprint.

Expected current result: **7 provisional passes**, **3 held for version/edition evidence**, **790 not in this pilot**. Both reviewers mark all ten as `approved`, but Ashka's notes explicitly flag unresolved version evidence on three entries. Humberto's notes still contain the old AI-generated placeholder despite approved votes; this discrepancy is flagged, not silently repaired or used to negate those votes.

The holds are *Hometown Glory (High Contrast remix)*, *intro (end of the world)*, and *Aunque estés con él* (version mismatch). They must not automatically enter gold training or evaluation labels. `split_group_id` values remain grouping suggestions pending adjudication.

**Cross-lingual focus:** test EN command / ES title (e.g., `Play Callaíta by Bad Bunny`) distinctly from EN/EN and ES/ES conditions. `Callaíta` is missing from the 800-row source catalog and requires an independently corroborated addition—not a fabricated recording MBID. Hold out entire song families across train/dev/test. Synthetic templates are not independent human evaluation data.

**Scope:** This PR reconciles review provenance and version uncertainty; it does not pretend that 800 songs are human-validated, assign real popularity counts, or create a final benchmark.
