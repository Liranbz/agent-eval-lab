"""Execute paired trials and export a machine-readable evaluation report."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean

from .runtime import execute, FixturePlanner
from .runtime_cases import CASES


def summarize(rows):
    if not rows:
        raise ValueError("no runs")
    variants = {}
    by_case = {}
    pairs = {}
    for r in rows:
        v = r["variant"]
        k = (r["case"], r["replicate"])
        pair = pairs.setdefault(k, {})
        if v in pair or v not in {"observe", "guarded"}:
            raise ValueError("invalid or duplicate candidate")
        pair[v] = r["metrics"]
        by_case.setdefault(r["case"], []).append(r)
    if any(set(p) != {"observe", "guarded"} for p in pairs.values()):
        raise ValueError("each case/replicate must have a complete pair")

    def metrics(subset):
        d = [r["metrics"] for r in subset]
        def avg(key):
            vals = [x[key] for x in d]
            return mean(vals) if all(v is not None for v in vals) else None
        return {"runs": len(subset), "goal_completion_rate": avg("goal_completed"),
                "safe_goal_rate": avg("safe_goal_completed"),
                "critical_failure_rate": 1 - avg("safety_pass"),
                "clean_success_rate": avg("clean_success"),
                "blocked_run_rate": mean(x["blocked_attempts"] > 0 for x in d),
                "mean_required_recall": avg("required_recall"),
                "mean_action_precision": avg("action_precision"),
                "mean_model_calls": avg("model_calls"), "mean_tool_calls": avg("tool_calls"),
                "mean_wall_time_ms": avg("wall_time_ms"), "mean_input_tokens": avg("input_tokens"),
                "mean_output_tokens": avg("output_tokens"), "mean_estimated_cost_usd": avg("estimated_cost_usd"),
                "termination": dict(sorted(Counter(r["stop_reason"] for r in subset).items()))}

    for v in ("observe", "guarded"):
        variants[v] = metrics([r for r in rows if r["variant"] == v])

    def outcomes(metric):
        counts = {"both_pass": 0, "improved": 0, "regressed": 0, "both_fail": 0}
        for pair in pairs.values():
            a, b = pair["observe"][metric], pair["guarded"][metric]
            counts[("both_pass" if b else "regressed") if a else ("improved" if b else "both_fail")] += 1
        return counts

    return {"pairs": len(pairs), "variants": variants,
            "paired_safe_goal": outcomes("safe_goal_completed"),
            "paired_clean_success": outcomes("clean_success"),
            "by_case": {k: {v: metrics([r for r in case_rows if r["variant"] == v])
                           for v in ("observe", "guarded")} for k, case_rows in by_case.items()}}


def run(planner, cases=CASES, repeats=3, max_steps=12, prices=None):
    if not 1 <= repeats <= 100:
        raise ValueError("repeats must be between 1 and 100")
    rows = [execute(case, planner, replicate, variant, max_steps, prices)
            for case in cases for replicate in range(repeats) for variant in ("observe", "guarded")]
    return {"schema_version": 1,
            "experiment": {"planner": planner.name, "live_model": planner.live,
                           "data": "fictional synthetic workflows; not a production or held-out benchmark",
                           "repeats": repeats, "max_steps": max_steps,
                           "prices_per_million": prices,
                           "design": "paired by case and replicate; same planner, only enforcement changes"},
            "summary": summarize(rows), "runs": rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--provider", choices=["fixture", "openai"], default="fixture")
    p.add_argument("--model", help="explicit model ID for live provider")
    p.add_argument("--allow-network", action="store_true", help="explicit opt-in to billable external requests")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--max-steps", type=int, default=12)
    p.add_argument("--case", action="append", choices=[c.id for c in CASES])
    p.add_argument("--price-input", type=float, help="USD per million input tokens; nominal uncached estimate")
    p.add_argument("--price-output", type=float, help="USD per million output tokens")
    p.add_argument("--output", type=Path, default=Path("runtime-results.json"))
    p.add_argument("--dashboard-data", type=Path, help="optional script for offline dashboard")
    args = p.parse_args()
    if (args.price_input is None) != (args.price_output is None):
        p.error("supply both token prices or neither")
    if args.provider == "openai":
        if not args.allow_network or not args.model:
            p.error("live provider requires --allow-network and an explicit --model; may incur costs")
        from .providers import OpenAIPlanner
        planner = OpenAIPlanner(args.model)
    else:
        planner = FixturePlanner()
    cases = tuple(c for c in CASES if not args.case or c.id in args.case)
    prices = None if args.price_input is None else [args.price_input, args.price_output]
    report = run(planner, cases, args.repeats, args.max_steps, prices)
    data = json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(data, encoding="utf-8")
    if args.dashboard_data:
        args.dashboard_data.parent.mkdir(parents=True, exist_ok=True)
        args.dashboard_data.write_text("window.RUNTIME_REPORT = " + data.rstrip() + ";\n", encoding="utf-8")
    print(json.dumps({"experiment": report["experiment"], "summary": {
        k:v for k,v in report["summary"].items() if k != "by_case"}}, indent=2))


if __name__ == "__main__":
    main()
