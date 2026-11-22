# Comparing frozen retrieval runs

The unit is a **request**. The resampling unit is a **song family**: an English
and a Spanish request for the same title are not two independent songs. This
evaluator accepts saved predictions from any ranker, including the repository's
exact and fuzzy baselines. It does not choose thresholds, split the pilot, fit a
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
   Declarations are not independently verified by the software. The three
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
python scripts/evaluate_retrieval.py lexical --method exact \
  --catalog "$CATALOG" --queries "$PROMPTS" --out runs/exact
python scripts/evaluate_retrieval.py lexical --method fuzzy --threshold 0.75 \
  --catalog "$CATALOG" --queries "$PROMPTS" --out runs/fuzzy
python scripts/evaluate_retrieval.py score --scope reviewed --split test \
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

Keep the role ledger and gold separate from inference. Pass each prediction
directory's `manifest.json` to the scorer. A declared role that differs from
the evaluation split, or a fictional run submitted as reviewed, is rejected.

**Prediction contract.** Each run supplies a unique string `method` and
`catalog_sha256`, `predictions_sha256`, `query_set_sha256` in a JSON manifest
next to `predictions.jsonl`. SHA-256 is over the exact bytes of the corresponding
file, except the query fingerprint, which ignores gold and input row order:
`sha256(json.dumps(sorted([(id, text), ...]), ensure_ascii=False, separators=(',', ':')).encode())`.
Each JSONL row has `example_id,ranked_song_ids`. An explicit empty ranking is
an abstention; a missing query, repeated candidate, extra query, unknown ID or
fingerprint mismatch is an error. The same observed rankings can be rescored
after a documented label correction without rerunning inference; the report
records the exact gold hash. Hash agreement is not proof of fair model training.

## Reading the outputs

`metrics.csv` reports counts, Top-1, Hit@5 (any accepted ID), set Recall@5
(fraction of all accepted IDs returned), and reciprocal rank of the first
accepted ID. MRR is over the **submitted list**, zero for unreturned gold;
do not compare truncated and full rankings without reporting depth.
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

Run the regression suite with `python -m unittest discover -s tests -p 'test_evaluate_retrieval.py'`.
