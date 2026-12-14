#!/usr/bin/env python3
"""Fail when a unittest run skipped more tests than allowed.

Reads verbose or plain ``unittest`` output from stdin, or runs discovery itself with ``--run``. Skips whose reason
matches an ``--allow-reason`` substring are counted separately and do not count against ``--max-skips``.
Exit codes: 0 within the limit, 1 limit exceeded or the run failed, 2 input error.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys

SKIP_LINE_RE = re.compile(r"^(?P<test>\S.*?)\s+\.\.\.\s+skipped\s+(?P<reason>'.*'|\".*\")\s*$")
SKIP_NO_RUNNER_RE = re.compile(r"^(?P<test>\S+ \(.+?\))\s+\.\.\.\s+skipped\s+(?P<reason>.*)$")
RAN_RE = re.compile(r"^Ran (\d+) tests?\b", re.M)
STATUS_RE = re.compile(r"^(?P<word>OK|FAILED)(?: \((?P<detail>[^)]*)\))?\s*$", re.M)


def parse_output(text: str) -> dict:
    """Counts, skip reasons and the test names that were skipped."""
    ran = RAN_RE.search(text)
    counts = {"failures": 0, "errors": 0, "skipped": 0, "expected_failures": 0, "unexpected_successes": 0}
    status = None
    for match in STATUS_RE.finditer(text):
        status = match
    if status and status.group("detail"):
        for part in status.group("detail").split(","):
            name, _, value = part.strip().partition("=")
            key = name.replace(" ", "_")
            if key in counts and value.isdigit():
                counts[key] = int(value)
    skips = []
    for line in text.splitlines():
        found = SKIP_LINE_RE.match(line) or SKIP_NO_RUNNER_RE.match(line)
        if found:
            skips.append({"test": found.group("test").strip(), "reason": found.group("reason").strip("'\" ")})
    return {"ran": int(ran.group(1)) if ran else None, "outcome": status.group("word") if status else None,
            **counts, "skip_details": skips}


def evaluate(parsed: dict, max_skips: int, allow_reasons: list[str]) -> dict:
    details = parsed["skip_details"]
    allowed = [s for s in details if any(r.casefold() in s["reason"].casefold() for r in allow_reasons)]
    counted = parsed["skipped"] - len(allowed)
    errors = []
    if parsed["ran"] is None or parsed["outcome"] is None:
        errors.append("no unittest summary found in the input")
    if parsed["outcome"] == "FAILED":
        errors.append(f"tests failed: failures={parsed['failures']} errors={parsed['errors']}")
    if details and len(details) != parsed["skipped"]:
        errors.append(f"skip lines ({len(details)}) disagree with the summary ({parsed['skipped']}); "
                      "run unittest with -v")
    if counted > max_skips:
        errors.append(f"skipped {counted} tests (limit {max_skips})")
    return {"ok": not errors, "ran": parsed["ran"], "outcome": parsed["outcome"], "failures": parsed["failures"],
            "errors_count": parsed["errors"], "skipped": parsed["skipped"], "skipped_allowed": len(allowed),
            "skipped_counted": counted, "max_skips": max_skips, "skip_details": details, "errors": errors}


def run_discovery(start: str, pattern: str, python: str) -> str:
    proc = subprocess.run([python, "-m", "unittest", "discover", "-s", start, "-p", pattern, "-v"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    sys.stderr.write(proc.stderr)
    return proc.stderr


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--max-skips", type=int, default=0, help="highest allowed number of counted skips")
    parser.add_argument("--allow-reason", action="append", default=[], metavar="TEXT",
                        help="skips whose reason contains TEXT are reported but not counted (repeatable)")
    parser.add_argument("--run", action="store_true", help="run unittest discovery instead of reading stdin")
    parser.add_argument("--start", default="tests", help="discovery folder for --run")
    parser.add_argument("--pattern", default="test_*.py", help="discovery pattern for --run")
    parser.add_argument("--python", default=sys.executable, help="interpreter for --run")
    parser.add_argument("--input", help="read the unittest output from this file instead of stdin")
    args = parser.parse_args(argv)
    if args.max_skips < 0:
        print(json.dumps({"ok": False, "error": "--max-skips must be >= 0"}))
        return 2
    if args.run:
        text = run_discovery(args.start, args.pattern, args.python)
    elif args.input:
        try:
            text = open(args.input, encoding="utf-8", errors="replace").read()
        except OSError as exc:
            print(json.dumps({"ok": False, "error": f"cannot read input: {exc}"}))
            return 2
    else:
        text = sys.stdin.read()
    report = evaluate(parse_output(text), args.max_skips, args.allow_reason)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"ran={report['ran']} skipped={report['skipped']} allowed={report['skipped_allowed']} "
          f"counted={report['skipped_counted']} max={report['max_skips']} -> {'OK' if report['ok'] else 'FAIL'}",
          file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
