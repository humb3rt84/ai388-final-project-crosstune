import json
import tempfile
import unittest
from pathlib import Path

from scripts.evaluate_retrieval import summarize_predictions


class RetrievalEvaluationTests(unittest.TestCase):
    def test_metrics_keep_methods_and_language_conditions_separate(self):
        predictions = [
            {"method": "exact", "condition": "EN_cmd_EN_title", "first_accepted_rank": 1},
            {"method": "exact", "condition": "EN_cmd_ES_title", "first_accepted_rank": None},
            {"method": "exact", "condition": "EN_cmd_ES_title", "first_accepted_rank": 5},
            {"method": "fuzzy", "condition": "EN_cmd_ES_title", "first_accepted_rank": 6},
        ]

        actual = {
            (row["method"], row["condition"]): (
                row["n"], row["top1_accuracy"], row["hit_at_5"]
            )
            for row in summarize_predictions(predictions)
        }

        self.assertEqual(actual, {
            ("exact", "EN_cmd_EN_title"): (1, 1.0, 1.0),
            ("exact", "EN_cmd_ES_title"): (2, 0.0, 0.5),
            ("fuzzy", "EN_cmd_ES_title"): (1, 0.0, 0.0),
        })


class PredictionWriterTests(unittest.TestCase):
    def test_first_accepted_rank_handles_cutoffs_misses_and_alternatives(self):
        from scripts.evaluate_retrieval import first_accepted_rank

        cases = [
            (["a", "b"], ["a"], 1),
            (["a", "b", "c", "d", "e"], ["e"], 5),
            (["a", "b", "c", "d", "e", "f"], ["f"], 6),
            (["a", "b"], ["c"], None),
            ([], ["a"], None),
            (["x", "b", "a"], ["a", "b"], 2),
        ]
        for ranked, accepted, expected in cases:
            with self.subTest(ranked=ranked, accepted=accepted):
                self.assertEqual(first_accepted_rank(ranked, accepted), expected)

    def test_ranker_predictions_survive_jsonl_round_trip(self):
        from scripts.evaluate_retrieval import evaluate_requests, write_predictions

        catalog = [
            {"song_id": "long", "title": "Luz de Luna", "primary_artist": "Mar Azul"},
            {"song_id": "short", "title": "Luna", "primary_artist": "Mar Azul"},
        ]
        requests = [
            {
                "example_id": "fixture_01",
                "query_text": "Play Luz de Luna by Mar Azul",
                "accepted_song_ids": ["long"],
                "condition": "EN_cmd_ES_title",
            },
            {
                "example_id": "fixture_02",
                "query_text": "Play Lz de Luna by Mar Azul",
                "accepted_song_ids": ["long"],
                "condition": "EN_cmd_ES_title",
            },
        ]

        predictions = evaluate_requests(catalog, requests)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "predictions.jsonl"
            write_predictions(output, predictions)
            saved = [
                json.loads(line)
                for line in output.read_text(encoding="utf-8").splitlines()
            ]

        self.assertEqual(saved, predictions)
        self.assertEqual(len(saved), 4)
        self.assertEqual(
            {
                (row["method"], row["example_id"]): (
                    row["ranked_song_ids"], row["first_accepted_rank"]
                )
                for row in saved
            },
            {
                ("exact", "fixture_01"): (["long", "short"], 1),
                ("exact", "fixture_02"): (["short"], None),
                ("fuzzy", "fixture_01"): (["long", "short"], 1),
                ("fuzzy", "fixture_02"): (["short", "long"], 2),
            },
        )
