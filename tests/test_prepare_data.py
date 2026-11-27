"""Offline tests. All artists, recordings, reviews and queries here are fixtures."""

import argparse
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from uuid import NAMESPACE_URL, uuid5

import prepare_data as data


def fixture_mbid(name):
    return str(uuid5(NAMESPACE_URL, "https://fixtures.invalid/" + name))


def fixture_catalog(per_language=10):
    rows = []
    languages = {}
    for language in ("en", "es"):
        for index in range(per_language):
            artist_id = fixture_mbid(f"{language}-artist-{index % 2}")
            recording_id = fixture_mbid(f"{language}-recording-{index}")
            title = f"English fixture {index}" if language == "en" else f"Canción de prueba {index}"
            artist = f"Fixture artist {language} {index % 2}"
            key = data.song_id(artist_id, title)
            rows.append({
                "song_id": key, "title": title, "primary_artist": artist,
                "primary_artist_mbid": artist_id,
                "artist_credits_json": json.dumps([artist]),
                "recording_candidates_json": json.dumps([{
                    "mbid": recording_id, "title": title, "artist_credit": artist, "disambiguation": "",
                }]),
                "metadata_source_url": f"https://musicbrainz.org/recording/{recording_id}",
                "metadata_license": "CC0-1.0", "sampling_group": "test_fixture_only",
            })
            languages[key] = language
    return rows, languages


def fixture_collection(path, approved=True, per_language=10):
    rows, languages = fixture_catalog(per_language)
    review = [{
        "song_id": row["song_id"], "title": row["title"], "primary_artist": row["primary_artist"],
        "title_language": languages[row["song_id"]] if approved else "unknown",
        "review_status": "approved" if approved else "pending",
        "reviewer_id": "fixture-reviewer" if approved else "",
        "split_group_id": data.default_group(row), "review_notes": "TEST FIXTURE, not a real review",
    } for row in rows]
    data.save_bundle(path, {
        "catalog_candidates.csv": data.csv_text(rows, data.CATALOG_FIELDS),
        "catalog_review.csv": data.csv_text(review, data.REVIEW_FIELDS),
    }, {"artifact_type": "collection"}, mutable_files=["catalog_review.csv"])
    return rows, review


def fixture_build(collection, out, size=20, audit=None, review=None):
    data.build(argparse.Namespace(collection=collection, out=out, size=size, seed=3882026, audit=audit, review=review))
    return data.validate_dataset(out)


