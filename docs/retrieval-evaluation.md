# Comparing frozen retrieval runs

The unit is a **request**. The resampling unit is a **song family**: an English
and a Spanish request for the same title are not two independent songs. This
analysis CLI (`scripts/analyze_frozen_retrieval.py`) accepts one saved prediction
bundle per method, including the repository's exact and fuzzy baselines. It does not choose thresholds, split the pilot, fit a
model, or turn source metadata into gold.

## Inputs to freeze before scoring

1. A single candidate CSV (`song_id,title,primary_artist` minimum). For a
   reviewed run each accepted row must have a human-reviewed `title_language`.
   Do not filter the candidate pool to the requested songs or to recordings with
   ListenBrainz data. Preserve the exact file bytes between methods.
2. A full CSV of `song_id,split_group_id,split` (or the catalog itself if it has
   these columns). `split` is `train`, `dev`, `test`, or `distractor`. Related IDs
   must stay together; do not treat a suggested family as adjudicated. Every
   accepted ID must be in the evaluation split. For reviewed alternatives in
   different families, the scorer resamples the connected families together
   (transitively). This does not make other family members relevant.
3. Queries have `example_id,query_text,condition,accepted_song_ids`. Inference
   only needs ID and text. For real scoring use `--scope reviewed`, with
   `writer_id`, distinct `reviewer_id`, `review_status=approved` and
   `source_type=human_authored_declared`, as in `prepare_data.py import-gold`.
   Declarations are not independently verified by the software. Reviewed
   scoring and human-gold import also reject the two withdrawn synthetic
   Bruno requests by ID or normalized fingerprint. This does not prevent
   genuinely new evaluation requests for the reserved family. The three
   conditions must all be present for a reviewed **test**. `--scope smoke` is
   for engineering checks, not a back door for scoring an unreviewed pilot.
4. Human adjudicators supply the accepted **catalog** IDs. `match_policy=generic`
   may list alternatives; `exact_version` permits one ID, never its siblings.
   Four-field packets use listed IDs exactly, **not** inferred original-only
   intent. If the catalog pair conflates recordings, adjudicate or exclude the
   request; this tool cannot distinguish recordings sharing one internal ID.
5. Optionally supply a versioned popularity CSV (`song_id,popularity_group`).
   Missing rows form `missing`; supplied strata, including unclassified, are
   preserved. If accepted alternatives span strata the label is `mixed_accepted`.
   Never stratify by the popularity of the model's prediction.

```bash
python scripts/analyze_frozen_retrieval.py lexical --method exact \
  --catalog "$CATALOG" --queries "$PROMPTS" --out runs/exact
python scripts/analyze_frozen_retrieval.py lexical --method fuzzy --threshold 0.75 \
  --catalog "$CATALOG" --queries "$PROMPTS" --out runs/fuzzy
python scripts/analyze_frozen_retrieval.py score --scope reviewed --split test \
  --catalog "$CATALOG" --families "$FAMILY_SPLITS" --gold "$LOCKED_GOLD" \
  --run runs/exact/manifest.json --run runs/fuzzy/manifest.json --baseline exact \
  --bootstrap 2000 --seed 388 --out reports/locked-01
```

For adaptation gains, use the **English-only checkpoint** as `--baseline`,
add its predictions and the matched adapted runs at the same seed, and use the
same catalog and prompts. Compute by seed first; seeds are not independent
test sets. Freeze model selection on development data before test inference.

With the [few-shot runner](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/11),
use the same catalog bytes and the same reviewed split decisions. If the frozen
catalog already includes `split_group_id` and `split`, pass the catalog itself
to the scorer's `--families`. Project its two family columns for the adaptation
steward's `--families` input; do **not** independently regenerate family IDs:

```python
import csv
from pathlib import Path
with Path("freeze/catalog.csv").open(encoding="utf-8-sig", newline="") as src, \
     Path("freeze/families.csv").open("x", encoding="utf-8", newline="") as out:
    writer = csv.DictWriter(out, fieldnames=["song_id", "split_group_id"], extrasaction="ignore")
    writer.writeheader()
    writer.writerows(csv.DictReader(src))
```

Keep the role ledger and gold separate from inference. Pass each `predict`
directory's `manifest.json` **unchanged** to `score --run`; no adapter is needed
for #11. A declared role that differs from the evaluation split, or a fictional
run submitted as reviewed, is rejected. The reverse direction is not implied:
the few-shot trainer's optional `--base-ranks` requires its own frozen backbone
configuration (`config_sha256`); a baseline evaluation export is not that input.

