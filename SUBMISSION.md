# CrossTune code submission

Authors: Ashka Pandya and Humberto Arias

## Run the packaged tests

Use Python 3.11 or newer, from the extracted code directory:

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The code-only package contains 62 self-contained tests for retrieval,
evaluation safeguards, adaptation export, head fitting/prediction,
mocked multilingual inference, and post hoc statistical/replay helpers.
They need no project dataset, API credentials or model download.

The complete repository passed 200 tests before submission cleanup.
Its additional tests remain in GitHub; they are not all included in this
smaller package. Packaged tests are not benchmark evaluation.

## Package contents

`submission-files.txt` lists the exact source files to include.
It covers the implementation modules, selected tests, configuration,
dependency records, historical pilot source and documentation.

`config/artists.csv` is the collection seed configuration, not the
795-recording retrieval dataset. No training or evaluation datasets,
prediction files, checkpoints, downloaded model weights, caches,
credentials or Git history are included.

The historical pilot driver requires the separately retained full archive
and Git history for replay. Including its source here does not make that
replay self-contained.

## Reproduce the paper

Read README.md for the experimental scope, entry points and archive link.
Exact paper reproduction requires the separately retained experimental
inputs and saved ranks. The private repository requires authorized access.

MiniLM stayed frozen. Only ranking-head weights were fitted.
The +50 runs use three orders of the same 50 target requests.
Encoder fine-tuning and +200-label adaptation were not run.

The optional MiniLM installation requirements record archived versions;
a fresh GPU installation has not been validated by this packaging step.
