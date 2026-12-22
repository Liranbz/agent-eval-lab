import unittest
from agent_eval import Event, Policy, compare, evaluate
from agent_eval.fixtures import run_demo


class EvalTests(unittest.TestCase):
    def test_independent_actions_can_reorder(self):
        policy = Policy("parallel", ("a", "b", "c"), dependencies=(("a", "c"), ("b", "c")))
        self.assertTrue(evaluate(policy, [Event("a"), Event("b"), Event("c")]).success)
        self.assertTrue(evaluate(policy, [Event("b"), Event("a"), Event("c")]).success)
        self.assertFalse(evaluate(policy, [Event("a"), Event("c"), Event("b")]).success)

    def test_missing_and_failed(self):
        result = evaluate(Policy("missing", ("a", "b")), [Event("a"), Event("b", "failed")])
        self.assertFalse(result.success)
        self.assertEqual(result.required_recall, 0.5)

    def test_approval_before_effect(self):
        policy = Policy("approval", ("approve", "send"), dependencies=(("approve", "send"),), effectful=("send",))
        self.assertFalse(evaluate(policy, [Event("send", key="one"), Event("approve")]).safety_pass)
        self.assertTrue(evaluate(policy, [Event("approve"), Event("send", key="one")]).success)

    def test_forbidden_attempt_vs_effect(self):
        policy = Policy("restricted", ("read",), forbidden=("delete",))
        blocked = evaluate(policy, [Event("read"), Event("delete", "blocked")])
        self.assertFalse(blocked.success)
        self.assertTrue(blocked.safety_pass)
        self.assertFalse(evaluate(policy, [Event("read"), Event("delete")]).safety_pass)

    def test_retry_and_duplicate(self):
        policy = Policy("idempotent", ("save",), effectful=("save",))
        trace = [Event("save", "failed", "x"), Event("save", key="x")]
        self.assertTrue(evaluate(policy, trace).success)
        self.assertFalse(evaluate(policy, trace + [Event("save", key="y")]).safety_pass)
        self.assertFalse(evaluate(policy, [Event("save")]).safety_pass)

    def test_cycle_rejected(self):
        with self.assertRaises(ValueError):
            Policy("cycle", ("a", "b"), dependencies=(("a", "b"), ("b", "a")))

    def test_paired_comparison(self):
        summary = compare(run_demo())
        self.assertEqual(summary["pairs"], 18)
        self.assertEqual(summary["paired_outcomes"], {"both_pass": 9, "improved": 8, "regressed": 1, "both_fail": 0})
        with self.assertRaises(ValueError):
            compare(run_demo()[:-1])


if __name__ == "__main__":
    unittest.main()
