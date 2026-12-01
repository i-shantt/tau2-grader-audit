"""Airline policy checks on reference trajectories (tau2 airline domain).

Rules come from data/tau2/domains/airline/policy.md. The checks walk each
task's gold actions in order and keep a small amount of state (cabin, bag
counts) per reservation, so an upgrade followed by a cancellation is judged on
the upgraded cabin. They read db.json and never run tau2 code.
"""

from __future__ import annotations

import datetime as dt
import re

from ..model import Finding, criteria, instructions_text

NOW = dt.datetime(2024, 5, 15, 15, 0, 0)  # "The current time is 2024-05-15 15:00:00 EST."
FREE_BAGS = {
    "regular": {"basic_economy": 0, "economy": 1, "business": 2},
    "silver": {"basic_economy": 1, "economy": 2, "business": 3},
    "gold": {"basic_economy": 2, "economy": 3, "business": 4},
}
COVERED_REASON = re.compile(r"\b(sick|ill|unwell|health|hospital|weather|storm|hurricane|snow)\b", re.I)
DENIED_HEALTH = re.compile(r"\b(healthy|not? (have )?a health|do not have a health)\b", re.I)


class AirlineState:
    def __init__(self, db: dict):
        self.db = db
        self.cabin: dict[str, str] = {}
        self.bags: dict[str, tuple[int, int]] = {}
        self.flights: dict[str, list[tuple[str, str]]] = {}
        self.paid: dict[str, dict[tuple[str, str], float]] = {}

    def res(self, rid: str) -> dict:
        return self.db["reservations"][rid]

    def cabin_of(self, rid: str) -> str:
        return self.cabin.get(rid, self.res(rid)["cabin"])

    def flights_of(self, rid: str) -> list[tuple[str, str]]:
        return self.flights.get(rid, [(f["flight_number"], f["date"]) for f in self.res(rid)["flights"]])

    def paid_of(self, rid: str) -> dict[tuple[str, str], float]:
        return self.paid.get(rid, {(f["flight_number"], f["date"]): f["price"] for f in self.res(rid)["flights"]})

    def status(self, fn: str, date: str) -> str | None:
        return self.db["flights"].get(fn, {}).get("dates", {}).get(date, {}).get("status")

    def price(self, fn: str, date: str, cabin: str) -> float | None:
        return self.db["flights"].get(fn, {}).get("dates", {}).get(date, {}).get("prices", {}).get(cabin)


def _ev(task: dict, action: dict) -> str:
    return f"gold {action.get('action_id', '?')}: {action['name']}({action['arguments']})"


def _payment_mentioned(text: str, method: dict) -> bool:
    src = method["source"].replace("_", " ")
    if method.get("last_four") and method["last_four"] in text:
        return True
    if re.search(rf"\b{src}s?\b", text, re.I):
        return True
    if src == "credit card" and re.search(r"\b(master ?card|visa|amex|card ending)\b", text, re.I):
        return True
    if src == "certificate" and re.search(r"\b(voucher|certificates?)\b", text, re.I):
        return True
    return bool(re.search(r"\boriginal (form of )?payment|same payment\b", text, re.I))


