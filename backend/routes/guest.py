"""The no-account trial: one bank question, the real agents, server-held state and a daily budget."""
import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal, TypeVar
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from agents.evaluator import EvaluatorAgent
from agents.interviewer import InterviewerAgent, plain_dashes
from agents.planner import PlannerAgent
from config.settings import Settings
from graph.session_start import keep_known_exemplars
from llm.client import direct_model_id
from llm.usage import CallUsage, price_for_model
from models.company_style import find_style
from models.contracts import (
    AnswerEvaluation, IntakeProfile, MemoryProfile, PlannedQuestion, QuestionPlan, RecurringWeakness, TrendPoint,
)
from models.guest import (
    GUEST_ROLES, GuestCharge, GuestDay, GuestInfo, GuestPlan, GuestQuestion, GuestReply, GuestTrial, GuestTurn,
    GuestVerdict, Step, TraceStep,
)
from models.loader import bank_for, find_exemplar, load_competency_map
from safety.guest_budget import (
    MAX_TOKENS, REPLY_LIMIT_S, TRIES, GuestRefused, admit, check_open, claim, day_for, settle, visitor_hash,
)
from safety.moderation import moderate
from store.base import MemoryStore, VersionConflict, update_guest_day

logger = logging.getLogger("crucible")
T = TypeVar("T")

MAX_CHARS, MAX_BYTES = 1500, 3000  # bytes too: the ceilings assume at most one token a byte
MAX_INTERVIEWER_CALLS = 2
CLOSING_LINE = "Okay, that's what I needed. Give me a moment to go over it."

_BASELINES = Path(__file__).resolve().parent.parent / "data" / "guest"


def first_memory(evaluation: AnswerEvaluation, today: str) -> MemoryProfile:
    """What one answer leaves behind. Counting to one needs no model."""
    scores = evaluation.rubric_scores
    return MemoryProfile(
        candidate_id="guest",
        recurring_weaknesses=[RecurringWeakness(tag=t, frequency=1, last_seen=today)
                              for t in dict.fromkeys(evaluation.weakness_tags)],
        improvement_trend=[TrendPoint(session_date=today, avg_score=round(sum(scores.values()) / len(scores), 2))]
        if scores else [],
        strong_areas=[k for k, v in scores.items() if v >= 4],
    )


def guest_planner(llm, settings: Settings) -> PlannerAgent:
    """The Planner as a real session builds it, so the comparison shows production behavior."""
    return PlannerAgent(llm=llm, model=settings.planner_model, temperature=settings.planner_temperature)


def guest_plan(planner: PlannerAgent, role_key: str, memory: MemoryProfile,
               usage_sink: list | None = None) -> QuestionPlan:
    """The next interview's questions. Everything but memory is fixed, the bank order too, so any
    difference between two plans comes from memory."""
    role = GUEST_ROLES[role_key]
    bank = [q for q in bank_for(role_key, mode="behavioral", level="mid") if q.id != role.exemplar_id]
    plan = planner.run(
        session_id="guest",
        profile=IntakeProfile(candidate_skills=[], years_experience=3, project_highlights=[],
                              target_role=role.label, jd_requirements=[], resume_to_jd_gaps=[]),
        memory=memory, competency_map=load_competency_map(role_key), mode="behavioral", level="mid",
        usage_sink=usage_sink, bank=bank, company_style=find_style("general"),
    )
    plan = keep_known_exemplars(plan, bank)
    return plan.model_copy(update={"questions": [
        q.model_copy(update={"id": f"q{i}", "prompt": plain_dashes(q.prompt)})
        for i, q in enumerate(plan.questions, 1)]})


def same_questions(a: QuestionPlan, b: QuestionPlan) -> bool:
    """Order and wording aside: a bank question asked in other words is still the same question."""
    def keys(plan: QuestionPlan) -> set[str]:
        return {q.exemplar_id or q.prompt for q in plan.questions}
    return keys(a) == keys(b)


