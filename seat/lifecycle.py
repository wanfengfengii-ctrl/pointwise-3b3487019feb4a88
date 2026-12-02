from dataclasses import replace

from lesson.wire import Problem
from seat.admission import bound_attempt, get_attempt


def _close_interval(db, attempt_id):
    db.execute('UPDATE listening_intervals SET ended = 1 WHERE attempt_id = ? AND ended = 0', (attempt_id,))


def leave_attempt(db, room, seat, attempt_id, playback_id):
    attempt = bound_attempt(db, room, seat, attempt_id, playback_id)
    _close_interval(db, attempt_id)
    return attempt


def seal_attempt(db, attempt, terminal):
    current = bound_attempt(db, attempt.room, attempt.seat, attempt.attempt_id, attempt.playback_id)
    if current.closed_at is not None:
        if current.closed_at != terminal:
            raise Problem(409, 'terminal_conflict')
        return current
    beyond_terminal = db.execute(
        'SELECT 1 FROM heard_beats WHERE attempt_id = ? AND sequence > ? LIMIT 1',
        (attempt.attempt_id, terminal),
    ).fetchone()
    if beyond_terminal or terminal < 1:
        raise Problem(409, 'terminal_conflict')
    _close_interval(db, attempt.attempt_id)
    db.execute('UPDATE listening_attempts SET closed_at = ? WHERE attempt_id = ?', (terminal, attempt.attempt_id))
    return replace(current, closed_at=terminal)


def get_attempt_closure(db, attempt_id):
    attempt = get_attempt(db, attempt_id)
    if attempt is None:
        raise Problem(404, 'unknown_attempt')
    return attempt.closed_at
