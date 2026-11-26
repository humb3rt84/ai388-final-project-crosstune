# Exporting reviewed adaptation inputs

This steward-side command exports explicitly approved requests and assignments.
It does not choose a catalog, assign families or roles, or grant approval.

## Required inputs

- `catalog.csv`: the agreed complete candidate catalog, including distractors.
- `families.csv`: exactly `song_id,split_group_id`, covering every candidate.
- `assignments.csv`: the role-approved ledger described in the
  [adaptation protocol](few-shot-adaptation.md).
- `requests.jsonl`: exactly `example_id`, `query_text`, `condition`, and
  `accepted_song_ids` per line, with exact coverage of the ledger.

The ledger must already contain exact and normalized query hashes.
The exporter verifies text, conditions, and accepted IDs against that ledger.
Query strings are preserved, including accents and trailing spaces. Unicode
separators such as U+0085 and U+2028 inside a query do not start a new record.

Pair acceptance is not role-specific approval. A review CSV such as
`ashka.csv` cannot be supplied directly to this command.

The shared preflight/export audit enforces the
[Bruno reservation](../reports/working-catalog-2026-11-25/README.md#first-two-family-reservations).
An accepted alternative from the reserved family is enough to reject a training
row. A retired synthetic request cannot become dev/test gold by changing its ID.
Locks made before this check must be regenerated; do not edit a v1 lock to reuse it.

## Command

These paths represent future reviewed inputs:

```bash
python -m scripts.export_adaptation_inputs \
  --catalog reviewed/catalog.csv \
  --families reviewed/families.csv \
  --assignments reviewed/assignments.csv \
  --requests reviewed/requests.jsonl \
  --provenance "REPLACE with review versions and label-source records" \
  --out freeze/experiment-v1
```

Use a new output directory. Inputs are validated before directory creation.
Existing output directories are rejected.

`--fictional` requires fictional review markers and marks output as a fixture.
Otherwise, assignments require role-specific `approved` status.
Software checks declarations, not whether human review actually occurred.

## Outputs and handoff

| Output | Purpose |
| --- | --- |
| `catalog.csv`, `families.csv`, `assignments.csv` | Steward's frozen inputs |
| `lock.json` | Trainer/predictor integrity checks |
| `readiness.json` | Role, condition, family, and budget availability |
| `training/source_train.jsonl` | English-source training |
| `training/target_train.jsonl` | Target adaptation |
| `blind/dev-prompts.jsonl`, `blind/test-prompts.jsonl` | Label-free inference |
| `evaluator/dev-gold.jsonl`, `evaluator/test-gold.jsonl` | Separate evaluation |
| `export_manifest.json` | Input/output and implementation hashes |

The output root contains held-out gold and the role ledger. Do not deliver
the whole directory to the trainer. Deliver only the catalog, lock, and
authorized training partition; supply blind prompts at inference.
Keep evaluator gold and the full ledger with the steward/evaluator.

Records are sorted by example ID. Catalog, family-map, and ledger bytes
are copied unchanged. Identical inputs and implementation produce identical
export bytes.

## Readiness and errors

Successful export exits 0. Missing source, dev, or test roles are rejected.
Missing conditions and insufficient target budgets remain explicit in
`readiness.json`. Export success does not establish full-design readiness.

A 50-example target pool can be exported while the 200-label arm remains
unavailable. No labels are padded or borrowed.

Invalid inputs exit 2: changed text or labels, unapproved roles, incomplete
coverage, duplicate IDs or normalized fingerprints, out-of-catalog answers,
and family leakage across roles. Every accepted alternative is checked.

## Tests

```bash
python -m unittest discover -s tests -p 'test_export_adaptation_inputs.py' -v
```

Tests use fictional data and cover deterministic exports, hashes, preserved
text, blind/gold separation, fitting and prediction, and invalid handoffs.
They establish no scientific result.
