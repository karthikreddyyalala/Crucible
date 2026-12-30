import json
import re

import pytest

from config.settings import Settings
from models.contracts import AnswerEvaluation, MemoryProfile, QuestionPlan, RecurringWeakness
from models.guest import GUEST_ROLES
from models.loader import bank_for, find_exemplar
from routes.guest import first_memory, guest_plan, guest_planner, load_baseline, same_questions

PROMPTS = {
    "sde": "Tell me about a time you fixed a problem nobody had asked you to fix.",
    "ai_engineer": "Tell me about a time a model's results looked too good to be true.",
}


class FakeLLM:
    def __init__(self, questions=None):
        self.calls = []
        self.questions = questions or [
            {"id": "x9", "type": "behavioral", "prompt": "Tell me — why?", "targetDifficulty": 3,
             "weightedFromWeakness": False, "exemplarId": "made-up"},
            {"id": "x9", "type": "behavioral", "prompt": "And then?", "targetDifficulty": 3,
             "weightedFromWeakness": True, "exemplarId": "sde-beh-initiative-1"},
        ]

    def structured(self, **kw):
        self.calls.append(kw)
        return kw["schema"].model_validate({"sessionId": "guest", "questions": self.questions})


def evaluation(tags, scores):
    return AnswerEvaluation(question_id="q", transcript="t", rubric_scores=scores, weakness_tags=tags,
                            follow_up_count=1, would_survive_real_interview=False, survival_reasoning="r")


def memory(*tags):
    return MemoryProfile(candidate_id="guest", improvement_trend=[], strong_areas=[],
                         recurring_weaknesses=[RecurringWeakness(tag=t, frequency=1, last_seen="2026-12-30") for t in tags])


@pytest.mark.parametrize("role", GUEST_ROLES)
def test_guest_questions_are_real_bank_questions(role):
    ex = find_exemplar(GUEST_ROLES[role].exemplar_id)
    assert ex.type == "behavioral" and "mid" in ex.levels
    assert ex.prompt == PROMPTS[role]
    assert ex.id in {q.id for q in bank_for(role, mode="behavioral", level="mid")}


def test_first_memory_counts_in_code():
    m = first_memory(evaluation(["vague-impact", "vague-impact", "no-ownership"], {"structure": 4, "impact": 1.5}), "2026-12-30")
    assert [(w.tag, w.frequency, w.last_seen) for w in m.recurring_weaknesses] == [
        ("vague-impact", 1, "2026-12-30"), ("no-ownership", 1, "2026-12-30")]
    assert m.improvement_trend[0].avg_score == 2.75
    assert m.strong_areas == ["structure"]
    assert first_memory(evaluation([], {}), "2026-12-30").improvement_trend == []


@pytest.mark.parametrize("role", GUEST_ROLES)
def test_plans_differ_only_by_memory(role):
    llm = FakeLLM()
    planner = guest_planner(llm, Settings(_env_file=None))
    guest_plan(planner, role, memory())
    guest_plan(planner, role, memory("vague-impact"))
    a, b = (re.sub(r"MemoryProfile:\n.*?\n\nCompetencyMap", "", c["user"], flags=re.S) for c in llm.calls)
    assert a == b and llm.calls[0]["user"] != llm.calls[1]["user"]
    assert GUEST_ROLES[role].exemplar_id not in a
    assert "sessionId: guest" in a and "mode: behavioral" in a and "level: mid" in a


def test_guest_planner_matches_session_start():
    s = Settings(_env_file=None, planner_model="p-model", planner_temperature=0.2)
    llm = FakeLLM()
    guest_plan(guest_planner(llm, s), "sde", memory())
    assert (llm.calls[0]["model"], llm.calls[0]["temperature"]) == ("p-model", 0.2)


@pytest.mark.parametrize("role", GUEST_ROLES)
def test_baselines_are_valid(role):
    plan = load_baseline(role)
    offered = {q.id for q in bank_for(role, mode="behavioral", level="mid")} - {GUEST_ROLES[role].exemplar_id}
    assert len(plan.questions) == 5 and not any(q.weighted_from_weakness for q in plan.questions)
    assert {q.exemplar_id for q in plan.questions} <= offered


def test_rewording_is_not_a_new_question():
    before = load_baseline("sde")
    reworded = before.model_copy(update={"questions": [
        q.model_copy(update={"prompt": f"So, {q.prompt}"}) for q in reversed(before.questions)]})
    assert same_questions(before, reworded)
    assert not same_questions(before, load_baseline("ai_engineer"))


def test_plan_ids_are_cleaned():
    plan = guest_plan(guest_planner(FakeLLM(), Settings(_env_file=None)), "sde", memory())
    assert [q.id for q in plan.questions] == ["q1", "q2"]
    # Invented, and the question they just answered: neither was offered.
    assert [q.exemplar_id for q in plan.questions] == [None, None]
    assert plan.questions[0].prompt == "Tell me, why?"
