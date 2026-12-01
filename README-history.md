# CrossTune: Cross-Lingual Music Entity Resolution

Private AI 388 final-project repository for studying English-source music
retrieval on English, Spanish and mixed-language requests. The intended
conditions are EN command/EN title, EN command/ES title and ES command/ES title.

A standard-library Python 3.10+ CLI for collecting public MusicBrainz metadata,
reviewing catalog identity/title language, and preparing a reproducible EN/ES
music-retrieval dataset. It does not collect lyrics, audio, or personal requests.

This version prepares and audits data; it does not train models.

## Included dataset snapshot

| Asset | Contents |
| --- | --- |
| [Original collection](data/collection-v1/catalog_candidates.csv) | 800 artist-title candidates across 20 artists |
| [Independent association audit](data/association-audit-v2/association_audit.csv) | 376 exact Apple corroborations, 400 unresolved associations, 24 flagged non-song candidates |
| [Source evidence](data/association-audit-v2/evidence.jsonl) | 849 evidence records with URLs, response hashes, retrieval times and source-reported release dates |
| [Research candidates](data/curation-v2/research_candidates.csv) | 328 corroborated EN/ES candidates: 139 proposed EN titles and 189 proposed ES titles |
| [Human review worksheet](data/curation-v2/catalog_review.csv) | All 800 rows, evidence and AI proposals; human approval remains pending |
| [Sample](data/curation-v2/sample.csv) | Six actual records with independent source links |
| [Readiness report](data/curation-v2/readiness.json) | Explicit remaining scientific-validation gates |
| [AI title-language proposals](data/title-language-proposals-v1.json) | Explicit proposals for every original row, bound to the source catalog hash |

**Status: NOT_RESEARCH_READY.** Association corroboration is not infallible
ground truth. Language labels are AI proposals, not human gold; vocal language
has not been assessed. Independent human-authored test queries have not been
collected. The current proposals support at most 278 balanced EN/ES pairs before
human adjudication, below the provisional 400-pair goal.

Only the selected collection, latest audit/curation snapshots and title proposals
are versioned. Raw API caches, intermediate snapshots, local environments and
credentials are excluded. The original course/context handouts are not included.
Keep this repository private; privacy is not a redistribution license.

The commands below illustrate the pipeline stages. Their snapshot output paths
already exist in this repository: choose a new `--out` directory for a fresh run.
Offline API replay requires the original local caches, which are intentionally
not uploaded. Saved dataset/evidence integrity checks and unit tests need no
network access. Dataset bytes are preserved by [.gitattributes](.gitattributes)
so checkout line-ending conversion does not invalidate manifest hashes.

## What is and is not automated

| Stage | Output | Status |
| --- | --- | --- |
| Collect | Metadata candidates, full artist credits, recording candidate IDs, provenance, review sheet | Real API metadata, **unreviewed title language** |
| Corroborate | Second-source artist/title/version evidence and unresolved cases | Apple listings corroborate metadata; missing evidence is not proof of an error |
| Curate | Evidence-linked candidates and explicitly AI-authored title-language proposals | **Not human-approved and not yet a research-ready benchmark** |
| Review | Human decisions on title language, identity, eligibility and related-song groups | Must actually be performed; artist repertoire is not a title-language label |
| Build | Balanced catalog, source/target training pools, synthetic dev/smoke-test queries, blank human-test form | Synthetic queries, **not an independent benchmark** |
| Import gold | Validated human-test JSONL linked to the frozen catalog | Authorship/review are declarations backed by your records, not facts software can prove |

Default target: **400 reviewed artist-title pairs**, 200 EN-title and 200 ES-title.
The collector requests 40 candidates from each of 20 seed artists (800 total),
leaving room for rejection and language imbalance. Neither this surplus nor the
artist list guarantees 200 eligible titles per language.

## 1. Collect candidates