@lru_cache(maxsize=None)
def load_baseline(role_key: str) -> QuestionPlan:
    """The same Planner's plan with no memory, made once by evals/guest_plan_check.py --save."""
    return QuestionPlan.model_validate_json((_BASELINES / f"baseline_{role_key}.json").read_text())


class _Body(BaseModel):
    # Anything else the browser sends (a question, a transcript) is refused, not ignored.
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")
    trial_id: UUID


class ReplyRequest(_Body):
    role_key: Literal["sde", "ai_engineer"]
    turn: int = Field(ge=1, le=MAX_INTERVIEWER_CALLS + 1)
    text: str


_ERRORS: dict[str, tuple[int, str]] = {
    "expired": (404, "This trial timed out."),
    "busy": (409, "Still working on that step."),
    "out_of_order": (409, "That step isn't next."),
    "conduct": (422, "Let's keep it professional."),
    "invalid": (422, "Answers need some text, up to 1,500 characters."),
    "daily_limit": (429, "Live trials are used up for today."),
    "full_now": (429, "All live spots are taken right now. Try again in a few minutes."),
    "visitor_limit": (429, "You've used today's 3 trials."),
    "trial_spent": (429, "This trial has used its budget."),
    "failed": (503, "Marcus hit a snag."),
    "unavailable": (503, "Live trials are closed right now."),
}


def _error(code: str) -> HTTPException:
    status, message = _ERRORS[code]
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _now() -> float:
    return time.time()


class _BoundedLLM:
    """The shared client, with the tries and output limits the step ceilings are priced for."""

    _STEP: dict[str, Step] = {"interviewer": "reply", "evaluator": "verdict", "planner": "plan"}

    def __init__(self, llm) -> None:
        self._llm = llm

    def structured(self, *, agent: str, **kwargs):
        kwargs |= {"max_retries": TRIES - 1, "max_tokens": MAX_TOKENS[self._STEP[agent]]}
        return self._llm.structured(agent=agent, **kwargs)


def _model_step(agent: str, note: str, usage: list[CallUsage]) -> TraceStep:
    u = usage[-1]
    return TraceStep(agent=agent, source="model", note=note, model=direct_model_id(u.model), latency_s=u.latency_s,
                     input_tokens=u.input_tokens, output_tokens=u.output_tokens, cost_usd=u.cost_usd)


