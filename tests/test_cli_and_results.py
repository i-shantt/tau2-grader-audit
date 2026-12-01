import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from graderaudit.__main__ import main
from graderaudit.tooltypes import tool_types_from_source

from tests.synth import task

ROOT = Path(__file__).resolve().parent.parent
TAU2 = ROOT / "third_party" / "tau2-bench"

TOOLS_SRC = '''
class T:
    @is_tool(ToolType.WRITE)
    def cancel(self, x): ...

    @is_tool(ToolType.READ)
    def look(self, x): ...

    @is_tool()
    def default_read(self): ...

    @is_tool(ToolType.WRITE, mutates_state=False)
    def signal_only(self): ...

    def helper(self): ...
'''


class TestToolTypes(unittest.TestCase):
    def test_parse(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tools.py"
            p.write_text(TOOLS_SRC)
            self.assertEqual(tool_types_from_source(p),
                             {"cancel": "WRITE", "look": "READ", "default_read": "READ", "signal_only": "GENERIC"})


class TestCli(unittest.TestCase):
    def test_scan_synthetic_files(self):
        with tempfile.TemporaryDirectory() as d:
            tasks = [task("a", actions=[("look", {})], comm=[], nl=["Agent should tell the user the price."]),
                     task("b", actions=[("cancel", {})])]
            (Path(d) / "tasks.json").write_text(json.dumps(tasks))
            (Path(d) / "tools.json").write_text(json.dumps({"look": "read", "cancel": "write"}))
            out = Path(d) / "out.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = main(["scan", "--domain", "mine", "--tasks", str(Path(d) / "tasks.json"),
                           "--tools", str(Path(d) / "tools.json"), "--json", str(out)])
            self.assertEqual(rc, 0)
            res = json.loads(out.read_text())
            self.assertEqual(res["n_tasks"], 2)
            self.assertEqual([f["key"] for f in res["findings"]], ["mine:a:ungated_nl_assertion"])
            self.assertTrue(res["facts"]["a"]["noop_full_reward_static"])
            self.assertFalse(res["facts"]["b"]["noop_full_reward_static"])
            self.assertIn("1 findings on 1 tasks", buf.getvalue())


@unittest.skipUnless((TAU2 / "data" / "tau2" / "domains" / "airline" / "tasks.json").exists(), "run `make fetch` first")
class TestPinnedTau2(unittest.TestCase):
    """Checks against the pinned tau2-bench files and the committed results."""

    @classmethod
    def setUpClass(cls):
        from graderaudit.scan import scan_tau2

        cls.airline = scan_tau2(TAU2, "airline")
        cls.retail = scan_tau2(TAU2, "retail")

    def test_static_noop_matches_evaluator(self):
        ev = json.loads((ROOT / "results" / "evaluator_runs.json").read_text())
        for dom, scan in (("airline", self.airline), ("retail", self.retail)):
            static = {t for t, f in scan["facts"].items() if f["noop_full_reward_static"] is True}
            run = next(b for b in ev["bulk"] if b["trajectory"] == "transfer_only" and b["domain"] == dom)
            # Every task the static check says a no-write trajectory passes, tau2's evaluator passes too.
            self.assertTrue(static <= set(run["full_reward_ids"]), dom)
            # The evaluator's extra passes can only come from gold writes that fail on replay.
            failed = {e["task_id"] for e in ev["gold_write_errors"] if e["domain"] == dom}
            self.assertTrue(set(run["full_reward_ids"]) - static <= failed, dom)

    def test_controls_score_one(self):
        ev = json.loads((ROOT / "results" / "evaluator_runs.json").read_text())
        for b in ev["bulk"]:
            if b["trajectory"] == "gold_replay":
                self.assertEqual(b["n_full_reward"], b["n_scored"], b["domain"])
        self.assertEqual(ev["meta"]["llm_calls"], 0)

    def test_demo_rewards_match_direction(self):
        ev = json.loads((ROOT / "results" / "evaluator_runs.json").read_text())
        for d in ev["demos"]:
            want = 1.0 if d["direction"] == "false_pass" else 0.0
            self.assertEqual(d["reward"], want, d["id"])

    def test_every_verdict_matches_a_finding(self):
        verdicts = json.loads((ROOT / "review" / "verdicts.json").read_text())["verdicts"]
        keys = {f["key"] for s in (self.airline, self.retail) for f in s["findings"]}
        mine = {k for k in verdicts if k.split(":")[0] in ("airline", "retail")}
        self.assertEqual(mine - keys, set())

    def test_every_airline_and_reviewed_retail_finding_has_a_verdict(self):
        verdicts = json.loads((ROOT / "review" / "verdicts.json").read_text())
        hand = set(verdicts["hand_checked"]["retail"]["tasks"])
        for f in self.airline["findings"]:
            self.assertIn(f["key"], verdicts["verdicts"])
        for f in self.retail["findings"]:
            if f["task_id"] in hand:
                self.assertIn(f["key"], verdicts["verdicts"])

    def test_report_is_current(self):
        from graderaudit.report import build

        with tempfile.TemporaryDirectory() as d:
            import shutil

            shutil.copy(ROOT / "results" / "evaluator_runs.json", Path(d) / "evaluator_runs.json")
            build(str(TAU2), str(ROOT / "review"), d)
            for name in ("REPORT.md", "summary.json", "findings.json"):
                self.assertEqual((Path(d) / name).read_text(), (ROOT / "results" / name).read_text(), name)


if __name__ == "__main__":
    unittest.main()
