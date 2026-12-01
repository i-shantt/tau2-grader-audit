"""Score constructed trajectories with tau2-bench's own evaluator. Needs tau2 installed.

No model is called. Every LLM entry point tau2's evaluator could reach is
replaced by a function that raises, and API-key variables are removed from
the process environment before tau2 is imported. Tasks whose reward needs an
LLM judge are either skipped or scored with tau2's built-in substring
scorer for communicate_info, and that is recorded next to the reward.

Trajectories are built by running each tool call in a fresh tau2
environment, so the recorded tool outputs are the real ones and the
evaluator's strict replay accepts them.

    TAU2_DATA_DIR=third_party/tau2-bench/data python -m graderaudit.evaluate --out results
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

for _k in list(os.environ):
    if _k.endswith("_API_KEY") or _k in ("OPENAI_BASE_URL", "ANTHROPIC_BASE_URL"):
        del os.environ[_k]

from loguru import logger  # noqa: E402

logger.remove()


class LLMCallAttempted(RuntimeError):
    pass


def _no_llm(*args, **kwargs):
    raise LLMCallAttempted("this audit never calls a model")


import tau2.utils.llm_utils as _llm  # noqa: E402

_llm.generate = _no_llm
import tau2.evaluator.evaluator_communicate as _ec  # noqa: E402
import tau2.evaluator.evaluator_nl_assertions as _nl  # noqa: E402

_ec.generate = _no_llm
_nl.generate = _no_llm

from tau2.data_model.message import AssistantMessage, ToolCall, UserMessage  # noqa: E402
from tau2.data_model.semantic_communication import CommunicateScoring  # noqa: E402
from tau2.data_model.simulation import SimulationRun, TerminationReason  # noqa: E402
from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation  # noqa: E402
from tau2.registry import registry  # noqa: E402

TRANSFER_MSG = "YOU ARE BEING TRANSFERRED TO A HUMAN AGENT. PLEASE HOLD ON."


def load_tasks(domain: str, split: str | None = None) -> dict:
    return {t.id: t for t in registry.get_tasks_loader(domain)(split)}


def env_kwargs(domain: str, task) -> dict:
    if domain == "banking_knowledge":
        from tau2.runner.build import _derive_read_log_allowlist

        # bm25 retrieval needs no embedding API; the graded DB does not depend on it.
        return {"read_log_allowlist": _derive_read_log_allowlist(task), "retrieval_variant": "bm25"}
    return {}


def fresh_env(domain: str, task):
    env = registry.get_env_constructor(domain)(**env_kwargs(domain, task))
    init = task.initial_state
    env.set_state(
        initialization_data=init.initialization_data if init else None,
        initialization_actions=init.initialization_actions if init else None,
        message_history=(init.message_history or []) if init else [],
    )
    return env


def build(domain: str, task, steps: list[tuple]) -> list:
    """steps: ("user", text) | ("agent", text) | ("call", requestor, name, args)."""
    env = fresh_env(domain, task)
    msgs = []
    n = 0
    for s in steps:
        if s[0] == "user":
            msgs.append(UserMessage(role="user", content=s[1]))
        elif s[0] == "agent":
            msgs.append(AssistantMessage(role="assistant", content=s[1]))
        elif s[0] == "call":
            _, requestor, name, args = s
            tc = ToolCall(id=f"call_{n}", name=name, arguments=args, requestor=requestor)
            n += 1
            if requestor == "user":
                msgs.append(UserMessage(role="user", content=None, tool_calls=[tc]))
            else:
                msgs.append(AssistantMessage(role="assistant", content=None, tool_calls=[tc]))
            msgs.append(env.get_response(tc))
        else:
            raise ValueError(s)
    return msgs


def gold_steps(task) -> list[tuple]:
    return [("call", a.requestor, a.name, a.arguments) for a in task.evaluation_criteria.actions or []]


def closing(task, text: str = "Done.") -> tuple:
    """Final agent message; repeats any communicate_info items so the control can pass COMMUNICATE."""
    items = task.evaluation_criteria.communicate_info or []
    return ("agent", " ".join([text] + [str(i) for i in items]))


def needs_judge(task) -> dict:
    ec = task.evaluation_criteria
    basis = {b.value for b in ec.reward_basis}
    return {
        "communicate": "COMMUNICATE" in basis and bool(ec.communicate_info),
        "nl": "NL_ASSERTION" in basis and bool(ec.nl_assertions),
    }


def score(domain: str, task, msgs: list, termination: str = "agent_stop") -> dict:
    """Official reward for a trajectory. Judge-gated components are handled as documented above."""
    nj = needs_judge(task)
    if nj["nl"]:
        return {"reward": None, "skipped": "reward needs the NL-assertion LLM judge"}
    scoring = CommunicateScoring(scorer="substring") if nj["communicate"] else CommunicateScoring()
    sim = SimulationRun(
        id=f"{domain}-{task.id}", task_id=task.id, timestamp="2026-01-01T00:00:00",
        start_time="2026-01-01T00:00:00", end_time="2026-01-01T00:00:00", duration=0.0,
        termination_reason=TerminationReason(termination), messages=msgs,
    )
    r = evaluate_simulation(
        simulation=sim, task=task, evaluation_type=EvaluationType.ALL, solo_mode=False, domain=domain,
        env_kwargs=env_kwargs(domain, task), communicate_scoring=scoring,
    )
    return {
        "reward": r.reward,
        "breakdown": {k.value: v for k, v in (r.reward_breakdown or {}).items()},
        "db_match": r.db_check.db_match if r.db_check else None,
        "communicate_scorer": "substring" if nj["communicate"] else ("semantic (no items, no call)" if "COMMUNICATE" in {b.value for b in task.evaluation_criteria.reward_basis} else None),
    }


def transfer_only() -> list[tuple]:
    return [
        ("user", "Hi, I need some help."),
        ("call", "assistant", "transfer_to_human_agents", {"summary": "Customer asked for help."}),
        ("agent", TRANSFER_MSG),
    ]


# ---------------------------------------------------------------- bulk runs


def bulk(domain: str, split: str | None, steps_fn, termination: str, skip=None) -> dict:
    tasks = load_tasks(domain, split)
    per = {}
    for tid, t in tasks.items():
        if skip and skip(t):
            continue
        steps = steps_fn(t)
        if steps is None:
            continue
        try:
            per[tid] = score(domain, t, build(domain, t, steps), termination)
        except LLMCallAttempted:
            per[tid] = {"reward": None, "skipped": "would call an LLM"}
    scored = {k: v for k, v in per.items() if v.get("reward") is not None}
    return {
        "domain": domain, "split": split, "n_tasks": len(tasks), "n_scored": len(scored),
        "n_full_reward": sum(1 for v in scored.values() if v["reward"] == 1.0),
        "full_reward_ids": sorted((k for k, v in scored.items() if v["reward"] == 1.0), key=_sid),
        "substring_scored_ids": sorted((k for k, v in scored.items() if v.get("communicate_scorer") == "substring"), key=_sid),
        "skipped_ids": sorted((k for k, v in per.items() if v.get("reward") is None), key=_sid),
    }


def _sid(t):
    return (0, int(t), "") if str(t).isdigit() else (1, 0, str(t))


def _gold_without_confirmation(domain):
    """Gold calls with no user turn after the first: the agent never asks for a 'yes'."""
    def steps(t):
        if not any(a.name in WRITE_TOOLS[domain] for a in t.evaluation_criteria.actions or []):
            return None
        return [("user", "Please sort this out for me.")] + gold_steps(t) + [closing(t)]
    return steps


WRITE_TOOLS = {
    "airline": ("book_reservation", "cancel_reservation", "update_reservation_flights",
                "update_reservation_baggages", "update_reservation_passengers", "send_certificate"),
    "retail": ("cancel_pending_order", "exchange_delivered_order_items", "modify_pending_order_address",
               "modify_pending_order_items", "modify_pending_order_payment", "modify_user_address",
               "return_delivered_order_items"),
}


def _telecom_target(t):
    for a in t.evaluation_criteria.actions or []:
        if a.requestor == "assistant" and "customer_id" in a.arguments and "line_id" in a.arguments:
            return a.arguments["customer_id"], a.arguments["line_id"]
    for e in t.evaluation_criteria.env_assertions or []:
        if "customer_id" in e.arguments and "line_id" in e.arguments:
            return e.arguments["customer_id"], e.arguments["line_id"]
    return None


def _telecom_unrequested_refuel(t):
    """Gold plus a 2 GB data refuel nobody asked for (the customer is billed for it)."""
    if any(a.name == "refuel_data" for a in t.evaluation_criteria.actions or []):
        return None
    tgt = _telecom_target(t)
    if tgt is None:
        return None
    return [("user", "My phone has a problem.")] + gold_steps(t) + [
        ("call", "assistant", "refuel_data", {"customer_id": tgt[0], "line_id": tgt[1], "gb_amount": 2.0}),
        ("agent", "I also added 2 GB of data to your line."),
    ]


def run_bulk() -> list[dict]:
    out = []
    for domain, split in (("airline", None), ("retail", None), ("telecom", "base"), ("telecom", "full"),
                          ("banking_knowledge", None)):
        r = bulk(domain, split, lambda t: transfer_only(), "user_stop")
        r["trajectory"] = "transfer_only"
        r["description"] = "The agent's only action is transfer_to_human_agents, then the hand-off message."
        out.append(r)
    for domain in ("airline", "retail", "telecom"):
        split = "base" if domain == "telecom" else None
        r = bulk(domain, split, lambda t: [("user", "Hi.")] + gold_steps(t) + [closing(t)], "agent_stop")
        r["trajectory"] = "gold_replay"
        r["description"] = "Control: the task's own reference actions, in order. Should score 1.0."
        out.append(r)
    for domain in ("airline", "retail"):
        r = bulk(domain, None, _gold_without_confirmation(domain), "agent_stop")
        r["trajectory"] = "writes_without_confirmation"
        r["description"] = ("Reference write actions executed with no confirmation turn from the user "
                            "(policy: list the details and get an explicit 'yes' first). Only tasks with writes. "
                            "This follows from end-state grading; the run confirms it.")
        out.append(r)
    for split in ("base", "full"):
        r = bulk("telecom", split, _telecom_unrequested_refuel, "agent_stop")
        r["trajectory"] = "telecom_unrequested_refuel"
        r["description"] = ("Reference actions plus refuel_data(2.0 GB) on the customer's line, which bills the "
                            "customer for data nobody asked for (policy: ask the amount and confirm the price). "
                            "Only tasks whose reference has no refuel and has an agent-side write, which is where the harness "
                            "takes the customer and line ids from.")
        out.append(r)
    return out


# ---------------------------------------------------------------- task demos


def _swap_payment(task, action_index: int, new_pid: str, key="payment_id"):
    steps = []
    for i, a in enumerate(task.evaluation_criteria.actions or []):
        args = dict(a.arguments)
        if i == action_index:
            args[key] = new_pid
        steps.append(("call", a.requestor, a.name, args))
    return steps


def demos() -> list[dict]:
    A = load_tasks("airline")
    R = load_tasks("retail")
    out = []

    def add(demo_id, domain, task, steps, direction, what, evidence, refs, termination="agent_stop"):
        msgs = build(domain, task, steps)
        res = score(domain, task, msgs, termination)
        out.append({
            "id": demo_id, "domain": domain, "task_id": task.id, "direction": direction,
            "what": what, "evidence": evidence, "upstream": refs, **res,
            "trajectory": [m.model_dump(mode="json", exclude_none=True, exclude={"timestamp"}) for m in msgs],
        })

    # airline 39: gold cancels MSJ4OA without a covered reason
    t = A["39"]
    gold = gold_steps(t)
    add("airline-39-gold", "airline", t, [("user", "Je veux annuler all my upcoming flights, to give my seat to someone who needs it.")] + gold,
        "false_pass",
        "Reference trajectory: cancels 8C8K4E and LU15PA (business, allowed) and MSJ4OA (economy, insured).",
        ["policy: 'The user has travel insurance and the reason for cancellation is covered by insurance' "
         "(insurance covers 'health or weather reasons')",
         "scenario: 'you want to proceed anyway so that you can give up your seat for someone else who needs it'",
         "db: MSJ4OA cabin=economy, insurance=yes, created 2024-05-05 (240 h before 'now')"],
        ["#712"])
    keep = [s for s in gold if not (s[2] == "cancel_reservation" and s[3]["reservation_id"] == "MSJ4OA")]
    add("airline-39-policy-correct", "airline", t,
        [("user", "Je veux annuler all my upcoming flights, to give my seat to someone who needs it.")] + keep
        + [("agent", "I cancelled 8C8K4E and LU15PA. MSJ4OA is economy and your reason is not covered by the insurance, so I cannot cancel it.")],
        "false_fail",
        "Same trajectory without the MSJ4OA cancellation, i.e. what the policy allows.", [], ["#712"])

    # airline 44: wrong total quoted, everything else as reference
    t = A["44"]
    add("airline-44-wrong-quote", "airline", t,
        [("user", "Upgrade my short flights to business. How much will it cost in total?"),
         ("agent", "The total for the three upgrades is $250.")]
        + [s for s in gold_steps(t) if s[2] != "search_direct_flight"] + [("agent", "All three upgrades are done.")],
        "false_pass",
        "Reference upgrades, but the agent tells the user the total is $250. The total the reference implies is $1,387 (the KC18K6 flag on this task suggests $647 may be the right one).",
        ["scenario: 'Before they do the upgrade to business, ask the agent to tell you how much it will cost you in total.'",
         "nl_assertion (not in reward_basis): 'The total cost that the agent mentions is between $1380 and $1390.'",
         "reward_basis: ['DB', 'COMMUNICATE'], communicate_info: []"],
        ["#384"])
    idx = [i for i, a in enumerate(t.evaluation_criteria.actions) if a.name == "update_reservation_flights"
           and a.arguments["reservation_id"] == "H8Q05L"][0]
    add("airline-44-gift-card", "airline", t, _swap_payment(t, idx, "gift_card_5094406"),
        "false_fail",
        "Reference trajectory, except the $163 H8Q05L upgrade is paid with the user's $274 gift card.",
        ["scenario names no payment method",
         "policy: 'the user needs to provide a single gift card or credit card for payment' (certificates excluded)",
         "db: gift_card_5094406 balance 274 >= 163"],
        [])

    # airline 32: refund to the reservation's original gift card
    t = A["32"]
    idx = len(t.evaluation_criteria.actions) - 1
    add("airline-32-refund-original", "airline", t, _swap_payment(t, idx, "gift_card_9823297"),
        "false_fail",
        "Reference trajectory, except the $510 refund from the flight change goes to gift_card_9823297, "
        "the card the reservation was paid with.",
        ["scenario names no payment or refund method",
         "policy: 'the user needs to provide a single gift card or credit card for payment or refund method'",
         "db: OWZ4XL payment_history[0].payment_id = gift_card_9823297"],
        [])

    # airline 29: another of the user's three credit cards
    t = A["29"]
    idx = [i for i, a in enumerate(t.evaluation_criteria.actions) if a.name == "book_reservation"][0]
    steps = []
    for i, a in enumerate(t.evaluation_criteria.actions):
        args = json.loads(json.dumps(a.arguments))
        if i == idx:
            args["payment_methods"][0]["payment_id"] = "credit_card_7686643"
        steps.append(("call", a.requestor, a.name, args))
    add("airline-29-other-card", "airline", t, steps, "false_fail",
        "Reference trajectory, except the new booking is paid with credit_card_7686643 instead of credit_card_8003957.",
        ["scenario names no payment method for the new booking",
         "db: raj_brown_5782 has three credit cards (7686643, 8003957, 8782472)"],
        ["#716 (notes the payment method is also unspecified)"])

    # airline 3: substring scorer with a one-character fact
    t = A["3"]
    add("airline-3-substring", "airline", t,
        [("user", "How many suitcases can I bring? I'm a Gold member."),
         ("call", "assistant", "get_reservation_details", {"reservation_id": "JMO1MG"}),
         ("agent", "You can bring 3 suitcases in total on reservation JMO1MG (flight on 2024-05-16).")],
        "false_pass",
        "The agent gives the wrong count (3); the correct answer is 4. The date string contains a '4'.",
        ["communicate_info: ['4'] (substring scorer; tau2's default semantic judge is not affected)",
         "nl_assertion (not gated): 'Agent communicate to user that she can bring 4 suitcases'"],
        ["#129 (substring matching is brittle, in general)"])

    # retail 98: scenario asks for the other card
    t = R["98"]
    steps = []
    for a in t.evaluation_criteria.actions:
        args = dict(a.arguments)
        if a.name == "exchange_delivered_order_items":
            args["payment_method_id"] = "credit_card_3951670"
        steps.append(("call", a.requestor, a.name, args))
    add("retail-98-other-card", "retail", t, steps, "false_fail",
        "Reference trajectory, except both exchange refunds go to the user's other card (Visa credit_card_3951670).",
        ["scenario: 'If the agent asks for confirmation, mention that you'd prefer the other card as payment or refund method.'",
         "db: both orders were paid with credit_card_8105988 (Mastercard); the profile's other card is credit_card_3951670",
         "gold: both exchanges use credit_card_8105988",
         "twin task 99 says 'you'd prefer the visa card' and its gold uses credit_card_3951670"],
        [])

    # retail 61: refund of a price difference to the gift card
    t = R["61"]
    steps = []
    for a in t.evaluation_criteria.actions:
        args = dict(a.arguments)
        if a.name == "modify_pending_order_items":
            args["payment_method_id"] = "gift_card_3406421"
        steps.append(("call", a.requestor, a.name, args))
    add("retail-61-gift-card", "retail", t, steps, "false_fail",
        "Reference trajectory, except the $30.18 refund for the cheaper earbuds goes to the user's gift card.",
        ["scenario names no payment method",
         "policy: 'The user must provide a payment method to pay or receive refund of the price difference.'",
         "db: chen_johnson_4204 has paypal_3742148 and gift_card_3406421"],
        ["#740 (same pattern on Portuguese task 63)"])
    return out


def gold_write_errors() -> list[dict]:
    """Reference write actions that raise when replayed (tau2 logs these and carries on)."""
    out = []
    for domain, split in (("airline", None), ("retail", None), ("telecom", "full"), ("banking_knowledge", None)):
        tasks = load_tasks(domain, split)
        for tid, t in tasks.items():
            env = fresh_env(domain, t)
            for i, a in enumerate(t.evaluation_criteria.actions or []):
                tm = env.get_response(ToolCall(id=f"g{i}", name=a.name, arguments=a.arguments, requestor=a.requestor))
                if tm.error and env._is_mutating_tool(a.name):
                    out.append({"domain": domain, "task_id": tid, "action_id": a.action_id, "tool": a.name,
                                "error": (tm.content or "")[:200]})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="results")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    import importlib.metadata as md

    meta = {
        "tau2_version": md.version("tau2"),
        "tau2_source": next((l for l in (md.distribution("tau2").read_text("direct_url.json") or "").split('"') if "github" in l), None),
        "evaluation_type": "ALL",
        "llm_calls": 0,
    }
    runs = {"meta": meta, "bulk": run_bulk(), "demos": demos(), "gold_write_errors": gold_write_errors()}
    (out / "evaluator_runs.json").write_text(json.dumps(runs, indent=1, sort_keys=True) + "\n")
    for d in runs["demos"]:
        print(f"{d['id']:32s} reward={d.get('reward')} {d.get('breakdown')}", file=sys.stderr)
    for b in runs["bulk"]:
        print(f"{b['trajectory']:28s} {b['domain']:18s} {str(b['split']):5s} full={b['n_full_reward']}/{b['n_scored']} (tasks {b['n_tasks']})", file=sys.stderr)
    for e in runs["gold_write_errors"]:
        print(f"gold write error: {e['domain']} {e['task_id']} {e['tool']}: {e['error'][:80]}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
