# Final-test request collection

## Status

Template only. The proposed goal is 300 requests, 100 per condition,
subject to team agreement. No test families or requests are assigned here.

## Before collection

Agree on test families and keep every related version out of source and
target training. Use development families for model selection.

Give writers the selected catalog ID, artist, title and version.
Do not show training requests, synthetic request templates, model predictions
or retrieval rankings while they write final-test requests.

## Writing requests

Write natural requests independently rather than copying existing examples.
Use these exact condition names:

- EN_cmd_EN_title: English command, English title.
- EN_cmd_ES_title: English command, Spanish title.
- ES_cmd_ES_title: Spanish command, Spanish title.

Use unique example IDs and identify the writer. Preserve the original text,
including punctuation, accents and mistakes. Do not manufacture ASR errors.
These are human-written text requests, not recorded speech or real ASR output.

The intended_song_id records the writer's intent; it is not exhaustive gold.
Do not pad counts by duplicating requests or mechanically changing templates.
Track distinct song families as well as request counts.

## Independent review

Have the other teammate review each request against the frozen catalog.
Record all acceptable IDs, version ambiguity and family membership in a
separate adjudication ledger. Leave unresolved cases pending.

Keep original wording and review changes traceable. Approve test roles only
after checking every accepted alternative for family leakage.

## Evaluation

Keep test gold with the evaluator. Supply ID/text-only prompts for prediction.
Freeze the reviewed test set before scoring. Do not use test results to tune
models, thresholds or prompts; use development data for those choices.
