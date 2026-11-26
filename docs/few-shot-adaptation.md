# English-source and 50/200-label adaptation

**What runs:** a standard-library CPU ranking head trained on labeled requests. The
English-only checkpoint uses `EN_cmd_EN_title` and **zero target training examples**.
Its predictions on Spanish-framed or mixed requests are zero-shot *with respect to
target supervision*, not zero task training. Two independent continuations start from
the same English checkpoint and consume exactly 50 and 200 target examples. They do
not train on dev/test, remove held-out songs from the catalog, or compute metrics.

The default head is a **lexical adaptation control**, not a multilingual encoder.
Ashka's [exact/fuzzy rankers](../scripts/retrieval_baselines.py) remain independent
baselines. To test a head over the team's planned frozen multilingual retriever, use
its rankings as the optional input described below and keep the same backbone for
all three arms. No encoder, translation system, or real transfer scores are supplied.

## Data handoff and preflight (steward, not trainer)

Keep adjudication and cross-review records. Choose the complete candidate CSV **once
for all methods**, including distractors, with `song_id,title,primary_artist`. Do not
use a pilot's selected-song CSV as the retrieval catalog. Provide two text-free UTF-8
CSVs; the following are exact column names (column order is immaterial).

| File | Columns | Meaning |
| --- | --- | --- |
| `families.csv` | `song_id,split_group_id` | One reviewed mapping for **every candidate**, no extraneous IDs. |
| `assignments.csv` | `example_id,role,condition,accepted_song_ids,review_status,query_sha256,normalized_query_sha256` | One row per approved request. `accepted_song_ids` is a JSON array in a CSV cell; use a CSV writer. |

- `role` is `source_train`, `target_train`, `dev`, or `test`; no `pilot`/unassigned
  rows. `target_train` accepts `EN_cmd_ES_title` and `ES_cmd_ES_title`. `review_status`
  must be `approved` **for that role**; `--fictional` instead requires `fictional` and
  marks all artifacts as fixtures. Catalog/title approval alone is not request approval.
  In `--provenance`, identify the versioned review record and distinguish human-authored
  from synthetic training labels. Preserve richer authoring records separately.
- Family IDs are a **steward decision**, not song IDs, normalized titles, artist-level
  groups, or `split_group_suggestion`. Group related originals, aliases, generic
  requests and remixes *before* assigning roles. Do not merge unrelated songs named
  “Intro” solely because they share a title. Audit checks the family of **every**
  accepted alternative, even when one request legitimately accepts multiple families.
  A family used in any role cannot occur in another role, including source vs. target.
  No software here proves edition identity, language, or the truth of a review.
- The steward takes the existing four-field gold (`example_id`, `query_text`,
  `accepted_song_ids`, `condition`) and computes `sha256(query_text.encode("utf-8"))`
  and `sha256(normalize(query_text).encode("utf-8"))`, respectively, as lowercase hex;
  `normalize` is `scripts.retrieval_baselines.normalize`. The first binds exact input,
  including trailing spaces. The second rejects normalized duplicates under different
  IDs. It does not detect paraphrases; audit template and semantic overlap separately.
  When a catalog supplies `title_language`, `review_status`, or `split`, accepted
  candidates must agree with those columns as well. AI proposals are never fallbacks.

```bash
# Run from the repository root. These are paths to future reviewed inputs.
ct() { python3 -m scripts.few_shot_adaptation "$@"; }
C=freeze/catalog.csv
ct preflight --catalog "$C" --families freeze/families.csv \
  --assignments freeze/assignments.csv --provenance 'REPLACE with review version and label sources' \
  --out runs/audit
L=runs/audit/lock.json
```

`readiness.json` reports actual role, condition and accepted-family counts and whether
each target budget is available. Exit 2 means missing/invalid inputs or incomplete
design. With valid nonempty source, dev and test assignments, a partial lock may still
be written: e.g. 60 target examples permit 50, **not** 200. No target examples are
padded, repeated, or silently borrowed from another role. A “ready” preflight concerns
metadata only, not model quality or final publication approval.

The trainer receives `lock.json`, **not** `assignments.csv` or any dev/test gold.
The v2 lock binds the steward's reservation policy by digest, not by song IDs
or answer sets. Regenerate older locks with preflight or the exporter. The
trainer does not need the policy file to read a current lock.
The lock binds the three input file hashes. Its dev/test entries contain only example
IDs and prompt fingerprints; there are no held-out labels, family links or texts.
Treat it as a trusted read-only artifact and retain the original freeze to reproduce
the audit. Hashes check integrity; they are not signatures or anonymization.

## Export reviewed inputs

The steward can use
[`scripts/export_adaptation_inputs.py`](../scripts/export_adaptation_inputs.py)
to validate and export explicitly reviewed requests and assignments.
See [the export guide](adaptation-input-export.md) for usage, readiness
semantics, and the separate trainer/evaluator handoff.

## Fit and predict

Deliver `training/source_train.jsonl` and `training/target_train.jsonl` as four-field
gold. If starting with `prepare_data.py` exports, the steward projects the four fields
only after validating role, provenance, review and families. Training and inference
commands do not use the dataset validator that opens all partitions.

