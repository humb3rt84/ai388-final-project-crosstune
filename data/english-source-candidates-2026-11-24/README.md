# English-source requests for baseline review

Start with the [25-song review sheet](english-source-review.csv). It pairs
50 synthetic English requests with 25 real catalog recordings by 13 artists.
The goal is to prepare the English-only baseline, then compare it with the
same checkpoint after limited Spanish-title supervision. These requests do
**not** count toward the +50 target budget in [the #16 packet](../target-request-candidates-2026-11-22/README.md).
Merging this packet records candidates; it approves no training or evaluation role.

## Suggested review order

1. Filter `prior_metadata_review` to `approved` to start with the five entries
   with prior English-title metadata approval. For the other 20, check the
   title language, recording and edition against the linked sources. An AI
   language proposal is not a human decision; title language is not vocal language.
2. Start the version checks with **Billie Eilish, Six Feet Under (Gazzo remix)**
   and **Bruno Mars, Just the Way You Are (Steve Smart & Westfunk club mix)**.
   The catalog also has the Jerry Folk remix of the first and two other remixes
   of the second. Decide which recording IDs answer the full and alternate
   requests **separately**. A related version is not automatically an acceptable answer.
3. Use a dated copy of the sheet for decisions; retain the original intake.
   Record acceptable IDs, the reviewed family, the proposed role decision and
   reviewer. Leave unresolved entries pending. If an accepted recording or
   any member of its family is reserved for development or test, withhold that
   request from source training.

The [JSONL](english-source-candidates.jsonl) contains 25 full-title requests
with artist, 20 full-title requests without artist and five partial-title
requests with artist. All were generated from templates, not written by
participants or transcribed from audio. `intended_song_id` names the prompted
recording; it is not an approved or exhaustive answer set.

## Screening and handoff

The [generator](../../scripts/build_english_source_candidates.py) uses a
nonrandom roster of retained entries in the [catalog proposal](../../reports/propuesta-800-listenbrainz-2026-11-22/popularidad_800_sin_vacios.csv).
It screens out both request pilots, the earlier metadata pilot, the #16
targets, and both sides of the 15-item replacement review queue. The screen
uses catalog IDs, recording MBIDs, normalized title stems and archived group
hints. No selected ID intersects that screen; aliases, translations, and
families reserved later still need review.

Do not pass this JSONL directly to the exporter. First agree on the catalog
and evaluation reservations, adjudicate families and accepted alternatives,
and approve requests specifically for `source_train` under the
[adaptation protocol](../../docs/few-shot-adaptation.md). No model was trained
or scored for this packet.

## Reproduce

The [provenance record](provenance.json) lists input and output hashes and the
templates used. From the repository root, with input commit
`15380800e6e242ba9922dc3f27b7e920dd6cfe4a` available in local Git history:

```sh
work=$(mktemp -d)
git worktree add --detach "$work/inputs" 15380800e6e242ba9922dc3f27b7e920dd6cfe4a
python scripts/build_english_source_candidates.py --repo "$work/inputs" --out "$work/packet"
diff -r -x README.md data/english-source-candidates-2026-11-24 "$work/packet"
git worktree remove "$work/inputs"
```

Use a new output directory. The command does not fetch metadata or overwrite
existing reviewer decisions.
