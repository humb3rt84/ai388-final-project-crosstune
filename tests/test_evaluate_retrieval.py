import unittest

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
