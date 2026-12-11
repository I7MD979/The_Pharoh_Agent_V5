"""Check the defensive review evaluator's CLI verdicts and exit status."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/review-evidence.py"
PREVIEW = '<testcase classname="inventory" name="preview"/>'
COMMIT = '<testcase classname="inventory" name="commit">{}</testcase>'


class ReviewEvidenceTests(unittest.TestCase):
    def run_review(self, cases):
        with TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.xml"
            report.write_text(f"<testsuite>{cases}</testsuite>", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(report),
                 "--required", "inventory::preview", "--required", "inventory::commit"],
                capture_output=True, text=True, check=False,
            )
        return result.returncode, json.loads(result.stdout)

    def test_completed_cases_support_a_verdict(self):
        code, result = self.run_review(PREVIEW + COMMIT.format(""))
        self.assertEqual((code, result["verdict"]), (0, "covered_cases_passed"))

    def test_failing_rule_check_identifies_the_counterexample(self):
        code, result = self.run_review(PREVIEW + COMMIT.format("<failure/>"))
        self.assertEqual((code, result["verdict"]), (1, "rule_check_failed"))
        self.assertIn("inventory::commit", result["next_step"])

    def test_incomplete_or_ambiguous_results_do_not_pass(self):
        for cases, status in (
            ("", "missing"),
            (COMMIT.format("<skipped/>"), "skipped"),
            (COMMIT.format("<error/>"), "error"),
            (COMMIT.format("") + COMMIT.format("<failure/>"), "ambiguous"),
        ):
            with self.subTest(status=status):
                code, result = self.run_review(PREVIEW + cases)
                self.assertEqual((code, result["verdict"]), (2, "insufficient_evidence"))
                self.assertEqual(result["checks"]["inventory::commit"], status)
                self.assertIn("inventory::commit", result["next_step"])
