"""Spending and time rules for no-account trials. Pure functions over one day's record.

A step's worst-case cost is charged before it runs and lowered to the real cost after, so a crash
can only over-count. A trial starts only if its whole worst case still fits under the daily cap.
"""
import hashlib
import ipaddress
import secrets
from datetime import datetime, timezone

from llm.usage import CallUsage
from models.guest import GuestCharge, GuestDay, Step

RESERVE_USD = 0.50  # one trial's worst case: two replies, a verdict and a plan
CEILING_USD: dict[Step, float] = {"reply": 0.14, "verdict": 0.12, "plan": 0.10}
MAX_TOKENS: dict[Step, int] = {"reply": 1000, "verdict": 1000, "plan": 1500}
TRIES = 2
MARGIN = 1.10  # Bedrock may charge more than list price
REPLY_LIMIT_S = 600  # answers are accepted for 10 minutes after the first one
TRIAL_LIMIT_S = 720  # the verdict and plan for them get 2 more, then the spot is free
LEASE_S = 65  # Lambda stops at 60, so a step busy for longer has crashed


class GuestRefused(Exception):
    """str() is the code the browser gets: daily_limit, full_now, visitor_limit, busy, expired,
    trial_spent or unavailable."""


def _live(charge: GuestCharge, now: float) -> bool:
    return not charge.done and now - charge.started_at <= TRIAL_LIMIT_S


def day_for(day: GuestDay | None, now: float) -> GuestDay:
    """Today's record. A new UTC day starts empty, except for trials still running."""
    today = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    if day and day.date >= today:  # later: this request began just before midnight
        return day
    running = {k: c for k, c in day.trials.items() if _live(c, now)} if day else {}
    return GuestDay(date=today, salt=secrets.token_hex(16), trials=running)


def committed_usd(day: GuestDay, now: float) -> float:
    return sum(max(c.charged_usd, RESERVE_USD) if _live(c, now) else c.charged_usd for c in day.trials.values())


def visitor_hash(day: GuestDay, host: str | None) -> str:
    """The address, scrambled differently every day (not secret from anyone who can read the salt). "" when unknown: only the daily cap applies."""
    try:
        ip = ipaddress.ip_address(host or "")
    except ValueError:
        return ""
    if ip.is_unspecified:
        return ""
    # One IPv6 household or phone holds a whole /64.
    group = ipaddress.ip_network(f"{ip}/64", strict=False).network_address if ip.version == 6 else ip
    return hashlib.sha256(f"{day.salt}{group}".encode()).hexdigest()[:16]


def check_open(day: GuestDay, visitor: str, now: float, *, cap: float, per_visitor: int) -> None:
    """Raise GuestRefused if this visitor can't start a trial right now."""
    if cap <= 0:
        raise GuestRefused("unavailable")
    if visitor and sum(c.visitor == visitor for c in day.trials.values()) >= per_visitor:
        raise GuestRefused("visitor_limit")
    room = cap - RESERVE_USD + 1e-9
    if sum(c.charged_usd for c in day.trials.values()) > room:
        raise GuestRefused("daily_limit")
    if committed_usd(day, now) > room:  # held by trials in progress, not spent
        raise GuestRefused("full_now")


def admit(day: GuestDay, trial_id: str, role_key: str, visitor: str, now: float, *,
          cap: float, per_visitor: int) -> GuestCharge:
    if trial_id not in day.trials:
        check_open(day, visitor, now, cap=cap, per_visitor=per_visitor)
        day.trials[trial_id] = GuestCharge(visitor=visitor, role_key=role_key, started_at=now)
    return day.trials[trial_id]


def claim(charge: GuestCharge, step: Step, now: float) -> None:
    """Charge the step's ceiling and mark the trial busy. Never looks at the daily cap: the trial's
    whole worst case was set aside when it started, so a running trial can always finish."""
    if now - charge.started_at > (REPLY_LIMIT_S if step == "reply" else TRIAL_LIMIT_S):
        raise GuestRefused("expired")
    if charge.busy_step and now - charge.busy_since < LEASE_S:
        raise GuestRefused("busy")
    if charge.charged_usd + CEILING_USD[step] > RESERVE_USD + 1e-9:
        raise GuestRefused("trial_spent")
    charge.charged_usd += CEILING_USD[step]
    charge.busy_step, charge.busy_since = step, now


def settle(charge: GuestCharge, step: Step, usage: list[CallUsage] | None) -> None:
    """Lower the ceiling to the real cost. [] means nothing ran. None (the step failed) or a retried
    call keeps the ceiling, because a try that timed out is billed but reports no tokens. Runs once per claim: if the save's reply is lost, it is replayed on
    its own result and must not refund again."""
    if charge.busy_step != step:
        return
    charge.busy_step = ""
    if usage is None or any(u.attempts > 1 or not u.success for u in usage):
        return
    charge.charged_usd += sum(u.cost_usd for u in usage) * MARGIN - CEILING_USD[step]
