# English-title pilot requests

Ten English requests for ten English-title songs across four artists. Each request names the title and artist and uses the same basic playback phrasing.

`requests.jsonl` is the runner input. Join it to `catalog_selection.csv` by `example_id` to check the accepted song ID, artist, and source links. `authoring_provenance.json` records the source snapshot and the one typo correction.

Intended use: pilot/development. Humberto completed independent cross-review of all ten requests at `56f3d58`.

## Human review

Humberto reviewed all ten requests against the selected catalog entries.
Copilot presented the options and transcribed his answers. All submitted
`accepted_song_ids` lists were retained.

For the generic requests, Humberto accepted only these entries:

| Request | Accepted song ID | Other versions excluded for this request |
|---|---|---|
| 04 — Into You | CT-8985322a465b0495932dbc29 | Baby Zionov Remix; Steven Redant club mix |
| 09 — Gorilla | CT-9badca3ab213511f70363752 | intro clean; Workout mix by G.G. |
| 10 — Grenade | CT-dc09fa4a4d9192717f1767e7 | Michael Meds mix; The Hooligans remix; Walmart Soundcheck version (live) |

These decisions apply to the specific requests in this packet. They do not
determine the eligibility of alternate versions for other requests.
The packet remains intended for pilot/development use.

Review record: https://github.com/humb3rt84/ai388-final-project-crosstune/pull/7
