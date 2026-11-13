import unittest

from scripts.retrieval_baselines import rank_exact, rank_fuzzy


CATALOG = [
    {"song_id": "s1", "title": "Luz de Luna", "primary_artist": "Mar Azul"},
    {"song_id": "s2", "title": "Luz de Luna", "primary_artist": "Río Norte"},
    {"song_id": "s3", "title": "Luna", "primary_artist": "Mar Azul"},
    {"song_id": "s4", "title": "Volverás", "primary_artist": "Río Norte"},
]


class RetrievalBaselineTests(unittest.TestCase):
    def test_exact_match(self):
        cases = [
            ("Play LUZ DE LUNA by Río Norte!", ["s2"]),
            ("Pon Luz de Luna de Mar Azul", ["s1"]),
            ("Play Lunatic", []),
            ("Play a song", []),
        ]
        for query, expected in cases:
            with self.subTest(query=query):
                self.assertEqual(rank_exact(query, CATALOG)[:1], expected)

    def test_fuzzy_match(self):
        cases = [
            ("Play Luz de Lna by Mar Azul", ["s1"]),
            ("Pon Volveras de Rio Norte", ["s4"]),
            ("Play Luz de Luna by Rio Norte", ["s2"]),
            ("What is the weather tomorrow?", []),
        ]
        for query, expected in cases:
            with self.subTest(query=query):
                self.assertEqual(rank_fuzzy(query, CATALOG)[:1], expected)

    def test_fuzzy_short_exact_title_outranks_longer_title_with_typo(self):
        catalog = [
            {"song_id": "long", "title": "Luz de Luna", "primary_artist": "Mar Azul"},
            {"song_id": "short", "title": "Luna", "primary_artist": "Mar Azul"},
        ]
        self.assertEqual(
            rank_fuzzy("Play Lz de Luna by Mar Azul", catalog),
            ["short", "long"],
        )
