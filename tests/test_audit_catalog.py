"""Offline evidence tests; no factual claims about real artists or songs."""

import argparse
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import audit_catalog as audit
import prepare_data as data
from test_prepare_data import fixture_collection


def response(results, url="https://itunes.apple.com/lookup?id=42"):
    payload = {"resultCount": len(results), "results": results}
    return audit.Response(url, "2026-11-08T00:00:00+00:00", payload, data.digest(data.json_text(payload).encode()))


def track(title="A Song (Live)", artist_id=42, track_id=123):
    return {
        "wrapperType": "track", "kind": "song", "artistId": artist_id,
        "trackId": track_id, "trackName": title, "artistName": "Fixture Artist",
        "collectionName": "Fixture Album", "country": "USA",
        "releaseDate": "2020-01-01T00:00:00Z",
        "trackViewUrl": f"https://music.apple.com/us/album/fixture/1?i={track_id}",
    }


class MatchingTests(unittest.TestCase):
    def test_exact_case_and_typography_only(self):
        self.assertEqual(audit.match_key("Don’t Stop [Live]"), audit.match_key("don't stop (live)"))
        self.assertNotEqual(audit.match_key("Callaíta"), audit.match_key("Callaita"))
        self.assertNotEqual(audit.match_key("Song (Live)"), audit.match_key("Song"))
        self.assertNotEqual(audit.match_key("Song (Radio Mix)"), audit.match_key("Song (Club Mix)"))

    def test_wrong_artist_id_never_confirms_homonym(self):
        self.assertEqual(audit.evidence_tracks(response([track(artist_id=99)]), 42), [])

    def test_non_song_records_flagged_without_excluding_named_songs(self):
        for title in ("<Chat On The Stage>", "[interview, part 2]", "[partial band introduction]"):
            with self.subTest(title=title):
                self.assertTrue(audit.non_song_reason(title))
        for title in ("Intro", "Small Talk", "Speechless", "Interview", "Live Forever"):
            with self.subTest(title=title):
                self.assertFalse(audit.non_song_reason(title))

    def test_commercial_commentary_is_not_automatically_a_music_entity(self):
        for title, artist in (
            ("Bad Bunny on VeLDÁ", "Bad Bunny"),
            ("Billie Eilish and FINNEAS on LUNCH", "Billie Eilish"),
            ("Billie on GOLDWING", "Billie Eilish"),
            ("Wood (Track by Track)", "Taylor Swift"),
            ("Teardrops on My Guitar (pop version / commentary)", "Taylor Swift"),
            ("Presentación de la banda (Rosa)", "Carlos Vives"),
        ):
            with self.subTest(title=title):
                self.assertTrue(audit.non_song_reason(title, artist))
        self.assertFalse(audit.non_song_reason("On Top of the World", "Imagine Dragons"))

    def test_music_video_not_song_evidence(self):
        item = track()
        item["kind"] = "music-video"
        self.assertEqual(audit.evidence_tracks(response([item]), 42), [])

    def test_version_evidence_not_inferred_from_base_song(self):
        tracks = audit.evidence_tracks(response([track("A Song")]), 42)
        status, matches = audit.classify({"title": "A Song (Live)"}, tracks, [])
        self.assertEqual(status, "not_corroborated")
        self.assertEqual(matches, [])

    def test_exact_match_and_source_errors_can_coexist(self):
        tracks = audit.evidence_tracks(response([track()]), 42)
        status, matches = audit.classify({"title": "A Song (Live)"}, tracks, ["ES unavailable"])
        self.assertEqual(status, audit.CORROBORATED)
        self.assertEqual(len(matches), 1)

    def test_failed_source_is_not_an_absent_song(self):
        status, _ = audit.classify({"title": "A Song"}, [], ["HTTP 503"])
        self.assertEqual(status, "source_unavailable")

    def test_cross_identifiers_deduplicated_and_host_checked(self):
        links = [
            "https://itunes.apple.com/gb/artist/id42",
            "https://music.apple.com/us/artist/fixture/42",
            "https://music.apple.com/us/artist/42",
            "https://music.apple.com.attacker.invalid/us/artist/999",
        ]
        payload = {"relations": [{"url": {"resource": link}} for link in links]}
        self.assertEqual(audit.apple_ids_from_relations(payload), {42})

    def test_profile_name_must_also_match(self):
        payload = response([{"wrapperType": "artist", "artistId": 42, "artistName": "Different Artist"}])
        self.assertFalse(audit.artist_identity(payload, 42, "Fixture Artist"))

    def test_evidence_has_dated_trace_to_original_response(self):
        result = audit.evidence_tracks(response([track()]), 42)[0]
        self.assertIn("request_url", result)
        self.assertIn("response_sha256", result)
        self.assertIn("retrieved_at_utc", result)
        self.assertIn("release_date_utc", result)
        self.assertNotIn("previewUrl", result)

    def test_preorder_is_not_treated_as_an_already_released_song(self):
        item = track()
        item["releaseDate"] = "2030-01-01T00:00:00Z"
        with self.assertLogs("crosstune.audit", level="WARNING"):
            self.assertEqual(audit.evidence_tracks(response([item]), 42), [])

    def test_missing_release_date_is_not_assumed_released(self):
        item = track()
        item.pop("releaseDate")
        with self.assertLogs("crosstune.audit", level="WARNING"):
            self.assertEqual(audit.evidence_tracks(response([item]), 42), [])


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.cache = Path(self.temporary.name)

    @staticmethod
    def network_response():
        result = MagicMock()
        result.__enter__.return_value.read.return_value = b'{"resultCount":0,"results":[]}'
        return result

    def test_cache_replay_without_network(self):
        with patch.object(audit, "urlopen", return_value=self.network_response()):
            first = audit.AppleClient(self.cache).get("search", {"term": "fixture"})
        with patch.object(audit, "urlopen", side_effect=AssertionError("network forbidden")):
            second = audit.AppleClient(self.cache, offline=True).get("search", {"term": "fixture"})
        self.assertEqual(first, second)

    def test_corrupted_cache_rejected(self):
        with patch.object(audit, "urlopen", return_value=self.network_response()):
            audit.AppleClient(self.cache).get("search", {"term": "fixture"})
        path = next(self.cache.glob("*.json"))
        content = data.read_json(path)
        content["payload"] = {"resultCount": 1, "results": [{}]}
        path.write_text(data.json_text(content), encoding="utf-8")
        with self.assertRaisesRegex(data.DataError, "Corrupted"):
            audit.AppleClient(self.cache, offline=True).get("search", {"term": "fixture"})

    def test_offline_miss_explicit(self):
        with self.assertRaises(audit.SourceUnavailable):
            audit.AppleClient(self.cache, offline=True).get("search", {"term": "absent"})

    def test_rate_limit_between_calls(self):
        client = audit.AppleClient(self.cache)
        with patch.object(audit, "urlopen", return_value=self.network_response()):
            with patch.object(audit.time, "monotonic", return_value=0), patch.object(audit.time, "sleep") as sleep:
                client.get("search", {"term": "one"})
                client.get("search", {"term": "two"})
                sleep.assert_called_once_with(3.2)

    def test_failed_source_has_bounded_retries(self):
        def fail(*_args, **_kwargs):
            raise HTTPError("https://itunes.apple.com/search", 503, "busy", {}, io.BytesIO())
        with patch.object(audit, "urlopen", side_effect=fail) as network, patch.object(audit.time, "sleep"):
            with self.assertRaises(audit.SourceUnavailable):
                audit.AppleClient(self.cache).get("search", {"term": "fixture"})
            self.assertEqual(network.call_count, 3)


