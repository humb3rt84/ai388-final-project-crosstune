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
The original [generator](../scripts/propose_complete_popularity.py) is included;
the private response and metadata caches are not. The repository tests verify
published bytes and internal relationships, not independent authenticity of
the underlying API responses.

## Reproducing the original proposal

The original generator is preserved byte-for-byte, and its SHA-256 is recorded
as `script_sha256` in the proposal manifest. It requires the following inputs:

* The tracked collection manifest and catalog: `data/collection-v1/manifest.json`
  (SHA-256 `443c438731cb4331d447e40211025af8cc6e7064cbd8215920f33fc590407ac9`)
  and `catalog_candidates.csv` (SHA-256 in the proposal manifest). The collection
  manifest identifies the sampled MusicBrainz page URLs, artists, offsets,
  retrieval times and response hashes. `resumen.json` records the receipts used
  for each artist. These archived page responses must be supplied separately.
* The tracked frozen `data/listenbrainz-popularity-v1` snapshot and
  `data/curation-v2/research_candidates.csv`, checked by the existing verifier.
  Supply the archived ListenBrainz caches
  `lb-exact-missing-recheck-20261122-2126.sqlite3` and
  `complete-proposal-v1-candidates.sqlite3` separately.
* The original `reports/popularity-design-2026-11-22` support bundle, whose
  manifest SHA-256 is `bd19c7a59e04a1a21037a246114393647900d9e1aa55142abb0e483775d3e44c`,
  and `reports/listenbrainz-callaita-2026-11-22`, whose manifest SHA-256 is
  `a88978ce14bca260ad448e36fefeea3cdfe2f6ba25c1b062eb1bc35d806b552e`.
  These separate local bundles are not included. The generator verifies their
  contents against their manifests; the first supplies pilot target IDs and the
  second supplies the Callaíta identity.

In a separate checkout, place those two complete support bundles at the
specified report paths and supply the two cache directories:

```sh
python3 scripts/propose_complete_popularity.py --offline \
  --cache /path/to/listenbrainz-cache \
  --metadata-cache /path/to/archived-musicbrainz-pages \
  --out /path/to/new-proposal
python3 scripts/propose_complete_popularity.py --verify \
  --cache /path/to/listenbrainz-cache --out /path/to/new-proposal
```

`--offline` requires the original cached observations, not current live
responses. The generated four core files match this snapshot when the original
inputs are available; the generated manifest has a new creation timestamp and
does not include the two later manual-review files. Those were added after
generation and are hashed by this proposal's current manifest. Without the
external bundles and caches a fresh clone alone cannot reproduce the snapshot.

For each artist, the generator excludes video-flagged records, records whose
first artist credit differs, titles flagged by its non-song filters, original
IDs and recording candidates, and existing family suggestions. Ambiguous
metadata for an MBID is excluded. It orders eligible candidates by
SHA-256 of UTF-8 `CrossTune-local-800-v1|artist_mbid|recording_mbid`, then
MBID; the specified Bad Bunny/Callaíta MBID takes precedence if eligible.
Candidates are accepted only with an observed nonnegative listener count and
unique proposed ID, MBID and family. Vacancies are paired with selections in
old-song-ID order within each artist. A proposed song ID is `CT-` plus the first
24 hex characters of SHA-256 over Python's UTF-8 JSON serialization
(`ensure_ascii=False`) of `[artist_mbid, normalized_title]`; normalization is
NFC, casefolding, and whitespace collapsing. Family suggestions are not
reviewed families and do not establish recording identity.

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
not implied. The current EN/ES pipeline requires a single matching language
for an accepted song and does not accept `en_es` as an experiment language.
Keep this judgment in the review record and exclude the ambiguous entry from
role assignment until both reviewers agree on a single experiment label or
approve a separately tested change to the protocol. Do not duplicate the song
across conditions or roles automatically. Title language is not vocal language.

The new table does **not** contain high/low groups. The threshold and groups
from #10 are tied to the old candidate pool and must not be copied to the
alternative. Agree on and freeze a grouping method separately before analysis.
Before adoption, the team must also agree on eligibility rules and review the
remaining 237 replacements (including potentially spoken, instrumental,
interlude and live/video material), adjudicate version identity and families,
and decide what to do with the three affected pilot requests. No replacement
inherits a request, label, split or approval from a removed song.

```sh
python3 -m unittest discover -s tests -p 'test_complete_popularity_snapshot.py' -v
```
