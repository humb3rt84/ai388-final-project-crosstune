import io
import json
import shutil
import sqlite3
import statistics
import unittest
from contextlib import closing
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from uuid import uuid4

from scripts import listenbrainz_client as lb
from scripts import listenbrainz_popularity as pop
from scripts.listenbrainz_client import Counts, parse_counts


def reply(*rows):
    return json.dumps([
        {"recording_mbid": mid, "total_user_count": users, "total_listen_count": listens}
        for mid, users, listens in rows
    ]).encode()


def mid(i):
    return f"00000000-0000-4000-8000-{i:012d}"


class ResponseTests(unittest.TestCase):
    def test_zero_null_partial_and_omitted_are_not_interchangeable(self):
        body = reply(("b", None, None), ("a", 0, 0), ("c", None, 15), ("d", 3, None))
        self.assertEqual(parse_counts(body, list("abcde")), {
            "a": Counts(0, 0, "returned_counts"), "b": Counts(None, None, "returned_null"),
            "c": Counts(None, 15, "partial_counts"), "d": Counts(3, None, "partial_counts"),
            "e": Counts(None, None, "not_returned"),
        })

    def test_malformed_data_fails_instead_of_becoming_missing(self):
        for body in [
            b"{}", b"[{}]", b"garbage", reply(("wrong", 1, 2)),
            reply(("a", 1, 2), ("a", 1, 2)), reply(("a", False, 3)),
            reply(("a", -1, 2)), reply(("a", "1", 2)), reply(("a", 3, 2)),
        ]:
            with self.subTest(body=body), self.assertRaises(ValueError):
                parse_counts(body, ["a"])


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.opener = Mock()
        self.client = lb.Client(self.opener, clock=lambda: self.now, sleep=self.advance)

    def advance(self, seconds):
        self.now += seconds

    @staticmethod
    def response(headers=None):
        body = io.BytesIO(b"[]")
        body.status = 200
        body.headers = headers or {}
        return body

    @staticmethod
    def error(code, headers=None):
        return HTTPError(lb.ENDPOINT, code, "mock HTTP error", headers or {}, io.BytesIO())

    def test_429_then_exhausted_success_then_next_batch(self):
        times = []
        responses = iter([
            self.error(429, {"Retry-After": "4", "X-RateLimit-Reset-In": "7"}),
            self.response({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset-In": "3"}),
            self.response(), self.response(),
        ])

        def open_mock(req, timeout):
            times.append(self.now)
            self.assertEqual((req.full_url, req.method), (lb.ENDPOINT, "POST"))
            self.assertEqual(json.loads(req.data), {"recording_mbids": [mid(1)]})
            self.assertNotIn("Authorization", dict(req.header_items()))
            self.assertIn("https://github.com/", req.get_header("User-agent"))
            result = next(responses)
            if isinstance(result, Exception):
                raise result
            return result

        self.opener.side_effect = open_mock
        for _ in range(3):
            self.client.fetch([mid(1)])
        self.assertEqual(times, [0, 7, 10, 10 + lb.INTERVAL])

    def test_deadline_headers_and_long_wait(self):
        self.assertEqual(lb.header_wait({"Retry-After": "Thu, 01 Jan 1970 00:00:11 GMT"}, 503, 4), 7)
        self.assertEqual(lb.header_wait({"X-RateLimit-Reset": "17"}, 429, 4), 13)
        self.opener.side_effect = self.error(429, {"Retry-After": "125"})
        with self.assertRaisesRegex(ValueError, "resume"):
            self.client.fetch([mid(1)])
        self.opener.assert_called_once()

    def test_transient_errors_are_bounded_and_400_is_not_retried(self):
        self.opener.side_effect = [URLError("mock network outage"), self.error(503), self.response()]
        self.assertEqual(self.client.fetch([mid(1)]), b"[]")
        self.assertEqual(self.opener.call_count, 3)
        self.opener.reset_mock()
        self.opener.side_effect = URLError("mock network outage")
        with self.assertRaisesRegex(ValueError, "unavailable after"):
            self.client.fetch([mid(1)])
        self.assertEqual(self.opener.call_count, lb.MAX_ATTEMPTS)
        self.opener.reset_mock()
        self.opener.side_effect = self.error(400)
        with self.assertRaisesRegex(ValueError, "HTTP 400"):
            self.client.fetch([mid(1)])
        self.opener.assert_called_once()

    def test_cannot_send_internal_ids_urls_or_other_columns(self):
        for invalid in [[], ["CT-local-id"], ["https://musicbrainz.org/recording/" + mid(1)],
                        [{"recording_mbid": mid(1), "query": "private"}], [mid(1), mid(1)]]:
            with self.subTest(batch=invalid), self.assertRaises((ValueError, TypeError)):
                self.client.fetch(invalid)
        self.opener.assert_not_called()


class LocalFiles(unittest.TestCase):
    def setUp(self):
        self.dir = pop.ROOT / "data/cache" / f"test-popularity-{uuid4().hex}"
        self.dir.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.dir)
        self.cache = self.dir / "cache.sqlite3"


class CacheTests(LocalFiles):
    def test_success_replays_exact_ids_timestamps_and_hashes_without_http(self):
        client = Mock()
        client.fetch.return_value = reply((mid(2), None, None), (mid(1), 0, 0)) + b"\n"
        ids = [mid(2), mid(1), mid(2)]
        online = lb.collect_observations(ids, self.cache, offline=False, client=client)
        self.assertEqual(online[mid(1)].response_sha256, lb.sha256(client.fetch.return_value))
        client.fetch.assert_called_once_with([mid(1), mid(2)])
        without_network = Mock()
        for offline in [True, False]:
            result = lb.collect_observations(ids, self.cache, offline=offline, client=without_network)
            self.assertEqual(result, online)
        without_network.fetch.assert_not_called()
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.execute("UPDATE batches SET body = ?", (b"[]",))
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            lb.collect_observations(ids, self.cache, offline=True)

    def test_interrupted_batches_resume_and_offline_misses_are_not_zeros(self):
        with self.assertRaisesRegex(ValueError, "offline cache not found"):
            lb.collect_observations([mid(1)], self.cache, offline=True)
        self.assertFalse(self.cache.exists())
        ids = [mid(1), mid(2)]
        client = Mock()
        client.fetch.side_effect = [reply((mid(1), 0, 0)), b"bad JSON", reply((mid(2), 2, 3))]
        with patch.object(lb, "BATCH_SIZE", 1):
            with self.assertRaises(ValueError):
                lb.collect_observations(ids, self.cache, offline=False, client=client)
            with self.assertRaisesRegex(ValueError, "offline cache miss"):
                lb.collect_observations(ids, self.cache, offline=True)
            result = lb.collect_observations(ids, self.cache, offline=False, client=client)
            self.assertEqual([result[i].counts.users for i in ids], [0, 2])
            self.assertEqual([c.args[0] for c in client.fetch.call_args_list],
                             [[mid(1)], [mid(2)], [mid(2)]])

    def test_input_and_output_guards_before_fetch(self):
        with patch.object(lb, "collect_observations") as net:
            with self.assertRaisesRegex(ValueError, "already exists"):
                pop.collect(self.dir, self.cache, False)
            with self.assertRaisesRegex(ValueError, "separate"):
                pop.collect(self.dir / "out", self.dir / "out/cache", False)
            path = self.dir / pop.CATALOG
            path.parent.mkdir(parents=True)
            path.write_bytes(b"modified catalog")
            with self.assertRaisesRegex(ValueError, "not the frozen input"):
                pop.load_songs(self.dir)
            net.assert_not_called()


class GroupingTests(unittest.TestCase):
    def test_anchor_is_the_catalog_source_not_first_candidate(self):
        candidates = [{"mbid": mid(1)}, {"mbid": mid(2)}]
        prefix = "https://musicbrainz.org/recording/"
        self.assertEqual(pop.anchor(prefix + mid(2), candidates), mid(2))
        self.assertEqual(pop.anchor("", candidates), "")
        for bad in [prefix + mid(3), "https://example.com/" + mid(1), prefix + "CT-1"]:
            with self.assertRaises(ValueError):
                pop.anchor(bad, candidates)

    def snapshot(self, values, eligible_n):
        songs, obs = [], {}
        for i, value in enumerate(values):
            song = pop.Song(f"s{i}", "fixture artist", mid(i), 1, i < eligible_n)
            songs.append(song)
            obs[mid(i)] = lb.Observation(Counts.returned(value, value), "2026-01-01T00:00:00+00:00",
                                         "a" * 64)
        files = pop.snapshot_bytes(songs, obs)
        return pop.csv_rows(files["popularity.csv"]), json.loads(files["summary.json"])

    def test_fit_only_on_eligible_observed_zero_included_and_ties_never_split(self):
        rows, summary = self.snapshot([0, 2, 2, 9, None, 1000, None], 5)
        self.assertEqual(summary["pool_listener_median"], 2)
        self.assertEqual(summary["pool_rows_tied_at_median"], 2)
        self.assertEqual(summary["catalog"]["returned_zero_listeners"], 1)
        self.assertEqual([r["grouping_reason"] for r in rows], [
            "below_median", "median_tie", "median_tie", "above_median", "no_listener_count",
            "outside_pool", "no_listener_count",
        ])
        self.assertEqual(summary["pool"]["groups"], {"low": 1, "high": 1, "missing": 1, "unclassified": 2})
        self.assertEqual((rows[0]["total_user_count"], rows[4]["total_user_count"]), ("0", ""))
        self.assertEqual(summary["artists_with_both_low_and_high_in_pool"], 1)

    def test_even_all_tied_and_no_observed_pool(self):
        rows, summary = self.snapshot([1, 2], 2)
        self.assertEqual(summary["pool_listener_median"], 1.5)
        self.assertEqual([r["popularity_group"] for r in rows], ["low", "high"])
        rows, _ = self.snapshot([0, 0], 2)
        self.assertEqual([r["popularity_group"] for r in rows], ["unclassified"] * 2)
        rows, summary = self.snapshot([None, 10], 1)
        self.assertIsNone(summary["pool_listener_median"])
        self.assertEqual([r["popularity_group"] for r in rows], ["missing", "unclassified"])

    def test_no_recording_is_missing_without_fake_provenance(self):
        song = pop.Song("s", "artist", "", 0, True)
        row, = pop.csv_rows(pop.snapshot_bytes([song], {})["popularity.csv"])
        self.assertEqual((row["popularity_group"], row["source_status"]), ("missing", "no_recording_mbid"))
        for k in ("source_url", "recording_mbid", "retrieved_at_utc", "response_sha256", "total_user_count"):
            self.assertEqual(row[k], "")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            pop.snapshot_bytes([pop.Song("s", "artist", mid(1), 1, True)], {})


class FrozenSnapshotTests(LocalFiles):
    def test_v1_join_hash_cutoff_and_published_summary_without_cache(self):
        with patch.object(lb, "Client", side_effect=AssertionError("no network")):
            pop.verify(pop.SNAPSHOT)
        raw = (pop.SNAPSHOT / "popularity.csv").read_bytes()
        self.assertEqual(lb.sha256(raw), "1b1e6c1c6a39abc01405f067897305b195ff868b7a12ad46350c072a521f0248")
        rows = pop.csv_rows(raw)
        self.assertEqual(len(rows), len({r["song_id"] for r in rows}))
        self.assertEqual(len(rows), 800)
        eligible = [r for r in rows if r["in_grouping_pool"] == "1"]
        observed = [int(r["total_user_count"]) for r in eligible if r["total_user_count"] != ""]
        self.assertEqual((len(eligible), len(observed), statistics.median(observed)), (328, 258, 198))

    def test_relabelled_csv_is_rejected_not_refitted(self):
        raw = (pop.SNAPSHOT / "popularity.csv").read_bytes()
        changed = raw.replace(b",high,above_median", b",low,below_median", 1)
        self.assertNotEqual(raw, changed)
        (self.dir / "popularity.csv").write_bytes(changed)
        shutil.copyfile(pop.SNAPSHOT / "summary.json", self.dir / "summary.json")
        with self.assertRaisesRegex(ValueError, "do not match"):
            pop.verify(self.dir)
