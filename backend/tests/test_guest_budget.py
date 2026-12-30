import json
from pathlib import Path

import pytest

from llm.usage import CallUsage
from models.guest import GUEST_ROLES, GuestCharge, GuestDay
from models.loader import bank_for, find_exemplar, load_competency_map
from safety import guest_budget as b

NOW = 1_800_000_000.0
SONNET = "us.anthropic.claude-sonnet-4-6"


def used(usd, attempts=1):
    return [CallUsage(agent="a", model=SONNET, latency_s=1, attempts=attempts, success=True,
                      input_tokens=round(usd / 3 * 1e6))]


def charge(**kw):
    return GuestCharge(**{"visitor": "v", "role_key": "sde", "started_at": NOW, **kw})


def day(*charges):
    d = b.day_for(None, NOW)
    d.trials = {f"t{i}": c for i, c in enumerate(charges)}
    return d


def admit(d, tid="new", visitor="x", now=NOW, cap=3.0):
    return b.admit(d, tid, "sde", visitor, now, cap=cap, per_visitor=3)


def refused(code):
    return pytest.raises(b.GuestRefused, match=f"^{code}$")


def test_claim_charges_ceiling_then_settle_lowers_it():
    c = charge()
    b.claim(c, "reply", NOW)
    assert c.charged_usd == pytest.approx(0.14)
    b.settle(c, "reply", used(0.02))
    assert c.charged_usd == pytest.approx(0.022, abs=1e-5) and c.busy_step == ""


@pytest.mark.parametrize("usage", [None, used(0.02, attempts=2)])
def test_failed_or_retried_step_keeps_its_ceiling(usage):
    c = charge()
    b.claim(c, "reply", NOW)
    b.settle(c, "reply", usage)
    assert c.charged_usd == pytest.approx(0.14) and c.busy_step == ""


def test_step_that_never_ran_is_refunded():
    c = charge()
    b.claim(c, "reply", NOW)
    b.settle(c, "reply", [])
    assert c.charged_usd == pytest.approx(0)


def test_second_claim_is_busy_until_the_lease_ends():
    c = charge()
    b.claim(c, "reply", NOW)
    with refused("busy"):
        b.claim(c, "reply", NOW + 64)
    b.claim(c, "reply", NOW + 66)
    assert c.charged_usd == pytest.approx(0.28)


def test_claim_never_passes_the_reserve():
    c = charge(charged_usd=0.45)
    with refused("trial_spent"):
        b.claim(c, "plan", NOW)
    assert c.charged_usd == 0.45 and c.busy_step == ""


def test_answers_stop_at_ten_minutes():
    with refused("expired"):
        b.claim(charge(), "reply", NOW + 601)
    b.claim(charge(), "verdict", NOW + 601)
    with refused("expired"):
        b.claim(charge(), "verdict", NOW + 721)


def test_admit_needs_the_whole_reserve():
    with refused("daily_limit"):
        admit(day(charge(charged_usd=2.51, done=True)))
    assert admit(day(charge(charged_usd=2.50, done=True))).visitor == "x"
    with refused("unavailable"):
        admit(day(), cap=0)


def test_full_now_is_not_daily_limit():
    d = day(*[charge(visitor=str(i), charged_usd=0.03) for i in range(6)])
    with refused("full_now"):
        admit(d)
    assert admit(d, now=NOW + 721)


def test_live_trials_count_as_the_reserve_and_finished_ones_as_charged():
    d = day(charge(charged_usd=0.1), charge(charged_usd=0.1, done=True), charge(charged_usd=0.1, started_at=NOW - 721))
    assert b.committed_usd(d, NOW) == pytest.approx(0.7)


def test_running_trial_can_finish_when_the_day_is_full():
    d = day(charge(charged_usd=2.9, done=True), charge())
    b.claim(d.trials["t1"], "plan", NOW)


def test_visitor_limit():
    d = day(*[charge(visitor="x", done=True) for _ in range(3)])
    with refused("visitor_limit"):
        admit(d)
    assert admit(d, tid="t0") is d.trials["t0"]  # their running trial, not a new one
    unknown = day(*[charge(visitor="", done=True) for _ in range(5)])
    assert admit(unknown, visitor="")


def test_new_day_starts_clean():
    d = day(charge(started_at=NOW - 800), charge(started_at=NOW - 60))
    d.date = "2020-01-01"
    fresh = b.day_for(d, NOW)
    assert fresh.date != d.date and fresh.salt != d.salt and list(fresh.trials) == ["t1"]
    assert b.day_for(fresh, NOW) is fresh


def test_visitor_hash_hides_the_address():
    d1, d2 = day(), day()
    h = b.visitor_hash(d1, "203.0.113.9")
    assert h and "203" not in h and h != b.visitor_hash(d2, "203.0.113.9") != ""
    assert b.visitor_hash(d1, "2001:db8:1:2::1") == b.visitor_hash(d1, "2001:db8:1:2:ffff::9")
    assert b.visitor_hash(d1, "2001:db8:1:2::1") != b.visitor_hash(d1, "2001:db8:1:3::1")
    assert [b.visitor_hash(d1, h) for h in (None, "", "0.0.0.0", "testclient")] == [""] * 4


def test_reserve_covers_every_step():
    c = b.CEILING_USD
    assert 2 * c["reply"] + c["verdict"] + c["plan"] <= b.RESERVE_USD + 1e-9


@pytest.mark.parametrize("role", GUEST_ROLES)
def test_ceilings_cover_the_prompts(role):
    """Fails when a prompt or bank grows past what the ceilings assume (3 characters a token)."""
    prompt = lambda n: len((Path(b.__file__).parent.parent / "prompts" / f"{n}.md").read_text())
    notes = len(find_exemplar(GUEST_ROLES[role].exemplar_id).model_dump_json()) + 1500
    keys = ("id", "type", "competency", "difficulty", "levels", "signal", "prompt", "asked")
    bank = len(json.dumps([{k: getattr(q, k) for k in keys} for q in bank_for(role, mode="behavioral", level="mid")], indent=2))
    comp = len(load_competency_map(role).model_dump_json(by_alias=True, indent=2))
    trusted = {"reply": prompt("interviewer") + notes, "verdict": prompt("evaluator") + notes,
               "plan": prompt("planner") + bank + comp + 1800}
    visitor_bytes = {"reply": 6000, "verdict": 9000, "plan": 0}  # worst case: one token a byte
    for step, ceiling in b.CEILING_USD.items():
        worst = ((trusted[step] / 3 + visitor_bytes[step]) * 3 + b.MAX_TOKENS[step] * 15) / 1e6
        assert worst * b.TRIES * b.MARGIN <= ceiling, step


def test_settling_twice_refunds_once():
    # A lost database reply makes the settle write run again on its own result.
    c = charge()
    b.claim(c, "reply", NOW)
    b.settle(c, "reply", used(0.02))
    b.settle(c, "reply", used(0.02))
    assert c.charged_usd == pytest.approx(0.022, abs=1e-5)


def test_a_request_from_before_midnight_keeps_the_new_day():
    today = day(charge(done=True, charged_usd=0.05))
    assert b.day_for(today, NOW - 86_400) is today
