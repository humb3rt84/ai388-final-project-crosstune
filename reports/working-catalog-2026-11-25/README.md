# Working catalog with the original development answers

Use [catalog.csv](catalog.csv) to prepare the split from
[#22](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/22).
All **30 proposed development requests** now have their original answers in
this working copy. No request text or answer was redirected. The catalog in
#14 and the request plan in #22 remain unchanged.

| Change to the #14 inventory | Recordings |
| --- | ---: |
| Starting inventory | 800 |
| Restore *Water Under the Bridge*, *Into You*, *Halley's Comet* under their original IDs | +3 |
| Exclude for this experiment | -5 |
| Withhold pending version evidence | -3 |
| **Working candidates** | **795** |

[Omissions](omissions.csv) follow the [eight individual dispositions](https://github.com/humb3rt84/ai388-final-project-crosstune/pull/20#issuecomment-7153691451).
Not being omitted is not an eligibility approval. No quota was backfilled.
The 792 retained rows with an observed ListenBrainz listener count keep their
original values and response hashes. The three restored rows use their own
recording MBIDs and the archived null recheck: `popularity` is **empty**, not
zero. Do not copy counts from the replacement songs or reuse the old
high/low cutoffs. There was no new network collection.

## First two family reservations

The [reservation file](family-reservations.csv) covers five known catalog
recordings, not five test requests:

- Keep all three listed *Just the Way You Are* versions in the searchable
  catalog but out of source and target training labels, including as alternate
  answers. Only the **Steve Smart & Westfunk club mix (7:06)** matches the
  two archived synthetic requests. The 3:55 bootleg remix and the 3:58 version
  with Lupe Fiasco do not. See the [version review](../experiment-split-proposal-2026-11-25/english-source-request-review.csv).
  Both old requests stay withheld from **all** roles. The evaluation reservation
  is for *new, independently written* requests, not for recycling those two.
- Keep the *Six Feet Under* family available for English-source training;
  do not use its Gazzo or Jerry Folk remix for evaluation under this policy.
  This does not approve either version for training or make Jerry Folk an
  acceptable answer to a request explicitly naming Gazzo.

The [text-free Bruno policy](../../config/bruno-family-reservation.json) is
checked by the adaptation preflight and exporter even when the standalone
check below was not run. It recognizes the known recording IDs/MBIDs and
follows the steward's family map. It rejects both old example IDs and copies
of their normalized wording under a new ID. It does not infer the answer to
a new request or change how the ranker treats any song. These are operational
holds, **not a full family map or a test freeze**. The working
catalog sets `review_status=pending`; it is not a role-approved input to
[the exporter](../../docs/adaptation-input-export.md). Keep the complete family
adjudication, role approvals and evaluator-only gold separate. Reserve the
remaining evaluation families before collecting the 300 independent requests.

## Offline build and checks

From the repo root:

```sh
scratch=$(mktemp -d)
python -m scripts.build_working_catalog --out "$scratch/snapshot"
diff -r -x README.md reports/working-catalog-2026-11-25 "$scratch/snapshot"
python -m unittest discover -s tests -p 'test_working_catalog.py' -v
```

To check a future text-free role ledger against this exact candidate pool
and the two known reservations, supply `example_id`, `role`, `accepted_song_ids`
and the protocol's `normalized_query_sha256`:

```sh
python -m scripts.build_working_catalog --check-assignments path/to/assignments.csv
```

This partial check supplements, not replaces, the full preflight. It never
assigns roles or opens final-test queries. [The manifest](manifest.json)
pins the source files, generator, output hashes and observed coverage.
