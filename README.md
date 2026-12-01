# CrossTune: Cross-Lingual Music Retrieval

AI 388 Natural Language Processing, Fall 2026
Authors: Ashka Pandya and Humberto Arias
Main track: Cross-Lingual Transfer

CrossTune ranks music recordings from English and Spanish text requests.
It compares exact matching, fuzzy matching, frozen multilingual MiniLM,
and a linear ranking head combining lexical features with frozen MiniLM rank.
Only the head is trained; the encoder remains frozen.

## Experiments

- Same 795 candidate recordings for every retrieval method.
- Development pilot: 30 team-authored requests.
- Main test: 296 batch-reviewed synthetic requests:
  96 EN-command/EN-title, 100 EN-command/ES-title,
  and 100 ES-command/ES-title.
- Main adaptation experiment: 48 English-source training requests,
  followed by 50 target requests in orders determined by seeds 13, 37 and 73.
- The separate preliminary pilot uses its own 48-source/+20 training set.
- Encoder fine-tuning and the proposed 200-label arm were not run.

The synthetic test is not spontaneous user speech. Its paired language
conditions share recordings and planned styles but have independently
generated wording. Follow-up analyses are exploratory.

## Setup

Use Python 3.11 or newer. Run commands from the project root.

```bash
python -m pip install -r requirements.txt
```

Lexical retrieval and CPU head fitting use the Python standard library.
NumPy supports embedding-ranking utilities and their tests.

Fresh MiniLM inference additionally requires PyTorch and Sentence Transformers:

```bash
python -m pip install -r requirements-minilm.txt
```

The optional requirements record the public package versions from the
archived inference manifest. The exact recorded CUDA build, Python version
and model revision are in `docs/minilm-recorded-environment.json`.
Installing those public versions on another platform does not establish
an identical GPU environment or guarantee byte-identical inference.
The optional installation has not been freshly validated by this cleanup.

## Tests

With the complete repository and its archived inputs:

```bash
python -m unittest discover -s tests -v
```

The complete repository suite contains archive-integrity checks and fictional
unit tests. The code-only package includes 62 self-contained tests; see
`SUBMISSION.md`. Unit tests do not measure benchmark performance or establish
annotation quality.

## Entry points

Use module invocation from the project root:

```bash
python -m scripts.analyze_frozen_retrieval --help
python -m scripts.multilingual_retrieval --help
python -m scripts.export_adaptation_inputs --help
python -m scripts.few_shot_adaptation --help
```

- `analyze_frozen_retrieval lexical`: exact/fuzzy prediction bundles.
- `multilingual_retrieval`: frozen MiniLM prediction bundles.
- `export_adaptation_inputs`: reviewed training/evaluation handoff.
- `few_shot_adaptation`: source fitting, target adaptation and prediction.
- `evaluate_retrieval`: metric helper functions; it has no scoring CLI.
- `posthoc_analysis`: archived-run replay and exploratory diagnostics.

Predictions use ID/text-only prompts; evaluation gold is retained separately.
Choose new output directories rather than overwriting archived runs.

## Reproducing the reported results

The complete archive and CPU replay commands are documented in:

https://github.com/humb3rt84/ai388-final-project-crosstune/blob/3764d8d0fb37690cad6603ba9bd965f3253ac5c0/reports/synthetic-evaluation-v1/HANDOFF.md

With that archive available, recompute the post hoc analyses on CPU:

```bash
python -m scripts.posthoc_analysis --repo /path/to/full/archive
```

This checks all six archived head checkpoints and complete test rankings.
It uses saved MiniLM rankings and needs no new encoder download.
Fresh inference uses the model revision pinned in
`configs/multilingual_minilm.json`.

The preliminary development-pilot driver and evidence are archived under
`reports/dev30-closeout-2026-11-26/` in the complete repository.

## Submission and archive

The Canvas package excludes datasets, model downloads, caches, credentials
and Git history. Exact experimental replay requires the separately retained
archive; the code-only ZIP does not contain those inputs.
The GitHub repository is private, so archive access requires authorization.

The experimental source snapshot is commit
`3764d8d0fb37690cad6603ba9bd965f3253ac5c0`.
Subsequent submission cleanup must preserve the experiment implementations
and archived artifacts.

## Historical documentation

`README-history.md` preserves the earlier collection and review documentation
verbatim. Its dated readiness statements describe historical snapshots.
Current experiment scope and limitations are documented above and in the
experiment handoff.
