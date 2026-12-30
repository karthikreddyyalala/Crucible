"""Does one weak spot really change the next plan? Prints plans with and without memory.

Costs real money (about $0.30). Claude API only, never Bedrock:
    cd backend && INTERVIEWAI_LLM_PROVIDER=anthropic python3 -m evals.guest_plan_check --save
"""
import argparse
import os
import sys

from config.settings import Settings
from llm.client import LLMClient
from models.contracts import MemoryProfile, QuestionPlan, RecurringWeakness
from models.guest import GUEST_ROLES
from routes.guest import _BASELINES, guest_plan, guest_planner

RUNS = ["", "", "vague-impact", "no-ownership", "rambling"]  # "" twice: how much plans vary by themselves
WORST_CALL_USD = 0.10


def prompts(plan: QuestionPlan) -> set[str]:
    return {q.exemplar_id or q.prompt for q in plan.questions}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=float, default=0.50)
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args()
    if os.getenv("INTERVIEWAI_LLM_PROVIDER") != "anthropic":
        sys.exit("Set INTERVIEWAI_LLM_PROVIDER=anthropic: this check runs on Claude API credits, never Bedrock.")
    settings = Settings(_env_file=None)
    planner, spent, ok = guest_planner(LLMClient(), settings), 0.0, True
    for role in GUEST_ROLES:
        plans: list[QuestionPlan] = []
        for tag in RUNS:
            if spent + WORST_CALL_USD > args.budget:
                sys.exit(f"Stopped at ${spent:.3f}: the next call could pass ${args.budget:.2f}.")
            usage: list = []
            memory = MemoryProfile(
                candidate_id="guest", improvement_trend=[], strong_areas=[],
                recurring_weaknesses=[RecurringWeakness(tag=tag, frequency=1, last_seen="2026-12-30")] if tag else [])
            plan = guest_plan(planner, role, memory, usage)
            spent += usage[0].cost_usd
            plans.append(plan)
            print(f"\n== {role} / {tag or 'no memory'}  in={usage[0].input_tokens} out={usage[0].output_tokens} "
                  f"{usage[0].latency_s:.1f}s ${usage[0].cost_usd:.4f}")
            for q in plan.questions:
                print(f"  {'*' if q.weighted_from_weakness else ' '} [{q.exemplar_id}] {q.prompt}")
        base = plans[0]
        noise = len(prompts(base) ^ prompts(plans[1]))
        ok &= not any(q.weighted_from_weakness for q in base.questions)
        for tag, plan in zip(RUNS[2:4], plans[2:4]):
            diff, marked = len(prompts(base) ^ prompts(plan)), sum(q.weighted_from_weakness for q in plan.questions)
            passed = marked >= 1 and diff > noise
            ok &= passed
            print(f"  gate {role}/{tag}: marked={marked} differs={diff} noise={noise} {'PASS' if passed else 'FAIL'}")
        if args.save:
            _BASELINES.mkdir(parents=True, exist_ok=True)
            (_BASELINES / f"baseline_{role}.json").write_text(base.model_dump_json(by_alias=True, indent=2) + "\n")
    print(f"\nSpent ${spent:.3f}. Gate: {'PASS' if ok else 'FAIL'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
