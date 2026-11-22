# Pilot and catalog audit, 2026-11-22

This is a machine-checked project handoff, **not** a final result, blind
annotation, new recording verdict or model run. The private Google Sheet
required sign-in. Its checklist, reviews, pilot and next-25 tabs were not
verified or changed. Git snapshots may lag that sheet.

## Frozen inputs and reproduction

- Collection and Spanish packet: `main` at `2c692aeaafaf9f984fab64aa0456d9338eb57fc9`.
- Ashka's dated review: [PR #6, `60a6134`](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/6).
- English packet: [PR #7, `56f3d58`](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/7).

From the repository root, fetch the two PRs into **local** worktrees if they are
not on your branch. Neither command changes a contributor's remote branch.

```bash
git fetch origin refs/pull/6/head refs/pull/7/head
git worktree add --detach ../ct-pr6 60a6134b9f8d4c25827a23185ed2170b3f29e40d
git worktree add --detach ../ct-pr7 56f3d589f209df9bcebed41e7191acef3537693c
python scripts/audit_pilot_inputs.py \
  --collection data/collection-v1/catalog_candidates.csv \
  --review ../ct-pr6/data/curation-v2/catalog_review_ashka_2026-11-18.csv \
  --english ../ct-pr7/data/english-title-requests-2026-11-22 \
  --spanish data/paired-spanish-requests-2026-11-17 --out /tmp/crosstune-new-audit
```

The [result](../reports/input-audit-2026-11-22/readiness.json) records hashes of
all inputs, counts, family IDs and a queue of possible alternatives. No query
scores are computed. The checks intentionally understand the IDs/paired format
of these two dated packets. They do not claim to validate every future authoring
format or identify a song by listening.

The [vector figure](../reports/pilot-coverage-2026-11-22/coverage.svg) and its
[counts and denominators](../reports/pilot-coverage-2026-11-22/counts.csv) are
descriptive material for the dataset section or slides, **not model results**.
Regenerate from the verified audit with `python scripts/figure_pilot_coverage.py
--bundle reports/input-audit-2026-11-22 --out /tmp/crosstune-coverage-new`.

| Unit | Observed | Interpretation |
| --- | ---: | --- |
| Catalog artist-title IDs / proposed families | 800 / 677 | Families are not all human-adjudicated. |
| Exact association corroborations / uncorroborated / non-song candidates | 376 / 400 / 24 | Counts of source evidence, not gold. |
| Approved / rejected / pending in #6 | 31 / 1 / 768 | One reviewer's export. |
| Title language in that export: EN / ES / unknown | 31 / 5 / 764 | Separate field from review status. |
| Pilot: EN command, EN title | 10 | Ten families, four artists; all use the same playback frame. |
| Pilot: EN command, ES title | 10 | Same ten songs as the following condition. |
| Pilot: ES command, ES title | 10 | Ten paired families across nine artists, not 20 independent songs. |
| Explicitly assigned source-training / target-training requests in these packets | 0 / 0 | Their existence does not authorize adaptation or scoring. |

The EN and ES packets have **no family IDs in common**; this does not establish
disjointness from a future training set. Two artist/title collisions after
case/accent/punctuation folding are Camilo's `BEBÉ`/`BEBÊ` and Luis Fonsi's
two `Aunque estés con él` entries. Each pair currently shares its own family.
Do not collapse the IDs: spelling, recording, credits or version can differ.
No recording MBID in the collection's candidate lists occurs under different
internal IDs. This is not proof that other aliases or mistaken groups are absent.

## Before using the requests

- A [blank 10-row human cross-review form](../reports/input-audit-2026-11-22/english_cross_review_blank.csv)
  places each submitted prompt beside its recording links and possible siblings.
  Write decisions in a new dated copy; all human decision columns in the
  generated file are deliberately empty. Never import suggestions as accepted IDs.
- The [initial PR #7 technical review](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/7#pullrequestreview-6014176786)
  identified 2, 2 and 3 alternative variants for *Into You*, *Gorilla* and
  *Grenade*, including the approved *Grenade (Michael Meds mix)* entry.
  The subsequent [human cross-review at `56f3d58`](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/7#pullrequestreview-6014386953)
  retained only `CT-8985322a465b0495932dbc29`, `CT-9badca3ab213511f70363752`
  and `CT-dc09fa4a4d9192717f1767e7`, respectively. Other versions were not
  accepted for those specific prompts; their eligibility for other requests
  is unchanged. The pinned audit, original ambiguity queue and blank form
  remain unchanged as historical evidence. Automatic family matching is
  **not** relevance, and this review does not assign split roles or authorize
  final-benchmark scoring.
- The two dated pilot-version exports reconcile to **0 provisional passes,
  10 holds and 790 outside**. `confirmed` from one reviewer is not a second vote.
- Keep both queries for every Spanish title on the same side of every split.
  Reserve any test families before authoring training examples; generate model
  settings on development only. No 50- or 200-example target pool exists in
  these packets. Zero-shot still requires a fitted EN source checkpoint and a
  separately reviewed, held-out target set.
- The [Callaíta proposal](callaita-candidate.md) documents the motivating gap
  without changing any frozen catalog or vote.

**Manuscript use.** The table above describes data collection and limitations,
not transfer performance. The main comparison is the *same* English-trained
ranker before and after limited target supervision, on the same full catalog
and prompts in each language condition. Popularity is a secondary stratification,
not the language-transfer intervention. For results, report requests and
families per group, model/seed/label budget, paired differences and family-level
uncertainty. Do not pool synthetic and independently reviewed results. This
handoff does not modify the shared manuscript or imply it is ready to submit.
