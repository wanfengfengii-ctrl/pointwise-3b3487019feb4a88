from dataclasses import dataclass, replace

from edition.freeze import FrozenEdition
from lesson.wire import Problem


SCHEMA = '''
CREATE TABLE IF NOT EXISTS playback_sessions (
    room TEXT PRIMARY KEY,
    edition_id TEXT NOT NULL REFERENCES frozen_editions(edition_id),
    playback_id TEXT NOT NULL UNIQUE,
    position INTEGER NOT NULL CHECK (position >= 0),
    state TEXT NOT NULL CHECK (state IN ('ready', 'paused', 'finished'))
);
'''


@dataclass(frozen=True)
class PlaybackSession:
    room: str
    edition_id: str
    playback_id: str
    position: int
    state: str


def create_session(db, room, edition: FrozenEdition):
    if db.execute('SELECT 1 FROM playback_sessions WHERE room = ?', (room,)).fetchone():
        raise Problem(409, 'room_exists')
    session = PlaybackSession(room, edition.edition_id, f'play:{room}', 0, 'ready')
    db.execute(
        'INSERT INTO playback_sessions VALUES (?, ?, ?, ?, ?)',
        (session.room, session.edition_id, session.playback_id, session.position, session.state),
    )
    return session


def get_session(db, room):
    row = db.execute('SELECT * FROM playback_sessions WHERE room = ?', (room,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_room')
    return PlaybackSession(**dict(row))


def set_transport_state(db, room, target):
    session = get_session(db, room)
    if session.state == 'finished':
        raise Problem(409, 'playback_finished')
    if target != session.state:
        db.execute('UPDATE playback_sessions SET state = ? WHERE room = ?', (target, room))
    return replace(session, state=target)


def advance_position(db, session, finished):
    state = 'finished' if finished else 'ready'
    position = session.position + 1
    changed = db.execute(
        'UPDATE playback_sessions SET position = ?, state = ? '
        'WHERE room = ? AND position = ? AND state = ?',
        (position, state, session.room, session.position, 'ready'),
    )
    if changed.rowcount != 1:
        raise Problem(409, 'playback_changed')
    return replace(session, position=position, state=state)
