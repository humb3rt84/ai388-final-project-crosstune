# Independent review handoff: 15 proposed replacements

This handoff supports Ashka's independent review of the proposed catalog in
[#14](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/14). It
does not adopt the catalog or record decisions for her. The proposal and its
original [15-row queue](../reports/propuesta-800-listenbrainz-2026-11-22/manual-review-queue.csv)
are unchanged. The queue's `review_sources` are provenance for the **removed**
entries, not independent evidence about the proposed replacements; three source
records are local and not included in the repository.

## Proposed experiment catalog

We propose using the **specific 800-row alternative in #14** as the candidate
catalog for the experiment, subject to team agreement and the reviews below.
The [complete candidate table](../reports/propuesta-800-listenbrainz-2026-11-22/popularidad_800_sin_vacios.csv)
includes IDs, titles, artists, recording MBIDs, listener counts, row origin and
source-response hashes. Its SHA-256 is
`d19689894b9bb9ab7b972c41c98ce476dfd7ec0010803039888867780030b29a`.
It contains 548 original entries and 252 different proposed recordings, with
800/800 observed ListenBrainz distinct-listener counts. This is a proposed
candidate pool, not 800 verified eligible songs or a final frozen benchmark.
Selecting only entries with observed counts can bias the sample.

Our proposed next steps are:

1. Ashka independently reviews the 15 overlapping replacements, starting with
   the three below; reconcile her decisions with Humberto's afterward.
2. Audit the other 237 replacements and retained candidates under the agreed
   eligibility and identity rules; resolve unsuitable records and `Piano`
   before freezing any final catalog. Changes would create a new version and
   could change 800/800 coverage.
3. If this exact candidate pool is retained, preserve the original three
   English pilot requests unchanged but **exclude them from runs using this
   pool**, because their accepted IDs are absent. Do not assign their labels
   to different songs. New replacement requests, if desired, need new
   authorship and review. All 20 Spanish-pilot accepted IDs and the other
   seven English-pilot accepted IDs appear in this candidate table; that
   presence alone does not establish their eligibility or split.
4. Agree on and freeze a full catalog, reviewed song families, separate
   train/dev/test roles, and popularity grouping before evaluation. Do not
   reuse the old catalog's popularity cutoffs without a new decision.

This proposes a starting point for agreement, not a unilateral decision or
authorization to score; the held-out evaluation remains untouched.

## Start with the three English pilot targets

The proposed recordings below are different songs, not alternate IDs for the
original requests. If the alternative catalog is adopted as proposed, the
original target IDs will not be in its 800 rows. Do not change the existing
request text or accepted IDs automatically.

| Pilot request | Removed target | Proposed replacement | Candidate identity |
| --- | --- | --- | --- |
| [03](../data/english-title-requests-2026-11-22/requests.jsonl) | Water Under The Bridge — Adele (`CT-37578293bea380363f3cca92`) | If It Hadn’t Been for Love (`CT-7da8366c660deb6ab5a17f88`) | [MusicBrainz](https://musicbrainz.org/recording/4f5c4119-7b91-4bb4-b45e-febc22838818) |
| [04](../data/english-title-requests-2026-11-22/requests.jsonl) | Into You — Ariana Grande (`CT-8985322a465b0495932dbc29`) | Just a Little Bit of Your Heart (`CT-fd74eeb382bf2b9f36b090a1`) | [MusicBrainz](https://musicbrainz.org/recording/63c88fde-8b1f-4b3d-baad-5e4763b55af1) |
| [07](../data/english-title-requests-2026-11-22/requests.jsonl) | Halley’s Comet — Billie Eilish (`CT-181a609f966788b892a6b4fe`) | What Was I Made For? (`CT-ce8a3ee4980e74878059fb60`) | [MusicBrainz](https://musicbrainz.org/recording/ea2a183f-5515-4a85-8228-72cf7e1ee90a) |

Original recording and Apple links are in the
[pilot selection](../data/english-title-requests-2026-11-22/catalog_selection.csv).
The MusicBrainz links above point to proposed MBIDs; they have not been
independently checked for this handoff. The source metadata and listener count
do not establish eligibility or title language.

## Review the remaining 12

Each row below links to the proposed recording. Original IDs, counts, and
previous-review provenance are in the blank queue.

| Removed title — artist | Proposed replacement | Candidate identity |
| --- | --- | --- |
| La difícil — Bad Bunny | O - Caro . ) O . (S280F - 011668 remix) | [MusicBrainz](https://musicbrainz.org/recording/f45a67be-a275-4952-9277-a993f768c24d) |
| Easy on Me — Adele | Crazy for You (video of her 2007 Glastonbury debut on the Guardian Live Lounge stage) | [MusicBrainz](https://musicbrainz.org/recording/4710e562-63e0-4768-8500-0ca7b6159d61) |
| Aunque Estes Con Él — Luis Fonsi | Le pido al cielo | [MusicBrainz](https://musicbrainz.org/recording/51b58a03-20e5-42bf-b80e-906d36bf052d) |
| Aunque estés con él — Luis Fonsi | Perfecta (remix) | [MusicBrainz](https://musicbrainz.org/recording/9ff902e5-4028-47d2-ab89-0efca967a0f7) |
| Despacito — Luis Fonsi | Perdóname | [MusicBrainz](https://musicbrainz.org/recording/8433618d-e515-4244-924e-f11073834cfe) |
| AMARGURA — KAROL G | Ay, DiOs Mío! | [MusicBrainz](https://musicbrainz.org/recording/d1e5e98d-8448-4959-a580-19e3119047c8) |
| Male Fantasy — Billie Eilish | Sometimes They Do | [MusicBrainz](https://musicbrainz.org/recording/7b4034ee-4fd3-422d-a495-8e2b3b16faba) |
| GOLDWING — Billie Eilish | my future | [MusicBrainz](https://musicbrainz.org/recording/01f6a3a6-6aac-4d28-9706-cde1b793f4b5) |
| sweetener — Ariana Grande | Come So Far (Got So Far to Go) | [MusicBrainz](https://musicbrainz.org/recording/ecad720e-3b87-4e1b-8fba-a7c6621e2315) |
| freak — Ariana Grande | Jada (interlude) | [MusicBrainz](https://musicbrainz.org/recording/09b54ba6-9077-44c8-bb10-5c6a526f7dfe) |
| test drive — Ariana Grande | Piano | [MusicBrainz](https://musicbrainz.org/recording/ff43cac2-cb30-4234-bd90-5260daa5ece6) |
| intro (end of the world) — Ariana Grande | past life (instrumental) | [MusicBrainz](https://musicbrainz.org/recording/84643c71-1e29-4665-b299-477d0cd0562d) |

## Recording decisions

Ashka can use a separate dated copy of the blank queue and record her own
title-language, identity, eligibility, reviewer, and notes for each row.
Record uncertainty or a hold explicitly and include sources consulted. For
independence, avoid consulting Humberto's separately recorded judgments before
making her own decisions; the existing file is available for later comparison,
so this is not a blinded workflow. Reconcile disagreements afterward rather
than treating either review as automatic consensus.

In particular, discuss eligibility for live/video, remix, instrumental, and
interlude entries under the agreed protocol. A title-language judgment does not
establish vocal language. For `Piano`, a dual-language judgment cannot be
silently mapped to a single experiment condition; see the
[proposal's review rules](complete-popularity-proposal.md#human-review-required).

Separately agree on the catalog and the fate of the three pilot requests: for
example, retain original targets in a revised catalog, retire affected requests
from an analysis, or author and review new requests for different songs. These
are alternatives for a team decision, not an instruction to rewrite gold. The
other 237 replacements, all family/split decisions, and the 50/200 training
data remain outside this handoff.
