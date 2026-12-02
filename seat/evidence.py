from dataclasses import dataclass

from seat.admission import bound_attempt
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


def read_attempt_evidence(db, room, seat, attempt_id, playback_id):
    attempt = bound_attempt(db, room, seat, attempt_id, playback_id)
    return AttemptEvidence(
        attempt.room, attempt.seat, attempt.attempt_id, attempt.playback_id,
        get_attempt_closure(db, attempt_id), list_heard_beats(db, attempt_id),
    )
