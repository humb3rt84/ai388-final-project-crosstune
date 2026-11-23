# Ashka replacement eligibility decisions — November 23, 2026

This report records Ashka Pandya's eligibility decisions for the 15 replacement
entries overlapping earlier manual review, identified in #14 and handed off
in #15.

It follows [Ashka's identity review in PR #17](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/17)
at commit `68ae4175269b7ba05cf9225fa603f76841d4b12b`.

## Outcome and meaning

[ashka.csv](ashka.csv) records seven eligible and eight excluded recordings.

- `eligible`: Ashka accepts the proposed recording as a candidate for the
  current experiment, based on the existing identity and title-language review.
- `excluded`: Ashka excludes the proposed recording from the current experiment.
  This is not a claim that the source entry or recording is invalid.

These are one reviewer's decisions. Team reconciliation and final catalog
adoption remain outstanding. Eligibility assigns no training, dev, or test role.

## Decision rationale

The seven eligible entries have verified identities and resolved EN/ES title
language. Remix labels, joint artist credits, and documented metadata differences
must be preserved.

The eight exclusions concern:
- Three recordings with unresolved exact remix, live, or Atmos identity.
- A short live-video entry, an unreleased/leaked recording, and bootleg/demo material.
- Piano, whose title language remains unresolved.
- past life (instrumental), excluded under the experiment scope decision
  to focus the current experiment on non-instrumental recordings.

Historical identity judgments and notes remain unchanged. Exclusion resolves
the current eligibility disposition without pretending the missing identity
evidence was obtained. No additional source or audio checks were performed
for this eligibility step.

## Catalog and pilot handling

This report changes no catalog rows or existing request labels.
In particular, the original requests for Water Under The Bridge, Into You,
and Halley's Comet must not be redirected to different replacement songs.
Their inclusion in a future run depends on the adopted catalog and explicit
role decisions.

This completes Ashka's eligibility disposition for this 15-entry overlap queue.
It does not establish review coverage or readiness for the full 800-row proposal.
Family grouping, acceptable-answer sets, role approvals, and final freeze
validation remain separate work.

## Provenance and validation

Source: `reports/replacement-review-ashka-2026-11-22/ashka.csv` at `68ae4175269b7ba05cf9225fa603f76841d4b12b`.

- Source CSV SHA-256: `4c65d1cadc82c8d8e9d5f303ed13886dbef8b90a4df5f239b177e5d605a0f190`
- This CSV SHA-256: `7345cb121dc3d0d06f4f5a785d1c2caab002080714e61727a00a946db8d237ff`

All 15 unique proposed IDs and their original order are preserved.
Only the original `eligibility_decision` values change; the separate
`eligibility_rationale` column records the approved reasons.
All seven eligible rows have verified identity and EN/ES title language.
