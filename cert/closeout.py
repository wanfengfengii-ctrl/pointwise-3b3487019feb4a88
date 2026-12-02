from broadcast.session import get_session
from cert.eligibility import evaluate_eligibility
from cert.issue import AttemptSettlement, get_settlement, record_settlement
from lesson.assignment import get_assignment, known_attempts
from lesson.roster import contains_seat
from lesson.wire import Problem, Unavailable


SettleResult = AttemptSettlement


def _resolve_seat(db, assignment, client, attempt_id):
    seat = known_attempts(db, assignment.room).get(attempt_id)
    if seat is None:
        for attempt in client.attempts(assignment.room):
            if attempt.attempt_id == attempt_id and attempt.playback_id == assignment.playback_id:
                return attempt.seat
        raise Problem(404, 'unknown_attempt')
    return seat


def settle_attempt(db, client, room, attempt_id, *, seat=None):
    assignment = get_assignment(db, room)
    prior = get_settlement(db, room, attempt_id)
    if prior is not None:
        return prior
    session = get_session(db, room)
    terminal = session.position if session.state == 'finished' else None
    evidence = None
    try:
        if seat is None:
            seat = _resolve_seat(db, assignment, client, attempt_id)
        if not contains_seat(assignment.roster, seat):
            raise Problem(409, 'attempt_assignment_conflict')
        evidence = client.evidence(room, seat, attempt_id, assignment.playback_id, terminal)
    except Unavailable:
        pass
    except Problem as error:
        if seat is None or error.code not in ('unknown_attempt', 'terminal_conflict', 'attempt_conflict'):
            raise
    decision = evaluate_eligibility(db, assignment, session, seat, attempt_id, evidence)
    if decision.status == 'pending':
        return SettleResult(room, attempt_id, seat, assignment.playback_id, 'pending', decision.provenance, None)
    return record_settlement(db, assignment, seat, attempt_id, decision)
