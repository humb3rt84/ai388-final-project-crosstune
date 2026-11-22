# Recording popularity, before retrieval evaluation

Use [popularity.csv](../data/listenbrainz-popularity-v1/popularity.csv) as a
**left join on `song_id`**, not as a replacement retrieval catalog. It has one
row per artist–title ID, including unknown counts. The primary quantity is
`total_user_count`: the number of distinct ListenBrainz users reported for
one recording. `total_listen_count` counts plays instead; it is not a fallback
for a missing listener count. Counting each listener once reduces the influence
of repeat plays. Neither measure is a model score.

## Measured snapshot: 2026-11-22 UTC

The grouping procedure was committed in `a1b386b` before the full collection.
Eight anonymous POSTs of 100 IDs each returned HTTP 200, with 100 distinct
recording rows per batch, from 20:00:53 to 20:01:00 UTC. All 800 IDs were
returned. **Returning an ID did not guarantee a count.**

| Population | Listener count present | Low | High | Missing | Unclassified |
| --- | ---: | ---: | ---: | ---: | ---: |
| Frozen catalog (800) | 548/800 (68.5%) | 129 | 129 | 252 | 290 |
| Grouping pool (328) | 258/328 (78.7%) | 129 | 129 | 70 | 0 |

The two middle pool values were 197 and 199 listeners, giving a cutoff of
**198**; no recording tied at the cutoff. Elsewhere in the observed pool, 82
rows shared their count with another row (210 distinct values among 258 rows).
All 252 missing catalog rows had two explicit nulls, not zero, and no count
of zero was returned. All 290 catalog rows marked `unclassified` had counts
but were outside the predefined pool. Ninety-three of the missing anchors
had multiple candidate recordings; this is not evidence that all versions
are unlistened-to.

Only 16/20 primary artists have observed pool recordings on both sides of the
cutoff. All six observed Adele anchors were high (six of eight eligible had
counts); Sebastián Yatra had 18 low and two high (20 of 21 had counts). The
complete per-artist denominators are in `summary.json`. This imbalance limits
within-artist comparisons even before any held-out requests are selected.

## Frozen population and rule (v1)

1. Start with all 800 rows of [`collection-v1/catalog_candidates.csv`](../data/collection-v1/catalog_candidates.csv)
   at `2c692aeaafaf9f984fab64aa0456d9338eb57fc9`. Use the recording MBID
   in each row's existing `metadata_source_url`, after checking it against
   `recording_candidates_json`. Do **not** pick the first array entry, search by
   title, prefer the most listened-to edition, or add listeners across versions.
   A user may have listened to multiple versions. Of 800 pairs, 198 list more
   than one candidate. This measures an **anchor recording**, not all listens
   for the work or proof that an exact edition is the intended answer.
2. Predefine the grouping pool by membership in
   [`curation-v2/research_candidates.csv`](../data/curation-v2/research_candidates.csv)
   at the same commit: 328 exact-corroborated metadata candidates with proposed
   EN/ES title labels. These are **not** 328 human-approved test songs. The
   pipeline pins the exact bytes of both CSVs by SHA-256 before any POST. It
   does not read requests, sheet edits, later reviews, splits or predictions.
3. Fit one pooled median on the **non-null listener counts** of those candidates,
   one vote per artist–title ID, including any integer zero. For an even number
   of values use the mean of the two middle values. A count strictly below is
   `low`; strictly above is `high`. Exact median ties remain `unclassified`:
   equal counts are never split using IDs. A returned count outside the pool is
   `unclassified`; an absent listener count is `missing` regardless of pool.
   No observed pool yields no threshold and no high/low comparison.

Use the frozen `popularity_group` labels unchanged across methods, language
conditions and query subsets. Do not refit on accepted answers, switch measures
after seeing results, or infer which of several accepted songs the user meant.
A request whose accepted IDs span different groups is not a fifth song group;
the evaluator must handle that case separately. A song ID absent from this
sidecar indicates a join/version error, not a returned null. A changed catalog
or pool requires a separately named freeze before scoring.

## What is in the files?

| CSV field | Meaning |
| --- | --- |
| `song_id`, `recording_mbid`, `n_recording_candidates` | Original join ID, exact recording queried, number of listed recording alternatives **including** the anchor. |
| `in_grouping_pool` | `1` for one of the 328 candidates; `0` otherwise. Not an approval or train/test assignment. |
| `source_url`, `retrieved_at_utc`, `response_sha256` | Endpoint, original time the client received the batch, SHA-256 of its HTTP entity bytes before JSON decoding. These do not change on cache replay. |
| `total_user_count`, `total_listen_count` | Nullable integers. Empty cell = unavailable; literal `0` = the API actually returned zero. |
| `source_status` | `returned_counts` (both present), `partial_counts` (one present), `returned_null` (both explicitly null), `not_returned` (ID omitted from a valid 200 list), or `no_recording_mbid` (no anchor, no request). |
| `popularity_group`, `grouping_reason` | `low`/`below_median`, `high`/`above_median`, `unclassified`/`median_tie` or `outside_pool`, `missing`/`no_listener_count`. |