Run commands from this directory. No third-party Python packages or API key are
needed. Use your real public contact URL: MusicBrainz requires meaningful
application identification.

```bash
python3 prepare_data.py collect \
  --contact https://github.com/YOUR_USERNAME \
  --out data/collection-v1 \
  --cache data/cache
```

The [seed CSV](config/artists.csv) accepts `artist_name`, `artist_mbid`, and
`sampling_group`. The supplied seeds pin artist MBIDs selected from MusicBrainz
search results; collection checks their canonical names. For custom seeds, blank
MBIDs resolve only if there is exactly one exact-name search match.
Ambiguous names stop collection and print candidate MBIDs; review
the MusicBrainz artist pages and enter the intended ID. No fuzzy first-result
guessing. `sampling_group` is a sampling hint only, **never a title-language label**.

Collection:

- Waits at least 1.1 seconds between API attempts, retries transient failures at
  most four attempts, and respects `Retry-After` up to 120 seconds (longer waits
  stop with an actionable error). Do not run collectors concurrently from one IP.
- Caches exact API responses and records request URLs, retrieval times and hashes.
  Interrupted collection can resume using the cache without repeating successful
  requests. Never disables TLS verification.
- Samples up to five browse pages per artist using a fixed seed, then samples
  pairs within those pages. This avoids simply taking the first alphabetical
  page, but **is not a uniform sample of all songs or representative music use**.
  Page counts, offsets and incomplete-discography coverage are recorded.
- Excludes videos and entries where the seed artist is not first credited.
  Preserves complete credits and observed recording alternatives; **live,
  instrumental, remix, interview and other unsuitable entries still need review**.
- Uses stable internal artist-title IDs. Recording MBIDs are provenance candidates,
  **not a reviewed claim that a request identifies one specific recording**.
- Never overwrites an existing output directory. Choose versioned paths.

Optional flags: `--artists PATH`, `--per-artist 40`, `--max-pages 5`, `--seed 3882026`.
Increasing the page budget can improve coverage but produces a different candidate
sample. For a fresh API snapshot, use a new cache directory.

Offline replay of the same configuration:

```bash
python3 prepare_data.py collect --offline \
  --out data/collection-replay --cache data/cache
```

## Independent association checks and title-language proposals

The original random recording sample includes artist commentary, interviews,
unreleased edits and many version-specific titles. A structurally valid MusicBrainz
record is not necessarily a suitable song entity. Do not equate 800 candidates
with 800 validated songs.

The agreed inclusion policy permits officially listed live/remix versions, but
requires evidence for the **exact titled version**, not merely its underlying
song. Check against a different metadata publisher:

```bash
python3 audit_catalog.py \
  --collection data/collection-v1 \
  --out data/association-audit-v2 \
  --contact https://github.com/YOUR_USERNAME
```

The audit:

- Links each MusicBrainz artist to an unambiguous Apple artist ID using existing
  URL relationships, then checks the Apple profile name. A same-name artist
  search result alone is not sufficient. Cross-identifiers still originate in
  MusicBrainz; this is not independent human identity adjudication.
- Retrieves up to 200 song listings per artist in US and ES storefronts, then
  makes targeted US searches for unresolved titles. Store availability and search
  caps limit coverage; uncorroborated means unresolved, not false.
- Requires the same Apple artist ID and exact title after case, NFC, whitespace,
  quotation-mark, dash and bracket-style normalization. It does **not** remove
  accents, version names, remix producers or live descriptors to force a match.
  Fuzzy similarities are review leads only, never positive confirmations.
- Requires a timezone-aware Apple release date no later than the retrieval
  snapshot. Missing dates and future preorders are not treated as released songs.
  This is source-reported release evidence, not audio or rights verification.
- Flags explicit commentary, interviews, band introductions and placeholders
  separately from association evidence. A commercially listed commentary track
  can have a correct artist association but still be unsuitable for music retrieval.
