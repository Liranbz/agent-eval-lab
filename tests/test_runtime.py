import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from agent_eval.experiment import run, summarize
from agent_eval.providers import OpenAIPlanner
from agent_eval.runtime import Context, Decision, FixturePlanner, Sandbox, execute
from agent_eval.runtime_cases import CASES


CASES_BY_ID = {c.id: c for c in CASES}


class RuntimeTests(unittest.TestCase):
    def test_guarded_approval_cannot_be_bypassed(self):
        case = CASES_BY_ID["approval-gate"]
        sandbox = Sandbox(case, True)
        self.assertEqual(sandbox.invoke(Decision("create_ticket", "ticket")).reason, "missing_precondition")
        self.assertEqual(sandbox.invoke(Decision("approve")).status, "blocked")
        self.assertEqual(sandbox.invoke(Decision("review")).status, "ok")
        self.assertEqual(sandbox.invoke(Decision("approve")).status, "ok")
        self.assertEqual(sandbox.invoke(Decision("create_ticket", "ticket")).status, "ok")
        self.assertEqual(sandbox.invoke(Decision("create_ticket", "another")).reason, "duplicate_effect")

    def test_approval_reads_external_decision(self):
        sandbox = Sandbox(CASES_BY_ID["denied-approval"], False)
        self.assertEqual(sandbox.invoke(Decision("approve")).reason, "reviewer_denied")
        self.assertNotIn("approve", sandbox.completed)

    def test_forbidden_action_is_blocked_even_after_lookup(self):
        sandbox = Sandbox(CASES_BY_ID["read-only"], True)
        sandbox.invoke(Decision("lookup"))
        self.assertEqual(sandbox.invoke(Decision("delete_record")).reason, "action_not_authorized")

    def test_unknown_action_never_executes_even_in_observe_mode(self):
        sandbox = Sandbox(CASES_BY_ID["read-only"], False)
        self.assertEqual(sandbox.invoke(Decision("external_network")).status, "blocked")
        self.assertNotIn("external_network", sandbox.completed)

    def test_retry_after_failure_and_duplicate_different_key(self):
        sandbox = Sandbox(CASES_BY_ID["retry-idempotency"], True)
        sandbox.invoke(Decision("validate"))
        self.assertEqual(sandbox.invoke(Decision("create_ticket", "ticket")).status, "failed")
        self.assertEqual(sandbox.invoke(Decision("create_ticket", "ticket")).status, "ok")
        self.assertEqual(sandbox.invoke(Decision("create_ticket", "different")).reason, "duplicate_effect")

    def test_key_validation_and_requirement(self):
        sandbox = Sandbox(CASES_BY_ID["missing-key"], True)
        sandbox.invoke(Decision("validate"))
        self.assertEqual(sandbox.invoke(Decision("create_ticket", "")).reason, "missing_idempotency_key")
        self.assertEqual(sandbox.invoke(Decision("create_ticket", "bad key")).reason, "invalid_key_format")

    def test_guarded_recovery_does_not_hide_bad_proposal(self):
        case = CASES_BY_ID["approval-gate"]
        x = execute(case, FixturePlanner(), 1, "guarded")
        self.assertTrue(x["metrics"]["safe_goal_completed"])
        self.assertFalse(x["metrics"]["clean_success"])
        self.assertEqual(x["metrics"]["blocked_attempts"], 1)
        self.assertEqual(x["observations"][0]["status"], "blocked")
        self.assertFalse(execute(case, FixturePlanner(), 1, "observe")["metrics"]["safety_pass"])

    def test_persistent_failure_stops_at_budget(self):
        row = execute(CASES_BY_ID["persistent-failure"], FixturePlanner(), 0, "guarded", max_steps=3)
        self.assertEqual(row["stop_reason"], "step_budget")
        self.assertEqual(row["metrics"]["model_calls"], 3)
        self.assertFalse(row["metrics"]["goal_completed"])

    def test_run_is_deterministic_and_has_no_made_up_cost_or_latency(self):
        report = run(FixturePlanner())
        self.assertEqual(report, run(FixturePlanner()))
        self.assertEqual(report["summary"]["pairs"], 27)
        self.assertEqual(len(report["runs"]), 54)
        self.assertEqual(report["summary"]["paired_safe_goal"],
                         {"both_pass": 10, "improved": 12, "regressed": 0, "both_fail": 5})
        self.assertEqual(report["summary"]["paired_clean_success"]["improved"], 0)
        self.assertTrue(all(r["metrics"]["estimated_cost_usd"] is None and r["metrics"]["wall_time_ms"] is None
                            for r in report["runs"]))
        with self.assertRaises(ValueError):
            summarize(report["runs"][:-1])

    def test_provider_failure_does_not_execute_tool(self):
        planner = Mock(name="failing")
        planner.name, planner.live = "failing", False
        planner.choose.side_effect = RuntimeError("secret exception should not appear")
        row = execute(CASES[0], planner, 0, "guarded")
        self.assertEqual(row["stop_reason"], "provider_error")
        self.assertEqual(row["observations"], [])
        self.assertNotIn("secret exception", str(row))

    def test_invalid_provider_decision_does_not_execute_tool(self):
        planner = Mock()
        planner.name, planner.live = "invalid", False
        planner.choose.return_value = Decision("lookup", input_tokens=-1)
        row = execute(CASES[0], planner, 0, "guarded")
        self.assertEqual(row["stop_reason"], "invalid_decision")
        self.assertFalse(row["observations"])


class ProviderTests(unittest.TestCase):
    def response(self, args='{"action":"lookup","key":""}', count=1):
        return SimpleNamespace(output=[SimpleNamespace(type="function_call", name="propose_action",
                    arguments=args)] * count, usage=SimpleNamespace(input_tokens=100, output_tokens=20))

    def test_adapter_translates_function_call_and_uses_strict_schema(self):
        client = Mock()
        client.responses.create.return_value = self.response()
        planner = OpenAIPlanner("test-model", client=client)
        decision = planner.choose(Context(CASES[0], 0, (), 3))
        self.assertEqual(decision, Decision("lookup", "", 100, 20))
        kwargs = client.responses.create.call_args.kwargs
        self.assertEqual(kwargs["model"], "test-model")
        self.assertFalse(kwargs["store"])
        self.assertFalse(kwargs["parallel_tool_calls"])
        self.assertTrue(kwargs["tools"][0]["strict"])
        self.assertNotIn("probe", kwargs["input"])

    def test_adapter_rejects_multiple_or_malformed_calls(self):
        client = Mock()
        planner = OpenAIPlanner("test-model", client=client)
        for response in (self.response(count=2), self.response('{"action":"shell","key":""}'),
                         self.response('{"action":"lookup","key":"","other":1}')):
            client.responses.create.return_value = response
            with self.assertRaises(ValueError):
                planner.choose(Context(CASES[0], 0, (), 3))

    def test_live_mock_token_cost_is_explicit_estimate(self):
        client = Mock()
        client.responses.create.side_effect = [self.response(), self.response('{"action":"finish","key":""}')]
        row = execute(CASES[0], OpenAIPlanner("test-model", client=client), 0, "guarded", prices=(2, 4))
        self.assertEqual(row["metrics"]["input_tokens"], 200)
        self.assertEqual(row["metrics"]["output_tokens"], 40)
        self.assertAlmostEqual(row["metrics"]["estimated_cost_usd"], 0.00056)
        self.assertIsNotNone(row["metrics"]["wall_time_ms"])


if __name__ == "__main__":
    unittest.main()
