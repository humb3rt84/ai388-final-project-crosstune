"""Exporter tests using entirely fictional songs and requests."""

import copy
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from scripts import adaptation_freeze as f
from scripts import export_adaptation_inputs as exporter
from scripts import few_shot_adaptation as runner


EN = "EN_cmd_EN_title"
MIX = "EN_cmd_ES_title"
ES = "ES_cmd_ES_title"


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=list(rows[0]), lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)


def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


class ExportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

        self.songs = [
            ("s", "Copper Kite", "en", "family-source"),
            ("s-remix", "Copper Kite (Moon edit)", "en", "family-source"),
            ("t", "Faro violeta", "es", "family-target"),
            ("de", "Silver Orchard", "en", "family-dev-en"),
            ("ds", "Nube de cobre", "es", "family-dev-es"),
            ("te", "Velvet Harbor", "en", "family-test-en"),
            ("ts", "Luna de vidrio", "es", "family-test-es"),
            ("x", "Amber Garden", "en", "family-distractor"),
        ]
        self.catalog = self.root / "catalog.csv"
        self.families = self.root / "families.csv"
        self.assignments = self.root / "assignments.csv"
        self.requests = self.root / "requests.jsonl"
        self.out = self.root / "export"

        write_csv(self.catalog, [
            dict(
                song_id=sid, title=title,
                primary_artist="Fictional Band", title_language=language,
            )
            for sid, title, language, group in self.songs
        ])
        write_csv(self.families, [
            dict(song_id=sid, split_group_id=group)
            for sid, title, language, group in self.songs
        ])

        self.gold = []
        self.ledger = []
        self.add("source_train", "source-1",
                 "Play Copper Kite  ", ["s"], EN)
        for number in range(50):
            condition = MIX if number % 2 else ES
            self.add(
                "target_train", f"target-{number:02}",
                f"Fictional request {number}: Faro violeta",
                ["t"], condition,
            )
        for role, english, spanish in [
            ("dev", "de", "ds"), ("test", "te", "ts")
        ]:
            self.add(role, role + "-en",
                     f"Play fictional {role} English song", [english], EN)
            self.add(role, role + "-mix",
                     f"Play fictional {role} Spanish song", [spanish], MIX)
            self.add(role, role + "-es",
                     f"Pon canción ficticia para {role}", [spanish], ES)

    def add(self, role, eid, query, ids, condition):
        self.gold.append(dict(
            example_id=eid, query_text=query,
            accepted_song_ids=ids, condition=condition,
        ))
        self.ledger.append(dict(
            example_id=eid, role=role, condition=condition,
            accepted_song_ids=json.dumps(ids),
            review_status="fictional",
            query_sha256=f.sha(query.encode("utf-8")),
            normalized_query_sha256=f.sha(
                f.normalize(query).encode("utf-8")
            ),
        ))

    def export(self, gold=None, ledger=None, out=None, fictional=True):
        write_csv(
            self.assignments, self.ledger if ledger is None else ledger
        )
        self.requests.write_bytes(exporter.jsonl(
            self.gold if gold is None else gold
        ))
        return exporter.export_inputs(
            self.catalog, self.families, self.assignments, self.requests,
            self.out if out is None else out,
            "Explicitly fictional exporter test", fictional,
        )

    def rejected(self, gold=None, ledger=None, fictional=True):
        with self.assertRaises(ValueError):
            self.export(gold=gold, ledger=ledger, fictional=fictional)
        self.assertFalse(self.out.exists())

    def test_handoff_preserves_text_separates_gold_and_runs_model(self):
        report = self.export()
        self.assertEqual(
            report["target_budget_available"], {"50": True, "200": False}
        )
        self.assertFalse(report["metadata_ready_for_full_design"])
        source = read_jsonl(self.out / "training/source_train.jsonl")
        self.assertEqual(source[0]["query_text"], "Play Copper Kite  ")

        lock = json.loads((self.out / "lock.json").read_bytes())
        for role in ("dev", "test"):
            prompts = read_jsonl(
                self.out / f"blind/{role}-prompts.jsonl"
            )
            gold = read_jsonl(self.out / f"evaluator/{role}-gold.jsonl")
            self.assertTrue(all(set(row) == f.PROMPT for row in prompts))
            self.assertTrue(all(set(row) == f.GOLD for row in gold))
            self.assertEqual(
                prompts,
                [{key: row[key] for key in ("example_id", "query_text")}
                 for row in gold],
            )
            for item in lock["partitions"][role].values():
                self.assertEqual(
                    set(item), {"query_sha256", "normalized_query_sha256"}
                )

        model_dir = self.root / "model"
        prediction_dir = self.root / "predictions"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(runner.main([
                "fit-source", "--catalog", str(self.out / "catalog.csv"),
                "--lock", str(self.out / "lock.json"),
                "--train-dir", str(self.out / "training"),
                "--seed", "37", "--out", str(model_dir),
            ]), 0)
            self.assertEqual(runner.main([
                "predict", "--catalog", str(self.out / "catalog.csv"),
                "--lock", str(self.out / "lock.json"),
                "--model", str(model_dir / "model.json"),
                "--role", "test",
                "--queries", str(self.out / "blind/test-prompts.jsonl"),
                "--out", str(prediction_dir),
            ]), 0)
        predictions = read_jsonl(prediction_dir / "predictions.jsonl")
        self.assertEqual(len(predictions), 3)
        for row in predictions:
            self.assertEqual(set(row), {"example_id", "ranked_song_ids"})
            self.assertCountEqual(
                row["ranked_song_ids"], [song[0] for song in self.songs]
            )

    def test_unicode_separators_in_request_text_round_trip(self):
        query = f"Find{chr(0x85)}the{chr(0x2028)}Copper Kite  "
        self.add("source_train", "source-unicode", query, ["s"], EN)
        self.export()

        source = read_jsonl(self.out / "training/source_train.jsonl")
        text = next(
            r["query_text"] for r in source
            if r["example_id"] == "source-unicode"
        )
        self.assertEqual(text, query)

        lock = json.loads((self.out / "lock.json").read_bytes())
        hashes = lock["partitions"]["source_train"]["source-unicode"]
        self.assertEqual(
            f.sha(text.encode("utf-8")), hashes["query_sha256"]
        )

    def test_export_blocks_reserved_version_as_secondary_training_answer(self):
        # Use a reserved ID as a canary; no real request or human decision is used.
        sibling = "CT-4249032dfdb015655b586677"
        with self.catalog.open("a", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerow([sibling, "Fixture recording", "Fictional Band", "en"])
        with self.families.open("a", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerow([sibling, "fixture-reserved"])
        self.add("source_train", "source-canary", "Another fictional query", ["s", sibling], EN)
        with self.assertRaisesRegex(ValueError, "reserved"):
            self.export()
        self.assertFalse(self.out.exists())

    def test_new_fixture_prompt_can_use_reserved_family_for_evaluation(self):
        sid = "CT-4d6d15235fef138103518789"
        with self.catalog.open("a", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerow([sid, "Fixture recording", "Fictional Band", "en"])
        with self.families.open("a", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerow([sid, "fixture-reserved"])
        self.add("test", "test-canary", "New fictional prompt for the held family", [sid], EN)
        self.export()
        self.assertEqual(self.catalog.read_bytes(), (self.out / "catalog.csv").read_bytes())
        gold = read_jsonl(self.out / "evaluator/test-gold.jsonl")
        self.assertEqual([r["accepted_song_ids"] for r in gold if r["example_id"] == "test-canary"], [[sid]])
        for role in ("source_train", "target_train"):
            self.assertTrue(all(sid not in r["accepted_song_ids"]
                                for r in read_jsonl(self.out / f"training/{role}.jsonl")))

    def test_hashes_copies_and_deterministic_exports(self):
        self.export()
        manifest = json.loads(
            (self.out / "export_manifest.json").read_bytes()
        )
        self.assertEqual(manifest["data_kind"], "fictional_fixture")
        for name, digest in manifest["output_sha256"].items():
            self.assertEqual(f.sha((self.out / name).read_bytes()), digest)
        for name, source in [
            ("catalog.csv", self.catalog),
            ("families.csv", self.families),
            ("assignments.csv", self.assignments),
        ]:
            self.assertEqual((self.out / name).read_bytes(), source.read_bytes())

        second = self.root / "second"
        self.export(out=second)
        first_files = {
            str(p.relative_to(self.out)): p.read_bytes()
            for p in self.out.rglob("*") if p.is_file()
        }
        second_files = {
            str(p.relative_to(second)): p.read_bytes()
            for p in second.rglob("*") if p.is_file()
        }
        self.assertEqual(first_files, second_files)

    def test_changed_text_condition_or_accepted_ids_rejected(self):
        for field, value in [
            ("query_text", "Play Copper Kite"),
            ("condition", MIX),
            ("accepted_song_ids", ["s-remix"]),
        ]:
            with self.subTest(field=field):
                gold = copy.deepcopy(self.gold)
                gold[0][field] = value
                self.rejected(gold=gold)

    def test_missing_extra_duplicate_and_extra_fields_rejected(self):
        extra = dict(self.gold[0], example_id="unassigned")
        cases = [
            self.gold[:-1],
            [*self.gold, extra],
            [*self.gold, self.gold[0]],
            [dict(self.gold[0], role="source_train"), *self.gold[1:]],
        ]
        for number, gold in enumerate(cases):
            with self.subTest(case=number):
                self.rejected(gold=gold)

    def test_pending_wrong_role_and_fictional_mode_rejected(self):
        for field, value in [
            ("review_status", "pending"), ("role", "pilot")
        ]:
            with self.subTest(field=field):
                ledger = copy.deepcopy(self.ledger)
                ledger[0][field] = value
                self.rejected(ledger=ledger)
        self.rejected(fictional=False)

    def test_secondary_accepted_family_leakage_rejected(self):
        ledger = copy.deepcopy(self.ledger)
        gold = copy.deepcopy(self.gold)
        entry = next(row for row in ledger if row["example_id"] == "test-en")
        entry["accepted_song_ids"] = json.dumps(["te", "s-remix"])
        entry = next(row for row in gold if row["example_id"] == "test-en")
        entry["accepted_song_ids"] = ["te", "s-remix"]
        self.rejected(gold=gold, ledger=ledger)

    def test_existing_output_is_never_overwritten(self):
        self.export()
        manifest = (self.out / "export_manifest.json").read_bytes()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.export()
        self.assertEqual(
            (self.out / "export_manifest.json").read_bytes(), manifest
        )


if __name__ == "__main__":
    unittest.main()
