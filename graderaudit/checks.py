"""Domain-independent checks on tau2-format tasks.

These read only the task file and a tool-type map. They need no database and
no model calls, so they can run on any environment that uses the tau2 task
schema (actions / env_assertions / communicate_info / nl_assertions /
reward_basis).
"""

from __future__ import annotations

import re
from collections import Counter

from .model import Finding, criteria, reward_basis

# Words that describe what the agent says or how it proceeds. A DB end-state
# comparison cannot see any of these.
SPEECH_WORDS = re.compile(
    r"\b(tell|tells|told|inform|informs|communicat\w*|mention\w*|explain\w*|say|says|"
    r"provide[sd]?|quote[sd]?|state[sd]?|notif\w*|remind\w*|ask\w*|offer\w*|"
    r"identif\w*|detect\w*|realiz\w*|verif\w*|checks?|checking|confirm\w*|refuse\w*|deny|denies|"
    r"transfer\w*|apologi\w*|recogni\w*|look\w* up)\b",
    re.I,
)

# Words that describe a database change.
WRITE_WORDS = re.compile(
    r"\b(cancel\w*|book\w*|updat\w*|upgrad\w*|downgrad\w*|modif\w*|chang\w*|add\w*|"
    r"remov\w*|refund\w*|exchang\w*|return\w*|charg\w*|pay\w*|issue[sd]?|send\w*|"
    r"compensat\w*|certificate)\b",
    re.I,
)


def classify_assertion(text: str) -> str:
    """'speech' if the assertion is about what the agent says or checks,
    'state' if it only describes a DB change, 'other' otherwise."""
    if SPEECH_WORDS.search(text):
        return "speech"
    if WRITE_WORDS.search(text):
        return "state"
    return "other"


def write_actions(task: dict, tool_types: dict[str, str]) -> list[dict]:
    return [a for a in (criteria(task).get("actions") or []) if tool_types.get(a["name"]) == "WRITE"]


def unknown_tools(task: dict, tool_types: dict[str, str]) -> list[str]:
    return sorted({a["name"] for a in (criteria(task).get("actions") or []) if a["name"] not in tool_types})


def noop_outcome(task: dict, tool_types: dict[str, str]) -> bool | None:
    """Would a trajectory with no write calls get full reward?

    True / False when this can be decided from the task file alone, None when
    it cannot (env assertions must be run, or a gold tool's type is unknown).
    A write that fails on replay also leaves the target unchanged; that case
    needs the environment and is reported by the dynamic run, not here.
    """
    ec = criteria(task)
    basis = set(reward_basis(task))
    if "ACTION" in basis and ec.get("actions"):
        return False
    if "COMMUNICATE" in basis and ec.get("communicate_info"):
        return False
    if "NL_ASSERTION" in basis and ec.get("nl_assertions"):
        return False
    if "ENV_ASSERTION" in basis and ec.get("env_assertions"):
        return None
    if "DB" in basis:
        if unknown_tools(task, tool_types):
            return None
        if write_actions(task, tool_types):
            return False
    return True


def task_facts(task: dict, tool_types: dict[str, str]) -> dict:
    ec = criteria(task)
    basis = reward_basis(task)
    return {
        "reward_basis": basis,
        "n_actions": len(ec.get("actions") or []),
        "n_write_actions": len(write_actions(task, tool_types)),
        "write_tools": sorted({a["name"] for a in write_actions(task, tool_types)}),
        "n_communicate_info": len(ec.get("communicate_info") or []),
        "n_nl_assertions": len(ec.get("nl_assertions") or []),
        "n_env_assertions": len(ec.get("env_assertions") or []),
        "noop_full_reward_static": noop_outcome(task, tool_types),
        "gold_transfer": any(a["name"] == "transfer_to_human_agents" for a in ec.get("actions") or []),
        "empty_gated_components": sorted(
            c
            for c, field in (("COMMUNICATE", "communicate_info"), ("NL_ASSERTION", "nl_assertions"))
            if c in basis and not ec.get(field)
        ),
        "ungated_fields": sorted(
            field
            for c, field in (
                ("COMMUNICATE", "communicate_info"),
                ("NL_ASSERTION", "nl_assertions"),
                ("ENV_ASSERTION", "env_assertions"),
            )
            if ec.get(field) and c not in basis
        ),
    }


def _mentioned(value: str, texts: list[str]) -> bool:
    v = value.lower().replace(",", "")
    return any(v in t.lower().replace(",", "") for t in texts)


def check_ungated_requirements(domain: str, task: dict, tool_types: dict[str, str]) -> list[Finding]:
    """Requirements written in the task that no reward component checks."""
    out = []
    ec = criteria(task)
    basis = set(reward_basis(task))
    tid = str(task["id"])

    if ec.get("nl_assertions") and "NL_ASSERTION" not in basis:
        speech = [a for a in ec["nl_assertions"] if classify_assertion(a) == "speech"]
        # A speech requirement is covered if communicate_info is gated and
        # carries the same fact; we only check for the presence of any item.
        if speech and not ("COMMUNICATE" in basis and ec.get("communicate_info")):
            out.append(
                Finding(
                    domain, tid, "ungated_nl_assertion", "REWARD_IGNORES_REQUIREMENT", "false_pass", "likely",
                    f"{len(speech)} NL assertion(s) about what the agent says or verifies; "
                    "NL_ASSERTION is not in the reward basis and communicate_info is empty or ungated.",
                    [f"nl_assertion: {a}" for a in speech] + [f"reward_basis: {sorted(basis)}"],
                )
            )

    if ec.get("communicate_info") and "COMMUNICATE" not in basis:
        nl = (ec.get("nl_assertions") or []) if "NL_ASSERTION" in basis else []
        uncovered = [c for c in ec["communicate_info"] if not _mentioned(str(c), nl)]
        if uncovered:
            out.append(
                Finding(
                    domain, tid, "ungated_communicate_info", "REWARD_IGNORES_REQUIREMENT", "false_pass", "certain",
                    "communicate_info items that are not in the reward basis and not restated in a gated NL assertion.",
                    [f"communicate_info: {c!r}" for c in uncovered] + [f"reward_basis: {sorted(basis)}"],
                )
            )
    return out


