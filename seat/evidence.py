from dataclasses import dataclass

from seat.admission import bound_attempt
from seat.clearance import get_clear_for_attempt
from seat.lifecycle import get_attempt_closure
from seat.listen import HeardBeat, list_heard_beats


@dataclass(frozen=True)
class AttemptEvidence:
    room: str
    seat: str
    attempt_id: str
    playback_id: str
    closed_at: int | None
    beats: tuple[HeardBeat, ...]
    verdict: str | None = None
    clear_request_id: str | None = None
    proof_edition_id: str | None = None


def read_attempt_evidence(db, room, seat, attempt_id, playback_id):
    attempt = bound_attempt(db, room, seat, attempt_id, playback_id)
    closure = get_attempt_closure(db, attempt_id)
    clearance = get_clear_for_attempt(db, attempt_id)
    if clearance is not None:
        # Cleared attempts never hand back beat-level personal details, even
        # if a stale row were somehow present.  The compact verdict is the
        # only surviving conclusion for teacher co-signing.
        return AttemptEvidence(
            attempt.room, attempt.seat, attempt.attempt_id, attempt.playback_id,
            closure, (), clearance['verdict'], clearance['request_id'],
            clearance['edition_id'],
        )
    return AttemptEvidence(
        attempt.room, attempt.seat, attempt.attempt_id, attempt.playback_id,
        closure, list_heard_beats(db, attempt_id),
    )