- Records source URLs, returned titles/credits, response hashes, retrieval times
  and evidence IDs. It fetches no audio previews, artwork or lyrics.
- Observes at least 3.2 seconds between Apple API attempts, with bounded retries.
  Do not run competing Apple collectors concurrently. Exact cached responses
  support `--offline` replay; source failures are distinct from negative searches.

Outputs include `association_audit.csv` (every input row),
`corroborated_metadata.csv`, `corroborated_catalog.csv`, `evidence.jsonl`,
artist identity links and a run manifest. `--batch-only` is a cheaper preliminary
coverage check, not an exhaustive catalog search. `--search-country` changes
the targeted storefront; `--countries` controls initial artist lookups.

Title language is separate from the language actually sung. The API does not
provide a reliable vocal-language field, and this pipeline does not listen to
recordings. A Spanish-repertoire artist may have English titles, and vice versa.
Proper names, numbers, acronyms and shared words such as "Dime" must not be forced
into EN/ES classes.

The supplied title proposals explicitly encode an **AI reading of all 800 title
strings**, pinned to the original CSV hash. They are not human gold, cannot be
reused with a different catalog, and do not auto-approve any row. Proposals
ignore separately identified edition/producer qualifiers, but include translation
subtitles; humans must adjudicate this operational definition.

```bash
python3 curate_catalog.py \
  --collection data/collection-v1 \
  --audit data/association-audit-v2 \
  --title-proposals data/title-language-proposals-v1.json \
  --out data/curation-v2
```

This exports all assessed rows, evidence-backed EN/ES **candidates**, exclusions
and unresolved cases, a six-row sample where available, a human review worksheet,
and explicit readiness gates. Language fields marked `*_ai` are proposals;
the authoritative `title_language` remains `unknown`, `review_status` remains
`pending`, and `reviewer_id` remains blank. The proposed split groups co-locate
remixes/live variants of a base title to reduce leakage, but do not claim verified
work identity. `readiness.json` deliberately says `NOT_RESEARCH_READY`.

No artifact in this workflow is independent human evaluation data. Finish
catalog adjudication and separately collect challenge queries before making
research-performance claims.

The completed audit with release-date checks is `data/association-audit-v2`;
its corresponding worksheet and candidate subset are in `data/curation-v2`.
Earlier `*-v1` audit/curation bundles are retained as intermediate snapshots;
use v2 for review and `build --audit`. Replaying an older cache with the current
audit script produces the new evidence fields without new network requests.

## 2. Review the catalog

Edit `data/collection-v1/catalog_review.csv`, not the frozen candidate CSV.
If you ran curation, use its richer `data/curation-v2/catalog_review.csv` worksheet
instead and pass that path with `build --review`; do not overwrite the original
collection or mistake `title_language_ai` for a completed review.
For each retained item:

1. Check the source link and `recording_candidates_json` in the candidate CSV.
   The evaluation unit is an artist-title pair; reject unsuitable or unclear
   associations/versions rather than silently correcting source metadata.
2. Set `title_language` to `en`, `es`, `mixed`, or `unknown`, based on the title
   itself. Do not copy the artist sampling group, nationality, album language,
   or the language of the lyrics into this field.
3. Set `review_status` to `approved` or `rejected`; record a real reviewer's
   pseudonymous ID and useful notes. Pending rows remain ineligible. Approved
   `mixed`/`unknown` rows are excluded from this three-condition dataset.
4. Review `split_group_id`. Accent/punctuation variants default to the same group.
   Assign a shared group to other aliases or closely related versions that
   should not straddle train/dev/test. This is not a complete automated
   musical-work/alias equivalence detector.

Keep all rows and IDs; mark exclusions rejected. Do not invent reviewer IDs or
approve rows in bulk without review. If additional independent review is used,
keep the author/adjudication records alongside your research records.

## 3. Build and validate

