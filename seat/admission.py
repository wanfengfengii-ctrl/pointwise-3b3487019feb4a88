from dataclasses import dataclass

from lesson.wire import Problem


SCHEMA = '''
CREATE TABLE IF NOT EXISTS listening_attempts (
    attempt_id TEXT PRIMARY KEY,
    room TEXT NOT NULL,
    seat TEXT NOT NULL,
    playback_id TEXT NOT NULL,
    closed_at INTEGER
);
CREATE INDEX IF NOT EXISTS attempts_room ON listening_attempts(room, seat, playback_id);
CREATE TABLE IF NOT EXISTS listening_intervals (
    interval_id INTEGER PRIMARY KEY,
    attempt_id TEXT NOT NULL REFERENCES listening_attempts(attempt_id),
    started_after INTEGER NOT NULL CHECK (started_after >= 0),
    ended INTEGER NOT NULL CHECK (ended IN (0, 1))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_interval
    ON listening_intervals(attempt_id) WHERE ended = 0;
'''


@dataclass(frozen=True)
class ListeningAttempt:
    attempt_id: str
    room: str
    seat: str
    playback_id: str
    closed_at: int | None = None


@dataclass(frozen=True)
class ListeningInterval:
    interval_id: int
    attempt_id: str
    started_after: int


def get_attempt(db, attempt_id):
    row = db.execute('SELECT * FROM listening_attempts WHERE attempt_id = ?', (attempt_id,)).fetchone()
    return None if row is None else ListeningAttempt(**dict(row))


def list_attempts(db, room):
    rows = db.execute('SELECT * FROM listening_attempts WHERE room = ? ORDER BY attempt_id', (room,))
    return tuple(ListeningAttempt(**dict(row)) for row in rows)


def bound_attempt(db, room, seat, attempt_id, playback_id):
    attempt = get_attempt(db, attempt_id)
    if attempt is None:
        raise Problem(404, 'unknown_attempt')
    if (attempt.room, attempt.seat, attempt.playback_id) != (room, seat, playback_id):
        raise Problem(409, 'attempt_conflict')
    return attempt


def get_active_interval(db, attempt_id):
    row = db.execute(
        'SELECT interval_id, attempt_id, started_after FROM listening_intervals '
        'WHERE attempt_id = ? AND ended = 0', (attempt_id,),
    ).fetchone()
    return None if row is None else ListeningInterval(**dict(row))


def active_attempt(db, room, seat, playback_id):
    row = db.execute(
        'SELECT a.* FROM listening_attempts a JOIN listening_intervals i USING (attempt_id) '
        'WHERE a.room = ? AND a.seat = ? AND a.playback_id = ? AND i.ended = 0',
        (room, seat, playback_id),
    ).fetchone()
    return None if row is None else ListeningAttempt(**dict(row))


def enter_attempt(db, room, seat, attempt_id, playback_id, position, *, finished=False):
    attempt = get_attempt(db, attempt_id)
    if attempt is not None:
        attempt = bound_attempt(db, room, seat, attempt_id, playback_id)
        if attempt.closed_at is not None:
            raise Problem(409, 'attempt_closed')
    if finished:
        raise Problem(409, 'playback_finished')
    current = active_attempt(db, room, seat, playback_id)
    if current is not None:
        if current.attempt_id == attempt_id:
            return current
        raise Problem(409, 'seat_occupied')
    if attempt is None:
        attempt = ListeningAttempt(attempt_id, room, seat, playback_id)
        db.execute(
            'INSERT INTO listening_attempts VALUES (?, ?, ?, ?, NULL)',
            (attempt_id, room, seat, playback_id),
        )
    db.execute(
        'INSERT INTO listening_intervals(attempt_id, started_after, ended) VALUES (?, ?, 0)',
        (attempt_id, position),
    )
    return attempt
