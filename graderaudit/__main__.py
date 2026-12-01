"""Command line entry point.

    # scan any tau2-format task file
    python -m graderaudit scan --domain mydomain --tasks tasks.json --tools tools.py [--db db.json]

    # scan a domain of a tau2-bench checkout
    python -m graderaudit scan --tau2-root third_party/tau2-bench --domain airline

    # rebuild results/ from the pinned checkout, the hand review and the evaluator runs
    python -m graderaudit report --tau2-root third_party/tau2-bench --out results
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter


def _print_summary(res: dict) -> None:
    by = Counter((f["category"], f["check"]) for f in res["findings"])
    tasks = {f["task_id"] for f in res["findings"]}
    print(f"{res['domain']}: {res['n_tasks']} tasks, {len(res['findings'])} findings on {len(tasks)} tasks")
    for (cat, chk), n in sorted(by.items()):
        print(f"  {n:5d}  {cat:34s} {chk}")
    noop = sum(1 for v in res["facts"].values() if v["noop_full_reward_static"] is True)
    print(f"  tasks a no-write trajectory passes (static): {noop}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="graderaudit", description="Static checks for tau2-format graders.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="run the checks on one domain")
    s.add_argument("--domain", required=True)
    s.add_argument("--tau2-root", help="tau2-bench checkout (uses the standard file layout)")
    s.add_argument("--tasks", help="tasks.json (list or {'tasks': [...]})")
    s.add_argument("--tools", nargs="*", default=[], help="tool source .py files or a JSON {tool: READ|WRITE|...} map")
    s.add_argument("--db", help="domain database JSON (enables airline/retail policy checks)")
    s.add_argument("--json", help="write the full result here")

    r = sub.add_parser("report", help="rebuild results/ (REPORT.md, summary.json, findings.json)")
    r.add_argument("--tau2-root", required=True)
    r.add_argument("--review", default="review")
    r.add_argument("--out", default="results")

    args = ap.parse_args(argv)
    if args.cmd == "scan":
        from .scan import scan_files, scan_tau2

        if args.tau2_root:
            res = scan_tau2(args.tau2_root, args.domain)
        elif args.tasks:
            res = scan_files(args.domain, args.tasks, args.tools, args.db)
        else:
            ap.error("give --tau2-root or --tasks")
        _print_summary(res)
        if args.json:
            with open(args.json, "w") as f:
                json.dump(res, f, indent=1, sort_keys=True)
        return 0
    if args.cmd == "report":
        from .report import build

        build(args.tau2_root, args.review, args.out)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
