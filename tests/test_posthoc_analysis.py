"""Checks for post hoc replay validation and exact paired tests."""

import unittest

from scripts.posthoc_analysis import (
    first_accepted_rank,
    mcnemar,
    signflip,
    validate_replay,
)


class ReplayValidationTests(unittest.TestCase):
    def test_matching_weights_and_complete_rankings_pass(self):
        validate_replay(
            [1.0, 2.0], [1.0, 2.0],
            {"q": ["a", "b", "c"]},
            {"q": ["a", "b", "c"]},
        )

    def test_changed_or_missing_weight_is_rejected(self):
        for weights in ([1.0, 3.0], [1.0]):
            with self.subTest(weights=weights):
                with self.assertRaisesRegex(ValueError, "weights"):
                    validate_replay(
                        weights, [1.0, 2.0],
                        {"q": ["a", "b"]}, {"q": ["a", "b"]},
                    )

    def test_changed_tail_is_rejected_even_when_gold_rank_matches(self):
        actual = ["a", "c", "b"]
        archived = ["a", "b", "c"]
        self.assertEqual(
            first_accepted_rank(actual, ["a"]),
            first_accepted_rank(archived, ["a"]),
        )
        with self.assertRaisesRegex(ValueError, "complete rankings"):
            validate_replay(
                [1.0], [1.0], {"q": actual}, {"q": archived},
            )

    def test_missing_or_extra_prompt_is_rejected(self):
        for actual in ({}, {"q": ["a"], "extra": ["a"]}):
            with self.subTest(actual=actual):
                with self.assertRaisesRegex(ValueError, "complete rankings"):
                    validate_replay(
                        [1.0], [1.0], actual, {"q": ["a"]},
                    )


class ExactPairedTestTests(unittest.TestCase):
    def test_mcnemar_known_discordant_counts_and_symmetry(self):
        self.assertEqual(mcnemar(7, 2), 0.1796875)
        self.assertEqual(mcnemar(2, 7), 0.1796875)

    def test_mcnemar_no_discordance_and_balanced_counts(self):
        self.assertEqual(mcnemar(0, 0), 1.0)
        self.assertEqual(mcnemar(4, 4), 1.0)

    def test_signflip_known_small_cases(self):
        self.assertEqual(signflip([1, 1, 1]), 0.25)
        self.assertEqual(signflip([1, -1]), 1.0)
        self.assertEqual(signflip([0, 0]), 1.0)
        self.assertEqual(signflip([0, 1, 1]), 0.5)

    def test_signflip_rejects_unsupported_enumeration_size(self):
        with self.assertRaises(ValueError):
            signflip([1] * 23)


if __name__ == "__main__":
    unittest.main()
