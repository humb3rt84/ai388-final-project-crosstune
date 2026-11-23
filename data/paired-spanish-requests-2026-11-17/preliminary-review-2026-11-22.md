# Preliminary review of paired Spanish-title pilot requests

Status: **assistant-assisted preliminary review; human confirmation and partner review pending**. This document does not approve any request, assign a split, or authorize training or scoring. Humberto authored the original requests; a further review by him would be an author review, not independent cross-review. Ashka may decide whether and how to review the PR; no approval is assumed.

## Scope and evidence

The existing [requests](requests.jsonl) contain 20 requests for 10 songs, paired by `_en` and `_es`. Each pair lists the same single accepted catalog ID. A manual inspection compared the request texts and IDs with [the selected catalog rows](catalog_selection.csv) and the original full catalog at main commit `6f69dc24f563ce0e541c74b730292c7e634b5300`; each selected ID appears in the full catalog with the stated title and artist. The selection rows link to MusicBrainz and Apple; those external pages were not rechecked for this document. Match-policy alternatives and family assignments are not adjudicated here.

| Pair | Song / artist | Preliminary reading of both requests | Author confirmation |
| --- | --- | --- | --- |
| 01 | A tu merced / Bad Bunny | Both name the selected title and artist; EN and ES frames. | Pending |
| 02 | Ropa cara / Camilo | Both name the selected title and artist; EN and ES frames. | Pending |
| 03 | Cómo mirarte / Sebastián Yatra | Both name the selected title and artist; ES wording `Suena` may warrant an author check. | Pending |
| 04 | Antes de huir / Natalia Lafourcade | Both name the selected title and artist; both ask about availability rather than explicitly asking to play. | Pending |
| 05 | Aunque es de noche / ROSALÍA | Both name the selected title and artist; ES wording `Suena` may warrant an author check. | Pending |
| 06 | Gotas de agua dulce / Juanes | Both name the selected title and artist; EN and ES frames. | Pending |
| 07 | Déjalos que miren / KAROL G | Both name the selected title and artist; EN and ES frames. | Pending |
| 08 | Dime que no / Luis Fonsi | Both name the selected title and artist; `Dale a la rola` is colloquial wording for author review. | Pending |
| 09 | Soltera / Shakira | Both name the selected title and artist; EN and ES frames. | Pending |
| 10 | Devuélveme el corazón / Sebastián Yatra | Both name the selected title and artist; EN and ES frames. | Pending |

Capitalization and missing accents in the original prompts have not been silently edited. The trailing space in pair 10's English request is preserved. These notes are not a claim that the current wording is incorrect; the author should decide what to retain. The existing accepted IDs and English/Spanish condition labels are unchanged.

## Remaining gates

- Obtain and record Humberto's actual decisions for each pair, including any text corrections and their provenance. Do not equate prior title/artist review with a new independent request review.
- Obtain an actual independent review if required by the study; a GitHub PR approval is not automatically a Spanish-language or annotation review. Do not presume Ashka's language proficiency.
- Decide eligible alternatives, reviewed family groups and split roles before approved training or scoring. Keep related requests in the same split and preserve the full candidate catalog. The proposed 800-recording alternative in PR #14 has not been adopted by this document.
- Even if all 20 requests are later approved, they comprise only 10 Spanish-title songs and are not a 50- or 200-example adaptation pool. Most contain both title and artist; scores on these requests would not by themselves establish cross-lingual understanding.

No requests, catalog records, labels, or test data were changed by this note. No model was run and no retrieval results are claimed.
