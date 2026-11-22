# Alternative 800-recording popularity proposal

This is a **proposal for review**, not an approved replacement catalog or a
ready-to-score benchmark. The existing catalog, pilot requests, annotations,
splits and #10 popularity snapshot remain unchanged.

[The proposed table](../reports/propuesta-800-listenbrainz-2026-11-22/popularidad_800_sin_vacios.csv)
has 800 distinct song IDs, each with a nonempty `popularity` integer. This is
the ListenBrainz `total_user_count` for the listed recording MBID: distinct
users, not plays and not a measure of model familiarity. The values were
collected on 2026-11-22; a source-reported zero would remain zero. The table
contains 548 original catalog entries with measured counts and 252 different
recordings proposed in place of original entries without counts. Each
replacement has its own song ID and count. The proposal preserves 40 entries
per artist across 20 artists.

The [replacement ledger](../reports/propuesta-800-listenbrainz-2026-11-22/sustituciones.csv)
maps removed IDs to proposed IDs and marks every replacement pending review.
The [recheck log](../reports/propuesta-800-listenbrainz-2026-11-22/reconsulta.csv)
records the second lookup for the 252 missing original recordings. The
[summary](../reports/propuesta-800-listenbrainz-2026-11-22/resumen.json)
and [manifest](../reports/propuesta-800-listenbrainz-2026-11-22/manifest.json)
record counts, collection details, source-response hashes and file hashes.

The selection uses same-first-credited-artist candidates from the original
archived MusicBrainz identity pages, in deterministic hash order, with the
prespecified Callaíta recording as an exception. Numeric counts come from the
ListenBrainz recording endpoint. Choosing only recordings with counts introduces
selection bias; a count does not establish song eligibility or identity.
The private response and metadata caches and the original local generation
script are not included. The author verified the snapshot against those caches
locally; the repository tests verify published bytes and internal relationships,
not independent authenticity of the underlying API responses.

## Human review required

Fifteen removed IDs overlap with manual work recorded in the local and tracked
review packets. Three are pilot targets: **Water Under The Bridge**, **Into You**
and **Halley's Comet**. Their existing requests still point to the original
IDs, which are absent from this alternative. Do not silently redirect them.

The [15-item review queue](../reports/propuesta-800-listenbrainz-2026-11-22/manual-review-queue.csv)
lists the corresponding proposed replacements, with blank decision fields.
Three of the original review records used to identify the queue are from a
local Spanish review packet not included in this repository. A queue entry is
not a vote; do not transfer the original song's language, identity, version,
approval or role to its replacement. All 252 proposed replacements need
appropriate review, not only these 15. Some entries may be unsuitable, including
an instrumental and a live-video recording in the 15-item queue.

Humberto's subsequent decisions are recorded separately in
[manual-review-humberto.csv](../reports/propuesta-800-listenbrainz-2026-11-22/manual-review-humberto.csv).
They record his statements made during the assistant-guided chat, not an
independently verified source check or an Ashka review. The original blank
queue remains intact. These decisions do not revise pilot requests or splits.
The `en_es` title-language value records the reviewer's judgment that a title
is valid in both English and Spanish; a later single-language assignment is
not implied. Title language is not vocal language.

The new table does **not** contain high/low groups. The threshold and groups
from #10 are tied to the old candidate pool and must not be copied to the
alternative. Agree on and freeze a grouping method separately before analysis.

```sh
python3 -m unittest discover -s tests -p 'test_complete_popularity_snapshot.py' -v
```
