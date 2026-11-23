# Ashka request-pair review — November 23, 2026

Reviewer: Ashka Pandya (`reviewer_id=ashka`).

This report reviews the 25 pairs / 50 requests from PR #16 at commit
`bb4ecaf544748cedc8f534eecf89c252afcb14c2`.
The decisions and source URLs are recorded in [ashka.csv](ashka.csv).

## Outcome

All 25 pairs are accepted for entity retrieval:
`decision_revisor=accepted_for_entity_retrieval`.

All recording-identity judgments are `verified` by the reviewer.
All training-eligibility values remain `pending`.

Acceptance supports the intended recording as an answer to both requests.
It does not establish an exhaustive set of acceptable recordings or approve
any training, development, or test role.

## Review method

I compared MusicBrainz and Apple Music metadata, supplied screenshots and
duration confirmations, and made the final reviewer decisions. An AI assistant
helped draft notes and validate the CSV. No audio comparison or vocal-language
assessment was performed. These are reviewed candidate requests, not a newly
collected independent human test set.

## Specific decisions and evidence limitations

- **5 pa' las 12:** I adjudicated identity as verified. Apple duration and
  ISRC were not confirmed; release differences remain documented.
- **La cigarra:** I adjudicated identity as verified despite unresolved
  duration (4:07 versus 4:10) and date (2006 versus 2010) differences.
- **MI EX TENÍA RAZÓN:** Play versus queue is acceptable for entity retrieval;
  the requested actions are not equivalent.
- **¿Quién tú eres?:** “Dale play a” counts as Spanish-framed with an English
  borrowing.
- **Maleta de sueños:** Search-only requests qualify for entity retrieval.
- **La historia de Juan:** The original-edition Apple listing and my duration
  confirmation support the intended recording. The earlier Remastered 2022
  listing is separate evidence.

Other date and edition differences remain in the individual notes.
Related remixes, remasters, and alternative versions have not been
exhaustively adjudicated.

## Validation and remaining work

The CSV contains 25 unique intended IDs and 50 unique example IDs.
Original intake columns, values, and row order are preserved except for
the completed `decision_revisor` column. All added review fields are populated.

Before training, settle acceptable-answer sets, assign song families, verify
family disjointness across roles, and record role-specific approval under the
[few-shot adaptation protocol](../../docs/few-shot-adaptation.md).

This report leaves candidate JSONL, catalog data, popularity values, and
existing splits unchanged.