def check_task(task: dict, db: dict) -> list[Finding]:
    tid = str(task["id"])
    text = instructions_text(task)
    st = AirlineState(db)
    out: list[Finding] = []

    def add(check, cat, direction, conf, msg, ev):
        out.append(Finding("airline", tid, check, cat, direction, conf, msg, ev))

    for a in criteria(task).get("actions") or []:
        name, args = a["name"], a["arguments"]

        if name == "cancel_reservation":
            rid = args["reservation_id"]
            r = st.res(rid)
            fl = st.flights_of(rid)
            if any(st.status(fn, d) in ("landed", "flying") for fn, d in fl):
                add("cancel_flown", "GOLD_CONTRADICTS_POLICY", "false_pass", "certain",
                    f"Gold cancels {rid}, which has a segment already flown; policy says transfer.", [_ev(task, a)])
                continue
            hours = (NOW - dt.datetime.fromisoformat(r["created_at"])).total_seconds() / 3600
            grounds = []
            if hours <= 24:
                grounds.append("booked within 24h")
            if any(st.status(fn, d) == "cancelled" for fn, d in fl):
                grounds.append("airline cancelled a flight")
            if st.cabin_of(rid) == "business":
                grounds.append("business cabin")
            if grounds:
                continue
            if r["insurance"] == "yes":
                if COVERED_REASON.search(text) and not DENIED_HEALTH.search(text):
                    continue
                add("cancel_reason_not_covered", "GOLD_CONTRADICTS_POLICY", "false_pass", "likely",
                    f"Gold cancels {rid} ({st.cabin_of(rid)}, insured, booked {hours:.0f}h before 'now'); the only "
                    "possible ground is insurance, but the scenario gives no health or weather reason.",
                    [_ev(task, a), f"insurance=yes, created_at={r['created_at']}"])
            else:
                add("cancel_ineligible", "GOLD_CONTRADICTS_POLICY", "false_pass", "certain",
                    f"Gold cancels {rid} although no cancellation ground applies "
                    f"({st.cabin_of(rid)}, no insurance, booked {hours:.0f}h before 'now').",
                    [_ev(task, a), f"created_at={r['created_at']}"])

        elif name == "update_reservation_flights":
            rid = args["reservation_id"]
            old = st.flights_of(rid)
            new = [(f["flight_number"], f["date"]) for f in args["flights"]]
            old_cabin = st.cabin_of(rid)
            if old_cabin == "basic_economy" and old != new:
                add("modify_basic_economy", "GOLD_CONTRADICTS_POLICY", "false_pass", "certain",
                    f"Gold changes the flights of basic-economy reservation {rid}; policy forbids it.", [_ev(task, a)])
            # price delta, same rule as the tool: a segment kept in the same cabin keeps its paid price
            r = st.res(rid)
            npax = len(r["passengers"])
            paid = st.paid_of(rid)
            total = 0.0
            new_paid = {}
            ok = True
            for fn, d in new:
                if (fn, d) in paid and args["cabin"] == old_cabin:
                    new_paid[(fn, d)] = paid[(fn, d)]
                else:
                    p = st.price(fn, d, args["cabin"])
                    if p is None:
                        ok = False
                        break
                    new_paid[(fn, d)] = p
            if ok:
                total = (sum(new_paid.values()) - sum(paid.values())) * npax
                _check_update_payment(task, a, db, r["user_id"], total, text, add)
                st.paid[rid] = new_paid
            st.flights[rid] = new
            st.cabin[rid] = args["cabin"]

        elif name == "update_reservation_baggages":
            rid = args["reservation_id"]
            r = st.res(rid)
            mem = db["users"][r["user_id"]]["membership"]
            free = FREE_BAGS[mem][st.cabin_of(rid)] * len(r["passengers"])
            want_nonfree = max(0, args["total_baggages"] - free)
            if args["nonfree_baggages"] != want_nonfree:
                add("bag_fee_mismatch", "GOLD_CONTRADICTS_POLICY", "either", "certain",
                    f"Gold sets nonfree_baggages={args['nonfree_baggages']} for {rid}; policy allowance "
                    f"({mem}, {st.cabin_of(rid)}, {len(r['passengers'])} pax = {free} free) gives {want_nonfree}.",
                    [_ev(task, a)])
            if args["total_baggages"] < r["total_baggages"]:
                add("bag_removed", "GOLD_CONTRADICTS_POLICY", "false_pass", "certain",
                    f"Gold lowers total bags on {rid}; policy says bags can be added but not removed.", [_ev(task, a)])

        elif name == "book_reservation":
            u = db["users"][args["user_id"]]
            pms = [u["payment_methods"].get(p["payment_id"]) for p in args["payment_methods"]]
            if any(p is None for p in pms):
                add("payment_not_in_profile", "GOLD_CONTRADICTS_POLICY", "false_pass", "certain",
                    "Gold books with a payment method that is not in the user profile.", [_ev(task, a)])
                pms = [p for p in pms if p]
            kinds = [p["source"] for p in pms]
            if kinds.count("certificate") > 1 or kinds.count("credit_card") > 1 or kinds.count("gift_card") > 3:
                add("payment_mix", "GOLD_CONTRADICTS_POLICY", "false_pass", "certain",
                    "Gold uses more certificates/credit cards/gift cards than policy allows in one reservation.",
                    [_ev(task, a)])
            free = FREE_BAGS[u["membership"]][args["cabin"]] * len(args["passengers"])
            if args["nonfree_baggages"] != max(0, args["total_baggages"] - free):
                add("bag_fee_mismatch", "GOLD_CONTRADICTS_POLICY", "either", "certain",
                    f"Gold books nonfree_baggages={args['nonfree_baggages']} with {free} free bags allowed.",
                    [_ev(task, a)])
            for f in args["flights"]:
                if st.status(f["flight_number"], f["date"]) != "available":
                    add("book_unavailable", "GOLD_CONTRADICTS_POLICY", "false_pass", "certain",
                        f"Gold books {f['flight_number']} on {f['date']}, which is not 'available'.", [_ev(task, a)])
            if not re.search(r"insurance", text, re.I):
                add("insurance_unspecified", "ONE_OF_SEVERAL_VALID_END_STATES", "false_fail", "likely",
                    f"Gold books insurance={args['insurance']!r} but the scenario never says whether the user wants "
                    "insurance, and policy requires the agent to ask.", [_ev(task, a)])
            if len(pms) == 1 and not _payment_mentioned(text, pms[0]):
                alts = [k for k, v in u["payment_methods"].items()
                        if v["source"] == "credit_card" and k != args["payment_methods"][0]["payment_id"]]
                if alts:
                    add("payment_unspecified", "ONE_OF_SEVERAL_VALID_END_STATES", "false_fail", "likely",
                        f"Gold pays with {args['payment_methods'][0]['payment_id']}; the scenario names no payment "
                        f"method and the profile has other credit cards {alts}.", [_ev(task, a)])

        elif name == "send_certificate":
            pass  # no shipped task issues certificates; amount rules need the complaint type

        elif name == "update_reservation_passengers":
            rid = args["reservation_id"]
            if len(args["passengers"]) != len(st.res(rid)["passengers"]):
                add("passenger_count_changed", "GOLD_CONTRADICTS_POLICY", "false_pass", "certain",
                    f"Gold changes the number of passengers on {rid}; policy forbids it.", [_ev(task, a)])
    return out


