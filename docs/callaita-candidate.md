# Proposed addition, not a benchmark row: Callaíta

**Disposition: `proposed_unreviewed`.** On 2026-11-22, the normalized
artist/title lookup (`Bad Bunny`, `Callaíta`, case/accent insensitive) found
no matching row in the 800-row collection at `2c692ae`. Consequently the
motivating request is not presently an in-catalog evaluation example.

| Field | Source-reported value |
| --- | --- |
| Recording | [Callaíta](https://musicbrainz.org/recording/3f288b3a-3270-4984-9638-201c4d6754d3) |
| Recording MBID, **not** a CrossTune `song_id` | `3f288b3a-3270-4984-9638-201c4d6754d3` |
| Credit in both sources | Bad Bunny & Tainy |
| Release chosen for corroboration | [Rimas 2019-05-31 single](https://musicbrainz.org/release/30acbd79-4142-4169-8f61-9bd787c0a9dc), barcode `193483903545`, track 1 |
| Apple Music | [Callaíta – Single, track 1465503235](https://music.apple.com/us/song/1465503235), collection `1465503234`, released 2019-05-31 |
| Recorded durations | MusicBrainz **recording** 250649 ms; Apple track 250534 ms |

Machine check, 2026-11-22: [MusicBrainz release with recording and artist credits](https://musicbrainz.org/ws/2/release/30acbd79-4142-4169-8f61-9bd787c0a9dc?fmt=json&inc=recordings%2Bartist-credits%2Burl-rels)
and [Apple lookup by track ID](https://itunes.apple.com/lookup?id=1465503235&country=us).
The release track title in MusicBrainz is unaccented `Callaita`; the linked
recording and Apple title are `Callaíta`. Release, track and recording IDs are
different entities. Matching credits, single, track and times support a
**candidate association**, not audio verification. No lyrics, audio, artwork or
bulk provider responses are included.

If both reviewers choose this version, create a **new versioned** catalog
through the normal collection/review process; retain both artist credits and
adjudicate related releases and the family. This proposal supplies neither
an internal ID, a human language/identity vote, a split, nor final-test gold.
Never add the song only for one method, or use the known motivating examples
as independent test requests.
