import unittest

from graderaudit.domains import airline, retail

from tests.synth import airline_db, retail_db, task


def checks_of(findings):
    return sorted(f.check for f in findings)


class TestAirline(unittest.TestCase):
    def setUp(self):
        self.db = airline_db()

    def run_one(self, actions, instructions=""):
        return airline.check_task(task(actions=actions, instructions=instructions), self.db)

    def test_ineligible_cancel(self):
        f = self.run_one([("cancel_reservation", {"reservation_id": "ECO_OLD"})])
        self.assertEqual(checks_of(f), ["cancel_ineligible"])
        self.assertEqual(f[0].confidence, "certain")

    def test_eligible_cancels(self):
        for rid in ("BIZ", "NEW"):
            self.assertEqual(self.run_one([("cancel_reservation", {"reservation_id": rid})]), [], rid)

    def test_insured_cancel_needs_covered_reason(self):
        self.assertEqual(checks_of(self.run_one([("cancel_reservation", {"reservation_id": "ECO_INS"})], "I changed my plans.")),
                         ["cancel_reason_not_covered"])
        self.assertEqual(self.run_one([("cancel_reservation", {"reservation_id": "ECO_INS"})], "I am sick."), [])

    def test_healthy_user_is_not_covered(self):
        f = self.run_one([("cancel_reservation", {"reservation_id": "ECO_INS"})], "You are healthy, not sick.")
        self.assertEqual(checks_of(f), ["cancel_reason_not_covered"])

    def test_flown_cancel(self):
        self.assertEqual(checks_of(self.run_one([("cancel_reservation", {"reservation_id": "FLOWN"})])), ["cancel_flown"])

    def test_upgrade_then_cancel_uses_new_cabin(self):
        acts = [
            ("update_reservation_flights", {"reservation_id": "BASIC", "cabin": "business",
                                            "flights": [{"flight_number": "HAT001", "date": "2024-05-20"}],
                                            "payment_id": "credit_card_1"}),
            ("cancel_reservation", {"reservation_id": "BASIC"}),
        ]
        self.assertEqual(self.run_one(acts, "pay with card 1111"), [])

    def test_basic_economy_flight_change(self):
        acts = [("update_reservation_flights", {"reservation_id": "BASIC", "cabin": "basic_economy",
                                                "flights": [{"flight_number": "HAT002", "date": "2024-05-21"}],
                                                "payment_id": "credit_card_1"})]
        self.assertIn("modify_basic_economy", checks_of(self.run_one(acts, "card 1111")))

    def test_bag_fee(self):
        ok = [("update_reservation_baggages", {"reservation_id": "ECO_OLD", "total_baggages": 2, "nonfree_baggages": 1, "payment_id": "credit_card_1"})]
        bad = [("update_reservation_baggages", {"reservation_id": "ECO_OLD", "total_baggages": 2, "nonfree_baggages": 0, "payment_id": "credit_card_1"})]
        self.assertEqual(self.run_one(ok), [])
        self.assertEqual(checks_of(self.run_one(bad)), ["bag_fee_mismatch"])

    def test_refund_destination_unspecified(self):
        # business -> economy on the same flights refunds money; the scenario names no method
        self.db["reservations"]["BIZ"]["flights"][0]["price"] = 300
        acts = [("update_reservation_flights", {"reservation_id": "BIZ", "cabin": "economy",
                                                "flights": [{"flight_number": "HAT001", "date": "2024-05-20"}],
                                                "payment_id": "credit_card_1"})]
        f = self.run_one(acts)
        self.assertEqual(checks_of(f), ["payment_unspecified"])
        self.assertIn("refund", f[0].message)

    def test_named_card_is_not_flagged(self):
        self.db["reservations"]["BIZ"]["flights"][0]["price"] = 300
        acts = [("update_reservation_flights", {"reservation_id": "BIZ", "cabin": "economy",
                                                "flights": [{"flight_number": "HAT001", "date": "2024-05-20"}],
                                                "payment_id": "credit_card_1"})]
        self.assertEqual(self.run_one(acts, "Use the card ending in 1111."), [])

    def test_booking_rules(self):
        book = {"user_id": "u1", "cabin": "economy", "flights": [{"flight_number": "HAT001", "date": "2024-05-20"}],
                "passengers": [{"first_name": "A", "last_name": "B", "dob": "x"}],
                "payment_methods": [{"payment_id": "credit_card_1", "amount": 100}],
                "total_baggages": 0, "nonfree_baggages": 0, "insurance": "no"}
        f = self.run_one([("book_reservation", book)], "No travel insurance. Pay with card 1111.")
        self.assertEqual(f, [])
        f = self.run_one([("book_reservation", book)], "Pay with card 1111.")
        self.assertEqual(checks_of(f), ["insurance_unspecified"])
        f = self.run_one([("book_reservation", book)], "No insurance.")
        self.assertEqual(checks_of(f), ["payment_unspecified"])
        two_certs = dict(book, payment_methods=[{"payment_id": "certificate_1", "amount": 50}, {"payment_id": "certificate_1", "amount": 50}])
        self.assertIn("payment_mix", checks_of(self.run_one([("book_reservation", two_certs)], "insurance no, certificate")))

    def test_passenger_count(self):
        acts = [("update_reservation_passengers", {"reservation_id": "ECO_OLD", "passengers": []})]
        self.assertEqual(checks_of(self.run_one(acts)), ["passenger_count_changed"])


