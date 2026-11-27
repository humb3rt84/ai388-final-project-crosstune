# Run MiniLM on the 30 CrossTune development requests

[Download the GPU packet](./CrossTune-dev30-for-Ashka.zip) using GitHub's **Download raw file** button. You do not need to clone the repository or wait for this PR to merge.

The goal is to rank the same 795 recordings for each request so we can compare MiniLM with exact and fuzzy matching. There are 10 requests in each condition: English command with English title, English command with Spanish title, and Spanish command with Spanish title. The packet contains request IDs and text, but no answer key.

## Run on the GPU

Use the same CUDA-enabled Python environment that ran the MiniLM smoke test. From the directory containing the downloaded ZIP, run:

```bash
python -m zipfile -e CrossTune-dev30-for-Ashka.zip .
cd CrossTune-dev30
python run_dev.py --check-only
python run_dev.py --out ../dev30-minilm-output
python run_dev.py --check-output ../dev30-minilm-output
```

The first check verifies the inputs without loading the model. The inference command uses CUDA by default and requires a **new** output directory. For a rerun, choose a new directory name in both commands. Leave the bundled catalog, prompts, and model configuration unchanged.

## What to return

After the output check passes, send Humberto only these two files from `dev30-minilm-output/`:

- `predictions.jsonl`: one ranking per request, with all 795 recording IDs in each ranking.
- `manifest.json`: identifies the inputs, model configuration, and predictions for this run.

These are development rankings, not accuracy scores. No training or final-test evaluation is part of this run.

ZIP SHA-256: `47e4b9a593319d82303c041708d5f82c461069b1afeb6323f85e9325b6f3a168`
