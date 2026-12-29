"""Synthetic acceptance tests: no clinical data, external network or packages."""
import csv
import hashlib
import unittest
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from workbench import InputError, analyze, main, parse_date, render_report

ROOT = Path(__file__).resolve().parents[1]
AS_OF = date(2026, 2, 10)
SUBJECT = "subject_id,site_id,baseline_date\nS001,SITE-A,2026-01-05\n"
HEADER = "subject_id,site_id,visit_code,visit_date,activity_score\n"


class ReportParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.row_count = 0
        self.column_headers = 0
        self.in_body = False

    def handle_starttag(self, tag, attrs):
        if tag == "tbody":
            self.in_body = True
        if tag == "tr" and self.in_body:
            self.row_count += 1
        if tag == "th" and dict(attrs).get("scope") == "col":
            self.column_headers += 1

    def handle_endtag(self, tag):
        if tag == "tbody":
            self.in_body = False


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.subjects = (ROOT / "fixtures/subjects.csv").read_text(encoding="utf-8")
        self.visits = (ROOT / "fixtures/visits.csv").read_text(encoding="utf-8")

    def test_gold_fixture_exact_findings_and_counts(self):
        result = analyze(self.subjects, self.visits, AS_OF)
        self.assertEqual(result["metrics"], {
            "registry_rows": 5, "usable_subjects": 5, "visit_rows": 15,
            "eligible_closed_windows": 13, "missing_closed_windows": 2,
            "open_or_future_windows": 2, "findings": 11, "p1": 7, "p2": 4,
        })
        expected = {
            ("MISSING_VISIT", "S002", "W4", ("subjects.csv:3", "plan:W4")),
            ("MISSING_VISIT", "S004", "BASE", ("subjects.csv:5", "plan:BASE")),
            ("DUPLICATE_VISIT", "S002", "W2", ("visits.csv:6", "visits.csv:7")),
            ("VISIT_REGISTRY", "S999", "BASE", ("visits.csv:13",)),
            ("VISIT_ID", "??", "BASE", ("visits.csv:14",)),
            ("DATE_INVALID", "S003", "W2", ("visits.csv:9",)),
            ("SITE_MISMATCH", "S004", "W4", ("visits.csv:12", "subjects.csv:5")),
            ("VISIT_CODE", "S001", "W8", ("visits.csv:15",)),
            ("WINDOW", "S002", "W2", ("visits.csv:6", "subjects.csv:3")),
            ("VALUE_RANGE", "S001", "W4", ("visits.csv:4",)),
            ("VALUE_RANGE", "S003", "W4", ("visits.csv:10",)),
        }
        got = {(i["rule_id"], i["subject_id"], i["visit_code"], tuple(i["evidence"])) for i in result["issues"]}
        self.assertEqual(got, expected)
        self.assertEqual(len({i["issue_id"] for i in result["issues"]}), len(expected))

    def test_deterministic_hash_and_no_source_mutation(self):
        result = analyze(self.subjects, self.visits, AS_OF)
        self.assertEqual(result, analyze(self.subjects, self.visits, AS_OF))
        self.assertEqual(result["sources"]["visits.csv"], hashlib.sha256(self.visits.encode()).hexdigest())
        self.assertEqual(result["sources"]["subjects.csv"], hashlib.sha256(self.subjects.encode()).hexdigest())
        self.assertEqual(render_report(result), render_report(analyze(self.subjects, self.visits, AS_OF)))

    def test_wrong_schema_and_malformed_records(self):
        for bad in ("wrong,header\na,b", HEADER + "S001,SITE-A,W2", HEADER + "S001,SITE-A,W2,2026-01-19,4,EXTRA"):
            with self.subTest(bad=bad), self.assertRaises(InputError):
                analyze(SUBJECT, bad, AS_OF)

    def test_window_boundaries_and_pending(self):
        # W2 window closes at day 16, never missing on the day itself.
        visits = HEADER + "S001,SITE-A,BASE,2026-01-05,0\n"
        result = analyze(SUBJECT, visits, date(2026, 1, 21))
        self.assertEqual(result["metrics"]["missing_closed_windows"], 0)
        self.assertEqual(result["metrics"]["open_or_future_windows"], 2)
        result = analyze(SUBJECT, visits, date(2026, 1, 22))
        self.assertEqual(result["metrics"]["missing_closed_windows"], 1)
        self.assertEqual(result["metrics"]["open_or_future_windows"], 1)

    def test_inclusive_visit_window_and_score_edges(self):
        visits = HEADER + "S001,SITE-A,BASE,2026-01-05,0\nS001,SITE-A,W2,2026-01-17,10\nS001,SITE-A,W4,2026-02-05,5\n"
        result = analyze(SUBJECT, visits, AS_OF)
        self.assertEqual(result["issues"], [])

    def test_invalid_visit_record_still_present(self):
        visits = HEADER + "S001,SITE-A,BASE,2026-01-05,0\nS001,SITE-A,W2,not-a-date,5\n"
        result = analyze(SUBJECT, visits, AS_OF)
        findings = {(i["rule_id"], i["visit_code"]) for i in result["issues"]}
        self.assertIn(("DATE_INVALID", "W2"), findings)
        self.assertNotIn(("MISSING_VISIT", "W2"), findings)
        self.assertIn(("MISSING_VISIT", "W4"), findings)

    def test_ambiguous_registry_does_not_invent_window(self):
        result = analyze(SUBJECT + "S001,SITE-B,2026-01-06\n", HEADER + "S001,SITE-A,W2,2026-01-19,6\n", AS_OF)
        rules = {i["rule_id"] for i in result["issues"]}
        self.assertEqual(rules, {"REG_DUPLICATE", "VISIT_REGISTRY"})
        self.assertEqual(result["metrics"]["usable_subjects"], 0)
        self.assertEqual(result["metrics"]["eligible_closed_windows"], 0)

    def test_malformed_registry_and_future_dates(self):
        subjects = SUBJECT + "bad,SITE-X,2026-01-01\nS002,WRONG,2026-02-11\n"
        visits = HEADER + "S001,WRONG,W2,2026-02-11,6\n"
        result = analyze(subjects, visits, AS_OF)
        rules = {i["rule_id"] for i in result["issues"]}
        self.assertTrue({"REG_ID", "REG_SITE", "REG_BASELINE", "VISIT_SITE", "DATE_FUTURE"}.issubset(rules))

    def test_invalid_or_future_dates_are_not_parsed_as_valid(self):
        for value in ("20260105", "2026-02-31", "2026-01-5", "2100-01-01", ""):
            with self.subTest(value=value):
                self.assertIsNone(parse_date(value))
        with self.assertRaises(InputError):
            analyze(SUBJECT, HEADER, datetime(2026, 2, 10))

    def test_empty_qualified_inputs(self):
        result = analyze("subject_id,site_id,baseline_date\n", HEADER, AS_OF)
        self.assertEqual(result["metrics"]["findings"], 0)
        self.assertEqual(result["metrics"]["eligible_closed_windows"], 0)
        self.assertIn("No findings under", render_report(result))

    def test_html_safe_and_accessible_structure(self):
        actual = render_report(analyze(self.subjects, self.visits, AS_OF))
        parser = ReportParser()
        parser.feed(actual)
        self.assertEqual(parser.row_count, 11)
        self.assertEqual(parser.column_headers, 5)
        evil = HEADER + 'S001,SITE-A,<script>alert(1)</script>,2026-01-05,5\n'
        rendered = render_report(analyze(SUBJECT, evil, AS_OF))
        self.assertNotIn("<script>alert(1)</script>", rendered)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)

    def test_cli_writes_html_and_json_without_input_overwrite(self):
        with patch("workbench.Path.read_text", side_effect=[self.subjects, self.visits]), patch("workbench.Path.mkdir"), patch("workbench.Path.write_text") as writer:
            self.assertEqual(main(["--subjects", "test-subject.csv", "--visits", "test-visits.csv", "--as-of", AS_OF.isoformat(), "--html", "sample.html", "--json", "sample.json"]), 0)
        contents = [c.args[0] for c in writer.call_args_list]
        self.assertEqual(len(contents), 2)
        self.assertTrue(contents[0].startswith("<!DOCTYPE html>"))
        self.assertIn('"findings": 11', contents[1])
        with patch("workbench.Path.read_text", side_effect=[self.subjects, self.visits]), patch("workbench.Path.write_text") as writer:
            with self.assertRaises(SystemExit):
                main(["--subjects", "test-subject.csv", "--visits", "test-visits.csv", "--html", "test-subject.csv"])
            writer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
