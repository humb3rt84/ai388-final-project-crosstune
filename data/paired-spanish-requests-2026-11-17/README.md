# Paired Spanish-title request pilot

**Status: ready for partner cross-review, not approved for scoring or declared
a frozen final test set.**

This is the request-writing deliverable discussed with Ashka: ten existing
Spanish-title songs, with one English-framed and one Spanish-framed request
per song. It is separate from the earlier work reviewing catalog metadata.

## Files and exact runner format

- [requests.jsonl](requests.jsonl): **20 requests, one JSON object per line**.
- [catalog_selection.csv](catalog_selection.csv): ten original song IDs, titles,
  artists, suggested song-family groups and source links.
- [selection_review.csv](selection_review.csv): the ten matching rows from
  Humberto's 2026-11-15 Spanish-title review, copied unchanged.
- [authoring_provenance.json](authoring_provenance.json): original human
  submissions, the user-authored revision, and approved copyedit explanations.

Only `requests.jsonl` is input for the request runner. Every record has exactly:

1. `example_id`: unique across these twenty requests.
2. `query_text`: the final human-authored request text.
3. `accepted_song_ids`: a one-element list containing the original catalog ID.
4. `condition`: `EN_cmd_ES_title` or `ES_cmd_ES_title`.

The `_en` and `_es` examples with the same numbered prefix form a pair. They
have the same singleton `accepted_song_ids` value. Counts are 10 requests per
condition, 10 songs and 9 artists.

## Selection and authorship

The songs were selected from Humberto's prior twenty-entry guided Spanish-title
review. All selected rows had an explicit confirmation and no recorded
`source_caution` in that review sheet. [selection_review.csv](selection_review.csv)
contains those ten rows unchanged, each with `title_language=es`,
`review_status=approved` and `version_status=confirmed`. The other ten reviewed
songs are not part of this packet. The shared `catalog_review.csv` was not
updated here and still lists these songs as pending. [catalog_selection.csv](catalog_selection.csv)
includes the ten selected IDs, canonical metadata and both source links, and
the IDs belong to the existing [catalog](../collection-v1/catalog_candidates.csv).
No other catalog row has the same title as a selected song, ignoring case and
accents. The original IDs and metadata were not rewritten. This selection
criterion is not proof of infallible recording identity or population
representativeness.

Humberto wrote the requests in two guided forms. The assistant supplied song
names and formatting instructions, not a batch of generated utterances to be
misrepresented as human-authored. The user then explicitly approved limited
edits: two English artist connectors, Natalia Lafourcade's surname, the swapped
English/Spanish Soltera fields, `del` to `el` in the Spanish Devuelveme title,
and, on 2026-11-18, adding `Play` to the English Rosalia request because it had
no English command verb. The user also rewrote one Spanish request to match an
English availability question. Seven final records differ from their first field
submission; all originals and the intermediate replies are preserved in the
provenance file.

This is **human-authored with assistant guidance and approved copyediting**,
not blind or unaided annotation. Some casing and omitted diacritics are retained
from the user's wording: for example `Como mirarte`, `Rosalia`, and `Dejalos`.
The original trailing space in example `harias_es_20261117_10_en` is retained.
These are not claimed to be real ASR errors or recordings of spontaneous speech.
The Spanish entity titles are not translated into English.

## Before scoring

1. Cross-review each pair for the intended song, language condition and matching
   information. The partner review is not yet recorded; no independent
   Spanish-language review is claimed.
2. Confirm every accepted ID against the **same complete candidate catalog**
   used by the English-title set and every model. The selection CSV is not a
   substitute for that full retrieval catalog.
3. Decide and freeze the split role. If these are final test requests, hold out
   all ten song families from supervised training/adaptation queries, while
   retaining their metadata in the searchable catalog. The group IDs remain
   suggestions requiring review; train/dev/test disjointness is not established
   by this handoff.
4. If these examples are used to tune thresholds, prompts, models or data
   generation, label them development/pilot data rather than later presenting
   them as an untouched final test.

Most requests explicitly contain the title and artist. Strong lexical scores
would therefore not establish cross-lingual understanding or adaptation benefit.
This small paired pilot is useful for an initial evaluation pass, not sufficient
by itself for the complete research study.

## Checks performed

SQLite JSON functions validated the serialized request records: 20 valid JSON
objects, 20 unique example IDs, exactly four keys per object, nonempty string
queries, singleton string-ID arrays, 10 entries per condition, and exactly one
English/Spanish pair sharing one accepted ID for each song. A separate
case/diacritic-insensitive text-presence check found the intended title and artist
in all twenty requests; it did not alter the stored text or replace semantic
review. On 2026-11-18 these checks were repeated with the Rosalia edit, together
with a check that every accepted ID matches a row in `selection_review.csv`.

No ranking scores have been generated. No popularity/familiarity values were
invented. The command-line evaluator and repository test suite have not been
run for this handoff; command execution was unavailable when it was prepared.
Sharing this packet does not change its pending cross-review or split status.