class AuditCoverageTests(unittest.TestCase):
    def test_all_rows_accounted_for_without_creating_human_reviews(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            rows, _ = fixture_collection(root / "collection", approved=False)
            by_artist = {}
            for row in rows:
                by_artist.setdefault(row["primary_artist_mbid"], []).append(row)
            ids = {key: index + 1 for index, key in enumerate(by_artist)}
            mb = MagicMock()
            mb.requests = []
            mb.network_requests = mb.cache_hits = 0

            def mb_get(endpoint, _params):
                key = endpoint.split("/")[1]
                return {
                    "name": by_artist[key][0]["primary_artist"],
                    "relations": [{"url": {"resource": f"https://music.apple.com/us/artist/{ids[key]}"}}],
                }

            mb.get.side_effect = mb_get
            apple = MagicMock()
            apple.requests = {}
            apple.network_requests = apple.cache_hits = 0

            def apple_get(_endpoint, params):
                artist_id = int(params["id"])
                key = next(key for key, value in ids.items() if value == artist_id)
                name = by_artist[key][0]["primary_artist"]
                results = [{"wrapperType": "artist", "artistId": artist_id, "artistName": name}]
                for index, row in enumerate(by_artist[key]):
                    item = track(row["title"], artist_id=artist_id, track_id=artist_id * 100 + index)
                    item["artistName"] = name
                    results.append(item)
                return response(results)

            apple.get.side_effect = apple_get
            args = argparse.Namespace(
                collection=root / "collection", out=root / "audit", mb_cache=root / "mb",
                apple_cache=root / "apple", contact="https://example.org/contact",
                offline=False, countries=["US"], search_country="US", batch_only=True,
            )
            with patch.object(data, "MusicBrainzClient", return_value=mb), patch.object(audit, "AppleClient", return_value=apple):
                audit.audit(args)
            manifest = data.verify_bundle(args.out, "association_audit")
            output = data.read_csv(args.out / "association_audit.csv", audit.AUDIT_FIELDS)
            self.assertEqual({row["song_id"] for row in output}, {row["song_id"] for row in rows})
            self.assertEqual(manifest["human_reviews_created"], 0)
            self.assertTrue(all(row["human_review_status"] == "pending" for row in output))
            self.assertEqual(manifest["association_counts"], {audit.CORROBORATED: len(rows)})
            self.assertTrue(all(row["vocal_language"] == "not_assessed" for row in output))


if __name__ == "__main__":
    unittest.main()
