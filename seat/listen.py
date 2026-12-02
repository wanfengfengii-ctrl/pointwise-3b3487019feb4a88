from dataclasses import dataclass

from broadcast.history import PlayedBeat
from lesson.wire import Problem
from seat.admission import active_attempt, get_active_interval


SCHEMA = '''
CREATE TABLE IF NOT EXISTS heard_beats (
    heard_order INTEGER PRIMARY KEY,
    attempt_id TEXT NOT NULL REFERENCES listening_attempts(attempt_id),
    interval_id INTEGER NOT NULL REFERENCES listening_intervals(interval_id),
    played_id TEXT NOT NULL,
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    beat TEXT NOT NULL,
    UNIQUE (attempt_id, played_id)
);
CREATE INDEX IF NOT EXISTS heard_attempt_order ON heard_beats(attempt_id, heard_order);
'''


@dataclass(frozen=True)
class HeardBeat:
    heard_order: int
    attempt_id: str
    interval_id: int
    played_id: str
    sequence: int
    beat: int


def _from_row(row):
    fields = dict(row)
    fields['beat'] = int(fields['beat'])
    return HeardBeat(**fields)


def get_heard_beat(db, attempt_id, played_id):
    row = db.execute(
        'SELECT * FROM heard_beats WHERE attempt_id = ? AND played_id = ?', (attempt_id, played_id),
    ).fetchone()
    return None if row is None else _from_row(row)


def list_heard_beats(db, attempt_id):
    rows = db.execute('SELECT * FROM heard_beats WHERE attempt_id = ? ORDER BY heard_order', (attempt_id,))
    return tuple(_from_row(row) for row in rows)


def record_heard_beat(db, seat, played: PlayedBeat):
    attempt = active_attempt(db, played.room, seat, played.playback_id)
    if attempt is None or attempt.closed_at is not None:
        return None
    previous = get_heard_beat(db, attempt.attempt_id, played.played_id)
    if previous is not None:
        if (previous.sequence, previous.beat) != (played.sequence, played.beat):
            raise Problem(409, 'played_identity_conflict')
        return previous
    interval = get_active_interval(db, attempt.attempt_id)
    if played.sequence <= interval.started_after:
        return None
    order = db.execute(
        'INSERT INTO heard_beats(attempt_id, interval_id, played_id, sequence, beat) VALUES (?, ?, ?, ?, ?)',
        (attempt.attempt_id, interval.interval_id, played.played_id, played.sequence, str(played.beat)),
    ).lastrowid
    return HeardBeat(order, attempt.attempt_id, interval.interval_id, played.played_id, played.sequence, played.beat)