```bash
for seed in 13 37 73; do
  R=runs/head-$seed
  ct fit-source --catalog "$C" --lock "$L" --train-dir training \
    --seed "$seed" --out "$R/en"
  for k in 50 200; do
    ct adapt --catalog "$C" --lock "$L" --train-dir training \
      --source-model "$R/en/model.json" --budget "$k" --out "$R/k$k"
  done
done

# Only after the configuration/checkpoints are fixed. Use exactly these blind prompts
# for all methods. For dev substitute --role dev and its own approved prompt file.
for seed in 13 37 73; do
  for arm in en k50 k200; do
    R=runs/head-$seed/$arm
    ct predict --catalog "$C" --lock "$L" --model "$R/model.json" \
      --role test --queries blind/test-prompts.jsonl --out "$R/test"
  done
done
```

`fit-source` needs **only** the source file; it works without target files or held-out
prompts. `adapt` opens only the target partition. For each seed, order its assigned
IDs by `(SHA256(UTF8("target:" + str(seed) + ":" + example_id)), example_id)`.
Take the first *k* IDs without replacement. Thus 50 is a prefix of 200 regardless of
file order; no stratification or equal condition counts are assumed. For strict
physical withholding, deliver only those *k* gold rows in a separate train directory
(`scripts.adaptation_freeze.target_order` implements the selection on IDs alone).
With a full pool, unselected labels are not required or used. The budget measures
**labels exposed to training**, not the cost to create the steward's reviewed pool.

The head starts at zero and makes one deterministic online pass. It scores each
candidate by a dot product with shared features: reciprocal rank from `rank_exact`
(zero if absent), and fractions of the candidate's accent-folded title and artist
tokens found in the query. No song-ID weights, split IDs, conditions, or gold-dependent
shortlists enter the features. If the mean accepted score is less than one above the
highest nonaccepted score, add `0.5 * (mean accepted features - hardest negative
features)` to the weights. Every accepted ID is excluded from negatives. Ties break
by `song_id`. Source order is ascending `example_id`; each continuation uses the
sampled order, with no source replay. The English fit itself has no randomness.
No development fitting, threshold search, or early stopping is implicit.

`model.json` records weights, fixed configuration, code hashes, seed, actual source
and target example IDs/counts/conditions, lock and catalog hashes, and the parent
checkpoint hash. Fit runtime/environment are separate so model bytes are reproducible.
All output directories must be new.

### Optional frozen multilingual rank feature

Pass `--base-ranks DIR` at **each** stage. The directory contains only the current
partition's label-free `predictions.jsonl` and `manifest.json`, in the exchange format
below. The producer also supplies `config_sha256`, a digest of its frozen model and
tokenizer revisions, preprocessing, pooling, scoring and dependencies, and uses the
same `method` identifier for all partitions. Archive that producer configuration.
Prompt coverage and digests must match the delivered input. Rankings may be partial;
known IDs get `1/rank` as an extra feature and omitted IDs get zero. Do not change
backbone between arms or generate test features until model choices are final.
This trains the head, **not** the encoder weights. Keep unadapted backbone predictions
as a separate comparison.

### Evaluator exchange

`predict` accepts **only** `{"example_id": "...", "query_text": "..."}` per line, with
exact coverage of the requested role. Supply neither conditions nor gold IDs. It emits:

- `predictions.jsonl`: exactly `example_id` and `ranked_song_ids` (strings), once per
  prompt, sorted by `example_id`, ranking the **whole** unchanged catalog.
- Adjacent `manifest.json`: `method` (arm + seed + checkpoint fingerprint),
  `catalog_sha256` (exact candidate CSV bytes), `predictions_sha256` (actual JSONL
  bytes, including newlines), and `query_set_sha256`. The manifest also identifies
  the lock, checkpoint, backbone, actual training counts and config. Compute the prompt
  digest from the original strings, with no normalization:

```python
pairs = sorted((row["example_id"], row["query_text"]) for row in prompts)
query_set_sha256 = hashlib.sha256(
    json.dumps(pairs, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
).hexdigest()
```

Give these two files to the separate evaluator; keep reviewed dev/test gold on its
side. Compare matching catalog and prompt digests. Do not select a winning seed,
budget, threshold or model on test.

## Snapshot check and fictional smoke

At base `2c692ae`, the following **real, metadata-only** check exits 2. It finds 800
candidates (CSV SHA256 `1fcf93d44410de7647b50cb14afdc37063da1be33910e1b48106a6548c22a168`)
but no supplied reviewed family freeze or approved role ledger. Eligible training
and held-out counts are **unknown**, not the number of pilot requests.

```bash
python3 -m scripts.few_shot_adaptation preflight --catalog data/collection-v1/catalog_candidates.csv
python3 -m unittest discover -s tests -p 'test_few_shot_adaptation.py' -v
```

The [paired Spanish-title packet](../data/paired-spanish-requests-2026-11-17/README.md)
has completed [cross-review](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/5#pullrequestreview-5964322071),
but its role and split assignments remain undecided. It is neither a 20-example
target training pool nor a locked test. The dated review exports and the English-title pilot
PR do not assign training roles either. The real study still needs the common catalog
freeze, adjudicated family mapping, role-specific approved English source and target
labels (at least 50/200 **distinct examples**), disjoint dev/test metadata, and matched
blind prompts with separately retained gold. The test suite generates explicitly
fictional fixtures and exercises fitting and prediction; it measures **no scientific
score**.
