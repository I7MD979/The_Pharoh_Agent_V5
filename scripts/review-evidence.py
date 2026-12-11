#!/usr/bin/env python3
"""Decide whether a defensive business rule has enough regression evidence."""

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="JUnit XML from the revision under review.")
    parser.add_argument("--required", type=case_id, action="append", required=True,
                        help="Rule check to evaluate, as classname::name. Repeat as needed.")
    args = parser.parse_args()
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
