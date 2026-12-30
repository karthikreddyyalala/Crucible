from concurrent.futures import ThreadPoolExecutor

import pytest

from models.contracts import MemoryProfile, PlannedQuestion, QuestionPlan
from models.guest import GuestCharge, GuestDay, GuestPlan, GuestReply, GuestTrial, GuestTurn, TraceStep
from safety.guest_budget import GuestRefused, admit
from store.base import VersionConflict, update_guest_day
from store.in_memory import InMemoryStore
from tests.test_store import _dynamo_store

NOW = 1_800_000_000.0
STORES = pytest.mark.parametrize("make", [InMemoryStore, _dynamo_store])


def _charge(**kw):
    return GuestCharge(**{"visitor": "0123456789abcdef", "role_key": "ai_engineer", "started_at": NOW, **kw})


@STORES
def test_guest_day_round_trip_and_conflict(make):
    store = make()
    assert store.get_guest_day() == (None, 0)
    d = GuestDay(date="2026-12-30", salt="s", trials={"t": _charge(charged_usd=0.022)})
    store.put_guest_day_cas(d, 0)
    assert store.get_guest_day() == (d, 1)
    with pytest.raises(VersionConflict):
        store.put_guest_day_cas(d, 0)
    store.put_guest_day_cas(d, 1)
    assert store.get_guest_day()[1] == 2


@STORES
def test_guest_trial_round_trip(make):
    store = make()
    assert store.get_guest_trial("t") is None
    trial = GuestTrial(turns=[GuestTurn(text="hi", reply=GuestReply(say="why?", needs_reply=True), probed=True)])
    store.put_guest_trial("t", trial)
    assert store.get_guest_trial("t") == trial


@STORES
def test_a_loaded_record_is_a_copy(make):
    """Changing what was read must not change the store until it is written."""
    store = make()
    store.put_guest_day_cas(GuestDay(date="d", salt="s"), 0)
    store.get_guest_day()[0].trials["x"] = _charge()
    assert store.get_guest_day()[0].trials == {}


def test_dynamo_keys_reads_and_expiry():
    store = _dynamo_store()
    store.put_guest_day_cas(GuestDay(date="d", salt="s"), 0)
    store.put_guest_trial("abc", GuestTrial())
    store.put_memory(MemoryProfile(candidate_id="c", recurring_weaknesses=[], improvement_trend=[], strong_areas=[]))
    items = store._table.items
    assert set(items) == {"guest#day", "guest#trial#abc", "c"}
    assert isinstance(items["guest#day"]["expiresAt"], int) and "expiresAt" not in items["c"]
    assert items["guest#day"]["expiresAt"] - items["guest#trial#abc"]["expiresAt"] == pytest.approx(86400, abs=5)
    store._table.reads.clear()
    store.get_guest_day(), store.get_guest_trial("abc")
    assert store._table.reads == [True, True]


def test_update_retries_after_a_conflict():
    class Racy(InMemoryStore):
        raced = False

        def put_guest_day_cas(self, day, expected_version):
            if not self.raced:
                self.raced = True
                other, v = self.get_guest_day()
                other = other or GuestDay(date=day.date, salt="other")
                other.trials["first"] = _charge()
                super().put_guest_day_cas(other, v)
            super().put_guest_day_cas(day, expected_version)

    store = Racy()
    update_guest_day(store, NOW, lambda d: d.trials.__setitem__("second", _charge()))
    assert set(store.get_guest_day()[0].trials) == {"first", "second"}


def test_update_gives_up_loudly():
    class Always(InMemoryStore):
        def put_guest_day_cas(self, day, expected_version):
            raise VersionConflict("x")

    with pytest.raises(VersionConflict):
        update_guest_day(Always(), NOW, lambda d: None)


def test_twenty_at_once_cannot_pass_the_cap():
    store = InMemoryStore()

    def one(i):
        try:
            update_guest_day(store, NOW, lambda d: admit(d, f"t{i}", "sde", str(i), NOW, cap=1.0, per_visitor=3))
            return True
        except (GuestRefused, VersionConflict):
            return False

    with ThreadPoolExecutor(20) as pool:
        assert sum(pool.map(one, range(20))) == 2
    assert len(store.get_guest_day()[0].trials) == 2


def test_a_full_day_fits():
    d = GuestDay(date="2026-12-30", salt="s" * 32, trials={
        f"00000000-0000-4000-8000-{i:012d}": _charge(charged_usd=0.123456789012, busy_step="verdict", busy_since=NOW)
        for i in range(200)})
    assert len(d.model_dump_json(by_alias=True).encode()) < 100_000
    plan = QuestionPlan(session_id="guest", questions=[
        PlannedQuestion(id="q1", type="behavioral", prompt="x" * 300, target_difficulty=3, weighted_from_weakness=True)] * 5)
    step = TraceStep(agent="Interviewer", source="model", note="Pushed back on the answer", model="m" * 40)
    trial = GuestTrial(
        turns=[GuestTurn(text="\U0001f600" * 750, reply=GuestReply(say="s" * 600, needs_reply=True, trace=[step]))] * 3,
        plan=GuestPlan(changed=True, before=plan, after=plan, trace=[step]))
    assert len(trial.model_dump_json(by_alias=True).encode()) < 40_000
