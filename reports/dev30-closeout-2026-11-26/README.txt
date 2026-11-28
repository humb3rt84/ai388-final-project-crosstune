CrossTune | Table 2 | 30-request development pilot

These are the preliminary English-source lexical head and its +20 continuation,
not the four-feature head or +50 continuation on the 296-request test.

What to open
  results/synthetic-training.csv   The 68 actual labeled training requests.
    EN_cmd_EN_title: 48 source requests over 24 English-title recordings.
    EN_cmd_ES_title and ES_cmd_ES_title: 10 each, over the same 10 Spanish
    titles. All 20 target requests were used in each continuation.
  inputs/training-candidates.json  Both stages' 34-candidate training pool.
    This is an export from pinned metadata; its bytes match training_roster_hash
    in results/models.json. The 795-recording catalog was used for inference.
  inputs/catalog.csv and inputs/dev-prompts.jsonl   Original evaluation inputs.
  results/models.json             Feature definitions, weights and counts.
  results/EN-head-predictions.jsonl                English-source head.
  results/EN+20-s{13,37,73}-predictions.jsonl      Three training orders.
    Each line has an example_id and all 795 recording IDs, in ranked order.
  results/per-request.csv         Original targets, first result and target rank.
  results/metrics.csv             Counts by method and language condition.
  results/run.json                Historical SHA-256 manifest.

The four JSONL files are copies of the saved local outputs, not substitutes
generated for this package. The +20 passes left the weights at [1, 0.75, 0.5]
and the complete rankings unchanged. All four files have SHA-256
300e21ada635a3b6f55f89ffb6c51673e17063790e2fd0b9b5eba9ac3ed2431b.
A fresh replay also matched all nine output hashes in results/run.json.

Code and replay
  closeout.py and protocol.json are the original pilot driver and protocol.
  engine/ contains the original implementation files that the driver loads
  from Git commit 65f1223fb778d6e23ca145a7f423fedfcaedc289.
  The pilot evidence and manifest are on results/dev30-and-synthetic-closeout
  at commit ccbc34e1efb2d5552d75ef09a111bde4bd57529f.

To replay the historical driver, use Python 3.11+, a full-history CrossTune
clone, and the original dev GPU packet (predictions.jsonl and manifest.json):

  python3 -B closeout.py --repo /path/to/CrossTune --gpu /path/to/dev-gpu-files --out replay

The output directory must not already exist. The driver validates the GPU
packet for the separate MiniLM comparator; neither lexical head uses it as a
feature. To check the saved head rankings without rerunning anything, from
the extracted directory run:

  shasum -a 256 results/*-predictions.jsonl
