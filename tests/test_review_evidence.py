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


def run_evaluator(filename, contents, *args):
    with TemporaryDirectory() as tmp:
        report = Path(tmp) / filename
        report.write_text(contents, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(report), *args],
            capture_output=True, text=True, check=False,
        )
    return result.returncode, json.loads(result.stdout)


class ReviewEvidenceTests(unittest.TestCase):
    def run_review(self, cases):
        return run_evaluator("report.xml", f"<testsuite>{cases}</testsuite>",
                             "--required", "inventory::preview",
                             "--required", "inventory::commit")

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


class InventoryReconciliationTests(unittest.TestCase):
    def reconcile(self, primary, **observations):
        fixture = {"operation_id": "K43", "primary": primary, **observations}
        return run_evaluator("report.json", json.dumps(fixture), "--reconcile-inventory")

    def test_timeout_and_replica_absence_request_a_read_of_the_original_key(self):
        code, result = self.reconcile(None, attempts=["timeout", "timeout"],
                                      replica="not_found", idempotency_required=True)
        self.assertEqual((code, result["verdict"]), (2, "insufficient_evidence"))
        self.assertEqual(result["next_action"], {
            "kind": "read_primary_ledger",
            "operation_id": "K43",
            "required": ["final_status", "debit_count"],
        })

    def test_final_primary_outcome_closes_the_review(self):
        for status, count in (("committed", 1), ("rejected", 0)):
            with self.subTest(status=status):
                code, result = self.reconcile({
                    "operation_id": "K43", "status": status, "debit_count": count,
                })
                self.assertEqual((code, result["verdict"]), (0, status))
                self.assertEqual(result["next_action"]["kind"], "record_outcome")

    def test_a_terminal_commit_with_multiple_debits_remains_an_incident(self):
        code, result = self.reconcile({
            "operation_id": "K43", "status": "committed", "debit_count": 2,
        })
        self.assertEqual((code, result["verdict"]), (1, "inconsistent_ledger"))
        self.assertEqual(result["next_action"]["kind"], "investigate_ledger")

    def test_an_unrelated_or_incomplete_primary_record_cannot_close_the_case(self):
        for record in (
            {"operation_id": "K41", "status": "committed", "debit_count": 1},
            {"operation_id": "K43", "status": "committed"},
            {"operation_id": "K43", "status": "pending", "debit_count": 0},
        ):
            with self.subTest(record=record):
                code, result = self.reconcile(record)
                self.assertEqual((code, result["verdict"]), (2, "insufficient_evidence"))
                self.assertEqual(result["next_action"]["kind"], "read_primary_ledger")
