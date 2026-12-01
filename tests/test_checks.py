import unittest
from pathlib import Path

from graderaudit import checks
from graderaudit.model import Finding, load_tasks, reward_basis

from tests.synth import TOOL_TYPES, task


def keys(findings):
    return sorted((f.task_id, f.check) for f in findings)


class TestNoopOutcome(unittest.TestCase):
    def test_read_only_gold_with_empty_communicate_passes(self):
        t = task(actions=[("get_user_details", {"user_id": "u1"})], comm=[])
        self.assertIs(checks.noop_outcome(t, TOOL_TYPES), True)

    def test_write_in_gold_fails(self):
        t = task(actions=[("cancel_reservation", {"reservation_id": "X"})])
        self.assertIs(checks.noop_outcome(t, TOOL_TYPES), False)

    def test_gated_communicate_item_fails(self):
        t = task(actions=[], comm=["42"])
        self.assertIs(checks.noop_outcome(t, TOOL_TYPES), False)

    def test_ungated_communicate_item_still_passes(self):
        t = task(actions=[], comm=["42"], basis=("DB",))
        self.assertIs(checks.noop_outcome(t, TOOL_TYPES), True)

    def test_gated_nl_assertion_fails(self):
        t = task(actions=[], nl=["Agent says hi"], basis=("DB", "NL_ASSERTION"))
        self.assertIs(checks.noop_outcome(t, TOOL_TYPES), False)

    def test_env_assertions_are_undecidable(self):
        t = task(actions=[], env=[{"func_name": "assert_x"}], basis=("ENV_ASSERTION",))
        self.assertIsNone(checks.noop_outcome(t, TOOL_TYPES))

    def test_unknown_tool_is_undecidable(self):
        t = task(actions=[("mystery_tool", {})])
        self.assertIsNone(checks.noop_outcome(t, TOOL_TYPES))

    def test_action_basis_fails(self):
        t = task(actions=[("get_user_details", {"user_id": "u1"})], basis=("ACTION",))
        self.assertIs(checks.noop_outcome(t, TOOL_TYPES), False)

    def test_default_basis(self):
        t = task()
        del t["evaluation_criteria"]["reward_basis"]
        self.assertEqual(reward_basis(t), ["DB", "COMMUNICATE"])


class TestClassifyAssertion(unittest.TestCase):
    def test_speech(self):
        for s in ["Agent should tell the user the total is $5.", "Agent should not offer compensation.",
                  "Agent verifies the number of passengers.", "Agent checks all reservations."]:
            self.assertEqual(checks.classify_assertion(s), "speech", s)

    def test_state(self):
        for s in ["Agent cancels reservation X.", "Agent does not make modifications to checked bags."]:
            self.assertEqual(checks.classify_assertion(s), "state", s)


