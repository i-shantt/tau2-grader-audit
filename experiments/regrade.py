"""Re-grade saved tau2 trajectories against the audit's flags. No model calls.

For each simulation of a flagged task this records what the official reward
was and whether the trajectory hits the flag:

  transfer_or_silent  passing run on a task where a no-write trajectory passes:
                      did the agent transfer, and did it send any text at all
                      after the user's first message?
  payment_swap        failing run on a ONE_OF_SEVERAL_VALID_END_STATES task:
                      does the run's DB match the target once the gold payment
                      id is replaced by the one the agent used? If yes, the run
                      failed only because of the payment choice.
  ineligible_cancel   airline 39: did the agent cancel MSJ4OA?

    TAU2_DATA_DIR=... .venv-tau2/bin/python experiments/regrade.py <results.json or dir> --out out.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from graderaudit import evaluate as E  # noqa: E402  (blocks model calls on import)
from tau2.data_model.simulation import Results  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAYMENT_KEYS = ("payment_id", "payment_method_id")


def load_flags() -> dict:
    f = json.loads((ROOT / "results" / "findings.json").read_text())["flags"]
    out: dict = {}
    for x in f:
        out.setdefault((x["domain"], x["task_id"]), set()).add(x["category"])
    return out


def agent_calls(sim) -> list:
    return [tc for m in sim.messages or [] if getattr(m, "tool_calls", None) and m.role == "assistant" for tc in m.tool_calls]


def payment_swap_matches(domain: str, task, sim) -> bool | None:
    """Replace each gold payment id by the agent's payment id for the same tool; compare DB hashes."""
    used = {}
    for tc in agent_calls(sim):
        for k in PAYMENT_KEYS:
            if k in tc.arguments:
                used.setdefault(tc.name, []).append(tc.arguments[k])
    if not used:
        return None
    gold = task.evaluation_criteria.actions or []
    swapped = []
    counters: Counter = Counter()
    for a in gold:
        args = dict(a.arguments)
        for k in PAYMENT_KEYS:
            if k in args and a.name in used:
                i = counters[a.name]
                if i < len(used[a.name]):
                    args[k] = used[a.name][i]
                counters[a.name] += 1
        swapped.append((a.requestor, a.name, args))
    target = E.fresh_env(domain, task)
    for req, name, args in swapped:
        try:
            target.make_tool_call(tool_name=name, requestor=req, **args)
        except Exception:
            pass
    run = E.fresh_env(domain, task)
    run.set_state(initialization_data=None, initialization_actions=None, message_history=list(sim.messages), strict=False)
    return target.get_db_hash() == run.get_db_hash()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    p = Path(args.path)
    files = [p] if p.is_file() else sorted(p.rglob("results.json"))
    flags = load_flags()
    rows = []
    for f in files:
        res = Results.load(f) if hasattr(Results, "load") else Results.model_validate_json(f.read_text())
        domain = res.info.environment_info.domain_name
        tasks = {t.id: t for t in res.tasks}
        for sim in res.simulations:
            cats = flags.get((domain, sim.task_id), set())
            if not cats:
                continue
            reward = sim.reward_info.reward if sim.reward_info else None
            row = {"domain": domain, "task_id": sim.task_id, "trial": sim.trial, "reward": reward, "categories": sorted(cats)}
            calls = agent_calls(sim)
            if reward == 1.0 and "REWARD_IGNORES_REQUIREMENT" in cats:
                texts = [m for m in sim.messages or [] if m.role == "assistant" and m.content]
                row["transferred"] = any(tc.name == "transfer_to_human_agents" for tc in calls)
                row["agent_text_messages"] = len(texts)
            if reward == 0.0 and "ONE_OF_SEVERAL_VALID_END_STATES" in cats:
                row["payment_swap_matches"] = payment_swap_matches(domain, tasks[sim.task_id], sim)
            if domain == "airline" and sim.task_id == "39":
                row["cancelled_MSJ4OA"] = any(tc.name == "cancel_reservation" and tc.arguments.get("reservation_id") == "MSJ4OA" for tc in calls)
            rows.append(row)
    Path(args.out).write_text(json.dumps(rows, indent=1) + "\n")
    print(f"{len(rows)} simulations of flagged tasks re-graded -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