class IdentityTests(unittest.TestCase):
    def test_unicode_identity_preserves_accents_but_unifies_composition(self):
        artist = fixture_mbid("artist")
        self.assertEqual(data.song_id(artist, "Callaíta"), data.song_id(artist, "Callai\u0301ta"))
        self.assertNotEqual(data.song_id(artist, "Callaíta"), data.song_id(artist, "Callaita"))
        self.assertEqual(data.normalized("  A  SONG "), "a song")
        self.assertEqual(data.folded("Callaíta!"), data.folded("Callaita"))

    def test_unicode_offsets_do_not_find_artist_inside_title(self):
        query, start, end, artist_start, artist_end = data.render_query(
            "Play {title} by {artist}.", "Beyoncé's canción 🎵", "Beyoncé"
        )
        self.assertEqual(query[start:end], "Beyoncé's canción 🎵")
        self.assertEqual(query[artist_start:artist_end], "Beyoncé")
        self.assertGreater(artist_start, end)

    def test_invalid_mbid(self):
        with self.assertRaises(data.DataError):
            data.mbid("CT-not-a-recording")

    def test_duplicate_catalog_id(self):
        rows, _ = fixture_catalog()
        with self.assertRaisesRegex(data.DataError, "Duplicate"):
            data.check_catalog(rows + [rows[0]])

    def test_conflicting_recording_provenance(self):
        rows, _ = fixture_catalog()
        rows[0]["metadata_source_url"] = "https://example.invalid/unrelated"
        with self.assertRaisesRegex(data.DataError, "source URL"):
            data.check_catalog(rows)


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name) / "cache"

    @staticmethod
    def response(payload):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(payload).encode("utf-8")
        return response

    def test_online_contact_required(self):
        for contact in (None, "not a URL", "https://example.org/\nheader", "http://example.org"):
            with self.subTest(contact=contact), self.assertRaises(data.DataError):
                data.MusicBrainzClient(self.cache, contact)

    def test_cache_supports_identical_offline_replay(self):
        payload = {"artists": [], "count": 0}
        with patch.object(data, "urlopen", return_value=self.response(payload)) as network:
            client = data.MusicBrainzClient(self.cache, "https://example.org/contact")
            self.assertEqual(client.get("artist", {"query": "fixture"}), payload)
            self.assertEqual(client.get("artist", {"query": "fixture"}), payload)
            network.assert_called_once()
            request = network.call_args.args[0]
            self.assertIn("CrossTuneData/", request.get_header("User-agent"))
        with patch.object(data, "urlopen", side_effect=AssertionError("network not allowed")):
            offline = data.MusicBrainzClient(self.cache, offline=True)
            self.assertEqual(offline.get("artist", {"query": "fixture"}), payload)
            self.assertEqual(offline.requests, client.requests[:1])

    def test_offline_miss_fails(self):
        with self.assertRaisesRegex(data.DataError, "Offline cache miss"):
            data.MusicBrainzClient(self.cache, offline=True).get("artist")

    def test_corrupt_cache_fails_instead_of_downloading(self):
        client = data.MusicBrainzClient(self.cache, "https://example.org")
        with patch.object(data, "urlopen", return_value=self.response({"count": 0})):
            client.get("artist")
        next(self.cache.glob("*.json")).write_text("{broken", encoding="utf-8")
        with patch.object(data, "urlopen", side_effect=AssertionError("must not hide corruption")):
            with self.assertRaisesRegex(data.DataError, "invalid JSON"):
                client.get("artist")

    def test_retry_after_and_minimum_interval(self):
        error = HTTPError("https://example.org", 503, "busy", {"Retry-After": "3"}, io.BytesIO())
        with patch.object(data, "urlopen", side_effect=[error, self.response({"ok": True})]) as network:
            with patch.object(data.time, "sleep") as sleep, patch.object(data.time, "monotonic", return_value=0):
                client = data.MusicBrainzClient(self.cache, "https://example.org")
                self.assertEqual(client.get("artist"), {"ok": True})
                self.assertEqual(network.call_count, 2)
                self.assertIn(unittest.mock.call(3.0), sleep.call_args_list)
                self.assertIn(unittest.mock.call(1.1), sleep.call_args_list)

    def test_nonretryable_http_error_fails_once(self):
        error = HTTPError("https://example.org", 404, "missing", {}, io.BytesIO())
        with patch.object(data, "urlopen", side_effect=error) as network:
            with self.assertRaisesRegex(data.DataError, "HTTP 404"):
                data.MusicBrainzClient(self.cache, "https://example.org").get("artist")
            network.assert_called_once()

    def test_network_failure_has_bounded_retries(self):
        with patch.object(data, "urlopen", side_effect=URLError("unavailable")) as network:
            with patch.object(data.time, "sleep"), self.assertRaisesRegex(data.DataError, "after 4 attempts"):
                data.MusicBrainzClient(self.cache, "https://example.org").get("artist")
            self.assertEqual(network.call_count, 4)

    def test_malformed_api_json_fails(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b"not-json"
        with patch.object(data, "urlopen", return_value=response):
            with self.assertRaisesRegex(data.DataError, "invalid JSON"):
                data.MusicBrainzClient(self.cache, "https://example.org").get("artist")

    def test_ambiguous_artist_is_never_guessed(self):
        client = MagicMock()
        client.get.return_value = {"count": 2, "artists": [
            {"id": fixture_mbid("one"), "name": "Same Name"},
            {"id": fixture_mbid("two"), "name": "Same Name"},
        ]}
        with self.assertRaisesRegex(data.DataError, "Set artist_mbid explicitly"):
            data.resolve_artist(client, {
                "artist_name": "Same Name", "artist_mbid": "", "sampling_group": "fixture",
            })

    def test_recording_page_merges_pairs_and_keeps_credits(self):
        artist_id = fixture_mbid("artist")
        artist = {"artist_mbid": artist_id, "artist_name": "Fixture", "sampling_group": "fixture"}

        def recording(index, title, video=False, first_artist=artist_id):
            return {
                "id": fixture_mbid(f"recording-{index}"), "title": title, "video": video,
                "artist-credit": [{
                    "name": "Fixture", "artist": {"id": first_artist}, "joinphrase": " feat. ",
                }, {
                    "name": "Guest", "artist": {"id": fixture_mbid("guest")}, "joinphrase": "",
                }],
                "disambiguation": "",
            }

        client = MagicMock()
        client.get.return_value = {
            "recording-count": 4, "recording-offset": 0, "recordings": [
                recording(0, "Song"), recording(1, "Song"),
                recording(2, "Video", video=True),
                recording(3, "Guest song", first_artist=fixture_mbid("other")),
            ],
        }
        pool, report = data.recording_pool(client, artist, 5, 1)
        self.assertEqual(len(pool), 1)
        self.assertEqual(len(json.loads(pool[0]["recording_candidates_json"])), 2)
        self.assertEqual(json.loads(pool[0]["artist_credits_json"]), ["Fixture feat. Guest"])
        self.assertEqual(report["skipped_recordings"], {"video": 1, "not_first_credited_artist": 1})

    def test_pagination_fetches_remaining_page(self):
        artist_id = fixture_mbid("artist")
        artist = {"artist_mbid": artist_id, "artist_name": "Fixture", "sampling_group": "fixture"}

        def get_page(endpoint, params):
            offset = int(params["offset"])
            return {
                "recording-count": 101, "recording-offset": offset,
                "recordings": [{
                    "id": fixture_mbid(f"recording-{i}"), "title": f"Song {i}",
                    "artist-credit": [{"name": "Fixture", "artist": {"id": artist_id}, "joinphrase": ""}],
                } for i in range(offset, min(offset + 100, 101))],
            }

        client = MagicMock()
        client.get.side_effect = get_page
        pool, report = data.recording_pool(client, artist, 2, 1)
        self.assertEqual(len(pool), 101)
        self.assertEqual(report["sampled_page_indices"], [0, 1])
        self.assertEqual(client.get.call_count, 2)

    def test_incomplete_page_is_an_error(self):
        client = MagicMock()
        client.get.return_value = {"recording-count": 100, "recording-offset": 0, "recordings": []}
        with self.assertRaisesRegex(data.DataError, "Incomplete recording page"):
            data.recording_pool(client, {
                "artist_mbid": fixture_mbid("artist"), "artist_name": "Fixture", "sampling_group": "fixture",
            }, 1, 1)


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.collection = self.root / "collection"

    def test_pending_reviews_cannot_become_gold(self):
        fixture_collection(self.collection, approved=False)
        with self.assertRaisesRegex(data.DataError, "approved en titles"):
            fixture_build(self.collection, self.root / "dataset")
        self.assertFalse((self.root / "dataset").exists())

    def test_approved_review_requires_reviewer(self):
        _, review = fixture_collection(self.collection)
        review[0]["reviewer_id"] = ""
        (self.collection / "catalog_review.csv").write_text(
            data.csv_text(review, data.REVIEW_FIELDS), encoding="utf-8"
        )
        with self.assertRaisesRegex(data.DataError, "reviewer_id"):
            data.reviewed_catalog(self.collection)

    def test_reviews_cannot_mutate_source_or_drop_ids(self):
        _, review = fixture_collection(self.collection)
        review[0]["title"] = "a corrected title without source evidence"
        (self.collection / "catalog_review.csv").write_text(
            data.csv_text(review, data.REVIEW_FIELDS), encoding="utf-8"
        )
        with self.assertRaisesRegex(data.DataError, "do not edit source"):
            data.reviewed_catalog(self.collection)
        (self.collection / "catalog_review.csv").write_text(
            data.csv_text(review[1:], data.REVIEW_FIELDS), encoding="utf-8"
        )
        with self.assertRaisesRegex(data.DataError, "retain every candidate"):
            data.reviewed_catalog(self.collection)

    def test_requested_400_pairs_all_shapes_and_reproducibility(self):
        fixture_collection(self.collection, per_language=200)
        first, second = self.root / "first", self.root / "second"
        catalog, outputs = fixture_build(self.collection, first, size=400)
        fixture_build(self.collection, second, size=400)
        self.assertEqual(len(catalog), 400)
        self.assertEqual(data.Counter(row["title_language"] for row in catalog), {"en": 200, "es": 200})
        self.assertEqual({name: len(rows) for name, rows in outputs.items()}, {
            "train_source_en.jsonl": 600, "train_target_pool.jsonl": 1200,
            "dev_synthetic.jsonl": 600, "test_synthetic.jsonl": 600,
        })
        human = data.read_csv(first / "human_test_template.csv", data.HUMAN_FIELDS)
        self.assertEqual(len(human), 120)
        self.assertTrue(all(not row["query_text"] and row["review_status"] == "pending" for row in human))
        hashes = data.read_json(first / "manifest.json")["files_sha256"]
        self.assertEqual(hashes, data.read_json(second / "manifest.json")["files_sha256"])
        self.assertTrue(all(row["condition"] == "EN_cmd_EN_title" for row in outputs["train_source_en.jsonl"]))
        for left, right in (("train", "dev"), ("train", "test"), ("dev", "test")):
            left_ids = {row["song_id"] for row in catalog if row["split"] == left}
            right_ids = {row["song_id"] for row in catalog if row["split"] == right}
            self.assertFalse(left_ids & right_ids)

    def test_manual_alias_groups_stay_together(self):
        fixture_collection(self.collection)
        rows = data.reviewed_catalog(self.collection)
        rows[0]["split_group_id"] = rows[1]["split_group_id"] = "manually-reviewed-alias-group"
        catalog = data.assign_splits(rows, 1)
        self.assertEqual(catalog[0]["split"], catalog[1]["split"])

    def test_accent_aliases_cannot_have_different_split_groups(self):
        fixture_collection(self.collection)
        rows = data.reviewed_catalog(self.collection)
        alias = copy.deepcopy(rows[0])
        alias["title"] += "!"
        alias["song_id"] = data.song_id(alias["primary_artist_mbid"], alias["title"])
        recording_id = fixture_mbid("different-recording")
        alias["recording_candidates_json"] = json.dumps([{"mbid": recording_id, "title": alias["title"]}])
        alias["metadata_source_url"] = f"https://musicbrainz.org/recording/{recording_id}"
        alias["split_group_id"] = "incorrectly-separated-alias"
        with self.assertRaisesRegex(data.DataError, "variants must share"):
            data.assign_splits(rows + [alias], 1)

    def test_frozen_dataset_tampering_is_detected(self):
        fixture_collection(self.collection)
        out = self.root / "dataset"
        fixture_build(self.collection, out)
        with (out / "train_source_en.jsonl").open("a", encoding="utf-8") as stream:
            stream.write("{}\n")
        with self.assertRaisesRegex(data.DataError, "checksum mismatch"):
            data.validate_dataset(out)

    def test_query_validation_rejects_leakage_wrong_language_empty_and_offsets(self):
        fixture_collection(self.collection)
        catalog, outputs = fixture_build(self.collection, self.root / "dataset")
        for field, value in (
            ("split", "test"), ("command_language", "es"),
            ("query_text", ""), ("title_start", 99999), ("song_id", "missing"),
        ):
            with self.subTest(field=field):
                changed = copy.deepcopy(outputs)
                changed["train_source_en.jsonl"][0][field] = value
                with self.assertRaises(data.DataError):
                    data.check_queries(catalog, changed)

    def test_duplicate_query_fails(self):
        fixture_collection(self.collection)
        catalog, outputs = fixture_build(self.collection, self.root / "dataset")
        outputs["train_source_en.jsonl"].append(outputs["train_source_en.jsonl"][0])
        with self.assertRaisesRegex(data.DataError, "Duplicate"):
            data.check_queries(catalog, outputs)

    def test_outputs_are_never_overwritten(self):
        fixture_collection(self.collection)
        out = self.root / "dataset"
        fixture_build(self.collection, out)
        before = (out / "manifest.json").read_bytes()
        with self.assertRaisesRegex(data.DataError, "Output already exists"):
            fixture_build(self.collection, out)
        self.assertEqual(before, (out / "manifest.json").read_bytes())

    def test_cli_reports_failure_with_nonzero_exit(self):
        fixture_collection(self.collection, approved=False)
        with self.assertLogs("crosstune.data", level="ERROR") as messages:
            status = data.main([
                "build", "--collection", str(self.collection),
                "--out", str(self.root / "dataset"), "--size", "20",
            ])
        self.assertEqual(status, 2)
        self.assertIn("approved en titles", messages.output[0])


class HumanImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        collection = self.root / "collection"
        fixture_collection(collection)
        self.dataset = self.root / "dataset"
        self.catalog, self.outputs = fixture_build(collection, self.dataset)
        self.input = self.root / "annotations.csv"
        self.out = self.root / "gold"
        self.rows = data.human_template(self.catalog)
        for index, row in enumerate(self.rows):
            row.update({
                "query_text": f"Independent TEST FIXTURE request number {index}",
                "writer_id": "fixture-writer", "reviewer_id": "fixture-reviewer",
                "review_status": "approved", "title_present": "absent", "artist_present": "no",
                "variant_type": "test_fixture", "ambiguity_type": "test_fixture",
            })

    def import_rows(self):
        self.input.write_text(data.csv_text(self.rows, data.HUMAN_FIELDS), encoding="utf-8")
        data.import_gold(argparse.Namespace(dataset=self.dataset, input=self.input, out=self.out))

    def test_withdrawn_synthetic_example_is_not_independent_gold(self):
        self.rows[0]["example_id"] = "ENPREP-cdb463e3e3e41ce0e5926bd3"
        with self.assertRaisesRegex(ValueError, "withdrawn"):
            self.import_rows()
        self.assertFalse(self.out.exists())

    def test_valid_annotations_export_with_provenance_caution(self):
        self.import_rows()
        manifest = data.verify_bundle(self.out, "human_gold")
        self.assertEqual(manifest["n_queries"], 6)
        self.assertIn("not software-verifiable", manifest["provenance_caution"])
        records = data.read_jsonl(self.out / "test_human.jsonl")
        self.assertEqual(len(records), 6)
        self.assertEqual(records[0]["source_type"], "human_authored_declared")

    def test_blank_or_unreviewed_template_is_rejected(self):
        self.rows = data.human_template(self.catalog)
        with self.assertRaisesRegex(data.DataError, "query_text"):
            self.import_rows()
        self.assertFalse(self.out.exists())

    def test_same_author_and_reviewer_is_rejected(self):
        self.rows[0]["reviewer_id"] = self.rows[0]["writer_id"]
        with self.assertRaisesRegex(data.DataError, "independent"):
            self.import_rows()

    def test_unknown_accepted_gold_is_rejected(self):
        self.rows[0]["accepted_song_ids"] = '["not-in-catalog"]'
        with self.assertRaisesRegex(data.DataError, "accepted gold"):
            self.import_rows()

    def test_training_song_as_gold_is_rejected(self):
        self.rows[0]["song_id"] = next(row["song_id"] for row in self.catalog if row["split"] == "train")
        with self.assertRaisesRegex(data.DataError, "held-out"):
            self.import_rows()

    def test_copy_of_generated_query_is_rejected(self):
        self.rows[0]["query_text"] = self.outputs["test_synthetic.jsonl"][0]["query_text"]
        with self.assertRaisesRegex(data.DataError, "copy of a generated example"):
            self.import_rows()

    def test_missing_language_condition_is_rejected(self):
        self.rows = [row for row in self.rows if row["condition"] != "ES_cmd_ES_title"]
        with self.assertRaisesRegex(data.DataError, "all three"):
            self.import_rows()


if __name__ == "__main__":
    unittest.main()
