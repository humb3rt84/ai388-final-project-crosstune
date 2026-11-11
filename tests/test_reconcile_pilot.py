"""Tests for independent human-review reconciliation; no silent gold labels."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from reconcile_pilot import reconcile

BASE = Path(__file__).resolve().parents[1]


class PilotReconciliationTests(unittest.TestCase):
    def test_real_pilot_review_decisions_are_preserved(self):
        catalog = BASE / 'data/curation-v2/catalog_review.csv'
        if not catalog.exists():
            self.skipTest('Run on repository checkout with versioned source catalog')
        with tempfile.TemporaryDirectory() as temp:
            report = reconcile(catalog,
                BASE / 'data/pilot-review-v1/ashka.csv',
                BASE / 'data/pilot-review-v1/humberto.csv', Path(temp))
            self.assertEqual(report['catalog_rows'], 800)
            self.assertEqual(report['status_counts']['provisional_pilot_pass'], 7)
            self.assertEqual(report['status_counts']['hold_for_adjudication'], 3)
            self.assertEqual(report['status_counts']['not_human_reviewed_in_pilot'], 790)
            self.assertTrue(report['callaita_example_missing_from_catalog'])
            with (Path(temp) / 'adjudication_queue.csv').open(encoding='utf8') as fp:
                rows = list(csv.DictReader(fp))
            self.assertTrue(all('version_or_edition_evidence_unresolved' in r['review_flags'] for r in rows))
            self.assertTrue(all(r['ashka_review_status'] == 'approved' for r in rows))
            self.assertTrue(all(r['humberto_review_status'] == 'approved' for r in rows))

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


if __name__ == '__main__':
    unittest.main()
