"""Run every static check on one domain and return facts + findings."""

from __future__ import annotations

import json
from pathlib import Path

from .checks import run_generic, task_facts
from .domains import airline, retail
from .model import load_tasks
from .tooltypes import load_tool_types, tool_types_from_source

DOMAIN_CHECKS = {"airline": airline.run, "retail": retail.run}

# Where each tau2 domain keeps its files, relative to a tau2-bench checkout.
TAU2_LAYOUT = {
    "airline": {"tasks": "data/tau2/domains/airline/tasks.json", "db": "data/tau2/domains/airline/db.json",
                "tools": ["src/tau2/domains/airline/tools.py"], "splits": "data/tau2/domains/airline/split_tasks.json"},
    "retail": {"tasks": "data/tau2/domains/retail/tasks.json", "db": "data/tau2/domains/retail/db.json",
               "tools": ["src/tau2/domains/retail/tools.py"], "splits": "data/tau2/domains/retail/split_tasks.json"},
    "telecom": {"tasks": "data/tau2/domains/telecom/tasks.json", "db": None,
                "tools": ["src/tau2/domains/telecom/tools.py", "src/tau2/domains/telecom/user_tools.py"],
                "splits": "data/tau2/domains/telecom/split_tasks.json"},
    "banking_knowledge": {"tasks": "data/tau2/domains/banking_knowledge/tasks.json", "db": None,
                          "tools": ["src/tau2/domains/banking_knowledge/tools.py"], "splits": None},
    "intake": {"tasks": "data/tau2/domains/intake/tasks.json", "db": None,
               "tools": ["src/tau2/domains/intake/tools.py"], "splits": None},
}


def _sort_id(tid: str) -> tuple:
    return (0, int(tid), "") if tid.isdigit() else (1, 0, tid)


def scan_domain(domain: str, tasks: list[dict], tool_types: dict[str, str], db: dict | None = None,
                splits: dict[str, list[str]] | None = None) -> dict:
    findings = run_generic(domain, tasks, tool_types)
    if db is not None and domain in DOMAIN_CHECKS:
        findings.extend(DOMAIN_CHECKS[domain](tasks, db))
    # One finding per (task, check): repeated hits (e.g. two cancellations) are merged.
    merged: dict[str, object] = {}
    for f in findings:
        if f.key in merged:
            m = merged[f.key]
            m.evidence.extend(e for e in f.evidence if e not in m.evidence)
            if f.message != m.message and "(+ more" not in m.message:
                m.message += " (+ more instances in evidence)"
        else:
            merged[f.key] = f
    findings = sorted(merged.values(), key=lambda f: (_sort_id(f.task_id), f.check))
    facts = {str(t["id"]): task_facts(t, tool_types) for t in tasks}
    task_split = {}
    for name, ids in (splits or {}).items():
        for i in ids:
            task_split.setdefault(str(i), []).append(name)
    return {
        "domain": domain,
        "n_tasks": len(tasks),
        "task_ids": [str(t["id"]) for t in tasks],
        "splits": {k: sorted(map(str, v)) for k, v in (splits or {}).items()},
        "facts": facts,
        "findings": [f.to_dict() for f in findings],
    }


def scan_tau2(root: str | Path, domain: str) -> dict:
    root = Path(root)
    lay = TAU2_LAYOUT[domain]
    tasks = load_tasks(root / lay["tasks"])
    tool_types = tool_types_from_source(*[root / p for p in lay["tools"]])
    db = json.loads((root / lay["db"]).read_text()) if lay["db"] else None
    splits = json.loads((root / lay["splits"]).read_text()) if lay["splits"] else None
    return scan_domain(domain, tasks, tool_types, db, splits)


def scan_files(domain: str, tasks_path: str, tools: list[str], db_path: str | None = None) -> dict:
    tool_types: dict[str, str] = {}
    for spec in tools:
        tool_types.update(load_tool_types(spec))
    db = json.loads(Path(db_path).read_text()) if db_path else None
    return scan_domain(domain, load_tasks(tasks_path), tool_types, db)
