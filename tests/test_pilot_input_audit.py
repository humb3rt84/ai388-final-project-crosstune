import subprocess
import tempfile
import unittest
from pathlib import Path
from scripts import audit_pilot_inputs as audit


class PilotInputAuditTests(unittest.TestCase):
    def test_provenance_requires_reviewed_bytes_not_just_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"catalog.csv"
            def git(*args):
                return subprocess.check_output(["git", "-C", tmp, *args], text=True).strip()
            git("init", "-q")
            path.write_text("example\n", encoding="utf-8")
            git("add", path.name)
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                "-c", "commit.gpgsign=false", "commit", "-qm", "Fixture")
            provenance = {"catalog_commit":git("rev-parse", "HEAD"), "catalog_path":path.name}
            self.assertEqual(audit.verify_snapshot(path, provenance), git("rev-parse", "HEAD:catalog.csv"))
            path.write_text("changed\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "bytes differ"):
                audit.verify_snapshot(path, provenance)

    def test_index_rejects_duplicates_and_blanks(self):
        for rows in ([{"id": "q"}, {"id": "q"}], [{"id": " "}]):
            with self.assertRaises(ValueError):
                audit.index(rows, "id")

    def test_family_suggestion_is_not_an_automatic_accepted_id(self):
        def row(title, artist, family):
            return dict(title=title, primary_artist=artist, split_group_id=family, review_status="pending")
        cat = {"a":row("Vía", "Sol", "f"), "b":row("Via (edit)", "Sol", "other"),
               "c":row("Unrelated", "Sol", "f"), "d":row("Via", "Luna", "g")}
        accepted = ["a"]
        alternatives = audit.review_queue(cat, cat["a"], accepted)
        self.assertEqual([(r["song_id"], r["same_family"]) for r in alternatives], [("b", False), ("c", True)])
        self.assertEqual(accepted, ["a"])
