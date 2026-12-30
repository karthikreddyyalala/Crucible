"""The no-account trial: one real question, answered by the real agents. Stored state and API shapes."""
from dataclasses import dataclass
from typing import Literal

from pydantic import Field

from models.contracts import AnswerEvaluation, MemoryProfile, QuestionPlan, _Base


@dataclass(frozen=True)
class GuestRole:
    label: str
    exemplar_id: str


# One bank question per role, both answerable from memory by someone who came to look, not prepare.
GUEST_ROLES: dict[str, GuestRole] = {
    "sde": GuestRole("Software Engineer", "sde-beh-initiative-1"),
    "ai_engineer": GuestRole("AI Engineer", "aie-beh-too-good-1"),
}


Step = Literal["reply", "verdict", "plan"]


class GuestQuestion(_Base):
    role_key: str
    role_label: str
    prompt: str


class GuestInfo(_Base):
    open: bool
    reason: Literal["", "daily_limit", "full_now", "visitor_limit", "unavailable"]
    minutes: int
    questions: list[GuestQuestion]


class TraceStep(_Base):
    """One line of "How it decided": which agent ran, and on what."""
    agent: str
    source: Literal["model", "code"]
    note: str
    model: str = ""
    latency_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class GuestReply(_Base):
    say: str
    needs_reply: bool
    trace: list[TraceStep] = []


class GuestVerdict(_Base):
    evaluation: AnswerEvaluation  # transcript stays "": the browser already has the conversation
    remembered: MemoryProfile
    trace: list[TraceStep]


class GuestPlan(_Base):
    changed: bool  # the questions themselves differ, compared in code
    before: QuestionPlan
    after: QuestionPlan
    trace: list[TraceStep]


class GuestTurn(_Base):
    text: str
    reply: GuestReply
    probed: bool = False  # Marcus pushed back this turn


class GuestTrial(_Base):
    """One visitor's conversation, its own record. The money lives in GuestDay."""
    turns: list[GuestTurn] = []
    verdict: GuestVerdict | None = None
    plan: GuestPlan | None = None


class GuestCharge(_Base):
    visitor: str  # salted hash; "" when the address is unknown
    role_key: str
    started_at: float
    charged_usd: float = 0.0
    busy_step: str = ""
    busy_since: float = 0.0
    done: bool = False


class GuestDay(_Base):
    """The whole day's spending in one small record, so one conditional write guards the cap."""
    date: str
    salt: str
    trials: dict[str, GuestCharge] = Field(default_factory=dict)