[summary.json](../data/listenbrainz-popularity-v1/summary.json) contains the
input/output hashes, sorted-batch request/response hashes, UTC times, cutoff,
coverage denominators, tie counts and a breakdown by catalog primary artist.
The recording endpoint does not date the underlying aggregation window:
`retrieved_at_utc` is a retrieval time, not a listen date.

## Reproduction and failures

Run from the repository root with Python 3.10+ (standard library only).

```bash
# No network or private cache needed. Recompute the join, median, labels,
# per-artist numbers, batch identities and CSV hash against the published data.
python3 scripts/listenbrainz_popularity.py verify

# Live collection; use NEW output and cache paths for a new vintage.
python3 scripts/listenbrainz_popularity.py collect \
  --cache data/cache/listenbrainz-new.sqlite3 --out data/listenbrainz-new

# Byte-identical replay of that run, with no clock or network dependency.
python3 scripts/listenbrainz_popularity.py collect --offline \
  --cache data/cache/listenbrainz-new.sqlite3 --out data/listenbrainz-replay
diff -ru data/listenbrainz-new data/listenbrainz-replay
python3 -m unittest discover -s tests -p 'test_listenbrainz_popularity.py' -v
```

`verify` checks internal reproducibility, not a third-party signature. Only a
collector with the private cache can verify the raw response hashes directly.
A new live collection may legitimately return different counts. The collection
above used Python 3.13.13, `--out data/listenbrainz-popularity-v1` and
`--cache data/cache/listenbrainz-popularity-v1.sqlite3`. Replaying those cached
responses with `--offline` reproduced both published files byte for byte. CSV
SHA-256: `1b1e6c1c6a39abc01405f067897305b195ff868b7a12ad46350c072a521f0248`.

The [recording popularity API](https://listenbrainz.readthedocs.io/en/latest/users/api/popularity.html#post--1-popularity-recording)
accepts `POST https://api.listenbrainz.org/1/popularity/recording` with a JSON
object containing only `recording_mbids`. Missing recordings are documented to
return null counts. We join responses by MBID, not position. The public endpoint
accepted an unauthenticated one-recording probe on 2026-11-22 at 19:55:59 UTC
(HTTP 200, `X-RateLimit-Limit: 30`, `Remaining: 29`, `Reset-In: 1`).

The client sends a project/version/contact [User-Agent](https://listenbrainz.readthedocs.io/en/latest/users/api/index.html#user-agent),
uses verified HTTPS without redirects and issues serial batches of 100 **public
recording MBIDs only**. No artist names/IDs, internal song IDs, titles, request
text, tokens or reviewer information leave the machine for this lookup. Attempts
start at least 1.1 seconds apart. On exhaustion the client honors
[rate reset headers](https://listenbrainz.readthedocs.io/en/latest/users/api/index.html#rate-limiting)
and `Retry-After`; transient failures get up to four attempts with exponential
backoff. A wait over 120 seconds stops the run rather than shortening the wait.
Do not run multiple collectors concurrently from the same IP.

Validated batches are committed to a local SQLite cache keyed by endpoint and
exact request-body SHA-256. Interrupted runs resume using the same cache.
Invalid responses, unexpected/duplicate IDs, cache corruption, offline misses
and terminal network errors stop the build; none is exported as zero or as a
successful absence. Start with an unused output directory. Offline tests use
fictional responses and do not contact any service.

## Interpretation, alternatives and rights

* ListenBrainz users self-select, and their past listens, imports and catalog
  mappings need not represent the listening population, language community or
  training corpus of any model. An obscure edit of a well-known song can have
  few listeners. Missing means unknown, not unpopular. Report the missing and
  unclassified denominators alongside any later comparison.
* The catalog sampled recordings for 20 seed artists rather than sampling
  uniformly from listeners or songs. Pool sizes, coverage and high/low balance
  can differ by artist; the pooled median does not control for artist, language,
  release age, family size or version. Do not interpret differences as causal
  effects of popularity or as proof of model familiarity.
* Network fallback: [dated ListenBrainz dumps](https://listenbrainz.readthedocs.io/en/latest/users/listenbrainz-dumps.html)
  contain listening statistics. A local reconstruction would need its own dump
  date, mapping version and validation against the API. A dump is not a second
  audience and cannot be presumed to fill missing recordings.
  [Last.fm `track.getInfo`](https://www.last.fm/api/show/track.getInfo) accepts
  an MBID and requires an API key; [its terms](https://www.last.fm/api/tos)
  ask researchers to contact Last.fm before use and restrict reuse. It was
  investigated, **not queried**. Any future approved analysis must have its
  own coverage, proxy and thresholds; no values from another service are mixed in.
* Source attribution: ListenBrainz / MetaBrainz Foundation (aggregate counts);
  MusicBrainz contributors (core recording IDs and primary-artist metadata).
  [MetaBrainz lists the underlying ListenBrainz dataset under CC0](https://metabrainz.org/datasets/postgres-dumps#listenbrainz);
  [MusicBrainz distinguishes core and supplementary licenses](https://musicbrainz.org/doc/About/Data_License).
  This sidecar exports counts, IDs and project-derived classifications, not user
  histories, Apple fields/evidence, art, lyrics or audio. The cache is private
  and must not be staged. Source licenses do not relicense the mixed-source
  catalog, human annotations or coursework. Keep the repository private, review
  rights before external release, and do not include datasets in the Canvas ZIP.
