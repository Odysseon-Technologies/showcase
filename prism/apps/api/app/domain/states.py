"""Allowed document states. A checked document goes back to "queued" when a person says it is something else.

 Orders and receipts stop at "ready_for_review"; only invoices go on to a decision."""

TRANSITIONS: dict[str, set[str]] = {
    "queued": {"processing"},
    "processing": {"needs_review", "ready_for_review", "queued", "failed"},
    "needs_review": {"ready_for_review", "rejected", "queued"},
    "ready_for_review": {"needs_review", "awaiting_approval", "rejected", "queued"},
    "awaiting_approval": {"needs_review", "ready_for_review", "approved", "rejected"},
    "approved": {"needs_review", "ready_for_review", "rejected", "exported"},
    "rejected": {"needs_review", "ready_for_review"},
    "exported": set(),  # the file may already be in someone's accounting software
    "failed": {"queued"},
}
STATES = tuple(TRANSITIONS)


class InvalidTransition(Exception):
    pass


def ensure_transition(current: str, new: str) -> None:
    if new != current and new not in TRANSITIONS[current]:
        raise InvalidTransition(f"{current} -> {new}")
