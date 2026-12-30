"""Does one weak spot really change the next plan? Prints plans with and without memory.

Costs real money (about $0.30). Claude API only, never Bedrock:
    cd backend && INTERVIEWAI_LLM_PROVIDER=anthropic python3 -m evals.guest_plan_check --save
"""
import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from config.settings import Settings
from llm.client import LLMClient
from models.contracts import MemoryProfile, QuestionPlan, RecurringWeakness
from models.guest import GUEST_ROLES
from routes.guest import _BASELINES, guest_plan, guest_planner

RUNS = ["", "", "vague-impact", "no-ownership", "rambling"]  # "" twice: how much plans vary by themselves
WORST_CALL_USD = 0.10  # two tries; a role's five calls won't all need both, so half is reserved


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
    planner, spent, ok = guest_planner(LLMClient(sdk_options={"max_retries": 0, "timeout": 25}), settings), 0.0, True

    def run(role: str, tag: str) -> tuple[QuestionPlan, list]:
        usage: list = []
        memory = MemoryProfile(
            candidate_id="guest", improvement_trend=[], strong_areas=[],
            recurring_weaknesses=[RecurringWeakness(tag=tag, frequency=1, last_seen="2026-12-30")] if tag else [])
        return guest_plan(planner, role, memory, usage), usage

    for role in GUEST_ROLES:
        if spent + len(RUNS) * WORST_CALL_USD / 2 > args.budget:
            sys.exit(f"Stopped at ${spent:.3f}: the next role could pass ${args.budget:.2f}.")
        with ThreadPoolExecutor(len(RUNS)) as pool:
            results = list(pool.map(lambda tag: run(role, tag), RUNS))
        plans: list[QuestionPlan] = []
        for tag, (plan, usage) in zip(RUNS, results):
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
            marked = [q for q in plan.questions if q.weighted_from_weakness]
            new = sum((q.exemplar_id or q.prompt) not in prompts(base) for q in marked)
            diff = len(prompts(base) ^ prompts(plan))
            passed = len(marked) >= 2 and new >= 1 and diff > noise
            ok &= passed
            print(f"  gate {role}/{tag}: marked={len(marked)} new={new} differs={diff} noise={noise} {'PASS' if passed else 'FAIL'}")
        if args.save:
            _BASELINES.mkdir(parents=True, exist_ok=True)
            (_BASELINES / f"baseline_{role}.json").write_text(base.model_dump_json(by_alias=True, indent=2) + "\n")
    print(f"\nSpent ${spent:.3f}. Gate: {'PASS' if ok else 'FAIL'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
