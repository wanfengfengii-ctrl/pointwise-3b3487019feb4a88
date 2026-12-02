import json
from dataclasses import asdict, dataclass

from lesson.wire import encode


SCHEMA = '''
CREATE TABLE IF NOT EXISTS played_beats (
    played_id TEXT PRIMARY KEY,
    room TEXT NOT NULL REFERENCES playback_sessions(room),
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    body TEXT NOT NULL,
    UNIQUE (room, sequence)
);
'''


@dataclass(frozen=True)
class PlayedBeat:
    played_id: str
    room: str
    playback_id: str
    sequence: int
    edition_id: str
    revision_id: str
    beat: int
    segment: str
    offset: int


def append_played_beat(db, session, edition, item):
    played = PlayedBeat(
        f'{session.playback_id}:{item.sequence}', session.room, session.playback_id,
        item.sequence, edition.edition_id, edition.revision_id, item.cue.beat,
        item.cue.segment, item.cue.offset,
    )
    db.execute(
        'INSERT INTO played_beats VALUES (?, ?, ?, ?)',
        (played.played_id, played.room, played.sequence, encode(asdict(played))),
    )
    return played


def get_played_beat(db, played_id):
    row = db.execute('SELECT body FROM played_beats WHERE played_id = ?', (played_id,)).fetchone()
    return None if row is None else PlayedBeat(**json.loads(row['body']))


def list_played_beats(db, room):
    rows = db.execute('SELECT body FROM played_beats WHERE room = ? ORDER BY sequence', (room,))
    return tuple(PlayedBeat(**json.loads(row['body'])) for row in rows)