def build_guest_router(*, llm, settings: Settings, store: MemoryStore) -> APIRouter:
    """Public on purpose: no current_sub. The server owns the question and the conversation; the browser
    only names a trial and sends the visitor's own words."""
    router = APIRouter(prefix="/api/guest")
    bounded = _BoundedLLM(llm)
    interviewer = InterviewerAgent(llm=bounded, model=settings.interviewer_model,
                                   temperature=settings.interviewer_temperature)
    evaluator = EvaluatorAgent(llm=bounded, model=settings.evaluator_model, temperature=settings.evaluator_temperature)
    planner = guest_planner(bounded, settings)
    limits = {"cap": settings.guest_daily_usd, "per_visitor": settings.guest_trials_per_visitor}
    try:
        for model in (settings.interviewer_model, settings.evaluator_model, settings.planner_model):
            price_for_model(model)
    except ValueError:  # spend can't be counted, so it can't be capped
        limits["cap"] = 0

    def update(change: Callable[[GuestDay], T]) -> T:
        try:
            return update_guest_day(store, _now(), change)
        except GuestRefused as refused:
            raise _error(str(refused)) from None
        except VersionConflict:
            raise _error("busy") from None
        except Exception:
            logger.exception("Guest budget record unavailable")
            raise _error("unavailable") from None

    def load(trial_id: str) -> GuestTrial:
        try:
            return store.get_guest_trial(trial_id) or GuestTrial()
        except Exception:
            logger.exception("Guest trial record unavailable")
            raise _error("unavailable") from None

    def charge_of(day: GuestDay, trial_id: str) -> GuestCharge:
        if trial_id not in day.trials:
            raise GuestRefused("expired")
        return day.trials[trial_id]

    def finish(trial_id: str, step: Step, usage: list[CallUsage] | None, done: bool = False) -> None:
        def change(day: GuestDay) -> None:
            if charge := day.trials.get(trial_id):  # gone only if the day rolled over after it expired
                settle(charge, step, usage)
                charge.done = charge.done or done
        try:
            update(change)
        except HTTPException:
            pass  # the ceiling stays charged and the lease runs out: over-counted, never under

    def paid(step: Step, trial_id: str, stored: Callable[[GuestTrial], T | None],
             run: Callable[[GuestTrial, str, list[CallUsage]], T],
             start: Callable[[GuestDay], GuestCharge] | None = None) -> T:
        """Charge, run, save, settle. Whatever `stored` finds is returned without paying again."""
        def begin(day: GuestDay) -> str:
            charge = start(day) if start else charge_of(day, trial_id)
            claim(charge, step, _now())
            return charge.role_key

        role_key = update(begin)
        usage: list[CallUsage] = []
        try:
            trial = store.get_guest_trial(trial_id) or GuestTrial()
            if (already := stored(trial)) is not None:  # finished while this request was on its way
                finish(trial_id, step, [])
                return already
            result = run(trial, role_key, usage)
            store.put_guest_trial(trial_id, trial)
        except Exception:
            logger.exception("Guest %s step failed", step)
            finish(trial_id, step, None)
            raise _error("failed") from None
        finish(trial_id, step, usage, done=step == "plan")
        return result

    def question(role_key: str) -> PlannedQuestion:
        ex = find_exemplar(GUEST_ROLES[role_key].exemplar_id)
        return PlannedQuestion(id="q1", type="behavioral", prompt=ex.prompt, target_difficulty=ex.difficulty,
                               weighted_from_weakness=False, exemplar_id=ex.id)

    def thread(q: PlannedQuestion, turns: list[GuestTurn], latest: str = "") -> str:
        lines = [f"Q: {q.prompt}"]
        for t in turns:
            lines.append(f"A: {t.text}")
            if t.reply.needs_reply:
                lines.append(f"Q: {' '.join(t.reply.say.split())}")
        return "\n".join(lines + ([f"A: {latest}"] if latest else []))

    @router.get("")
    def info(request: Request) -> GuestInfo:
        reason = ""
        try:
            now = _now()
            day = day_for(store.get_guest_day()[0], now)
            check_open(day, visitor_hash(day, request.client.host if request.client else None), now, **limits)
        except GuestRefused as refused:
            reason = str(refused)
        except Exception:
            logger.exception("Guest budget record unavailable")
            reason = "unavailable"
        return GuestInfo(open=not reason, reason=reason, minutes=REPLY_LIMIT_S // 60, questions=[
            GuestQuestion(role_key=k, role_label=r.label, prompt=find_exemplar(r.exemplar_id).prompt)
            for k, r in GUEST_ROLES.items()])

    @router.post("/reply")
    def reply(req: ReplyRequest, request: Request) -> GuestReply:
        text = " ".join(req.text.split())  # one line, so it can't forge a "Q:" or "A:" line of its own
        if not text or len(req.text) > MAX_CHARS or len(req.text.encode()) > MAX_BYTES:
            raise _error("invalid")
        if moderate(text).kind != "ok":
            raise _error("conduct")
        trial_id = str(req.trial_id)

        def stored(trial: GuestTrial) -> GuestReply | None:
            return trial.turns[req.turn - 1].reply if len(trial.turns) >= req.turn else None

        trial = load(trial_id)
        if (already := stored(trial)) is not None:
            return already
        if req.turn > 1 and not trial.turns:
            raise _error("expired")
        if req.turn != len(trial.turns) + 1 or (trial.turns and not trial.turns[-1].reply.needs_reply):
            raise _error("out_of_order")

        if any(t.probed for t in trial.turns) or len(trial.turns) >= MAX_INTERVIEWER_CALLS:
            def still_open(day: GuestDay) -> None:
                if _now() - charge_of(day, trial_id).started_at > REPLY_LIMIT_S:
                    raise GuestRefused("expired")
            update(still_open)
            closing = GuestReply(say=CLOSING_LINE, needs_reply=False)
            trial.turns.append(GuestTurn(text=text, reply=closing))
            try:
                store.put_guest_trial(trial_id, trial)
            except Exception:
                logger.exception("Guest trial record unavailable")
                raise _error("failed") from None
            return closing

        def ask(trial: GuestTrial, role_key: str, usage: list[CallUsage]) -> GuestReply:
            q = question(role_key)
            decision = interviewer.run_turn(
                question=q, candidate_answer=thread(q, trial.turns, text), follow_up_count=0, is_last_question=True,
                mode="behavioral", level="mid", usage_sink=usage, exemplar=find_exemplar(q.exemplar_id))
            say = (decision.say or decision.follow_up_prompt or "").strip()
            waits = decision.action in ("follow_up", "clarify") and bool(say)
            note = ("Nothing left to probe" if not waits else "Pushed back on the answer"
                    if decision.action == "follow_up" else "Answered your question")
            out = GuestReply(say=say if waits else CLOSING_LINE, needs_reply=waits,
                             trace=[_model_step("Interviewer", note, usage)])
            trial.turns.append(GuestTurn(text=text, reply=out, probed=waits and decision.action == "follow_up"))
            return out

        def begin(day: GuestDay) -> GuestCharge:
            if req.turn > 1:
                return charge_of(day, trial_id)
            host = request.client.host if request.client else None  # the gateway's word, never a header
            return admit(day, trial_id, req.role_key, visitor_hash(day, host), _now(), **limits)

        return paid("reply", trial_id, stored, ask, begin)

    @router.post("/verdict")
    def verdict(req: _Body) -> GuestVerdict:
        trial_id = str(req.trial_id)
        trial = load(trial_id)
        if trial.verdict:
            return trial.verdict
        if not trial.turns:
            raise _error("expired")
        if trial.turns[-1].reply.needs_reply:
            raise _error("out_of_order")

        def judge(trial: GuestTrial, role_key: str, usage: list[CallUsage]) -> GuestVerdict:
            q = question(role_key)
            ev = evaluator.run(question=q, transcript=thread(q, trial.turns),
                               follow_up_count=sum(t.probed for t in trial.turns), usage_sink=usage,
                               exemplar=find_exemplar(q.exemplar_id))
            ev = ev.model_copy(update={"transcript": "", "question_id": q.id,
                                       "follow_up_count": sum(t.probed for t in trial.turns)})
            memory = first_memory(ev, datetime.fromtimestamp(_now(), timezone.utc).date().isoformat())
            tags = ", ".join(w.tag.replace("-", " ").capitalize() for w in memory.recurring_weaknesses)
            trial.verdict = GuestVerdict(evaluation=ev, remembered=memory, trace=[
                _model_step("Evaluator", "Would survive" if ev.would_survive_real_interview else "Would not survive",
                            usage),
                TraceStep(agent="Memory", source="code", note=f"Remembered: {tags}" if tags else "Nothing to remember"),
            ])
            return trial.verdict

        return paid("verdict", trial_id, lambda t: t.verdict, judge)

    @router.post("/plan")
    def plan(req: _Body) -> GuestPlan:
        trial_id = str(req.trial_id)
        trial = load(trial_id)
        if trial.plan:
            return trial.plan
        if not trial.turns:
            raise _error("expired")
        if not trial.verdict:
            raise _error("out_of_order")

        def replan(trial: GuestTrial, role_key: str, usage: list[CallUsage]) -> GuestPlan:
            before, memory = load_baseline(role_key), trial.verdict.remembered
            if memory.recurring_weaknesses:
                after = guest_plan(planner, role_key, memory, usage)
                marked = sum(q.weighted_from_weakness for q in after.questions)
                step = _model_step(
                    "Planner", f"{marked} of {len(after.questions)} questions aimed at a weak spot", usage)
            else:
                after = before
                step = TraceStep(agent="Planner", source="code", note="Didn't run: nothing to carry over")
            trial.plan = GuestPlan(changed=not same_questions(before, after),
                                   before=before, after=after, trace=[step])
            return trial.plan

        return paid("plan", trial_id, lambda t: t.plan, replan)

    return router