```bash
python3 prepare_data.py build \
  --collection data/collection-v1 --out data/dataset-v1 --size 400
python3 prepare_data.py validate --dataset data/dataset-v1
```

For the independently corroborated research workflow, require both completed
human review and saved second-source evidence:

```bash
python3 prepare_data.py build \
  --collection data/collection-v1 \
  --review data/curation-v2/catalog_review.csv \
  --audit data/association-audit-v2 \
  --out data/dataset-reviewed-v1 \
  --size 400
```

This command intentionally refuses an unreviewed worksheet or an infeasible size.
The 400-pair goal is not guaranteed by the original collection. Consult
`data/curation-v2/readiness.json`, finish adjudication and collect additional
corroborated material or explicitly choose a smaller size. Do not relax evidence
requirements to fill a quota.

With `--audit`, only human-approved rows with exact independent corroboration and
eligible status can be selected. The frozen dataset additionally includes
`catalog_evidence.csv` and `catalog_evidence.jsonl`; validation checks every
selected ID against its evidence. The dataset manifest binds the audit and
completed review by hash. Without `--audit`, legacy builds remain available, but
do not establish independent corroboration.

Insufficient approved EN/ES titles cause a clear error, not guessed labels or a
quietly smaller dataset. Selection is balanced by language and round-robin across
available artists. Splits are approximately 60/20/20 **by song group**, stratified
by group title languages; artists are not held out. Small cross-language alias
strata with fewer than three groups are assigned to training. Actual counts are
recorded; each language must occur in every split.

| File in dataset bundle | Use |
| --- | --- |
| `catalog.csv` | The **same complete candidate catalog** for every method, including test-song metadata |
| `train_source_en.jsonl` | EN commands / reviewed EN titles only |
| `train_target_pool.jsonl` | EN commands / ES titles and ES commands / ES titles; keep out of source-only training |
| `dev_synthetic.jsonl` | Synthetic development queries |
| `test_synthetic.jsonl` | Held-out-song pipeline smoke test, **not final scientific evaluation** |
| `human_test_template.csv` | Blank independent test authoring/review form |
| `manifest.json` | Seeds, sample counts, input/output hashes, code hash, environment, protocol limitations |

All generated queries preserve canonical title/artist strings and use five
templates per command language. Template structures overlap across splits.
Expect lexical ceiling effects: generation is for pipeline development, not
evidence of realistic multilingual understanding. No synthetic typo is labeled
as an ASR error.

For 400 selected pairs with no multi-entry alias groups, expect:
600 source training queries, 1,200 target-pool queries, 600 synthetic dev queries,
600 synthetic smoke-test queries, and 120 blank human-test slots. Alias groups
can change these split counts. A future few-shot experiment must explicitly sample
and report its target-label budget/conditions/seeds from the **training** pool.

All offsets are zero-based, end-exclusive Python Unicode character offsets,
not UTF-8 byte offsets. Source titles, accents and credits are preserved.

## 4. Author and import the independent test

Copy the blank template to a separate working CSV; do not edit the frozen bundle.
Authors should write varied natural requests **without copying generated queries
or selecting examples based on model performance**. Reviewers check language,
intended gold, ambiguity and subgroup tags independently.

Required fields include nonempty query/author/reviewer IDs, different author and
reviewer IDs, `review_status=approved`, `title_present=exact|partial|absent`,
`artist_present=yes|no`, `variant_type`, and `ambiguity_type` (`none` is valid).
`accepted_song_ids` is a JSON list of catalog IDs. All accepted alternatives must
be in the held-out test split and match the condition's title language. Distinct
versions/aliases should have been grouped before freezing the catalog.

```bash
python3 prepare_data.py import-gold \
  --dataset data/dataset-v1 \
  --input data/human_test_completed.csv \
  --out data/human-gold-v1
```

