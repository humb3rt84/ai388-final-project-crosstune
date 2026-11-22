import csv
import io
import unittest
from xml.etree.ElementTree import fromstring

from scripts.figure_pilot_coverage import render


class PilotFigureTests(unittest.TestCase):
    def setUp(self):
        self.report = {"catalog_rows": 4, "association_status": {"corroborated_exact": 4},
                       "review_status": {"pending": 4},
                       "packets": {"ES": {"requests": 2, "conditions": {"EN_cmd_ES_title": 1, "ES_cmd_ES_title": 1}}}}

    def test_denominators_are_not_pooled_across_panels(self):
        svg, csv_text = render(self.report)
        fromstring(svg)
        counts = {r["category"]: (r["n"], r["denominator"]) for r in csv.DictReader(io.StringIO(csv_text))}
        self.assertEqual(counts["pending"], ("4", "4"))
        self.assertEqual(counts["EN_cmd_ES_title"], ("1", "2"))
        self.assertEqual(counts["EN_cmd_EN_title"], ("0", "2"))

    def test_incomplete_counts_do_not_render_as_success(self):
        self.report["catalog_rows"] = 5
        with self.assertRaisesRegex(ValueError, "denominator"):
            render(self.report)
