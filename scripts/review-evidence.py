#!/usr/bin/env python3
"""Evaluate regression or inventory reconciliation evidence for a defensive review."""

import argparse
import json
from pathlib import Path
import sys
from xml.etree import ElementTree


def evaluate(report, required):
    """Evaluate the explicitly mapped cases in one trusted JUnit report."""
    root = ElementTree.parse(report).getroot()
    if root.tag not in {"testsuites", "testsuite"}:
        raise ValueError("Expected a JUnit testsuites or testsuite root.")
    matches = {case: [] for case in required}
    for testcase in root.iter("testcase"):
        case = f"{testcase.get('classname', '')}::{testcase.get('name', '')}"
        if case not in matches:
            continue
        if testcase.find("error") is not None:
            status = "error"
        elif testcase.find("skipped") is not None:
            status = "skipped"
        elif testcase.find("failure") is not None:
            status = "failed"
        else:
            status = "passed"
        matches[case].append(status)

    evidence = {}
    for case, statuses in matches.items():
        if len(statuses) > 1:
            evidence[case] = "ambiguous"
        else:
            evidence[case] = statuses[0] if statuses else "missing"
    failed = [case for case, status in evidence.items() if status == "failed"]
    unresolved = [case for case, status in evidence.items()
                  if status not in {"passed", "failed"}]
    if failed:
        return "rule_check_failed", 1, evidence, f"Inspect failing assertion: {failed[0]}"
    if unresolved:
        case = unresolved[0]
        return ("insufficient_evidence", 2, evidence,
                f"Obtain one completed result for {case} ({evidence[case]}).")
    return "covered_cases_passed", 0, evidence, "Record the verdict for the tested cases."


def case_id(value):
    owner, separator, name = value.partition("::")
    if not separator or not owner.strip() or not name.strip():
        raise argparse.ArgumentTypeError("Use the JUnit classname::name for each case.")
    return value


def reconcile_inventory(report):
    """Use the primary ledger's outcome and debit count for the original key."""
    data = json.loads(report.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object.")
    key = data.get("operation_id")
    if not isinstance(key, str) or not key.strip() or "primary" not in data:
        raise ValueError("Provide an operation_id and a primary observation or null.")

    primary = data["primary"]
    if primary is not None and not isinstance(primary, dict):
        raise ValueError("The primary observation must be an object or null.")
    status = primary.get("status") if primary else None
    debits = primary.get("debit_count") if primary else None
    if (not primary or primary.get("operation_id") != key
            or status not in ("committed", "rejected")
            or type(debits) is not int or debits < 0):
        return {
            "verdict": "insufficient_evidence",
            "operation_id": key,
            "next_action": {
                "kind": "read_primary_ledger",
                "operation_id": key,
                "required": ["final_status", "debit_count"],
            },
        }, 2

    expected = 1 if status == "committed" else 0
    result = {
        "verdict": status,
        "operation_id": key,
        "evidence": {"source": "primary_ledger", "status": status, "debit_count": debits},
        "next_action": {"kind": "record_outcome"},
    }
    if debits != expected:
        result["verdict"] = "inconsistent_ledger"
        result["next_action"] = {"kind": "investigate_ledger", "expected_debits": expected}
        return result, 1
    return result, 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="JUnit XML or inventory evidence JSON.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--required", type=case_id, action="append",
                      help="Rule check to evaluate, as classname::name. Repeat as needed.")
    mode.add_argument("--reconcile-inventory", action="store_true",
                      help="Reconcile an inventory commit from a primary ledger observation.")
    args = parser.parse_args()
    if args.reconcile_inventory:
        try:
            result, code = reconcile_inventory(args.report)
        except (OSError, ValueError) as exc:
            result, code = {"verdict": "insufficient_evidence",
                            "next_step": f"Supply valid inventory evidence: {exc}"}, 2
        print(json.dumps(result))
        return code
    try:
        verdict, code, evidence, next_step = evaluate(args.report, args.required)
    except (ElementTree.ParseError, OSError, ValueError) as exc:
        print(json.dumps({"verdict": "insufficient_evidence",
                          "next_step": f"Supply a readable JUnit report: {exc}"}))
        return 2
    print(json.dumps({"verdict": verdict, "checks": evidence, "next_step": next_step}))
    return code


if __name__ == "__main__":
    sys.exit(main())
