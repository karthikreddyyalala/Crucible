"""The no-account trial: one bank question, the real agents, server-held state and a daily budget."""
from functools import lru_cache
from pathlib import Path

from agents.interviewer import plain_dashes
from agents.planner import PlannerAgent
from config.settings import Settings
from graph.session_start import keep_known_exemplars
from models.company_style import find_style
from models.contracts import (
    AnswerEvaluation, IntakeProfile, MemoryProfile, QuestionPlan, RecurringWeakness, TrendPoint,
)
from models.guest import GUEST_ROLES
from models.loader import bank_for, load_competency_map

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


@lru_cache(maxsize=None)
def load_baseline(role_key: str) -> QuestionPlan:
    """The same Planner's plan with no memory, made once by evals/guest_plan_check.py --save."""
    return QuestionPlan.model_validate_json((_BASELINES / f"baseline_{role_key}.json").read_text())
