from broadcast.session import get_session
from cert.eligibility import EligibilityDecision, evaluate_eligibility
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


def _settle_hidden(db, assignment, seat, attempt_id, evidence):
    """Co-sign a privacy session from the seat's sealed clearance verdict.

    The beat-by-beat comparison against the fixed required table ran at
    clearance time on the seat, where the actual listening order still
    existed.  After deletion only the compact verdict survives; the board
    still verifies exact session/seat/attempt/playback and fixed-proof
    identity before issuing the first certificate.
    """
    identity = (assignment.room, seat, attempt_id, assignment.playback_id)
    if evidence is None:
        return SettleResult(assignment.room, attempt_id, seat, assignment.playback_id,
                            'pending', (), None)
    evidence_identity = (evidence.room, evidence.seat, evidence.attempt_id, evidence.playback_id)
    if (evidence.verdict not in ('complete', 'incomplete')
            or evidence_identity != identity
            or evidence.proof_edition_id != assignment.brief.edition_id):
        return SettleResult(assignment.room, attempt_id, seat, assignment.playback_id,
                            'pending', (), None)
    return record_settlement(
        db, assignment, seat, attempt_id, EligibilityDecision(evidence.verdict, ()),
    )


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
    if assignment.hide_listening_details:
        return _settle_hidden(db, assignment, seat, attempt_id, evidence)
    decision = evaluate_eligibility(db, assignment, session, seat, attempt_id, evidence)
    if decision.status == 'pending':
        return SettleResult(room, attempt_id, seat, assignment.playback_id, 'pending', decision.provenance, None)
    return record_settlement(db, assignment, seat, attempt_id, decision)
