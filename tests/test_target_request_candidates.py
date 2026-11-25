import csv
import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

from scripts.retrieval_baselines import normalize


DATA = Path(__file__).resolve().parents[1] / "data"
PACKET = DATA / "target-request-candidates-2026-11-22"
REQUESTS = "solicitudes-candidatas.jsonl"
PAIRS = "pares-para-revision.csv"


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


class CandidateIntakeTests(unittest.TestCase):
    def setUp(self):
        self.provenance = json.loads((PACKET / "procedencia.json").read_text(encoding="utf-8"))
        self.requests = read_jsonl(PACKET / REQUESTS)
        self.pairs = read_csv(PACKET / PAIRS)

    def test_provenance_covers_sources_and_exports(self):
        first, second = self.provenance["inputs"]
        outputs = self.provenance["outputs"]
        self.assertEqual(set(outputs), {REQUESTS, PAIRS})
        for path, digest in [
            *outputs.items(),
            (first["source"], first["sha256"]),
            (first["existing_provenance"], first["existing_provenance_sha256"]),
            (second["source"], second["sha256"]),
            (second["selection"], second["selection_sha256"]),
            (self.provenance["catalog"]["file"], self.provenance["catalog"]["sha256"]),
        ]:
            with self.subTest(path=path):
                self.assertEqual(hashlib.sha256((PACKET / path).read_bytes()).hexdigest(), digest)

    def test_requests_match_pairs_proposal_and_pilot_metadata(self):
        self.assertIsNone(self.provenance["role"])
        self.assertEqual(len(self.pairs), 25)
        self.assertEqual(len(self.requests), 50)
        by_id = {r["example_id"]: r for r in self.requests}
        self.assertEqual(len({normalize(r["query_text"]) for r in self.requests}), 50)
        self.assertCountEqual(by_id.keys(), [
            p[key] for p in self.pairs for key in ("es_example_id", "en_example_id")
        ])
        catalog = {r["song_id"]: r for r in read_csv(PACKET / self.provenance["catalog"]["file"])}
        original = {r["song_id"] for r in read_csv(DATA / "collection-v1/catalog_candidates.csv")}
        pilots = {
            r["song_id"]
            for directory in ("paired-spanish-requests-2026-11-17", "english-title-requests-2026-11-22")
            for r in read_csv(DATA / directory / "catalog_selection.csv")
        }
        targets = {p["intended_song_id"] for p in self.pairs}
        self.assertEqual(len(targets), 25)
        self.assertTrue(targets.isdisjoint(pilots))
        self.assertEqual(Counter(p["lote"] for p in self.pairs), {"01": 3, "02": 22})
        for p in self.pairs:
            sid = p["intended_song_id"]
            self.assertEqual(sid in original, p["lote"] == "02")
            self.assertEqual((catalog[sid]["title"], catalog[sid]["primary_artist"]), (p["titulo"], p["artista"]))
            for lang in ("ES", "EN"):
                eid = p[f"{lang.lower()}_example_id"]
                self.assertEqual(by_id[eid], {
                    "example_id": eid, "query_text": p[lang],
                    "condition": f"{lang}_cmd_ES_title", "intended_song_id": sid,
                })

    def test_both_submissions_round_trip_without_copyediting(self):
        first, second = self.provenance["inputs"]
        batch1 = [p for p in self.pairs if p["lote"] == "01"]
        received = [
            (r["example_id"], r["query_text"], r["condition"], r["accepted_song_ids"])
            for r in read_jsonl(PACKET / first["source"])
        ]
        self.assertCountEqual(received, [
            (p[f"{lang.lower()}_example_id"], p[lang], f"{lang}_cmd_ES_title", [p["intended_song_id"]])
            for p in batch1 for lang in ("ES", "EN")
        ])
        batch2 = [p for p in self.pairs if p["lote"] == "02"]
        template = read_csv(PACKET / second["selection"])
        self.assertEqual(
            [(p["numero_en_lote"], p["intended_song_id"]) for p in batch2],
            [(p["numero"], p["song_id"]) for p in template],
        )
        self.assertEqual((PACKET / second["source"]).read_text(encoding="utf-8").splitlines(), [
            f"{int(p['numero_en_lote'])}. {p['titulo']} — {p['artista']} | ES: {p['ES']} | EN: {p['EN']}"
            for p in batch2
        ])