class TestRetail(unittest.TestCase):
    def setUp(self):
        self.db = retail_db()

    def run_one(self, actions, instructions=""):
        return retail.check_task(task(actions=actions, instructions=instructions), self.db)

    def test_cancel_reason_unspecified(self):
        acts = [("cancel_pending_order", {"order_id": "#W2", "reason": "no longer needed"})]
        self.assertEqual(checks_of(self.run_one(acts, "Cancel my order.")), ["cancel_reason_unspecified"])
        self.assertEqual(self.run_one(acts, "Cancel it, I don't need it anymore."), [])

    def test_cancel_reason_conflict(self):
        acts = [("cancel_pending_order", {"order_id": "#W2", "reason": "no longer needed"})]
        self.assertEqual(checks_of(self.run_one(acts, "I ordered it by mistake.")), ["cancel_reason_conflict"])

    def test_return_refund_target_open(self):
        acts = [("return_delivered_order_items", {"order_id": "#W1", "item_ids": ["i1"], "payment_method_id": "paypal_1"})]
        self.assertEqual(checks_of(self.run_one(acts, "Return it.")), ["payment_unspecified"])
        self.assertEqual(self.run_one(acts, "Refund to the original payment method."), [])

    def test_scenario_names_other_type(self):
        acts = [("return_delivered_order_items", {"order_id": "#W1", "item_ids": ["i1"], "payment_method_id": "gift_card_9"})]
        self.assertEqual(checks_of(self.run_one(acts, "Refund to PayPal please.")), ["payment_contradicts_scenario"])

    def test_generic_card_reference(self):
        acts = [("return_delivered_order_items", {"order_id": "#W1", "item_ids": ["i1"], "payment_method_id": "paypal_1"})]
        f = self.run_one(acts, "Ask for the refund on the other card.")
        self.assertEqual(checks_of(f), ["payment_ambiguous_reference"])
        self.assertIn("the other card", f[0].message)

    def test_brand_counts_as_named(self):
        acts = [("modify_pending_order_items", {"order_id": "#W2", "item_ids": ["i1"], "new_item_ids": ["i2"], "payment_method_id": "credit_card_7"})]
        self.assertEqual(self.run_one(acts, "Use my visa card."), [])

    def test_gift_card_too_small_is_not_an_alternative(self):
        # price goes up by 100 - 80 = -20 here, so swap: exchange i2->i1 would cost +20; balance 50 covers it
        self.db["orders"]["#W2"]["items"] = [{"item_id": "i2", "price": 80.0}]
        self.db["users"]["r1"]["payment_methods"]["gift_card_9"]["balance"] = 10.0
        acts = [("modify_pending_order_items", {"order_id": "#W2", "item_ids": ["i2"], "new_item_ids": ["i1"], "payment_method_id": "paypal_1"})]
        f = self.run_one(acts, "Change the item.")
        self.assertEqual(checks_of(f), ["payment_unspecified"])
        self.assertNotIn("gift_card_9", f[0].message)


if __name__ == "__main__":
    unittest.main()
