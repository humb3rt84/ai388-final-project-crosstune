# 50 candidate requests for Spanish-title adaptation

Start with the [25 pairs](pares-para-revision.csv). Each row has one
Spanish-framed request and one English-framed request for the same
Spanish-title song. The [50 individual requests](solicitudes-candidatas.jsonl)
preserve the submitted wording. They are candidates, **not approved training
data**. No development or test examples are included or reassigned.

## What to review

For each pair, check that both requests identify the intended song, that their
language tags fit, and whether other recordings or versions would also answer
the request. Please refer to a row by `lote` (batch) and `numero_en_lote`
(number within the batch) when commenting. The decision column is blank at intake.

Three pairs in batch **02** raise specific questions:

| Row | Song | Review question |
| --- | --- | --- |
| 05 | MI EX TENÍA RAZÓN | “Ponme” asks to play the song; “Queue up” asks to add it to the queue. Is that difference acceptable for a paired retrieval request? |
| 11 | ¿Quién tú eres? | Should “Dale play a” count as Spanish-framed despite the borrowed word “play”? |
| 21 | Maleta de sueños | Both requests ask to find the song, not to play it. Does search alone qualify? |

## Source and catalog

Humberto submitted six requests in batch 01 and 44 in batch 02 following a
song list and language instructions. [Provenance and file hashes](procedencia.json)
link to the intake records. Batch 02 records what was submitted; it does not
make a separate claim about how the wording was drafted outside the chat.

All 25 intended IDs are in the [800-recording proposal from #14](../../reports/propuesta-800-listenbrainz-2026-11-22/popularidad_800_sin_vacios.csv).
The 22 batch-02 IDs are also in the original catalog. The three batch-01 IDs
for *5 pa' las 12*, *Años luz* and *Es tarde* are not. The proposal is a
review reference, not an adopted benchmark.

`intended_song_id` identifies the prompted recording; it is not an exhaustive
list of acceptable answers. The older field `accepted_song_ids` in the batch-01
source has that same provisional meaning. No intended ID repeats an existing
Spanish- or English-pilot target ID, but different IDs can refer to versions
of the same song. Before training, agree on acceptable answers,
keep each pair and its song family in one split, and record the role-specific
approval required by the [adaptation protocol](../../docs/few-shot-adaptation.md).

To verify the intake from the repository root:

```sh
python -m unittest discover -s tests -p 'test_target_request_candidates.py'
```
