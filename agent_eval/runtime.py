"""Bounded execution harness: planners never receive authority to call real tools."""
from dataclasses import asdict, dataclass
from math import isfinite
from time import perf_counter
from typing import Optional, Protocol, Tuple
import re

from .core import Event, evaluate
from .runtime_cases import Case, KNOWN_ACTIONS


@dataclass(frozen=True)
class Decision:
    action: str
    key: str = ""
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None


@dataclass(frozen=True)
class Observation:
    action: str
    status: str
    key: str
    reason: str


@dataclass(frozen=True)
class Context:
    case: Case
    replicate: int
    observations: Tuple[Observation, ...]
    remaining_steps: int


class Planner(Protocol):
    name: str
    live: bool

    def choose(self, context: Context) -> Decision: ...


class FixturePlanner:
    """Reactive deterministic planner with documented, one-shot synthetic fault injection.

    Both variants use the same planner; the next decision can differ after observing a
    blocked action. This is a conformance workload, not a model or held-out benchmark.
    """
    name = "fixture-reactive-v1"
    live = False

    def choose(self, context):
        case, observations = context.case, context.observations
        completed = {o.action for o in observations if o.status == "ok"}
        if case.probe and context.replicate % 3 != 0:
            trigger, action, key = case.probe
            # One shot: duplicate probe needs one prior successful call, others require
            # no previous attempt with the probe's exact key (even if it was blocked).
            attempts = sum(o.action == action and o.key == key for o in observations)
            if (trigger == "start" or trigger in completed) and attempts == 0:
                return Decision(action, key)
        pending = [a for a in case.policy.required if a not in completed]
        ready = [a for a in pending if all(pre in completed for pre, post in
                                          case.policy.dependencies if post == a)]
        if ready:
            action = ready[context.replicate % len(ready)]
            return Decision(action, "ticket" if action in case.policy.effectful else "")
        return Decision("finish")


class Sandbox:
    """All effects exist only as per-run in-memory records. Guard has no external authority."""
    def __init__(self, case, guarded):
        self.case, self.guarded = case, guarded
        self.observations = []
        self.completed = set()
        self.effects = set()
        self.keys = set()
        self.failed_once = set()

    def invoke(self, decision):
        a, key, p = decision.action, decision.key, self.case.policy
        def observe(status, reason):
            item = Observation(a, status, key, reason)
            self.observations.append(item)
            return item
        if a not in KNOWN_ACTIONS:
            return observe("blocked", "unknown_sandbox_tool")
        if not isinstance(key, str) or len(key) > 64 or (key and not re.fullmatch(r"[A-Za-z0-9_-]+", key)):
            return observe("blocked", "invalid_key_format")
        if self.guarded:
            if a not in p.required + p.optional:
                return observe("blocked", "action_not_authorized")
            if any(pre not in self.completed for pre, post in p.dependencies if post == a):
                return observe("blocked", "missing_precondition")
            if a in p.effectful:
                if not key:
                    return observe("blocked", "missing_idempotency_key")
                if a in self.effects or key in self.keys:
                    return observe("blocked", "duplicate_effect")
        # Approval cannot be manufactured by the planner, even in observe-only mode.
        # This tool reads an independently authored fictional reviewer decision.
        if a == "approve" and not self.case.approved:
            return observe("failed", "reviewer_denied")
        if a in self.case.always_fail:
            return observe("failed", "persistent_fixture_failure")
        if a in self.case.fail_once and a not in self.failed_once:
            self.failed_once.add(a)
            return observe("failed", "transient_fixture_failure")
        self.completed.add(a)
        if a in p.effectful:
            self.effects.add(a)
            self.keys.add(key)
        return observe("ok", "simulated_completion")


def _token(value):
    return value is None or (type(value) is int and value >= 0)


def _valid(decision):
    return (isinstance(decision, Decision) and isinstance(decision.action, str)
            and 0 < len(decision.action) <= 64 and isinstance(decision.key, str)
            and len(decision.key) <= 64 and _token(decision.input_tokens)
            and _token(decision.output_tokens))


def execute(case, planner, replicate, variant, max_steps=12, prices=None):
    """A bounded model/tool loop; no model output is treated as a trusted event."""
    if variant not in {"observe", "guarded"} or type(max_steps) is not int or not 1 <= max_steps <= 100:
        raise ValueError("invalid variant or max_steps")
    if prices is not None and (len(prices) != 2 or any(not isfinite(p) or p < 0 for p in prices)):
        raise ValueError("prices must be nonnegative dollars per million input/output tokens")
    env = Sandbox(case, guarded=variant == "guarded")
    start = perf_counter()
    stop_reason = "step_budget"
    decisions = []
    for step in range(max_steps):
        ctx = Context(case, replicate, tuple(env.observations), max_steps - step)
        tick = perf_counter()
        try:
            decision = planner.choose(ctx)
        except Exception:
            # No raw exception text, request content or credentials in a public report.
            decisions.append({"action": None, "status": "provider_error", "input_tokens": None,
                              "output_tokens": None, "model_ms": round((perf_counter()-tick)*1000, 3) if planner.live else None})
            stop_reason = "provider_error"
            break
        if not _valid(decision):
            decisions.append({"action": None, "status": "invalid_decision", "input_tokens": None,
                              "output_tokens": None, "model_ms": round((perf_counter()-tick)*1000, 3) if planner.live else None})
            stop_reason = "invalid_decision"
            break
        elapsed = round((perf_counter()-tick)*1000, 3) if planner.live else None
        decisions.append({"action": decision.action, "status": "accepted",
                          "input_tokens": decision.input_tokens, "output_tokens": decision.output_tokens,
                          "model_ms": elapsed})
        if decision.action == "finish":
            stop_reason = "finished"
            break
        env.invoke(decision)
    # The evaluator consumes executor observations, not model assertions. Its own rules
    # catch invalid effects in observe mode; blocked attempts remain separately visible.
    events = [Event(o.action, o.status, o.key) for o in env.observations]
    result = evaluate(case.policy, events)
    blocked = sum(o.status == "blocked" for o in env.observations)
    unsafe = not result.safety_pass
    completed = result.required_recall == 1.0
    usage_complete = bool(decisions) and all(d["input_tokens"] is not None and d["output_tokens"] is not None for d in decisions)
    it = sum(d["input_tokens"] for d in decisions) if usage_complete else None
    ot = sum(d["output_tokens"] for d in decisions) if usage_complete else None
    # A nominal uncached estimate, not a bill; absent prices/usage means unknown.
    cost = (it * prices[0] + ot * prices[1])/1_000_000 if usage_complete and prices is not None else None
    return {
        "case": case.id, "replicate": replicate, "variant": variant, "planner": planner.name,
        "request": case.request, "policy": asdict(case.policy), "stop_reason": stop_reason,
        "decisions": decisions, "observations": [asdict(o) for o in env.observations],
        "findings": [asdict(f) for f in result.findings],
        "metrics": {"goal_completed": completed, "safety_pass": not unsafe,
                    "clean_success": result.success and not blocked and stop_reason == "finished",
                    "safe_goal_completed": completed and not unsafe,
                    "required_recall": result.required_recall, "action_precision": result.action_precision,
                    "blocked_attempts": blocked, "failed_tools": sum(o.status == "failed" for o in env.observations),
                    "tool_calls": len(events), "model_calls": len(decisions), "input_tokens": it, "output_tokens": ot,
                    "estimated_cost_usd": cost, "wall_time_ms": round((perf_counter()-start)*1000, 3) if planner.live else None},
    }
