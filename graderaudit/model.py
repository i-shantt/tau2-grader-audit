"""Task loading, the issue taxonomy and the Finding record. Standard library only."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

# The taxonomy. Each finding gets exactly one category.
CATEGORIES = {
    "REWARD_IGNORES_REQUIREMENT": (
        "The task states a requirement (an NL assertion, a communicate_info item, "
        "a policy step) that no component of the reward basis checks."
    ),
    "ONE_OF_SEVERAL_VALID_END_STATES": (
        "The reference trajectory fixes a value the scenario and policy leave open, "
        "so other valid end states are scored 0."
    ),
    "GOLD_CONTRADICTS_POLICY": (
        "The reference trajectory (or the outcome it implies) breaks the domain "
        "policy or the user scenario."
    ),
    "GOLD_NOT_EXECUTABLE": (
        "A reference write action raises when replayed, so the target state is "
        "not the state the task describes."
    ),
    "ASSERTION_NOT_CHECKABLE": (
        "A gated assertion cannot be checked reliably from what the grader sees "
        "(e.g. a one-character substring, or an NL assertion about tool calls the "
        "judge cannot see)."
    ),
}

# Which way the grader errs if the issue bites.
DIRECTIONS = {
    "false_pass": "passes a trajectory that violates the task or policy",
    "false_fail": "fails a trajectory that is correct",
    "either": "can err in both directions",
}

CONFIDENCE = ("certain", "likely")


@dataclass
class Finding:
    domain: str
    task_id: str
    check: str  # detector check id, e.g. "noop_passes"
    category: str
    direction: str
    confidence: str  # detector's own confidence before hand review
    message: str
    evidence: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.category not in CATEGORIES:
            raise ValueError(f"unknown category {self.category}")
        if self.direction not in DIRECTIONS:
            raise ValueError(f"unknown direction {self.direction}")
        if self.confidence not in CONFIDENCE:
            raise ValueError(f"unknown confidence {self.confidence}")

    @property
    def key(self) -> str:
        return f"{self.domain}:{self.task_id}:{self.check}"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["key"] = self.key
        return d


def load_tasks(path: str | Path) -> list[dict]:
    """Load a tau2 tasks file: either a JSON list or {"tasks": [...]}."""
    data = json.loads(Path(path).read_text())
    if isinstance(data, dict) and "tasks" in data:
        data = data["tasks"]
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a list of tasks")
    return data


def criteria(task: dict) -> dict:
    return task.get("evaluation_criteria") or {}


def reward_basis(task: dict) -> list[str]:
    ec = criteria(task)
    basis = ec.get("reward_basis")
    # tau2's schema default when the field is absent.
    return list(basis) if basis is not None else ["DB", "COMMUNICATE"]


def instructions_text(task: dict) -> str:
    """All user-scenario text the user simulator sees, joined."""
    us = task.get("user_scenario") or {}
    parts = []
    if us.get("persona"):
        parts.append(str(us["persona"]))
    ins = us.get("instructions")
    if isinstance(ins, dict):
        for k in ("reason_for_call", "known_info", "unknown_info", "task_instructions"):
            if ins.get(k):
                parts.append(str(ins[k]))
    elif ins:
        parts.append(str(ins))
    return "\n".join(parts)


def purpose_text(task: dict) -> str:
    desc = task.get("description") or {}
    return " ".join(str(desc.get(k) or "") for k in ("purpose", "notes")).strip()
