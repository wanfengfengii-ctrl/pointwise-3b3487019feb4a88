from dataclasses import dataclass

from cert.closeout import SettleResult, settle_attempt
from lesson.assignment import get_assignment, known_attempts
from lesson.wire import Unavailable


@dataclass(frozen=True)
class ClassroomCompletion:
    room: str
    seats: tuple[str, str]
    rows: tuple[SettleResult, ...]
    all_settled: bool
    directory_available: bool


def build_completion_report(db, client, room):
    assignment = get_assignment(db, room)
    seats = assignment.roster.seats
    attempts = known_attempts(db, room)
    directory_available = True
    try:
        current = client.attempts(room)
    except Unavailable:
        directory_available = False
    else:
        attempts.update({
            item.attempt_id: item.seat for item in current
            if item.playback_id == assignment.playback_id and item.seat in seats
        })
    rows = tuple(
        settle_attempt(db, client, room, attempt_id, seat=seat)
        for seat in seats
        for attempt_id in sorted(attempts)
        if attempts[attempt_id] == seat
    )
    all_settled = (
        directory_available
        and {row.seat for row in rows} == set(seats)
        and all(row.status != 'pending' for row in rows)
    )
    return ClassroomCompletion(room, seats, rows, all_settled, directory_available)
