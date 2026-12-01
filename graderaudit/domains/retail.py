"""Retail checks on reference trajectories (tau2 retail domain).

The retail tools enforce order status and the cancellation-reason list
themselves, so a gold action that breaks those rules fails on replay and is
caught by the dynamic run. The static checks here look for values the gold
fixes that the scenario leaves open: the payment method and the cancellation
reason. They read db.json and never run tau2 code.
"""

from __future__ import annotations

import re

from ..model import Finding, criteria, instructions_text

REASON_HINTS = {
    "no longer needed": re.compile(r"no longer need|don'?t need|do not need|not need(ed)? anymore|no need", re.I),
    "ordered by mistake": re.compile(r"mistake|accident|by error|wrong(ly)? order", re.I),
}

TYPE_WORDS = {
    "gift_card": re.compile(r"\bgift ?cards?\b", re.I),
    "paypal": re.compile(r"\bpay ?pal\b", re.I),
    "credit_card": re.compile(r"\b(credit ?cards?|visa|master ?card|amex|american express|discover)\b", re.I),
}
GENERIC_CARD = re.compile(r"\b(the other|another|other|different|second|new) card\b", re.I)
ORIGINAL = re.compile(r"\boriginal (form of )?payment|same payment|original method|paid with\b", re.I)


def _mentioned_types(text: str) -> set[str]:
    return {k for k, rx in TYPE_WORDS.items() if rx.search(text)}


def _ev(action: dict) -> str:
    return f"gold {action.get('action_id', '?')}: {action['name']}({action['arguments']})"


def _diff(db: dict, order: dict, item_ids: list[str], new_ids: list[str]) -> float | None:
    """Price difference new - old for an exchange/modify, from db prices."""
    old = 0.0
    prices = {i["item_id"]: i["price"] for i in order["items"]}
    for i in item_ids:
        if i not in prices:
            return None
        old += prices[i]
    new = 0.0
    for n in new_ids:
        found = None
        for p in db["products"].values():
            if n in p["variants"]:
                found = p["variants"][n]["price"]
                break
        if found is None:
            return None
        new += found
    return round(new - old, 2)


def check_task(task: dict, db: dict) -> list[Finding]:
    tid = str(task["id"])
    text = instructions_text(task)
    named = _mentioned_types(text)
    out: list[Finding] = []

    def add(check, cat, direction, conf, msg, ev):
        out.append(Finding("retail", tid, check, cat, direction, conf, msg, ev))

    for a in criteria(task).get("actions") or []:
        name, args = a["name"], a["arguments"]
        order = db["orders"].get(args.get("order_id", ""))

        if name == "cancel_pending_order":
            reason = args.get("reason", "")
            hint = REASON_HINTS.get(reason)
            other = [r for r, rx in REASON_HINTS.items() if r != reason and rx.search(text)]
            if hint is not None and not hint.search(text) and reason not in text.lower():
                if other:
                    add("cancel_reason_conflict", "GOLD_CONTRADICTS_POLICY", "false_fail", "likely",
                        f"Gold cancels with reason {reason!r}, but the scenario points to {other}.", [_ev(a)])
                else:
                    add("cancel_reason_unspecified", "ONE_OF_SEVERAL_VALID_END_STATES", "false_fail", "likely",
                        f"Gold fixes cancellation reason {reason!r}; the scenario gives no reason and policy "
                        "accepts either 'no longer needed' or 'ordered by mistake'. The reason is stored in the DB.",
                        [_ev(a)])

        pid = args.get("payment_method_id")
        if not pid or order is None:
            continue
        user = db["users"][order["user_id"]]
        methods = user["payment_methods"]
        chosen = methods.get(pid)
        if chosen is None:
            continue
        ctype = chosen["source"]
        last4 = chosen.get("last_four")
        brand = chosen.get("brand")
        explicitly = (last4 and last4 in text) or (brand and re.search(rf"\b{re.escape(brand)}\b", text, re.I)) or (ctype in named and len([m for m in methods.values() if m["source"] == ctype]) == 1)
        original = order["payment_history"][0]["payment_method_id"] if order["payment_history"] else None

        if name == "return_delivered_order_items":
            # Allowed refund targets: the original method or any gift card.
            allowed = {k for k, m in methods.items() if m["source"] == "gift_card"} | ({original} if original else set())
            alts = sorted(allowed - {pid})
            amount = None
        elif name in ("exchange_delivered_order_items", "modify_pending_order_items"):
            amount = _diff(db, order, args.get("item_ids", []), args.get("new_item_ids", []))
            alts = sorted(
                k for k, m in methods.items()
                if k != pid and not (m["source"] == "gift_card" and amount is not None and amount > 0 and m.get("balance", 0) < amount)
            )
        else:
            continue

        if named and ctype not in named and not (pid == original and ORIGINAL.search(text)):
            add("payment_contradicts_scenario", "GOLD_CONTRADICTS_POLICY", "false_fail", "likely",
                f"Gold uses {pid} ({ctype}) but the scenario names only {sorted(named)}.", [_ev(a)])
        elif not named and not explicitly and GENERIC_CARD.search(text) and alts:
            m = GENERIC_CARD.search(text)
            add("payment_ambiguous_reference", "ONE_OF_SEVERAL_VALID_END_STATES", "false_fail", "likely",
                f"Gold uses {pid}; the scenario refers to a card without naming it ({m.group(0)!r}) and "
                f"{alts} are also allowed. Read the scenario to see which one it means.",
                [_ev(a), f"scenario: ...{text[max(0, m.start() - 60):m.end() + 60]}..."])
        elif not named and not explicitly and not (pid == original and ORIGINAL.search(text)) and alts:
            add("payment_unspecified", "ONE_OF_SEVERAL_VALID_END_STATES", "false_fail", "likely",
                f"Gold uses {pid}; the scenario names no payment method and {alts} are also allowed"
                + (f" (price difference {amount})" if amount is not None else "") + ".",
                [_ev(a)])
        elif ctype in named and not explicitly and len([k for k in alts if methods[k]["source"] == ctype]) > 0:
            add("payment_ambiguous_within_type", "ONE_OF_SEVERAL_VALID_END_STATES", "false_fail", "likely",
                f"Gold uses {pid}; the scenario says '{ctype.replace('_', ' ')}' but the profile has several "
                f"allowed {ctype} methods: {[k for k in alts if methods[k]['source'] == ctype] + [pid]}.",
                [_ev(a)])
    return out


def run(tasks: list[dict], db: dict) -> list[Finding]:
    out = []
    for t in tasks:
        out.extend(check_task(t, db))
    return out
