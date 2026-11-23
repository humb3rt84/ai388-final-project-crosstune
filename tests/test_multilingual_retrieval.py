"""Fictional embeddings; no model downloads or benchmark requests."""

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.multilingual_retrieval import rank_embeddings


class MultilingualRankingTests(unittest.TestCase):
    def test_full_rankings_and_song_id_tie_break(self):
        actual = rank_embeddings(
            ["b", "a", "c"],
            [[1, 0], [1, 0], [0, 1]],
            [[1, 0], [0, 1]],
        )
        self.assertEqual(actual, [
            ["a", "b", "c"],
            ["c", "a", "b"],
        ])

    def test_reordering_catalog_preserves_rankings(self):
        queries = [[1, 0]]
        first = rank_embeddings(
            ["b", "a", "c"],
            [[1, 0], [1, 0], [0, 1]],
            queries,
        )
        reordered = rank_embeddings(
            ["c", "b", "a"],
            [[0, 1], [1, 0], [1, 0]],
            queries,
        )
        self.assertEqual(first, reordered)

    def test_invalid_embeddings_and_ids_are_rejected(self):
        cases = [
            (["a", "a"], [[1, 0], [0, 1]], [[1, 0]]),
            (["a"], [[1, 0], [0, 1]], [[1, 0]]),
            (["a"], [[1, 0]], [[1, 0, 0]]),
            (["a"], [[float("nan"), 0]], [[1, 0]]),
            (["a"], [[1, 0]], [[float("inf"), 0]]),
            (["a"], [[0, 0]], [[1, 0]]),
            (["a"], [[2, 0]], [[1, 0]]),
        ]
        for ids, candidates, queries in cases:
            with self.subTest(ids=ids, candidates=candidates, queries=queries):
                with self.assertRaises(ValueError):
                    rank_embeddings(ids, candidates, queries)


class PredictionBundleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.catalog = self.root / "catalog.csv"
        with self.catalog.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerows([
                ["song_id", "title", "primary_artist"],
                ["a", "Luz", "Mar Azul"],
                ["b", "Luna", "Mar Azul"],
            ])
        self.prompts = [
            {"example_id": "q2", "query_text": "Pon Luna "},
            {"example_id": "q1", "query_text": "Play Lúz"},
        ]
        self.rankings = [["b", "a"], ["a", "b"]]
        self.config = {"model_id": "fictional-encoder", "revision": "fixture"}

    def write_bundle(self, name, prompts=None, rankings=None):
        from scripts.multilingual_retrieval import write_prediction_bundle

        output = self.root / name
        write_prediction_bundle(
            output, self.catalog,
            self.prompts if prompts is None else prompts,
            self.rankings if rankings is None else rankings,
            self.config,
        )
        return output

    def test_predictions_and_fingerprints_match_exact_inputs(self):
        output = self.write_bundle("run")
        raw = (output / "predictions.jsonl").read_bytes()
        rows = [json.loads(line) for line in raw.splitlines()]
        manifest = json.loads((output / "manifest.json").read_text())

        self.assertEqual(rows, [
            {"example_id": "q1", "ranked_song_ids": ["a", "b"]},
            {"example_id": "q2", "ranked_song_ids": ["b", "a"]},
        ])
        pairs = sorted((row["example_id"], row["query_text"]) for row in self.prompts)
        query_bytes = json.dumps(
            pairs, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        config_bytes = json.dumps(
            self.config, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")

        self.assertEqual(manifest["catalog_sha256"],
                         hashlib.sha256(self.catalog.read_bytes()).hexdigest())
        self.assertEqual(manifest["predictions_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(manifest["query_set_sha256"], hashlib.sha256(query_bytes).hexdigest())
        self.assertEqual(manifest["config_sha256"], hashlib.sha256(config_bytes).hexdigest())

        reordered = self.write_bundle(
            "reordered", list(reversed(self.prompts)), list(reversed(self.rankings))
        )
        other = json.loads((reordered / "manifest.json").read_text())
        self.assertEqual(manifest["query_set_sha256"], other["query_set_sha256"])
        self.assertEqual(raw, (reordered / "predictions.jsonl").read_bytes())

        changed = [dict(self.prompts[0], query_text="Pon Luna"), self.prompts[1]]
        changed_output = self.write_bundle("changed", changed)
        changed_manifest = json.loads((changed_output / "manifest.json").read_text())
        self.assertNotEqual(manifest["query_set_sha256"],
                            changed_manifest["query_set_sha256"])

    def test_invalid_prompts_and_rankings_leave_no_output(self):
        from prepare_data import DataError

        cases = [
            (
                [dict(self.prompts[0], accepted_song_ids=["b"]), self.prompts[1]],
                self.rankings,
                "Prompts must contain only example_id and query_text",
            ),
            (
                [self.prompts[0], self.prompts[0]],
                self.rankings,
                "Duplicate example_id",
            ),
            (
                self.prompts, [["b"], ["a", "b"]],
                "expected each catalog ID exactly once",
            ),
            (
                self.prompts, [["b", "b"], ["a", "b"]],
                "expected each catalog ID exactly once",
            ),
            (
                self.prompts, [["b", "unknown"], ["a", "b"]],
                "expected each catalog ID exactly once",
            ),
            (
                self.prompts, self.rankings[:1],
                "Expected one ranking per prompt",
            ),
        ]
        for index, (prompts, rankings, message) in enumerate(cases):
            name = f"invalid-{index}"
            with self.subTest(index=index):
                with self.assertRaisesRegex(DataError, message):
                    self.write_bundle(name, prompts, rankings)
                self.assertFalse((self.root / name).exists())

    def test_existing_bundle_is_preserved(self):
        from prepare_data import DataError

        output = self.write_bundle("existing")
        original = (output / "predictions.jsonl").read_bytes()
        with self.assertRaises(DataError):
            self.write_bundle("existing")
        self.assertEqual(original, (output / "predictions.jsonl").read_bytes())



    def test_cli_writes_bundle_with_pinned_model(self):
        import io
        import types
        import numpy as np
        from contextlib import redirect_stdout
        from unittest.mock import Mock, patch

        from scripts.multilingual_retrieval import main

        config_path = (
            Path(__file__).resolve().parents[1]
            / "configs/multilingual_minilm.json"
        )
        config = json.loads(config_path.read_text(encoding="utf-8"))
        prompts_path = self.root / "prompts.jsonl"
        prompts_path.write_text(
            "".join(json.dumps(row) + chr(10) for row in self.prompts),
            encoding="utf-8",
        )

        encoder = Mock()
        encoder.encode.side_effect = [
            np.array([[1, 0], [0, 1]], dtype=np.float32),
            np.array([[0, 1], [1, 0]], dtype=np.float32),
        ]
        constructor = Mock(return_value=encoder)
        fake_module = types.ModuleType("sentence_transformers")
        fake_module.SentenceTransformer = constructor
        output = self.root / "cli-output"

        with patch.dict("sys.modules", {"sentence_transformers": fake_module}):
            with patch("importlib.metadata.version", return_value="fixture-1.0"):
                with redirect_stdout(io.StringIO()):
                    result = main([
                        "--catalog", str(self.catalog),
                        "--queries", str(prompts_path),
                        "--config", str(config_path),
                        "--out", str(output),
                        "--device", "cpu",
                    ])

        self.assertEqual(result, 0)
        constructor.assert_called_once_with(
            config["model_id"],
            revision=config["model_revision"],
            device="cpu",
            trust_remote_code=False,
        )
        encoder.float.assert_called_once_with()
        encoder.eval.assert_called_once_with()

        rows = [
            json.loads(line)
            for line in (output / "predictions.jsonl").read_text().splitlines()
        ]
        self.assertEqual(rows, [
            {"example_id": "q1", "ranked_song_ids": ["a", "b"]},
            {"example_id": "q2", "ranked_song_ids": ["b", "a"]},
        ])
        manifest = json.loads((output / "manifest.json").read_text())
        self.assertEqual(manifest["prediction_count"], 2)
        self.assertEqual(
            manifest["producer_config"]["model_revision"],
            config["model_revision"],
        )
        self.assertEqual(
            manifest["producer_config"]["libraries"]["sentence-transformers"],
            "fixture-1.0",
        )

    def test_cli_preserves_existing_output_before_model_load(self):
        import io
        import types
        from contextlib import redirect_stderr
        from unittest.mock import Mock, patch

        from scripts.multilingual_retrieval import main

        output = self.root / "existing-cli"
        output.mkdir()
        sentinel = output / "keep.txt"
        sentinel.write_text("preserve this", encoding="utf-8")

        constructor = Mock()
        fake_module = types.ModuleType("sentence_transformers")
        fake_module.SentenceTransformer = constructor

        with patch.dict("sys.modules", {"sentence_transformers": fake_module}):
            with redirect_stderr(io.StringIO()) as errors:
                result = main([
                    "--catalog", str(self.catalog),
                    "--queries", str(self.root / "unused.jsonl"),
                    "--config", str(self.root / "unused.json"),
                    "--out", str(output),
                ])

        self.assertEqual(result, 2)
        self.assertIn("Output path already exists", errors.getvalue())
        constructor.assert_not_called()
        self.assertEqual(sentinel.read_text(), "preserve this")


class EncodingTests(unittest.TestCase):
    def test_encoder_receives_candidate_identities_and_exact_prompt_text(self):
        import numpy as np
        from unittest.mock import Mock, call

        from scripts.multilingual_retrieval import encode_rankings

        config_path = Path(__file__).resolve().parents[1] / "configs/multilingual_minilm.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        encoder = Mock()
        encoder.encode.side_effect = [
            np.array([[1, 0], [0, 1]], dtype=np.float32),
            np.array([[0, 1]], dtype=np.float32),
        ]

        rankings = encode_rankings(
            encoder,
            [
                {"song_id": "a", "title": "Lúz", "primary_artist": "Mar Azul"},
                {"song_id": "b", "title": "Luna", "primary_artist": "Mar Azul"},
            ],
            [{"example_id": "q1", "query_text": "Pon Luna "}],
            config,
        )

        self.assertEqual(rankings, [["b", "a"]])
        self.assertEqual(encoder.max_seq_length, 128)
        options = {
            "batch_size": 32,
            "normalize_embeddings": True,
            "precision": "float32",
            "convert_to_numpy": True,
            "show_progress_bar": False,
        }
        self.assertEqual(encoder.encode.call_args_list, [
            call(["Lúz by Mar Azul", "Luna by Mar Azul"], **options),
            call(["Pon Luna "], **options),
        ])
