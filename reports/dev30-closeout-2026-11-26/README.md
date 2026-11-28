# CrossTune: results from the 30-request development pilot

This is the retrospective November 26 pilot, **not** the 296-request synthetic test or the later +50 experiment. All methods searched the same 795 candidates. The 30 requests point to 20 writer-listed recording IDs, ten requests per condition. The scoring rule was fixed after blind agreement was known; no answer was changed after scoring. The singleton ID is not a judgment about every version a listener might accept.

| Method | Target first / 30 | Target within five / 30 |
|---|---:|---:|
| Exact | 24 | 24 |
| Fuzzy (threshold 0.75) | 30 | 30 |
| Frozen MiniLM | 22 | 25 |
| Lexical head, 48 synthetic English requests | 30 | 30 |
| Same lexical head, +20 synthetic requests | 30 | 30 |

All eight MiniLM first-choice misses retained the intended primary artist. Folding accents in the original exact ranker recovered all six of its abstentions. This diagnostic is post-hoc. The pilot head has **three lexical features and no MiniLM rank feature**. Its 48 source prompts are **not** the 48 source examples used in the later test experiment. Here the +20 prompts were generated; no +50 or +200 data were used.

## Evidence and replay

- [Protocol](protocol.json), [blind agreement counts](blind-agreement.csv) (not accuracy), [condition metrics](results/metrics.csv), [paired frames](results/paired-frames.csv) and [per-request ranks](results/per-request.csv).
- [Training roster and generated prompts](results/synthetic-training.csv), [head weights and recipe](results/models.json), [run and output hashes](results/run.json), and [accent diagnostic](accent-ablation.csv).
- [Ashka's original GPU files](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/24#issuecomment-7205246234) and [the working catalog](../working-catalog-2026-11-25/README.md). Extract the two returned files into one directory. Do not use the GPU *input* ZIP as the prediction bundle.

From a full-history clone, using Python 3.11+ and Git:

```sh
P=reports/dev30-closeout-2026-11-26
R=$(mktemp -d)
python -B "$P/closeout.py" --repo . --gpu /path/to/returned-gpu-files --out "$R/results"
python -B "$P/accent_check.py" --repo . --results "$R/results" --out "$R/accent.csv"
diff "$P/results/metrics.csv" "$R/results/metrics.csv"
diff "$P/results/per-request.csv" "$R/results/per-request.csv"
diff "$P/accent-ablation.csv" "$R/accent.csv"
```

The four complete head ranking files were byte-identical; they are recreated by replay rather than duplicated in Git. Their SHA-256 values are in the run manifest. It records the original Python version; compare data outputs rather than expecting the whole manifest to match across interpreter versions.

## The subsequent synthetic test

Use [the experiment handoff](../synthetic-evaluation-v1/HANDOFF.md) for the later 48-source / 50-target / 30-dev / 296-test study. It trains a **four-feature** linear head over lexical evidence and unchanged MiniLM rankings. The 50 labels are the same in all three orders; they improve mean Top-1 by 4.3 points (EN/ES) and 5.7 points (ES/ES), not mean Hit@5.

From the repository root, `python scripts/verify_synthetic_closeout.py` independently rescores all nine archived ranking files and checks the published counts and between-order sample SDs. Its [output](../synthetic-evaluation-v1/verified-set-recall.csv) also gives mean set Recall@5. This differs from Hit@5 for the English-title lexical baselines because three requests have two accepted IDs. No encoder was fine-tuned, no +200 arm was run, and neither study establishes performance on independently collected human test requests.
