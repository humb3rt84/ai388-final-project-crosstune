"""Tests for independent human-review reconciliation; no silent gold labels."""
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from reconcile_pilot import REVIEW_FIELDS, reconcile

BASE = Path(__file__).resolve().parents[1]


class PilotReconciliationTests(unittest.TestCase):
    def test_real_pilot_review_decisions_are_preserved(self):
        catalog = BASE / 'data/curation-v2/catalog_review.csv'
        if not catalog.exists():
            self.skipTest('Run on repository checkout with versioned source catalog')
        inputs = [catalog, BASE / 'data/pilot-review-v1/ashka.csv',
                  BASE / 'data/pilot-review-v1/humberto.csv']
        original_bytes = {path: path.read_bytes() for path in inputs}
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'new-run'
            report = reconcile(catalog,
                inputs[1], inputs[2], output)
            self.assertEqual(report['catalog_rows'], 800)
            self.assertEqual(report['status_counts']['provisional_pilot_pass'], 0)
            self.assertEqual(report['status_counts']['hold_for_adjudication'], 10)
            self.assertEqual(report['status_counts']['not_human_reviewed_in_pilot'], 790)
            self.assertTrue(report['callaita_example_missing_from_catalog'])
            with (output / 'adjudication_queue.csv').open(encoding='utf8') as fp:
                rows = list(csv.DictReader(fp))
            self.assertEqual(len(rows), 10)
            self.assertEqual(sum('version_or_edition_evidence_unresolved' in r['review_flags']
                                 for r in rows), 3)
            self.assertTrue(all('ashka_version_status_missing' in r['review_flags']
                                and 'humberto_version_status_missing' in r['review_flags'] for r in rows))
            self.assertTrue(all(r['ashka_review_status'] == 'approved' for r in rows))
            self.assertTrue(all(r['humberto_review_status'] == 'approved' for r in rows))
            self.assertTrue(all(r['ashka_reviewer_id'] == 'ashka' for r in rows))
            self.assertTrue(all(r['humberto_reviewer_id'] == 'harias' for r in rows))
            self.assertEqual(report['input_sha256'], {
                label: hashlib.sha256(original_bytes[path]).hexdigest()
                for label, path in zip(('catalog', 'ashka', 'humberto'), inputs)
            })
        self.assertEqual(original_bytes, {path: path.read_bytes() for path in inputs})

    def test_unknown_song_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fields = ['song_id', 'title', 'primary_artist', 'title_language',
                      'review_status', 'reviewer_id', 'split_group_id',
                      'review_notes', 'association_status', 'eligibility_status']
            def save(path, entry):
                with path.open('w', newline='', encoding='utf8') as fp:
                    writer = csv.DictWriter(fp, fieldnames=fields)
                    writer.writeheader(); writer.writerow(entry)
            original = dict(song_id='S1',title='Title',primary_artist='Artist',
                title_language='unknown', review_status='pending', reviewer_id='',
                split_group_id='GR1', review_notes='',association_status='corroborated_exact',
                eligibility_status='metadata_candidate')
            save(root / 'catalog.csv', original)
            unknown = dict(original, song_id='S2',review_status='approved',title_language='es')
            save(root / 'ashka.csv', unknown)
            save(root / 'humberto.csv', unknown)
            with self.assertRaisesRegex(ValueError, 'absent from catalog'):
                reconcile(root/'catalog.csv',root/'ashka.csv',root/'humberto.csv',root/'out')


class ReconciliationSafeguardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='pilot-review-fixture-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.catalog = self.root / 'catalog.csv'
        self.ashka = self.root / 'reviewer-a.csv'
        self.humberto = self.root / 'reviewer-b.csv'
        self.fields = list(REVIEW_FIELDS) + [
            'version_status', 'association_status', 'eligibility_status',
        ]
        self.source = {
            'song_id': 'FIXTURE-1', 'title': 'Fixture Song', 'primary_artist': 'Fixture Artist',
            'title_language': 'unknown', 'review_status': 'pending', 'reviewer_id': '',
            'split_group_id': 'FIXTURE-GROUP', 'review_notes': '',
            'association_status': 'corroborated_exact', 'eligibility_status': 'metadata_candidate',
        }
        self.first = {
            **self.source, 'title_language': 'en', 'review_status': 'approved',
            'reviewer_id': 'fixture-reviewer-a', 'version_status': 'confirmed',
        }
        self.second = {**self.first, 'reviewer_id': 'fixture-reviewer-b'}
        self.save(self.catalog, self.source)
        self.save(self.ashka, self.first)
        self.save(self.humberto, self.second)

    def save(self, path, row, fields=None):
        with path.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields or self.fields)
            writer.writeheader()
            writer.writerow(row)

    def run_reconciliation(self, name='run'):
        output = self.root / name
        report = reconcile(self.catalog, self.ashka, self.humberto, output)
        with (output / 'reconciliation.csv').open(encoding='utf-8', newline='') as stream:
            row = next(csv.DictReader(stream))
        return report, row

    def test_explicit_confirmation_from_distinct_reviewers_allows_provisional_pass(self):
        report, row = self.run_reconciliation()
        self.assertEqual(report['status_counts']['provisional_pilot_pass'], 1)
        self.assertEqual(row['ashka_version_status'], 'confirmed')
        self.assertEqual(row['humberto_version_status'], 'confirmed')
        self.assertEqual(row['ashka_reviewer_id'], self.first['reviewer_id'])
        self.assertEqual(row['humberto_reviewer_id'], self.second['reviewer_id'])
        self.assertEqual(report['readiness'], 'NOT_RESEARCH_READY')

    def test_same_reviewer_file_does_not_count_as_two_reviews(self):
        report = reconcile(self.catalog, self.ashka, self.ashka, self.root / 'run')
        self.assertEqual(report['status_counts']['provisional_pilot_pass'], 0)
        self.assertEqual(report['status_counts']['hold_for_adjudication'], 1)
        self.assertEqual(report['review_flags']['reviewer_identity_not_independent'], 1)

    def test_reviewer_identity_is_normalized_before_comparison(self):
        self.save(self.ashka, {**self.first, 'reviewer_id': '  A\u0301SHKA  '})
        self.save(self.humberto, {**self.second, 'reviewer_id': 'áshka'})
        report, row = self.run_reconciliation()
        self.assertEqual(report['status_counts']['provisional_pilot_pass'], 0)
        self.assertIn('reviewer_identity_not_independent', row['review_flags'])
        self.assertEqual(row['ashka_reviewer_id'], '  A\u0301SHKA  ')

    def test_whitespace_reviewer_id_is_missing(self):
        for index, value in enumerate(('', ' ', '\t', '\u00a0')):
            with self.subTest(value=value):
                self.save(self.humberto, {**self.second, 'reviewer_id': value})
                report, row = self.run_reconciliation(f'run-{index}')
                self.assertEqual(report['status_counts']['provisional_pilot_pass'], 0)
                self.assertIn('humberto_reviewer_id_missing', row['review_flags'])

    def test_legacy_exports_without_version_column_remain_pending(self):
        for path, row in ((self.ashka, self.first), (self.humberto, self.second)):
            self.save(path, {key: value for key, value in row.items() if key != 'version_status'},
                      [field for field in self.fields if field != 'version_status'])
        report, row = self.run_reconciliation()
        self.assertEqual(report['status_counts']['hold_for_adjudication'], 1)
        self.assertEqual(row['ashka_version_status'], '')
        self.assertEqual(row['humberto_version_status'], '')
        self.assertIn('ashka_version_status_missing', row['review_flags'])
        self.assertIn('humberto_version_status_missing', row['review_flags'])

    def test_pending_or_incompatible_version_blocks_either_reviewer(self):
        for index, (reviewer, state) in enumerate((
            ('ashka', 'pending'), ('humberto', 'pending'),
            ('ashka', 'incompatible'), ('humberto', 'incompatible'),
        )):
            with self.subTest(reviewer=reviewer, state=state):
                self.save(self.ashka, {**self.first, 'version_status': state if reviewer == 'ashka' else 'confirmed'})
                self.save(self.humberto, {**self.second, 'version_status': state if reviewer == 'humberto' else 'confirmed'})
                report, row = self.run_reconciliation(f'run-{index}')
                self.assertEqual(report['status_counts']['provisional_pilot_pass'], 0)
                self.assertIn(f'{reviewer}_version_status_{state}', row['review_flags'])
                self.assertEqual(row[f'{reviewer}_review_status'], 'approved')

    def test_notes_cannot_substitute_for_explicit_version_confirmation(self):
        for index, note in enumerate((
            '', 'Both sources match perfectly.',
            'Apple lists a different version.',
            'La versión de Apple no coincide con MusicBrainz.',
            'Unresolved issue described using an unexpected phrase.',
        )):
            with self.subTest(note=note):
                self.save(self.ashka, {**self.first, 'version_status': '', 'review_notes': note})
                report, row = self.run_reconciliation(f'run-{index}')
                self.assertEqual(report['status_counts']['provisional_pilot_pass'], 0)
                self.assertIn('ashka_version_status_missing', row['review_flags'])

    def test_known_contradictory_notes_still_flag_confirmed_rows(self):
        for index, note in enumerate((
            'Apple lists a different version.',
            'La versión de Apple no coincide con MusicBrainz.',
            'The recording is incorrect; do not use this as gold.',
        )):
            with self.subTest(note=note):
                self.save(self.ashka, {**self.first, 'review_notes': note})
                report, row = self.run_reconciliation(f'run-{index}')
                self.assertEqual(report['status_counts']['provisional_pilot_pass'], 0)
                self.assertIn('version_or_edition_evidence_unresolved', row['review_flags'])

    def test_invalid_version_status_is_an_explicit_input_error(self):
        self.save(self.ashka, {**self.first, 'version_status': 'looks-fine'})
        with self.assertRaisesRegex(ValueError, 'version_status'):
            self.run_reconciliation()
        self.assertFalse((self.root / 'run').exists())

    def test_stale_placeholder_does_not_reverse_explicit_human_votes(self):
        note = 'AI proposals and external evidence supplied; no human review has occurred.'
        self.save(self.humberto, {**self.second, 'review_notes': note})
        report, row = self.run_reconciliation()
        self.assertEqual(report['status_counts']['provisional_pilot_pass'], 1)
        self.assertEqual(row['humberto_review_status'], 'approved')
        self.assertIn('humberto_note_not_updated', row['review_flags'])

    def test_language_disagreement_and_unmatched_association_still_block(self):
        self.save(self.ashka, {**self.first, 'title_language': 'es'})
        report, row = self.run_reconciliation('disagreement')
        self.assertEqual(report['status_counts']['provisional_pilot_pass'], 0)
        self.assertIn('reviewer_language_disagreement', row['review_flags'])
        self.save(self.ashka, self.first)
        self.save(self.catalog, {**self.source, 'association_status': 'not_corroborated'})
        report, row = self.run_reconciliation('unmatched')
        self.assertEqual(report['status_counts']['provisional_pilot_pass'], 0)
        self.assertIn('not_independently_corroborated', row['review_flags'])

    def test_input_output_collision_preserves_original_catalog_bytes(self):
        collision = self.root / 'reconciliation.csv'
        self.save(collision, self.source)
        original = collision.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Output already exists'):
            reconcile(collision, self.ashka, self.humberto, self.root)
        self.assertEqual(collision.read_bytes(), original)
        self.assertFalse((self.root / 'reconciliation_report.json').exists())

    def test_existing_results_cannot_be_overwritten(self):
        self.run_reconciliation()
        output = self.root / 'run'
        before = {path.name: path.read_bytes() for path in output.iterdir()}
        with self.assertRaisesRegex(ValueError, 'Output already exists'):
            self.run_reconciliation()
        self.assertEqual(before, {path.name: path.read_bytes() for path in output.iterdir()})

    def test_report_hashes_identify_all_exact_input_snapshots(self):
        report, _ = self.run_reconciliation()
        expected = {
            label: hashlib.sha256(path.read_bytes()).hexdigest()
            for label, path in (('catalog', self.catalog), ('ashka', self.ashka), ('humberto', self.humberto))
        }
        self.assertEqual(report['input_sha256'], expected)
        self.assertEqual(report['source_sha256'], expected['catalog'])
        manifest = json.loads((self.root / 'run/manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['input_sha256'], expected)
        for name, fingerprint in manifest['files_sha256'].items():
            self.assertEqual(hashlib.sha256((self.root / 'run' / name).read_bytes()).hexdigest(), fingerprint)

    def test_repeated_fresh_runs_have_identical_csvs_and_report(self):
        self.run_reconciliation('first')
        self.run_reconciliation('second')
        for name in ('reconciliation.csv', 'provisional_pilot.csv',
                     'adjudication_queue.csv', 'reconciliation_report.json'):
            self.assertEqual((self.root / 'first' / name).read_bytes(),
                             (self.root / 'second' / name).read_bytes())

    def test_failed_write_leaves_no_partial_output_or_mutated_inputs(self):
        original = {path: path.read_bytes() for path in (self.catalog, self.ashka, self.humberto)}
        write_text = Path.write_text

        def fail_one_output(path, *args, **kwargs):
            if path.name == 'provisional_pilot.csv':
                raise OSError('fixture write failure')
            return write_text(path, *args, **kwargs)

        with patch.object(Path, 'write_text', fail_one_output):
            with self.assertRaisesRegex(OSError, 'fixture write failure'):
                self.run_reconciliation()
        self.assertFalse((self.root / 'run').exists())
        self.assertEqual(original, {path: path.read_bytes() for path in original})

    def test_duplicate_headers_and_incomplete_rows_are_rejected(self):
        for index, content in enumerate((
            'song_id,title,title,primary_artist,title_language,review_status,reviewer_id,split_group_id,review_notes\n'
            'FIXTURE-1,Fixture Song,Fixture Song,Fixture Artist,en,approved,reviewer,group,notes\n',
            ','.join(self.fields) + '\nFIXTURE-1,Fixture Song\n',
        )):
            with self.subTest(content=content):
                self.ashka.write_text(content, encoding='utf-8')
                with self.assertRaises(ValueError):
                    self.run_reconciliation(f'run-{index}')
                self.assertFalse((self.root / f'run-{index}').exists())

    def test_cli_reports_output_collision_without_success_json(self):
        result = subprocess.run([
            sys.executable, str(BASE / 'scripts/reconcile_pilot.py'),
            '--catalog', str(self.catalog), '--ashka', str(self.ashka),
            '--humberto', str(self.humberto), '--out', str(self.root),
        ], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('Output already exists', result.stderr)
        self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
