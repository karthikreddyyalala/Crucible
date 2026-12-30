import random
import time
from typing import Callable, Protocol, TypeVar

from models.contracts import MemoryProfile, SessionRecord, SessionSummary
from models.guest import GuestDay, GuestTrial
from safety.guest_budget import day_for

T = TypeVar("T")


class VersionConflict(Exception):
    """Raised by a compare-and-swap write when the stored version has moved
    since it was read — another writer won the race.

    This is the conflict signal for optimistic locking: the store layer owns
    detecting the race (via a DynamoDB ConditionExpression in production, or
    an equivalent version check in the in-memory test/local-dev store) and
    raises this instead of silently overwriting. Callers that must survive a
    concurrent writer for the same key catch this and decide how to react —
    typically: re-read, recompute, retry, bounded.
    """


class MemoryStore(Protocol):
    """Persistence seam for cross-session memory.

    The whole product differentiator (memory that reshapes future sessions)
    depends on this surviving past a single browser, so it lives behind a
    swappable interface: InMemoryStore for tests/local, DynamoMemoryStore in
    production.
    """

    def get_memory(self, candidate_id: str) -> MemoryProfile | None: ...

    def get_memory_with_version(self, candidate_id: str) -> tuple[MemoryProfile | None, int]:
        """Like get_memory, but also returns the item's current version (0 if
        the item does not exist yet). Round-trip the version through
        put_memory_cas to perform a safe optimistic-locked read-modify-write.
        """
        ...

    def put_memory(self, profile: MemoryProfile) -> None:
        """Unconditional overwrite — fine for seeding/local-dev/one-shot
        callers, but NOT safe against a concurrent writer for the same
        candidate. The finalize route (which races real user traffic across
        two tabs / retried requests) must use put_memory_cas instead."""
        ...

    def put_memory_cas(self, profile: MemoryProfile, expected_version: int) -> None:
        """Compare-and-swap write: succeeds only if the stored version still
        equals expected_version (as returned by get_memory_with_version).
        Raises VersionConflict, performing no write, if it has moved."""
        ...

    # Per-session records power the dashboard's reviewable session history.
    # put_session's own index-upsert race (see DynamoMemoryStore) is handled
    # internally by each implementation — it never touches an LLM, so it is
    # cheap to retry entirely inside the store rather than pushing that onto
    # every caller.
    def put_session(self, record: SessionRecord) -> None: ...

    def list_sessions(self, candidate_id: str) -> list[SessionSummary]: ...

    def get_session(self, candidate_id: str, session_id: str) -> SessionRecord | None: ...

    # No-account trials. The day record (all spending) is compare-and-swap; a trial's own record is a
    # plain put because only the holder of its busy lease writes it.
    def get_guest_day(self) -> tuple[GuestDay | None, int]: ...

    def put_guest_day_cas(self, day: GuestDay, expected_version: int) -> None: ...

    def get_guest_trial(self, trial_id: str) -> GuestTrial | None: ...

    def put_guest_trial(self, trial_id: str, trial: GuestTrial) -> None: ...


_GUEST_DAY_ATTEMPTS = 8


def update_guest_day(store: MemoryStore, now: float, change: Callable[[GuestDay], T]) -> T:
    """Read today's record, change it, save it only if nobody else did meanwhile; otherwise start over
    from their version. Whatever `change` raises is raised before anything is saved."""
    for attempt in range(_GUEST_DAY_ATTEMPTS):
        stored, version = store.get_guest_day()
        day = day_for(stored, now)
        result = change(day)
        try:
            store.put_guest_day_cas(day, version)
            return result
        except VersionConflict:
            if attempt == _GUEST_DAY_ATTEMPTS - 1:
                raise
            time.sleep(random.uniform(0, 0.05 * (attempt + 1)))
    raise AssertionError("unreachable")