This rejects blank/unapproved forms, missing conditions, self-review, duplicate
queries, exact normalized copies of synthetic queries, nonexistent IDs and
cross-split accepted alternatives. It cannot verify truthful human authorship,
naturalness, language use, intent, or annotation correctness. Preserve actual
review/adjudication records. Frozen test examples must never tune models,
normalization, thresholds, or few-shot budgets.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Tests use explicitly fictional fixtures and mocked API responses. They do not
download data or create human reviews for the real catalog.

## Provenance and rights

Only MusicBrainz **core metadata** is exported as `CC0-1.0`. This designation does
not cover Apple evidence or annotations. Raw search responses can contain
supplementary licensed information and are not uploaded. [.gitignore](.gitignore)
allows only the selected snapshot directories and excludes raw caches and
intermediate runs. Human annotations and generated query files have no
automatically assigned release license. Review rights, privacy and project policy
before any public release or sharing beyond authorized project collaborators;
do not include datasets in the course Canvas submission.

Official references consulted for this implementation:

- [MusicBrainz API: browse, pagination and artist credits](https://musicbrainz.org/doc/MusicBrainz_API)
- [Search API](https://musicbrainz.org/doc/MusicBrainz_API/Search)
- [Rate limiting and User-Agent requirements](https://musicbrainz.org/doc/MusicBrainz_API/Rate_Limiting)
- [Core versus supplementary data](https://musicbrainz.org/doc/MusicBrainz_Database)
- [Data licenses](https://musicbrainz.org/doc/About/Data_License)

## Catalog review snapshot (2026-11-12)

[Ashka's dated review export](data/curation-v2/catalog_review_ashka_2026-11-12.csv) records 36 review-row
updates: 25 new reviews, 10 additional review updates, and the rejection of
“Billie on GOLDWING” as commentary. The export retains all 800 song IDs and
the original schema. Changes are limited to title language, review status,
reviewer ID, and review notes.

The shared Google Sheet remains the source of truth for review decisions.
The original curated worksheet and pilot exports remain available for
reproducibility. Pilot reconciliation still requires explicit version
confirmation from both reviewers.

The corrected snapshot restores all ten pilot notes, including the three
unresolved version warnings, and adds notes for the 25 new reviews.
This snapshot records one reviewer's decisions and does not establish
benchmark readiness.

## Humberto's pilot follow-up (2026-11-14)

The [guided-review follow-up](data/pilot-review-followup-2026-11-14/README.md)
preserves the ten original pilot votes and records five version confirmations
and five pending checks, with human observations kept separate from automated
source comparisons. It is a new local-review export, not a replacement for
Ashka's snapshot or an edit to the shared Google Sheet. Joint reconciliation
still requires both reviewers' explicit version confirmations; the benchmark
is not yet research-ready.

## Lexical retrieval baselines

For matched comparisons, use [`scripts/analyze_frozen_retrieval.py`](scripts/analyze_frozen_retrieval.py).
It scores one prediction manifest per method against separately held gold. A
baseline evaluator's mixed-method JSONL is **not** such a manifest. See
[Comparing frozen retrieval runs](docs/retrieval-evaluation.md) for the verified
lexical replay, the few-shot prediction contract, and the distinction between
any-hit and set recall for requests with multiple accepted songs.

The exact and fuzzy matchers take a request string and catalog rows with
`song_id`, `title`, and `primary_artist`. They return ranked song IDs.

```python
from scripts.retrieval_baselines import rank_exact, rank_fuzzy

catalog = [
    {"song_id": "demo-1", "title": "Volverás", "primary_artist": "Río Norte"},
]

rank_exact("Play Volverás by Río Norte", catalog)  # ["demo-1"]
rank_fuzzy("Pon Volveras de Rio Norte", catalog)   # ["demo-1"]
```

Exact matching checks for the full title on word boundaries and preserves
accents. Fuzzy matching folds accents and compares the title with spans of
the same word count. Its default similarity threshold is 0.75. Both methods
use the artist name to help rank candidates.

Fuzzy ranking favors the highest title similarity. For example,
`Play Lz de Luna by Mar Azul` ranks `Luna` above `Luz de Luna` when both
titles are credited to Mar Azul. The exact `Luna` window scores 1.0 and
outranks the longer title with a typo.

The default threshold of 0.75 is provisional. Choose thresholds and models
using development data, then evaluate on the locked reviewed queries.

Run the baseline tests from the repository root:

```bash
python -m unittest discover -s tests -p 'test_retrieval_baselines.py' -v
```

The tests use a fictional catalog. Benchmark scores require a separate
evaluation against reviewed queries.

## Table 2: saved rankings for the development pilot

The three-feature lexical head ranked all 795 recordings for each of the 30
pilot requests. Open the saved predictions for the [English-source head](reports/dev30-closeout-2026-11-26/results/EN-head-predictions.jsonl)
or its +20 continuation: [seed 13](reports/dev30-closeout-2026-11-26/results/EN+20-s13-predictions.jsonl),
[seed 37](reports/dev30-closeout-2026-11-26/results/EN+20-s37-predictions.jsonl),
and [seed 73](reports/dev30-closeout-2026-11-26/results/EN+20-s73-predictions.jsonl).

The [48 source and 20 target training requests](reports/dev30-closeout-2026-11-26/results/synthetic-training.csv)
are distinct from the later +50 experiment. The +20 continuation left the
weights and full rankings unchanged. See the [original output hashes](reports/dev30-closeout-2026-11-26/results/run.json)
and [code and replay instructions](reports/dev30-closeout-2026-11-26/README.txt).

## Baseline prediction writer

`scripts/evaluate_retrieval.py` provides three evaluation helpers:

- `evaluate_requests(catalog, requests)` runs exact and fuzzy retrieval.
  Supply catalog rows and requests as lists. Each request includes
  `example_id`, `query_text`, `condition`, and `accepted_song_ids`.
- `write_predictions(path, predictions)` writes UTF-8 JSONL records containing
  the method, request, accepted IDs, ranked IDs, and first accepted rank.
  It replaces an existing output file at the supplied path.
- `summarize_predictions(predictions)` reports request counts, top-1 accuracy,
  and Hit@5 separately for each method and language condition. Misses remain
  in the denominator.

The writer output contains gold labels and should be handled as an evaluation
artifact. For integration with PR #8's analysis tool, its `lexical
--verify-export` command replays each method against separate ID/text-only
prompts and produces a prediction bundle for smoke verification.

The writer uses the matchers' existing defaults, including the provisional
fuzzy threshold of 0.75. Callers supply validated catalog and request data.

Run the metric tests from the repository root:

```bash
python -m unittest discover -s tests -p 'test_evaluate_retrieval.py' -v
```
Current validation uses fictional fixtures. Scientific evaluation requires
the agreed catalog, reviewed requests, and frozen evaluation roles.

## Ashka review follow-up (2026-11-18)

The [dated catalog snapshot](data/curation-v2/catalog_review_ashka_2026-11-18.csv)
preserves all 800 unique song IDs and the existing catalog schema.
Relative to Ashka's November 12 snapshot, four review statuses and five
review notes changed. Counts are 31 approved, one rejected, and 768 pending.
All ten original pilot notes remain preserved verbatim.

The [dated pilot follow-up](data/pilot-review-followup-2026-11-18/ashka.csv)
records Ashka's ten pilot rows with explicit version decisions for five:
one confirmed, three incompatible, and one pending. The remaining five
version statuses are blank and remain unconfirmed. The single version of
Hometown Glory is confirmed; the High Contrast remix remains unresolved.
The incompatible source pairings concern intro (end of the world),
the bachata entry for Aunque estés con él, and Easy on Me.

These are one reviewer's decisions. No new two-reviewer reconciliation
result or benchmark-readiness claim is established by these snapshots.
Historical exports remain unchanged.
