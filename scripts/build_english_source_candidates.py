"""Build the CrossTune English-source review packet, not a training partition."""

import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path


REV = "15380800e6e242ba9922dc3f27b7e920dd6cfe4a"
PROPOSAL = "reports/propuesta-800-listenbrainz-2026-11-22/"
SOURCE = "data/target-request-candidates-2026-11-22/"
CAT_HASH = "d19689894b9bb9ab7b972c41c98ce476dfd7ec0010803039888867780030b29a"
ROSTER = {
    "Adele": ["Love Is a Game"],
    "Billie Eilish": ["hostage", "bellyache (Marian Hill remix)", "Six Feet Under (Gazzo remix)"],
    "Bruno Mars": ["Just the Way You Are (Steve Smart & Westfunk club mix)", "Somewhere in Brooklyn", "Moonshine"],
    "Dua Lipa": ["Garden"],
    "Ed Sheeran": ["All of the Stars", "Save Myself", "Touch and Go"],
    "Imagine Dragons": ["Every Night", "Second Chances", "Who We Are"],
    "Juanes": ["Lay Your Head on Me", "Goodbye for Now"],
    "KAROL G": ["Pineapple"],
    "Luis Fonsi": ["Keep My Cool", "Turn It Up", "Save Me"],
    "Natalia Lafourcade": ["Let’s Get Out"],
    "Sebastián Yatra": ["Below Zero"],
    "Shakira": ["Animal City", "Spotlight"],
    "The Weeknd": ["Don’t Break My Heart"],
}
PARTIAL = {
    "Love Is a Game": "is a game",
    "Somewhere in Brooklyn": "in Brooklyn",
    "All of the Stars": "the stars",
    "Lay Your Head on Me": "lay your head",
    "Don’t Break My Heart": "break my heart",
}
TITLE_ONLY = ('Play "{title}".', 'Can you put on "{title}"?', 'I want to hear "{title}".')
PARTIAL_FRAME = 'Find the {artist} song with "{cue}" in the title.'


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def csv_bytes(records):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(records[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    return buf.getvalue().encode("utf-8")


def build(repo, out):
    need(not out.exists(), f"Output already exists: {out}")
    repo = repo.resolve(strict=True)
    hashes = {}

    def blob(path):
        data = subprocess.check_output(["git", "-C", str(repo), "show", f"{REV}:{path}"])
        hashes[path] = digest(data)
        return data

    def read(path):
        return list(csv.DictReader(io.StringIO(blob(path).decode("utf-8-sig"), newline="")))

    for path in ("prepare_data.py", "scripts/retrieval_baselines.py"):
        need((repo / path).read_bytes() == blob(path), f"Check out {REV} for {path}")
    sys.path.insert(0, str(repo))
    import prepare_data as prep
    from scripts.retrieval_baselines import fold_accents, normalize

    def key(s):
        return fold_accents(normalize(s))

    def base(s):
        return key(re.split(r"\s*[\[(]|\s+[-–—]\s+|\s+RMX\b", s, maxsplit=1, flags=re.I)[0])

    def choose_index(sid, n):
        return int(digest(("ct-source-draft-01|" + sid).encode()), 16) % n

    catalog_path = PROPOSAL + "popularidad_800_sin_vacios.csv"
    catalog = {r["song_id"]: r for r in read(catalog_path)}
    need(len(catalog) == 800 and hashes[catalog_path] == CAT_HASH, "Wrong proposal")
    archived = {r["song_id"]: r for r in read("data/curation-v2/catalog_review_ashka_2026-11-18.csv")}
    old = {r["song_id"]: r for r in read("data/curation-v2/all_assessed.csv")}
    en = read("data/english-title-requests-2026-11-22/catalog_selection.csv")
    es = read("data/paired-spanish-requests-2026-11-17/catalog_selection.csv")
    pilot_metadata = read("data/pilot-review-v1/ashka.csv") + read("data/pilot-review-v1/humberto.csv")
    target = read(SOURCE + "pares-para-revision.csv")
    disputed_queue = read(PROPOSAL + "manual-review-queue.csv")
    need((len(en), len(es), len(target), len(disputed_queue)) == (10, 10, 25, 15), "Unexpected inventories")
    direct = {r["song_id"] for r in en + es + pilot_metadata}
    direct.update(r["intended_song_id"] for r in target)
    direct.update(r[k] for r in disputed_queue for k in ("removed_song_id", "proposed_song_id"))

    # Hints connect versions transitively. They deliberately overblock homonyms and are not reviewed families.
    features = defaultdict(set)
    index = defaultdict(set)
    for sid in set(old) | set(catalog):
        found = features[sid]
        if sid in old:
            m = archived[sid]
            found.update(("group", m[k]) for k in ("split_group_suggestion", "split_group_id") if m[k])
            found.update(("mbid", x["mbid"]) for x in json.loads(old[sid]["recording_candidates_json"]))
            found.update(("title", base(t)) for t in (m["title"], m["apple_title"]) if base(t))
        if sid in catalog:
            found.add(("mbid", catalog[sid]["recording_mbid"]))
            if base(catalog[sid]["title"]):
                found.add(("title", base(catalog[sid]["title"])))
        for token in found:
            index[token].add(sid)
    need(direct <= features.keys(), "Protected entry missing from catalog history")

    def connected(ids):
        seen = set(ids)
        work = list(seen)
        while work:
            sid = work.pop()
            for token in features[sid]:
                more = index[token] - seen
                seen.update(more)
                work.extend(more)
        return seen

    protected = connected(direct)
    taken = set()
    by_name = defaultdict(list)
    for r in catalog.values():
        by_name[r["primary_artist"], r["title"]].append(r)
    titles = Counter(key(r["title"]) for r in catalog.values())
    queries, sheet = [], []
    for artist, names in ROSTER.items():
        for title in names:
            matches = by_name[artist, title]
            need(len(matches) == 1, f"Non-unique artist/title: {artist} / {title}")
            c = matches[0]
            sid, mbid = c["song_id"], c["recording_mbid"]
            family_hint = connected([sid])
            need(not family_hint & (protected | taken), f"Protected or duplicate family hint: {title}")
            taken.update(family_hint)
            a, m = old[sid], archived[sid]
            recs = json.loads(a["recording_candidates_json"])
            rec = [x for x in recs if x["mbid"] == mbid]
            need(c["row_origin"] == "retained" and titles[key(title)] == 1, f"Origin/title ambiguity: {title}")
            need(len(rec) == 1 and not rec[0]["disambiguation"], f"Unresolved recording qualifier: {title}")
            need(m["association_status"] == "corroborated_exact" and m["eligibility_status"] == "metadata_candidate",
                 f"Missing recording evidence: {title}")
            need(m["metadata_source_url"] == f"https://musicbrainz.org/recording/{mbid}"
                 and m["apple_track_url"].startswith("https://music.apple.com/")
                 and key(m["apple_artist"]) == key(artist) and key(m["apple_title"]) == key(title),
                 f"Source title/artist/recording mismatch: {title}")
            reviewed_en = m["title_language"] == "en" and m["review_status"] == "approved"
            need(reviewed_en or (m["review_status"] == "pending" and m["title_language_ai"] == "en"),
                 f"Ineligible language candidate: {title}")
            if not reviewed_en:
                need(base(title) == key(title) and family_hint & set(catalog) == {sid},
                     f"Too many possible editions for an unreviewed entry: {title}")
            frame = choose_index(sid, len(prep.TEMPLATES["en"]))
            full = prep.render_query(prep.TEMPLATES["en"][frame], title, artist)[0]
            examples = [(f"repo-en-{frame + 1:02}", "full_title_and_artist", full)]
            if title in PARTIAL:
                cue = PARTIAL[title]
                need(key(cue) != key(title) and f" {key(cue)} " in f" {key(title)} ", f"Invalid partial cue: {title}")
                cue_matches = {
                    row["song_id"] for row in catalog.values()
                    if key(row["primary_artist"]) == key(artist)
                    and f" {key(cue)} " in f" {key(row['title'])} "
                }
                need(cue_matches == {sid}, f"Partial cue matches more than the intended entry: {title}")
                examples.append(("partial-with-artist-01", "partial_title_and_artist",
                                 PARTIAL_FRAME.format(artist=artist, cue=cue)))
            else:
                idx = choose_index(sid, len(TITLE_ONLY))
                examples.append((f"title-only-{idx + 1:02}", "full_title_without_artist", TITLE_ONLY[idx].format(title=title)))
            pair = []
            for template_id, variant, query in examples:
                eid = prep.stable_id("ENPREP-", sid, template_id, query)
                queries.append(dict(example_id=eid, query_text=query, intended_song_id=sid,
                                    condition_proposed="EN_cmd_EN_title", source_type="synthetic_template",
                                    template_id=template_id, variant=variant, text_noise="none",
                                    is_real_asr_output=False, accepted_ids_status="pending",
                                    role=None, review_status="pending"))
                pair.append((eid, query))
            sheet.append(dict(title=title, artist=artist, intended_song_id=sid, recording_mbid=mbid,
                              full_example_id=pair[0][0], full_query=pair[0][1],
                              alternate_example_id=pair[1][0], alternate_query=pair[1][1],
                              prior_title_language=m["title_language"], prior_metadata_review=m["review_status"],
                              prior_reviewer=m["reviewer_id"], title_language_proposal=m["title_language_ai"],
                              original_recording_mbid_count=len(recs),
                              related_proposal_ids_to_check=";".join(sorted((family_hint & set(catalog)) - {sid})),
                              original_group_hint=m["split_group_suggestion"], musicbrainz_url=m["metadata_source_url"],
                              apple_url=m["apple_track_url"], reviewed_title_language="", reviewed_family_id="",
                              acceptable_ids_full="", acceptable_ids_alternate="", source_role_decision="", role_reviewer=""))

    need(len(sheet) == 25 and len(queries) == 50, "Wrong intake dimensions")
    need(len({q["example_id"] for q in queries}) == len({normalize(q["query_text"]) for q in queries}) == 50,
         "Duplicate English drafts")
    need(all(q["role"] is None and "accepted_song_ids" not in q for q in queries), "Unexpected training labels")
    files = {
        "english-source-review.csv": csv_bytes(sheet),
        "english-source-candidates.jsonl": "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in queries).encode(),
    }
    manifest = dict(
        date="2026-11-24", repository="https://github.com/humb3rt84/ai388-final-project-crosstune",
        input_commit=REV, status="proposal_only", source_role_approved=0, input_sha256=hashes,
        output_sha256={name: digest(data) for name, data in files.items()},
        build_script_sha256=digest(Path(__file__).read_bytes()),
        roster_method="Explicit, nonrandom starter roster; up to three entries per artist. All are retained in #14.",
        source_type="synthetic_template", artist_frames=list(prep.TEMPLATES["en"]),
        title_only_frames=list(TITLE_ONLY), partial_frame=PARTIAL_FRAME, partial_cues=PARTIAL,
        historical_metadata_status=dict(Counter(r["prior_metadata_review"] for r in sheet)),
        artist_count=len(ROSTER), intended_recordings=len(sheet), english_drafts=len(queries),
        variants=dict(Counter(q["variant"] for q in queries)),
        direct_protected_ids=len(direct), protected_with_hints=len(protected),
        source_ids_in_protected_component=len({q["intended_song_id"] for q in queries} & protected),
        proposal_neighbors_flagged=sum(bool(r["related_proposal_ids_to_check"]) for r in sheet),
        screening_limits="IDs/MBIDs, normalized title stems and archived family hints are not a reviewed work-family map. Translations, covers and not-yet-reserved evaluation families need human adjudication.",
        pending="Catalog adoption, title/recording and acceptable-alternative checks, complete adjudicated families, independent evaluation reservation and role-specific approval.",
    )
    files["provenance.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    out.mkdir(parents=True)
    for name, data in files.items():
        (out / name).write_bytes(data)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    manifest = build(**vars(parser.parse_args()))
    for item in ("intended_recordings", "artist_count", "english_drafts", "historical_metadata_status",
                 "variants", "source_ids_in_protected_component", "proposal_neighbors_flagged"):
        print(f"{item}: {manifest[item]}")