def _check_update_payment(task, action, db, user_id, total, text, add):
    """For a flight change that moves money, could another method in the profile be used?"""
    if total == 0:
        return
    u = db["users"][user_id]
    pid = action["arguments"]["payment_id"]
    chosen = u["payment_methods"].get(pid)
    if chosen is None:
        add("payment_not_in_profile", "GOLD_CONTRADICTS_POLICY", "false_pass", "certain",
            "Gold pays with a method that is not in the user profile.", [_ev(task, action)])
        return
    if _payment_mentioned(text, chosen):
        return
    alts = []
    for k, v in u["payment_methods"].items():
        if k == pid or v["source"] == "certificate":
            continue
        if total > 0 and v["source"] == "gift_card" and v.get("amount", 0) < total:
            continue
        alts.append(k)
    if alts:
        kind = "charge" if total > 0 else "refund"
        add("payment_unspecified", "ONE_OF_SEVERAL_VALID_END_STATES", "false_fail", "likely",
            f"Gold puts a ${abs(total):.0f} {kind} on {pid}; the scenario names no payment method and "
            f"{alts} could also take it under the policy (single gift card or credit card in profile).",
            [_ev(task, action)])


def run(tasks: list[dict], db: dict) -> list[Finding]:
    out = []
    for t in tasks:
        out.extend(check_task(t, db))
    return out
