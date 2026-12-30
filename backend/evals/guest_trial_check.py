"""Six scripted visitors take the no-account trial through the real routes, to be read by hand.

Costs real money (about $0.50). Claude API only, never Bedrock:
    cd backend && INTERVIEWAI_LLM_PROVIDER=anthropic python3 -m evals.guest_trial_check --record vague
The trial's own daily cap is set to --budget, so the code under test is what stops the spending.
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from evals.human_feel_interview import slop_hits
from models.guest import GUEST_ROLES
from models.loader import find_exemplar

VISITORS = json.loads((Path(__file__).parent / "golden" / "guest_visitors.json").read_text())
EXAMPLE = Path(__file__).resolve().parents[2] / "src" / "lib" / "guestExample.json"


def make_app(llm, budget: float):
    from app import create_app
    from config.settings import Settings
    from store.in_memory import InMemoryStore

    settings = Settings(_env_file=None, guest_daily_usd=budget, guest_trials_per_visitor=100, persistence="memory")
    return create_app(llm=llm, settings=settings, store=InMemoryStore())


def run_visitor(http, visitor: dict) -> dict:
    """One whole trial. Raises RuntimeError with the server's code if a step is refused."""
    trial_id, times = str(uuid4()), []

    def post(step: str, **body) -> dict:
        t0 = time.monotonic()
        res = http.post(f"/api/guest/{step}", json={"trialId": trial_id, **body})
        times.append((step, time.monotonic() - t0))
        if res.status_code != 200:
            raise RuntimeError(f"{visitor['id']}/{step}: {res.json()['detail']}")
        return res.json()

    replies, used = [], []
    for turn, text in enumerate(visitor["answers"], 1):
        used.append(text)
        replies.append(post("reply", roleKey=visitor["roleKey"], turn=turn, text=text))
        if not replies[-1]["needsReply"]:
            break
    else:  # Marcus answered them instead of pushing back, so he still waits for one more
        used.append(visitor["answers"][-1])
        replies.append(post("reply", roleKey=visitor["roleKey"], turn=len(replies) + 1, text=used[-1]))
    return {"answers": used, "replies": replies, "verdict": post("verdict"), "plan": post("plan"), "times": times}


def cost_of(run: dict) -> float:
    return sum(s["costUsd"] for part in [*run["replies"], run["verdict"], run["plan"]] for s in part["trace"])


def show(visitor: dict, run: dict) -> None:
    q = find_exemplar(GUEST_ROLES[visitor["roleKey"]].exemplar_id).prompt
    print(f"\n{'=' * 20} {visitor['id']} ({visitor['roleKey']})\nMARCUS  {q}")
    for text, r in zip(run["answers"], run["replies"]):
        print(f"VISITOR {text}\nMARCUS  {r['say']}   {slop_hits(r['say']) or ''}")
    ev, plan = run["verdict"]["evaluation"], run["plan"]
    print(f"VERDICT survives={ev['wouldSurviveRealInterview']} scores={ev['rubricScores']} tags={ev['weaknessTags']}")
    print(f"  why: {ev['survivalReasoning']}\n  strength: {ev['strength']!r}\n  points: {ev['keyPoints']}")
    print(f"PLAN changed={plan['changed']}")
    for q in plan["after"]["questions"]:
        print(f"  {'*' if q['weightedFromWeakness'] else ' '} {q['prompt']}")
    for part in [*run["replies"], run["verdict"], plan]:
        for s in part["trace"]:
            print(f"  {s['agent']:12} {s['note']:45} in={s['inputTokens']} out={s['outputTokens']} "
                  f"{s['latencyS']:.1f}s ${s['costUsd']:.4f}")
    print(f"  slowest request {max(t for _, t in run['times']):.1f}s  total ${cost_of(run):.4f}")


def main(argv: list[str] | None = None, llm=None) -> list[dict]:
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=float, default=1.50)
    ap.add_argument("--record", default="")
    ap.add_argument("--at-once", type=int, default=2)  # each holds $0.50 of the budget while it runs
    args = ap.parse_args(argv)
    if llm is None:
        if os.getenv("INTERVIEWAI_LLM_PROVIDER") != "anthropic":
            sys.exit("Set INTERVIEWAI_LLM_PROVIDER=anthropic: this check runs on Claude API credits, never Bedrock.")
        from llm.client import LLMClient
        llm = LLMClient(sdk_options={"max_retries": 0, "timeout": 25})
    http, runs = TestClient(make_app(llm, args.budget)), []

    def attempt(visitor: dict) -> dict | RuntimeError:
        try:
            return run_visitor(http, visitor)
        except RuntimeError as refused:
            return refused

    with ThreadPoolExecutor(args.at_once) as pool:
        results = list(pool.map(attempt, VISITORS))
    for visitor, run in zip(VISITORS, results):
        if isinstance(run, RuntimeError):
            print(f"\nSTOPPED {run}")
            continue
        runs.append(run)
        show(visitor, run)
        if visitor["id"] == args.record:
            role = GUEST_ROLES[visitor["roleKey"]]
            EXAMPLE.write_text(json.dumps({
                "recordedAt": date.today().isoformat(),
                "question": {"roleKey": visitor["roleKey"], "roleLabel": role.label,
                             "prompt": find_exemplar(role.exemplar_id).prompt},
                "answers": run["answers"], "replies": run["replies"], "verdict": run["verdict"], "plan": run["plan"],
            }, indent=2) + "\n")
    if runs:
        costs = [cost_of(r) for r in runs]
        print(f"\n{len(runs)}/{len(VISITORS)} visitors, average ${sum(costs) / len(costs):.4f}, total ${sum(costs):.3f}, "
              f"slowest request {max(t for r in runs for _, t in r['times']):.1f}s")
    return runs


if __name__ == "__main__":
    main()
