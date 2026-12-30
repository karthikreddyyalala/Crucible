"""The no-account trial: one real question, answered by the real agents. Stored state and API shapes."""
from dataclasses import dataclass


@dataclass(frozen=True)
class GuestRole:
    label: str
    exemplar_id: str


# One bank question per role, both answerable from memory by someone who came to look, not prepare.
GUEST_ROLES: dict[str, GuestRole] = {
    "sde": GuestRole("Software Engineer", "sde-beh-initiative-1"),
    "ai_engineer": GuestRole("AI Engineer", "aie-beh-too-good-1"),
}
