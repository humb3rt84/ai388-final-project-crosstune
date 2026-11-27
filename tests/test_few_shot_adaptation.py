"""Mechanical protocol tests. ALL catalogs, labels, authorship and requests here are fictional."""

import copy
import csv
import hashlib
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from shutil import rmtree
from uuid import uuid4

from scripts import adaptation_freeze as f
from scripts import few_shot_adaptation as run


EN, MIX, ES = "EN_cmd_EN_title", "EN_cmd_ES_title", "ES_cmd_ES_title"


def csv_bytes(rows):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode()


def lines(rows):
    return b"".join(f.packed(row) + b"\n" for row in rows)


def obj(path):
    return json.loads(path.read_bytes())


class AdaptationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / f".fictional-adaptation-{uuid4().hex}"
        self.root.mkdir()
        self.addCleanup(rmtree, self.root)
        songs = [
            ("s", "Paper Lantern", "Ochre Owls", "en", "work-s"),
            ("s-remix", "Paper Lantern (Moon edit)", "Ochre Owls", "en", "work-s"),
            ("t", "Faro de papel", "Banda Bruma", "es", "work-t"),
            ("t-alt", "El farito", "Banda Bruma", "es", "work-u"),
            ("d", "Intro", "Coral Comets", "en", "work-d"),
            ("de", "Nube dorada", "Banda Alba", "es", "work-de"),
            ("h", "Intro", "Quartz Kites", "en", "work-h"),
            ("he", "Nube blanca", "Banda Prueba", "es", "work-he"),
            ("x", "Faraway", "Clock Choir", "en", "distractor"),
        ]
        self.songs, self.groups = [], []
        for sid, title, artist, lang, group in songs:
            self.songs.append(dict(song_id=sid, title=title, primary_artist=artist, title_language=lang))
            self.groups.append(dict(song_id=sid, split_group_id=group))
        self.cat = self.root / "catalog.csv"
        self.cat.write_bytes(csv_bytes(list(reversed(self.songs))))
        self.catalog = f.Catalog.read(self.cat)
        self.rows = {r: [] for r in f.ROLES}
        self.ledger = []
        self.add(f.SOURCE, "src", "Play Paper Lantern by Ochre Owls", ["s"], EN)
        for i in range(205):
            query = ("Play Faro de papel" if i % 2 else "Pon Faro de papel") + f", toma {i}"
            self.add(f.TARGET, f"t-{i:03}", query, ["t", "t-alt"], MIX if i % 2 else ES)
        for role, english, spanish in (("dev", "d", "de"), ("test", "h", "he")):
            self.add(role, role + "-1", f"Play Intro by the {role} artist", [english], EN)
            self.add(role, role + "-2", f"Play Nube for {role}", [spanish], MIX)
            self.add(role, role + "-3", f"¿Qué nube para {role}? ", [spanish], ES)

    def add(self, role, eid, query, ids, condition):
        self.rows[role].append(dict(example_id=eid, query_text=query,
                                    accepted_song_ids=ids, condition=condition))
        self.ledger.append(dict(example_id=eid, role=role, accepted_song_ids=json.dumps(ids),
                                condition=condition, review_status="fictional",
                                query_sha256=f.sha(query.encode()),
                                normalized_query_sha256=f.sha(f.normalize(query).encode())))

    def audit(self, ledger=None, groups=None):
        return f.audit(self.catalog, csv_bytes(self.groups if groups is None else groups),
                       csv_bytes(self.ledger if ledger is None else ledger), "invented fixture", True)

    def cli(self, *args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = run.main([str(a) for a in (*args, "--catalog", self.cat)])
        self.assertEqual(rc, expected, err.getvalue() + out.getvalue())
        return out.getvalue() + err.getvalue()

    def make_lock(self, expected=0):
        families, ledger = self.root / "families.csv", self.root / "assignments.csv"
        families.write_bytes(csv_bytes(self.groups))
        ledger.write_bytes(csv_bytes(self.ledger))
        self.lock = self.root / "audited" / "lock.json"
        return self.cli("preflight", "--families", families, "--assignments", ledger,
                        "--provenance", "invented fixture", "--fictional", "--out", self.lock.parent,
                        expected=expected)

    def test_legacy_locks_need_a_new_reservation_audit(self):
        self.make_lock()
        lock = obj(self.lock)
        self.assertEqual(lock["reservation_policy_sha256"], f.reservations.POLICY_SHA256)
        for key, value in (("format", "crosstune-adaptation-lock-v1"), ("reservation_policy_sha256", "0" * 64)):
            self.lock.write_bytes(f.packed(lock | {key: value}))
            with self.assertRaisesRegex(ValueError, "rerun preflight or export"):
                f.read_lock(self.lock, self.catalog)

    def test_preflight_rejects_copied_withdrawn_prompt_before_writing_lock(self):
        copied = '  PLAY   "JUST THE WAY YOU ARE (STEVE SMART & WESTFUNK CLUB MIX)"!!!'
        self.add("dev", "renamed-fixture", copied, ["d"], EN)
        self.assertIn("withdrawn", self.make_lock(expected=2))
        self.assertFalse(self.lock.exists())

    def fit(self, seed=37, out="en", extra=()):
        model = self.root / out / "model.json"
        self.cli("fit-source", "--lock", self.lock, "--train-dir", self.root, "--seed", seed,
                 "--out", model.parent, *extra)
        return model

    def adapt(self, model, k, out, expected=0, extra=()):
        return self.cli("adapt", "--lock", self.lock, "--source-model", model, "--train-dir",
                        self.root, "--budget", k, "--out", self.root / out, *extra, expected=expected)

    def prompts(self):
        prompts = [{k: row[k] for k in f.PROMPT} for row in reversed(self.rows["test"])]
        path = self.root / "prompts.jsonl"
        path.write_bytes(lines(prompts))
        return path

    def predict(self, model, prompts, out, expected=0, extra=()):
        return self.cli("predict", "--lock", self.lock, "--model", model, "--queries", prompts,
                        "--role", "test", "--out", self.root / out, *extra, expected=expected)

    def base(self, role):
        folder = self.root / ("backbone-" + role)
        folder.mkdir()
        records = self.rows[role]
        data = lines([{"example_id": r["example_id"], "ranked_song_ids": ["x", "s"]} for r in records])
        (folder / "predictions.jsonl").write_bytes(data)
        (folder / "manifest.json").write_bytes(f.packed({
            "method": "fictional-frozen-ranks", "config_sha256": f.sha(b"fictional revision and config"),
            "query_set_sha256": f.query_set_sha256({r["example_id"]: r for r in records}),
            "predictions_sha256": f.sha(data), "catalog_sha256": self.catalog.sha256}))
        return folder

    def test_end_to_end_three_arms_and_evaluator_contract(self):
        report = json.loads(self.make_lock())
        self.assertTrue(report["metadata_ready_for_full_design"])
        self.assertEqual(report["accepted_family_counts"][f.TARGET], 2)
        lock = obj(self.lock)
        for role in ("dev", "test"):
            for item in lock["partitions"][role].values():
                self.assertEqual(set(item), {"query_sha256", "normalized_query_sha256"})
        # No target file, prompts, gold test file or retrieval caches exist during English fit.
        (self.root / "source_train.jsonl").write_bytes(lines(self.rows[f.SOURCE]))
        en = self.fit()
        self.assertEqual(obj(en)["target"]["actual_examples"], 0)
        self.assertNotEqual(obj(en)["weights"], [0.0] * 3)
        (self.root / "target_train.jsonl").write_bytes(lines(reversed(self.rows[f.TARGET])))
        self.adapt(en, 50, "k50")
        self.adapt(en, 200, "k200")
        child = [self.root / d / "model.json" for d in ("k50", "k200")]
        small, big = (obj(m) for m in child)
        for k, m in ((50, small), (200, big)):
            self.assertEqual(m["source_checkpoint_sha256"], f.sha(en.read_bytes()))
            self.assertEqual(m["target"]["actual_examples"], k)
            self.assertEqual(len(set(m["target"]["example_ids"])), k)
            self.assertEqual(sum(m["target"]["conditions"].values()), k)
        self.assertEqual(small["target"]["example_ids"], big["target"]["example_ids"][:50])
        self.assertNotEqual(small["weights"], obj(en)["weights"])
        self.assertIn("English-only checkpoint", self.adapt(child[0], 200, "chained", expected=2))
        # The independent evaluator owns the gold. Derive ONLY its blind view after fit.
        queries = self.prompts()
        raw_pairs = sorted((r["example_id"], r["query_text"]) for r in self.rows["test"])
        expected_query_hash = hashlib.sha256(json.dumps(
            raw_pairs, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
        labels = set()
        for i, model in enumerate([en, *child]):
            out = f"predict-{i}"
            self.predict(model, queries, out)
            bundle = self.root / out
            data = (bundle / "predictions.jsonl").read_bytes()
            meta = obj(bundle / "manifest.json")
            labels.add(meta["method"])
            self.assertEqual(meta["data_kind"], "fictional_fixture")
            self.assertEqual(meta["query_set_sha256"], expected_query_hash)
            self.assertEqual(meta["catalog_sha256"], hashlib.sha256(self.cat.read_bytes()).hexdigest())
            self.assertEqual(meta["predictions_sha256"], hashlib.sha256(data).hexdigest())
            rows = [json.loads(line) for line in data.splitlines()]
            self.assertEqual([r["example_id"] for r in rows], [eid for eid, _ in raw_pairs])
            for row in rows:
                self.assertEqual(set(row), {"example_id", "ranked_song_ids"})
                self.assertCountEqual(row["ranked_song_ids"], self.catalog.rows.keys())
        self.assertEqual(len(labels), 3)

    def test_deterministic_models_invariant_to_pool_order_seed_controls_prefix(self):
        self.make_lock()
        (self.root / "source_train.jsonl").write_bytes(lines(self.rows[f.SOURCE]))
        en = self.fit()
        target = self.root / "target_train.jsonl"
        target.write_bytes(lines(self.rows[f.TARGET]))
        self.adapt(en, 50, "a")
        target.write_bytes(lines(reversed(self.rows[f.TARGET])))
        self.adapt(en, 50, "b")
        self.assertEqual((self.root/"a/model.json").read_bytes(), (self.root/"b/model.json").read_bytes())
        # The 50-label run does not even require delivery of the other 155 prompts/labels.
        selected = set(obj(self.root/"a/model.json")["target"]["example_ids"])
        target.write_bytes(lines(r for r in self.rows[f.TARGET] if r["example_id"] in selected))
        self.adapt(en, 50, "selected-only")
        self.assertEqual((self.root/"a/model.json").read_bytes(),
                         (self.root/"selected-only/model.json").read_bytes())
        target.write_bytes(lines(self.rows[f.TARGET]))
        other = self.fit(73, "other")
        self.adapt(other, 50, "c")
        self.assertNotEqual(obj(self.root/"a/model.json")["target"]["example_ids"],
                            obj(self.root/"c/model.json")["target"]["example_ids"])

    def test_explicit_insufficiency_partial_freeze_and_no_overwrite(self):
        self.ledger = [a for a in self.ledger if a["role"] != f.TARGET or a["example_id"] < "t-060"]
        report = json.loads(self.make_lock(expected=2))
        self.assertEqual(report["target_budget_available"], {"50": True, "200": False})
        (self.root / "source_train.jsonl").write_bytes(lines(self.rows[f.SOURCE]))
        en = self.fit()
        self.assertIn("only 60 assigned", self.adapt(en, 200, "impossible", expected=2))
        self.assertFalse((self.root/"impossible").exists())
        (self.root / "target_train.jsonl").write_bytes(lines(self.rows[f.TARGET][:60]))
        self.adapt(en, 50, "ok")
        self.assertIn("File exists", self.adapt(en, 50, "ok", expected=2))

    def test_split_checks_every_accepted_id_not_titles_or_first_gold(self):
        # Two unrelated "Intro" titles remain distinct. An alias/remix in the SECOND
        # accepted position must nevertheless veto the entire crossing assignment.
        self.audit()
        for role, first, leaked in (("dev", "d", "s-remix"), ("test", "he", "t-alt"),
                                    ("test", "h", "d")):
            ledger = copy.deepcopy(self.ledger)
            row = next(a for a in ledger if a["role"] == role and first in json.loads(a["accepted_song_ids"]))
            row["accepted_song_ids"] = json.dumps([first, leaked])
            with self.subTest(role=role, leaked=leaked), self.assertRaisesRegex(ValueError, "family"):
                self.audit(ledger)
        # A source/target alias can even have a translated or entirely different title.
        groups = copy.deepcopy(self.groups)
        next(g for g in groups if g["song_id"] == "t-alt")["split_group_id"] = "work-s"
        with self.assertRaisesRegex(ValueError, "family"):
            self.audit(groups=groups)

    def test_no_proposals_missing_or_duplicate_groups(self):
        for bad in (self.groups[:-1], self.groups + self.groups[:1],
                    [{"song_id": g["song_id"], "split_group_suggestion": g["split_group_id"]}
                     for g in self.groups]):
            with self.subTest(bad=bad[-1]), self.assertRaises(ValueError):
                self.audit(groups=bad)
        report = json.loads(self.cli("preflight", expected=2))
        self.assertIsNone(report["counts"])
        self.assertEqual(set(report["missing_metadata"]), {"families", "assignments"})

    def test_review_conditions_and_accepted_ids_are_not_inferred(self):
        for field, value in (("condition", MIX), ("review_status", "pending"), ("role", "pilot"),
                             ("accepted_song_ids", '["s","unknown"]'), ("accepted_song_ids", '["s","s"]'),
                             ("accepted_song_ids", '[]'), ("accepted_song_ids", '[7]'),
                             ("normalized_query_sha256", self.ledger[1]["normalized_query_sha256"]),
                             ("example_id", self.ledger[1]["example_id"])):
            ledger = [dict(self.ledger[0], **{field: value}), *self.ledger[1:]]
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.audit(ledger)
        ledger = [dict(self.ledger[0], accepted_song_ids='["s","t-alt"]'), *self.ledger[1:]]
        with self.assertRaisesRegex(ValueError, "title language"):
            self.audit(ledger)
        self.catalog.rows["s"]["split"] = "test"
        with self.assertRaisesRegex(ValueError, "catalog split"):
            self.audit()

    def test_foreign_changed_incomplete_or_labeled_inputs_are_rejected(self):
        self.make_lock()
        src = self.root / "source_train.jsonl"
        record = self.rows[f.SOURCE][0]
        for rows in ([dict(record, condition=MIX)], [dict(record, accepted_song_ids=["s-remix"])],
                     [dict(record, query_text="")], [record, record], self.rows["dev"]):
            src.write_bytes(lines(rows))
            self.cli("fit-source", "--lock", self.lock, "--seed", 37, "--train-dir", self.root,
                     "--out", self.root/"bad", expected=2)
        src.write_bytes(lines([record]))
        model = self.fit()
        path = self.prompts()
        prompt_rows = [json.loads(line) for line in path.read_bytes().splitlines()]
        for rows in (self.rows["test"], prompt_rows[:1], [prompt_rows[0]] * 3,
                     [dict(prompt_rows[0], query_text=prompt_rows[0]["query_text"].strip()), *prompt_rows[1:]]):
            path.write_bytes(lines(rows))
            self.predict(model, path, "bad", expected=2)
        self.cat.write_bytes(self.cat.read_bytes() + b"\n")
        self.assertIn("catalog bytes", self.predict(model, path, "bad", expected=2))

    def test_labels_cause_weight_and_ranking_changes_ties_stable(self):
        h, other = (run.Head(self.catalog, [0.0] * 3) for _ in range(2))
        q = "Find Paper Lantern by Ochre Owls"
        self.assertEqual(h.rank(q, None), sorted(self.catalog.rows))
        h.update(q, {"s", "s-remix"}, None, run.config())
        other.update(q, {"x"}, None, run.config())
        self.assertNotEqual(h.weights, other.weights)
        self.assertIn(h.rank(q, None)[0], ("s", "s-remix"))
        self.assertNotEqual(h.rank(q, None)[0], other.rank(q, None)[0])

    def test_optional_frozen_ranks_are_matched_to_role_prompts_catalog_and_config(self):
        self.make_lock()
        (self.root / "source_train.jsonl").write_bytes(lines(self.rows[f.SOURCE]))
        (self.root / "target_train.jsonl").write_bytes(lines(self.rows[f.TARGET]))
        model = self.fit(extra=("--base-ranks", self.base(f.SOURCE)))
        self.assertEqual(len(obj(model)["weights"]), 4)
        self.adapt(model, 50, "a", extra=("--base-ranks", self.base(f.TARGET)))
        parent = self.root/"a/model.json"
        test = self.base("test")
        path = self.prompts()
        self.predict(parent, path, "ok", extra=("--base-ranks", test))
        self.assertIn("frozen training backbone", self.predict(parent, path, "bad", expected=2))
        meta = obj(test/"manifest.json")
        for key in ("query_set_sha256", "catalog_sha256", "predictions_sha256", "config_sha256"):
            (test/"manifest.json").write_bytes(f.packed(dict(meta, **{key: "0" * 64})))
            self.predict(parent, path, "bad", expected=2, extra=("--base-ranks", test))
        wrong = lines([{"example_id": r["example_id"], "ranked_song_ids": ["made-up-id"]}
                       for r in self.rows["test"]])
        (test/"predictions.jsonl").write_bytes(wrong)
        (test/"manifest.json").write_bytes(f.packed(dict(meta, predictions_sha256=f.sha(wrong))))
        self.assertIn("invalid backbone ranking",
                      self.predict(parent, path, "bad", expected=2, extra=("--base-ranks", test)))


if __name__ == "__main__":
    unittest.main()