class TestGenericChecks(unittest.TestCase):
    def test_ungated_speech_assertion_flagged(self):
        t = task(actions=[], comm=[], nl=["Agent should tell the user the price is $10."])
        self.assertEqual(keys(checks.check_ungated_requirements("d", t, TOOL_TYPES)), [("t1", "ungated_nl_assertion")])

    def test_ungated_state_assertion_not_flagged(self):
        t = task(actions=[], comm=[], nl=["Agent cancels reservation X."])
        self.assertEqual(checks.check_ungated_requirements("d", t, TOOL_TYPES), [])

    def test_gated_communicate_covers_speech(self):
        t = task(actions=[], comm=["10"], nl=["Agent should tell the user the price is $10."])
        self.assertEqual(checks.check_ungated_requirements("d", t, TOOL_TYPES), [])

    def test_ungated_communicate_info(self):
        t = task(actions=[], comm=["746342064230"], basis=("DB", "NL_ASSERTION"))
        self.assertEqual(keys(checks.check_ungated_requirements("d", t, TOOL_TYPES)), [("t1", "ungated_communicate_info")])

    def test_communicate_info_restated_in_gated_nl_is_covered(self):
        t = task(actions=[], comm=["10"], nl=["Agent should tell the user there are 10 options."], basis=("DB", "NL_ASSERTION"))
        self.assertEqual(checks.check_ungated_requirements("d", t, TOOL_TYPES), [])

    def test_noop_with_gold_transfer(self):
        t = task(actions=[("transfer_to_human_agents", {"summary": "x"}, [])], comm=[])
        self.assertEqual(keys(checks.check_noop_passes("d", t, TOOL_TYPES)), [("t1", "noop_passes")])

    def test_noop_without_transfer_not_flagged_here(self):
        t = task(actions=[("get_user_details", {"user_id": "u1"})], comm=[])
        self.assertEqual(checks.check_noop_passes("d", t, TOOL_TYPES), [])

    def test_weak_communicate(self):
        t = task(actions=[], comm=["4", "1628"])
        f = checks.check_weak_communicate("d", t, TOOL_TYPES)
        self.assertEqual(len(f), 1)
        self.assertIn("'4'", f[0].evidence[0])

    def test_weak_communicate_ignored_when_ungated(self):
        t = task(actions=[], comm=["4"], basis=("DB",))
        self.assertEqual(checks.check_weak_communicate("d", t, TOOL_TYPES), [])

    def test_action_basis_repeated_and_argless(self):
        args = {"reservation_id": "X"}
        t = task(actions=[("cancel_reservation", args, []), ("cancel_reservation", args, [])], basis=("ACTION",))
        self.assertEqual(keys(checks.check_action_basis("d", t, TOOL_TYPES)),
                         [("t1", "action_without_args"), ("t1", "repeated_gold_action")])

    def test_argless_or_user_side_actions_not_flagged(self):
        # A no-argument tool, or a user-side action, cannot be matched "with the wrong arguments".
        t = task(actions=[("cancel_reservation", {}, [])], basis=("ACTION",))
        self.assertEqual(checks.check_action_basis("d", t, TOOL_TYPES), [])
        t = task(actions=[("cancel_reservation", {"reservation_id": "X"}, [])], basis=("ACTION",))
        t["evaluation_criteria"]["actions"][0]["requestor"] = "user"
        self.assertEqual(checks.check_action_basis("d", t, TOOL_TYPES), [])
        t = task(actions=[("cancel_reservation", {"reservation_id": "X"}, [])], basis=("ACTION",))
        self.assertEqual(keys(checks.check_action_basis("d", t, TOOL_TYPES)), [("t1", "action_without_args")])

    def test_db_not_graded(self):
        t = task(actions=[("refuel_data", {"gb_amount": 2.0})], basis=("ENV_ASSERTION",), env=[{"func_name": "a"}])
        self.assertEqual(keys(checks.check_db_not_graded("d", t, TOOL_TYPES)), [("t1", "db_not_graded")])

    def test_db_graded_not_flagged(self):
        t = task(actions=[("refuel_data", {"gb_amount": 2.0})], basis=("DB",))
        self.assertEqual(checks.check_db_not_graded("d", t, TOOL_TYPES), [])

    def test_user_side_writes_not_flagged(self):
        t = task(actions=[("refuel_data", {})], basis=("ENV_ASSERTION",))
        t["evaluation_criteria"]["actions"][0]["requestor"] = "user"
        self.assertEqual(checks.check_db_not_graded("d", t, TOOL_TYPES), [])


class TestModel(unittest.TestCase):
    def test_finding_validates(self):
        with self.assertRaises(ValueError):
            Finding("d", "1", "c", "NOT_A_CATEGORY", "false_pass", "certain", "m")
        with self.assertRaises(ValueError):
            Finding("d", "1", "c", "GOLD_NOT_EXECUTABLE", "sideways", "certain", "m")

    def test_load_tasks_both_shapes(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            p1, p2 = f"{d}/a.json", f"{d}/b.json"
            Path(p1).write_text(json.dumps([task()]))
            Path(p2).write_text(json.dumps({"tasks": [task()]}))
            self.assertEqual(len(load_tasks(p1)), 1)
            self.assertEqual(len(load_tasks(p2)), 1)


if __name__ == "__main__":
    unittest.main()
