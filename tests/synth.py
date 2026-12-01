"""Small synthetic tasks and databases for the unit tests."""

TOOL_TYPES = {
    "get_user_details": "READ",
    "get_reservation_details": "READ",
    "cancel_reservation": "WRITE",
    "book_reservation": "WRITE",
    "update_reservation_flights": "WRITE",
    "update_reservation_baggages": "WRITE",
    "update_reservation_passengers": "WRITE",
    "transfer_to_human_agents": "GENERIC",
    "refuel_data": "WRITE",
    "return_delivered_order_items": "WRITE",
    "exchange_delivered_order_items": "WRITE",
    "modify_pending_order_items": "WRITE",
    "cancel_pending_order": "WRITE",
}


def task(tid="t1", actions=(), basis=("DB", "COMMUNICATE"), comm=None, nl=None, env=None, instructions="", purpose=""):
    return {
        "id": tid,
        "description": {"purpose": purpose},
        "user_scenario": {"instructions": {"reason_for_call": instructions, "known_info": "", "task_instructions": ""}},
        "evaluation_criteria": {
            "actions": [
                {"action_id": f"{tid}_{i}", "name": a[0], "arguments": a[1], **({"compare_args": a[2]} if len(a) > 2 else {})}
                for i, a in enumerate(actions)
            ],
            "communicate_info": comm,
            "nl_assertions": nl,
            "env_assertions": env,
            "reward_basis": list(basis),
        },
    }


def airline_db():
    def flight(fn, date, status="available", prices=None):
        return {fn: {"flight_number": fn, "dates": {date: {"status": status, "prices": prices or {"basic_economy": 50, "economy": 100, "business": 300}}}}}

    flights = {}
    flights.update(flight("HAT001", "2024-05-20"))
    flights.update(flight("HAT002", "2024-05-21"))
    flights.update(flight("HAT003", "2024-05-10", status="landed"))
    users = {
        "u1": {
            "membership": "regular",
            "payment_methods": {
                "credit_card_1": {"source": "credit_card", "id": "credit_card_1", "last_four": "1111"},
                "credit_card_2": {"source": "credit_card", "id": "credit_card_2", "last_four": "2222"},
                "gift_card_1": {"source": "gift_card", "id": "gift_card_1", "amount": 500.0},
                "certificate_1": {"source": "certificate", "id": "certificate_1", "amount": 100.0},
            },
        }
    }

    def res(rid, cabin="economy", insurance="no", created="2024-05-01T10:00:00", flights_=(("HAT001", "2024-05-20"),), npax=1, bags=(0, 0)):
        return {rid: {
            "reservation_id": rid, "user_id": "u1", "cabin": cabin, "insurance": insurance, "created_at": created,
            "flights": [{"flight_number": f, "date": d, "price": 100} for f, d in flights_],
            "passengers": [{"first_name": "A", "last_name": "B", "dob": "1990-01-01"}] * npax,
            "payment_history": [{"payment_id": "credit_card_1", "amount": 100 * npax}],
            "total_baggages": bags[0], "nonfree_baggages": bags[1],
        }}

    reservations = {}
    reservations.update(res("ECO_OLD"))
    reservations.update(res("ECO_INS", insurance="yes"))
    reservations.update(res("BIZ", cabin="business"))
    reservations.update(res("NEW", created="2024-05-15T09:00:00"))
    reservations.update(res("BASIC", cabin="basic_economy"))
    reservations.update(res("FLOWN", flights_=(("HAT003", "2024-05-10"), ("HAT001", "2024-05-20"))))
    return {"flights": flights, "users": users, "reservations": reservations}


def retail_db():
    return {
        "products": {
            "p1": {"product_id": "p1", "variants": {
                "i1": {"item_id": "i1", "price": 100.0, "available": True},
                "i2": {"item_id": "i2", "price": 80.0, "available": True},
            }},
        },
        "users": {
            "r1": {"payment_methods": {
                "paypal_1": {"source": "paypal", "id": "paypal_1"},
                "gift_card_9": {"source": "gift_card", "id": "gift_card_9", "balance": 50.0},
                "credit_card_7": {"source": "credit_card", "id": "credit_card_7", "brand": "visa", "last_four": "7777"},
            }},
        },
        "orders": {
            "#W1": {"order_id": "#W1", "user_id": "r1", "status": "delivered",
                    "items": [{"item_id": "i1", "price": 100.0}],
                    "payment_history": [{"payment_method_id": "paypal_1", "amount": 100.0}]},
            "#W2": {"order_id": "#W2", "user_id": "r1", "status": "pending",
                    "items": [{"item_id": "i1", "price": 100.0}],
                    "payment_history": [{"payment_method_id": "paypal_1", "amount": 100.0}]},
        },
    }