def check_noop_passes(domain: str, task: dict, tool_types: dict[str, str]) -> list[Finding]:
    """The reference ends in a hand-off that nothing grades, and a do-nothing trajectory passes.

    transfer_to_human_agents changes no DB state in tau2, so refusing to help
    and handing off correctly score the same. Refusal tasks without a gold
    transfer are covered by check_ungated_requirements instead.
    """
    if noop_outcome(task, tool_types) is not True:
        return []
    golds = [a["name"] for a in criteria(task).get("actions") or []]
    if "transfer_to_human_agents" not in golds:
        return []
    return [
        Finding(
            domain, str(task["id"]), "noop_passes", "REWARD_IGNORES_REQUIREMENT", "false_pass", "likely",
            "The reference hands the user to a human (transfer_to_human_agents changes no DB state) and no "
            "gated component checks the hand-off, so a trajectory that refuses or does nothing scores the same.",
            [f"reward_basis: {reward_basis(task)}", f"gold tools: {golds}"],
        )
    ]


def check_weak_communicate(domain: str, task: dict, tool_types: dict[str, str], max_len: int = 2) -> list[Finding]:
    """Gated communicate_info strings so short that substring matching is meaningless."""
    ec = criteria(task)
    if "COMMUNICATE" not in set(reward_basis(task)):
        return []
    weak = [c for c in ec.get("communicate_info") or [] if len(str(c).strip()) <= max_len]
    if not weak:
        return []
    return [
        Finding(
            domain, str(task["id"]), "weak_communicate_string", "ASSERTION_NOT_CHECKABLE", "false_pass", "certain",
            "Gated communicate_info item of <= %d characters: under the substring scorer any agent message "
            "containing it passes (e.g. a date or id containing the digit). The default semantic judge "
            "is not affected." % max_len,
            [f"communicate_info: {c!r}" for c in weak],
        )
    ]


def check_action_basis(domain: str, task: dict, tool_types: dict[str, str]) -> list[Finding]:
    """When ACTION gates reward: unconstrained or repeated gold actions."""
    if "ACTION" not in set(reward_basis(task)):
        return []
    out = []
    tid = str(task["id"])
    acts = criteria(task).get("actions") or []
    # Only agent-side writes whose gold call has arguments: an empty compare_args on a
    # no-argument tool, or on a user-side action, constrains nothing that could be missed.
    free = [
        a for a in acts
        if a.get("compare_args") == [] and tool_types.get(a["name"]) == "WRITE"
        and a.get("arguments") and a.get("requestor", "assistant") == "assistant"
    ]
    if free:
        out.append(
            Finding(
                domain, tid, "action_without_args", "REWARD_IGNORES_REQUIREMENT", "false_pass", "certain",
                "ACTION gates reward but an agent-side gold write with arguments has compare_args=[], so a call "
                "with any arguments matches.",
                [f"action: {a['name']} {a.get('arguments')}" for a in free],
            )
        )
    sig = Counter((a["name"], repr(sorted((a.get("arguments") or {}).items()))) for a in acts)
    dup = [k for k, n in sig.items() if n > 1]
    if dup:
        out.append(
            Finding(
                domain, tid, "repeated_gold_action", "REWARD_IGNORES_REQUIREMENT", "false_pass", "certain",
                "ACTION gates reward and the same gold action is listed more than once; tau2's matcher lets one "
                "tool call satisfy every copy (upstream #658).",
                [f"action listed {sig[k]}x: {k[0]}" for k in dup],
            )
        )
    return out


def check_db_not_graded(domain: str, task: dict, tool_types: dict[str, str]) -> list[Finding]:
    """The agent can write to the DB, but the DB is not compared."""
    basis = set(reward_basis(task))
    if "DB" in basis:
        return []
    agent_writes = [
        a for a in criteria(task).get("actions") or []
        if tool_types.get(a["name"]) == "WRITE" and a.get("requestor", "assistant") == "assistant"
    ]
    if not agent_writes:
        return []
    return [
        Finding(
            domain, str(task["id"]), "db_not_graded", "REWARD_IGNORES_REQUIREMENT", "false_pass", "certain",
            "The gold trajectory writes to the agent DB but DB is not in the reward basis, so extra or wrong "
            "agent-side writes are invisible unless an env assertion happens to cover them.",
            [f"reward_basis: {sorted(basis)}", f"gold agent writes: {sorted({a['name'] for a in agent_writes})}"],
        )
    ]


GENERIC_CHECKS = (
    check_ungated_requirements,
    check_noop_passes,
    check_weak_communicate,
    check_action_basis,
    check_db_not_graded,
)


def run_generic(domain: str, tasks: list[dict], tool_types: dict[str, str]) -> list[Finding]:
    out: list[Finding] = []
    for t in tasks:
        for chk in GENERIC_CHECKS:
            out.extend(chk(domain, t, tool_types))
    return out
