# Multilingual retrieval producer

Run from the repository root with NumPy, PyTorch, Transformers, and
Sentence Transformers installed. The prediction manifest records the
resolved library versions.

The initial pretrained baseline uses
`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` at revision
`e8f8c211226b894fcb81acc59f3b34ba3efd5f42`.
Encoding settings are in `configs/multilingual_minilm.json`.

Supply a catalog CSV with unique `song_id`, `title`, and `primary_artist`
columns. Supply a JSONL prompt file containing exactly `example_id` and
`query_text` per record. Each example ID must be unique.

Run GPU inference with:

    python -m scripts.multilingual_retrieval \
      --catalog PATH_TO_CATALOG.csv \
      --queries PATH_TO_PROMPTS.jsonl \
      --config configs/multilingual_minilm.json \
      --device cuda \
      --out PATH_TO_NEW_OUTPUT_DIRECTORY

Use `--device cpu` for CPU inference. Model weights download on first use.
The output directory must be new.

Candidate text is `title by primary_artist`. Submitted query text is
preserved. Encoding uses the pinned model's pooling, a maximum sequence
length of 128, float32 weights, and unit-normalized embeddings. Rankings
use descending dot-product similarity and ascending song ID for ties.
Every prompt receives a ranking of the entire catalog.

The output contains `predictions.jsonl` and `manifest.json`. Prediction rows
contain only `example_id` and `ranked_song_ids`. The manifest binds the
catalog bytes, exact prompt strings, prediction bytes, and producer
configuration. The configuration includes the model revision, library
versions, execution device, encoding settings, and producer source hash.

Use this bundle as PR #11's `--base-ranks` input for the corresponding
partition. Keep the same configuration and candidate catalog across
source training, target adaptation, and evaluation. Each partition has
its own prompt and prediction fingerprints. Device or dependency changes
produce a different configuration fingerprint.

PR #8's analysis interface consumes the same prediction bundle format.
Evaluation roles and reviewed gold are supplied separately to the scorer.

The automated tests use fictional embeddings and a mocked model.
A separate T4 smoke check exercised real encoding on three fictional
candidates and prompts, and the generated bundle was accepted by #11.
Scientific retrieval results require the agreed experimental inputs.