**Prediction contract.** Each run supplies a unique string `method` and
`catalog_sha256`, `predictions_sha256`, `query_set_sha256` in a JSON manifest
next to `predictions.jsonl`. SHA-256 is over the exact bytes of the corresponding
file, except the query fingerprint, which ignores gold and input row order:
`sha256(json.dumps(sorted([(id, text), ...]), ensure_ascii=False, separators=(',', ':')).encode())`.
Each JSONL row has exactly `example_id,ranked_song_ids` and no labels. An explicit empty ranking is
an abstention; a missing query, repeated candidate, extra query, unknown ID or
fingerprint mismatch is an error. The same observed rankings can be rescored
after a documented label correction without rerunning inference; the report
records the exact gold hash. Hash agreement is not proof of fair model training.

## Replaying a baseline writer's export

The separate [baseline evaluator at `a6c80eb`](https://github.com/humb3rt84/ai388-final-project-crosstune/blob/a6c80eb1faaeac2f006788b70d0a40d0fd9fef43/scripts/evaluate_retrieval.py)
has a Python interface: `evaluate_requests(catalog_rows, requests)` returns
rows for `exact` and `fuzzy`; `write_predictions(path, rows)` writes them together
as UTF-8 JSONL. Each row includes `method`, `example_id`, `query_text`,
`ranked_song_ids`, `condition`, `accepted_song_ids`, and `first_accepted_rank`.
Its `summarize_predictions` output is a table of Top-1 and any-hit-at-5 counts
and rates by method and condition, **not** rankings and **not** set Recall@5.

To check a **fictional** export against an independently frozen candidate CSV and
ID/text-only prompts, run once per method with a new output directory:

```bash
for method in exact fuzzy; do
  python scripts/analyze_frozen_retrieval.py lexical --method "$method" \
    --catalog "$CATALOG" --queries "$BLIND_PROMPTS" --verify-export "$WRITER_JSONL" \
    --out "runs/replay-$method"
done
```

Replay requires one row for every prompt for the selected method, identical
prompt text, and exactly the same ordered IDs as the frozen ranker returns
(including `[]`). It never fills a prefix, accepts a rank without IDs, or
uses the writer's labels or first-rank field. The resulting label-free bundle
binds the export bytes, replay code, ranker, catalog, prompt set and
predictions. Keep the source export for audit, separate from training.
Matching a replay does **not** recover the original catalog fingerprint, role
or review provenance: the writer does not emit them. Its verified bundles
are marked `unattested_export` and can be compared only with `--scope smoke`.
For a reviewed run, generate a fresh native manifest on the assigned blind
prompts and use independently reviewed, family-disjoint gold. Do not run
either path on unassigned pilots.

## Reading the outputs

`metrics.csv` reports counts, Top-1, Hit@5 (any accepted ID), set Recall@5
(fraction of all accepted IDs returned), and reciprocal rank of the first
accepted ID. The metric key `mrr_submitted` (formerly `mrr`) is over the
**submitted list**, zero for unreturned gold. The report manifest records the
minimum and maximum list length and how many queries ranked the entire catalog
for each method. Only a complete catalog order for every query supports calling
this full-rank MRR. A paired difference across depths is a difference between
the systems' returned lists, not an estimate of unobserved ranks.
`paired_deltas.csv` reports **method minus baseline** on the same queries, in
fraction units (multiply by 100 for percentage points). Groups include overall,
each observed language condition and each observed popularity stratum; an absent
group is unmeasured, not zero. Estimates are query-weighted. The descriptive
95% percentile interval samples family clusters with replacement, keeping all their
requests and both methods' outcomes together. One cluster has no reported interval.
`n_families` counts the distinct accepted families in the stratum; `n_clusters`
counts resampling units. `per_query.jsonl` records both the accepted families
and cluster membership.

`per_query.jsonl` preserves rankings and labels; `errors.csv` lists **all**
Top-1 errors with a deterministic description, not a claimed linguistic cause.
For example, an unaccepted same-family ID is not assumed to be a valid version.
`condition_top1.svg`, and when applicable `popularity_top1.svg` and
`paired_top1.svg`, render the measured rows and denominators. The saved manifest
links input and output hashes, code and seed. A smoke figure is never a paper
result. No pilot benchmark scores accompany this implementation.

Run `python -m unittest discover -s tests -p 'test_analyze_frozen_retrieval.py' -v`.
The fictional writer round trip runs when the separate baseline module is
present; the analysis CLI and the other contract tests do not import it.

For measured results, distinguish the [retrospective development pilot](../reports/dev30-closeout-2026-11-26/README.md)
from the [batch-reviewed synthetic test and +50 follow-up](../reports/synthetic-evaluation-v1/HANDOFF.md).
The former uses each writer's recorded ID and does not change benchmark approvals.
For the latter, `python scripts/verify_synthetic_closeout.py` checks the frozen
rankings and reports both any-hit@5 and set Recall@5, without rerunning the GPU.
