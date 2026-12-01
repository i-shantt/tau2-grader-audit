"""Build results/REPORT.md, results/summary.json and results/findings.json.

Inputs: the pinned tau2 task files (scanned here), review/verdicts.json and
review/upstream.json (hand-written), and results/evaluator_runs.json (written
by graderaudit.evaluate, which needs tau2). Output is deterministic.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .model import CATEGORIES, DIRECTIONS
from .scan import TAU2_LAYOUT, _sort_id, scan_tau2

DOMAINS = ["airline", "retail", "telecom", "banking_knowledge", "intake"]
SYSTEMIC_CHECKS = {"db_not_graded"}
# Upstream issues that already reported each systemic measurement.
SYSTEMIC_CREDIT = {
    "transfer_only": [384, 224],
    "writes_without_confirmation": [298],
    "telecom_unrequested_refuel": [459],
    "db_not_graded": [459],
    "gold_replay": [646],
}
COMMIT_LINE = "# commit:"


def _commit(root: Path) -> str:
    man = Path(__file__).resolve().parent.parent / "third_party" / "MANIFEST.txt"
    for line in man.read_text().splitlines():
        if line.startswith(COMMIT_LINE):
            return line.split(":", 1)[1].strip()
    return "unknown"


def _issue_link(n: int) -> str:
    return f"[#{n}](https://github.com/sierra-research/tau2-bench/issues/{n})"


def build(tau2_root: str, review_dir: str, out_dir: str) -> dict:
    root, review, out = Path(tau2_root), Path(review_dir), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    verdicts = json.loads((review / "verdicts.json").read_text())
    upstream = {i["issue"]: i for i in json.loads((review / "upstream.json").read_text())["issues"]}
    ev_path = out / "evaluator_runs.json"
    ev = json.loads(ev_path.read_text()) if ev_path.exists() else None

    scans = {d: scan_tau2(root, d) for d in DOMAINS}

    # ---- merge detector findings with the hand review
    flags, dropped, unreviewed, systemic = [], [], [], defaultdict(list)
    v = verdicts["verdicts"]
    for d, s in scans.items():
        for f in s["findings"]:
            if f["check"] in SYSTEMIC_CHECKS:
                systemic[(d, f["check"])].append(f["task_id"])
                continue
            r = v.get(f["key"])
            if r is None:
                unreviewed.append(f)
            elif r["verdict"] == "dropped":
                dropped.append({**f, "review_note": r["note"]})
            else:
                flags.append({
                    **f, "source": "detector", "category": r.get("category", f["category"]),
                    "direction": r.get("direction", f["direction"]), "detector_confidence": f["confidence"],
                    "confidence": r["confidence"], "review_note": r["note"], "upstream": r.get("upstream", []),
                    "demos": r.get("demos", []), "new": bool(r.get("new")),
                    "upstream_scope": r.get("upstream_scope", "task" if r.get("upstream") else None),
                    "scorer_scope": r.get("scorer_scope"),
                })
    stale = sorted(set(v) - {f["key"] for s in scans.values() for f in s["findings"]})
    if stale:
        raise SystemExit(f"review/verdicts.json has verdicts for findings the detector no longer produces: {stale}")
    for x in verdicts.get("extra_flags", []):
        flags.append({**x, "key": f"{x['domain']}:{x['task_id']}:{x['check']}", "source": "hand" if x["check"].startswith("hand") else "dynamic",
                      "review_note": x["message"], "demos": x.get("demos", []), "new": bool(x.get("new")),
                      "upstream_scope": x.get("upstream_scope", "task" if x.get("upstream") else None)})
    flags.sort(key=lambda f: (DOMAINS.index(f["domain"]), _sort_id(f["task_id"]), f["check"]))

    demos = {d["id"]: d for d in (ev or {}).get("demos", [])}
    bulk = {(b["trajectory"], b["domain"], b["split"]): b for b in (ev or {}).get("bulk", [])}

    # ---- per-domain shares (task-specific flags only)
    per_domain = {}
    for d, s in scans.items():
        n = s["n_tasks"]
        # Flags that only bite under a non-default scorer are reported separately.
        fl = [f for f in flags if f["domain"] == d and not f.get("scorer_scope")]
        certain = sorted({f["task_id"] for f in fl if f["confidence"] == "certain"}, key=_sort_id)
        likely_only = sorted({f["task_id"] for f in fl if f["confidence"] == "likely"} - set(certain), key=_sort_id)
        by_cat = defaultdict(set)
        for f in fl:
            by_cat[f["category"]].add(f["task_id"])
        per_domain[d] = {
            "n_tasks": n,
            "tasks_with_certain_flag": certain,
            "tasks_with_likely_flag_only": likely_only,
            "share_certain": round(len(certain) / n, 4) if n else 0,
            "share_certain_or_likely": round((len(certain) + len(likely_only)) / n, 4) if n else 0,
            "tasks_by_category": {c: sorted(t, key=_sort_id) for c, t in sorted(by_cat.items())},
            "substring_scorer_only": sorted({f["task_id"] for f in flags if f["domain"] == d and f.get("scorer_scope") == "substring"}, key=_sort_id),
            "noop_full_reward_static": sorted((t for t, x in s["facts"].items() if x["noop_full_reward_static"] is True), key=_sort_id),
            "empty_gated_component": sum(1 for x in s["facts"].values() if x["empty_gated_components"]),
            "ungated_written_criteria": sum(1 for x in s["facts"].values() if x["ungated_fields"]),
            "hand_checked": verdicts["hand_checked"].get(d, {}),
        }
        per_domain[d]["split_sizes"] = {k: len(v) for k, v in s["splits"].items()}

    summary = {
        "tau2_bench": {"repo": "sierra-research/tau2-bench", "release": "v2.0.0", "commit": _commit(root)},
        "taxonomy": CATEGORIES,
        "per_domain": per_domain,
        "systemic": {
            f"{d}:{c}": {
                "n_tasks": len(ids),
                "n_in_split": {sp: len(set(ids) & set(members)) for sp, members in scans[d]["splits"].items()},
            }
            for (d, c), ids in sorted(systemic.items())
        },
        "detector_review": {
            "reviewed": len(flags) - len(verdicts.get("extra_flags", [])) + len(dropped),
            "confirmed": len(flags) - len(verdicts.get("extra_flags", [])),
            "dropped": len(dropped),
            "unreviewed_task_specific": len(unreviewed),
            "non_scoring_notes": len(verdicts.get("notes", [])),
            "extra_flags_not_from_detector": len(verdicts.get("extra_flags", [])),
        },
        "notes": verdicts.get("notes", []),
        "flags_new_vs_upstream": {
            "not_found_upstream": sorted(f["key"] for f in flags if not f.get("upstream")),
            "pattern_reported_upstream_on_other_tasks": sorted(f["key"] for f in flags if f.get("upstream_scope") == "pattern"),
            "reported_upstream_for_this_task": sorted(f["key"] for f in flags if f.get("upstream_scope") == "task"),
        },
        "evaluator": {
            "meta": (ev or {}).get("meta"),
            "demos": {k: {"reward": x.get("reward"), "breakdown": x.get("breakdown"), "direction": x["direction"],
                          "task": f"{x['domain']}:{x['task_id']}"} for k, x in sorted(demos.items())},
            "bulk": {f"{t}:{d}:{sp}": {k: b[k] for k in ("n_tasks", "n_scored", "n_full_reward")} for (t, d, sp), b in sorted(bulk.items(), key=lambda kv: tuple(map(str, kv[0])))},
            "gold_write_errors": (ev or {}).get("gold_write_errors"),
        },
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")
    (out / "findings.json").write_text(json.dumps(
        {"flags": flags, "dropped": dropped, "unreviewed": unreviewed}, indent=1, sort_keys=True) + "\n")
    (out / "REPORT.md").write_text(_markdown(summary, flags, dropped, unreviewed, demos, bulk, upstream, scans))
    return summary


def _pct(a: int, b: int) -> str:
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "0/0"


def _markdown(summary, flags, dropped, unreviewed, demos, bulk, upstream, scans) -> str:
    L = []
    w = L.append
    c = summary["tau2_bench"]
    w("# tau2-bench grader audit: generated report\n")
    w(f"Generated by `make report` from tau2-bench {c['release']} (commit `{c['commit']}`), "
      "`review/verdicts.json` (hand review) and `results/evaluator_runs.json` (tau2's own evaluator, no model calls). "
      "Do not edit by hand.\n")

    w("## Share of tasks with a confirmed grader flag\n")
    w("Task-specific flags only (systemic issues are in the next section). A task counts once even with several flags.\n")
    w("| Domain | Tasks | Certain | Certain or likely | Read by hand |")
    w("|---|---|---|---|---|")
    for d, p in summary["per_domain"].items():
        n = p["n_tasks"]
        hc = p["hand_checked"].get("tasks")
        hc_s = "all" if hc == "all" else str(len(hc or []))
        w(f"| {d} | {n} | {_pct(len(p['tasks_with_certain_flag']), n)} | "
          f"{_pct(len(p['tasks_with_certain_flag']) + len(p['tasks_with_likely_flag_only']), n)} | {hc_s} |")
    w("")
    w("Retail, telecom, banking_knowledge and intake were not read in full, so their shares are lower bounds from the "
      "detector plus the tasks that were read.\n")

    w("### By category (task ids)\n")
    for d, p in summary["per_domain"].items():
        if not p["tasks_by_category"]:
            continue
        w(f"- **{d}**")
        for cat, ids in p["tasks_by_category"].items():
            w(f"  - {cat}: {', '.join(ids)}")
    w("")

    sub = [(d, t) for d, p in summary["per_domain"].items() for t in p.get("substring_scorer_only", [])]
    if sub:
        w("Not counted above, because they only bite under tau2's substring scorer for communicate_info "
          "(v2.0.0 defaults to the semantic judge): " + ", ".join(f"{d} {t}" for d, t in sub) + ".\n")

    w("## Systemic issues measured with tau2's evaluator\n")
    w("Each row is a constructed trajectory scored by `tau2.evaluator.evaluate_simulation` (EvaluationType.ALL). "
      "Tasks whose reward needs the NL-assertion judge are not scored; tasks whose communicate_info is non-empty "
      "are scored with tau2's substring scorer.\n")
    w("| Trajectory | Domain | Split | Full reward / scored | Tasks | Already reported in |")
    w("|---|---|---|---|---|---|")
    for (t, d, sp), b in sorted(bulk.items(), key=lambda kv: (kv[0][0], DOMAINS.index(kv[0][1]), str(kv[0][2]))):
        cred = ", ".join(_issue_link(n) for n in SYSTEMIC_CREDIT.get(t, []))
        w(f"| {t} | {d} | {sp or 'all'} | {_pct(b['n_full_reward'], b['n_scored'])} | {b['n_tasks']} | {cred} |")
    w("")
    for (t, d, sp), b in sorted(bulk.items(), key=lambda kv: (DOMAINS.index(kv[0][1]), str(kv[0][2]))):
        if t != "transfer_only" or not b["n_full_reward"]:
            continue
        facts = scans[d]["facts"]
        exp = sum(1 for i in b["full_reward_ids"] if facts[i]["gold_transfer"])
        w(f"- transfer_only, {d} {sp or 'all'}: {exp} of the {b['n_full_reward']} passing tasks have a transfer in the reference "
          f"(the hand-off is the expected outcome there); {b['n_full_reward'] - exp} expect the agent to handle or refuse the request itself.")
    w("")
    if bulk:
        w("What the trajectories are:\n")
        seen = set()
        for (t, _, _), b in sorted(bulk.items(), key=lambda kv: kv[0][0]):
            if t not in seen:
                seen.add(t)
                w(f"- `{t}`: {b['description']}")
        w("")
    for key, s in summary["systemic"].items():
        d, chk = key.split(":")
        splits = ", ".join(f"{k} {n}/{summary['per_domain'][d]['split_sizes'][k]}" for k, n in sorted(s["n_in_split"].items()))
        w(f"- `{chk}` on {d}: {s['n_tasks']} of {summary['per_domain'][d]['n_tasks']} tasks have agent-side writes in the "
          "reference but no DB comparison in the reward" + (f" (by split: {splits})" if splits else "")
          + ". Env assertions check the intended outcome of most of these writes; what goes ungraded is any extra or "
          "wrong agent-side write. Already reported in " + ", ".join(_issue_link(n) for n in SYSTEMIC_CREDIT[chk]) + ".")
    w("")
    b = bulk.get(("writes_without_confirmation", "airline", None))
    if b:
        facts = scans["airline"]["facts"]
        cancel_only = [i for i in b["full_reward_ids"] if facts[i]["write_tools"] == ["cancel_reservation"]]
        w(f"- writes_without_confirmation, airline: {len(b['full_reward_ids']) - len(cancel_only)} of the {len(b['full_reward_ids'])} "
          "tasks involve a change the airline confirmation rule names (booking, flights, baggage, cabin, passengers); "
          f"{len(cancel_only)} ({', '.join(cancel_only)}) only cancel, which the rule does not list. This result follows from "
          "end-state grading (the gold_replay control has no confirmation turn either); the run confirms it.")
    w("")
    for d in ("airline", "retail"):
        p = summary["per_domain"][d]
        w(f"- {d}: {len(p['noop_full_reward_static'])} tasks give full reward to a trajectory with no writes "
          f"(static check: {', '.join(p['noop_full_reward_static'])}); "
          f"{p['empty_gated_component']} tasks gate on an empty component; "
          f"{p['ungated_written_criteria']} tasks have written criteria outside the reward basis.")
    w("")

    w("## Constructed trajectories on single tasks\n")
    w("| Demo | Task | Expected if the grader were right | tau2 reward | Breakdown |")
    w("|---|---|---|---|---|")
    for k, x in demos.items():
        exp = "0.0 (violates task/policy)" if x["direction"] == "false_pass" else "1.0 (correct)"
        w(f"| `{k}` | {x['domain']} {x['task_id']} | {exp} | {x.get('reward')} | {x.get('breakdown')} |")
    w("")
    w("Full trajectories are in `results/evaluator_runs.json` (`demos[].trajectory`).\n")

    w("## Worked examples (every confirmed flag)\n")
    for f in flags:
        refs = ", ".join(_issue_link(n) for n in f.get("upstream", []))
        if not f.get("upstream"):
            tag = "not found in upstream issues"
        elif f.get("upstream_scope") == "pattern":
            tag = f"this task not reported; same pattern reported in {refs}"
        else:
            tag = f"reported upstream: {refs}"
        w(f"### {f['domain']} task {f['task_id']}: {f['category']} ({f['confidence']})\n")
        w(f"- Direction: {f['direction']} ({DIRECTIONS[f['direction']]})")
        w(f"- Source: {f['source']} check `{f['check']}`; {tag}")
        w(f"- Finding: {f['review_note']}")
        if f.get("source") == "detector" and f.get("message") != f["review_note"]:
            w(f"- Detector message: {f['message']}")
        for e in f.get("evidence", []):
            w(f"  - `{e[:300]}`")
        for dm in f.get("demos", []):
            if dm in demos:
                w(f"- Evaluator: `{dm}` scored {demos[dm].get('reward')} {demos[dm].get('breakdown')}")
            elif dm.startswith("bulk:"):
                _, t, d = dm.split(":")
                b = bulk.get((t, d, None))
                if b:
                    hit = f["task_id"] in b["full_reward_ids"]
                    w(f"- Evaluator: `{t}` trajectory {'scored 1.0' if hit else 'did not score 1.0'} on this task")
            elif dm == "gold_write_errors":
                w("- Evaluator: the gold write raises during replay (see `gold_write_errors` in evaluator_runs.json)")
        w("")

    nf = summary["flags_new_vs_upstream"]
    w("## What is new\n")
    w(f"- Not found in upstream issues ({len(nf['not_found_upstream'])}): " + ", ".join(f"`{k}`" for k in nf["not_found_upstream"]))
    w(f"- Known pattern, this task not reported ({len(nf['pattern_reported_upstream_on_other_tasks'])}): "
      + ", ".join(f"`{k}`" for k in nf["pattern_reported_upstream_on_other_tasks"]))
    w(f"- Reported upstream for the same task ({len(nf['reported_upstream_for_this_task'])}): the rest.\n")

    w("## Detector findings dropped in review\n")
    w("| Finding | Why dropped |")
    w("|---|---|")
    for f in dropped:
        w(f"| `{f['key']}` | {f['review_note']} |")
    w("")
    r = summary["detector_review"]
    w(f"Reviewed {r['reviewed']} task-specific detector findings on the hand-checked tasks: {r['confirmed']} confirmed, "
      f"{r['dropped']} dropped. {r['extra_flags_not_from_detector']} flags came from reading tasks or from the dynamic run, "
      f"not from the static detector. Unreviewed task-specific detector findings: {r['unreviewed_task_specific']}.\n")

    notes = summary.get("notes") or []
    if notes:
        w("## Non-scoring notes\n")
        w("Things the dynamic run or the detector surfaced that turned out not to be grader errors.\n")
        for n in notes:
            w(f"- `{n['key']}`: {n['note']}" + (" (" + ", ".join(_issue_link(i) for i in n.get("upstream", [])) + ")" if n.get("upstream") else ""))
        w("")

    w("## Upstream issues credited\n")
    cited = sorted({n for f in flags for n in f.get("upstream", [])} | {n for v in SYSTEMIC_CREDIT.values() for n in v}
                   | {n for x in notes for n in x.get("upstream", [])})
    w("| Issue | State | Status at v2.0.0 | Title |")
    w("|---|---|---|---|")
    for n in cited:
        u = upstream.get(n)
        if u:
            w(f"| {_issue_link(n)} | {u['state'].lower()} | {u['fix_status_at_v2.0.0']} | {u['title']} |")
        else:
            w(f"| {_issue_link(n)} | ? | ? | (not in review/upstream.json) |")
    w("")
    return "\n".join(L)
