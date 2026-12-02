import json
from dataclasses import dataclass

from broadcast.session import create_session, get_session
from edition.freeze import get_frozen_edition
from lesson.brief import LessonBrief, build_lesson_brief
from lesson.roster import LessonRoster, build_roster, contains_seat
from lesson.wire import Problem, encode


SCHEMA = '''
CREATE TABLE IF NOT EXISTS lesson_assignments (
    room TEXT PRIMARY KEY REFERENCES playback_sessions(room),
    required_beats TEXT NOT NULL,
    seats TEXT NOT NULL,
    hide_details INTEGER NOT NULL DEFAULT 0 CHECK (hide_details IN (0, 1))
);
CREATE TABLE IF NOT EXISTS known_attempts (
    attempt_id TEXT PRIMARY KEY,
    room TEXT NOT NULL REFERENCES lesson_assignments(room),
    seat TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS known_attempts_room ON known_attempts(room);
'''


@dataclass(frozen=True)
class ListeningAssignment:
    room: str
    playback_id: str
    brief: LessonBrief
    roster: LessonRoster
    hide_listening_details: bool = False


def ensure_assignment_columns(db):
    """Add columns introduced after the initial schema to existing databases."""
    columns = {row['name'] for row in db.execute('PRAGMA table_info(lesson_assignments)')}
    if 'hide_details' not in columns:
        db.execute(
            'ALTER TABLE lesson_assignments '
            'ADD COLUMN hide_details INTEGER NOT NULL DEFAULT 0 CHECK (hide_details IN (0, 1))'
        )


def privacy_proof(assignment: ListeningAssignment) -> dict:
    """Fixed proof fields handed to the seat end so it can adjudicate a clearance."""
    return {
        'edition_id': assignment.brief.edition_id,
        'required_beats': list(assignment.brief.required_beats),
        'hide_listening_details': assignment.hide_listening_details,
    }


def open_lesson(db, room, edition_id, ranges, seats, *, hide_listening_details=False):
    edition = get_frozen_edition(db, edition_id)
    brief = build_lesson_brief(edition, ranges)
    roster = build_roster(seats)
    session = create_session(db, room, edition)
    db.execute(
        'INSERT INTO lesson_assignments (room, required_beats, seats, hide_details) '
        'VALUES (?, ?, ?, ?)',
        (room, encode(brief.required_beats), encode(roster.seats), 1 if hide_listening_details else 0),
    )
    return ListeningAssignment(
        room, session.playback_id, brief, roster, bool(hide_listening_details),
    )


def get_assignment(db, room):
    session = get_session(db, room)
    row = db.execute('SELECT * FROM lesson_assignments WHERE room = ?', (room,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_assignment')
    brief = LessonBrief(session.edition_id, tuple(json.loads(row['required_beats'])))
    roster = LessonRoster(tuple(json.loads(row['seats'])))
    hide = bool(row['hide_details']) if 'hide_details' in row.keys() else False
    return ListeningAssignment(room, session.playback_id, brief, roster, hide)


def get_seat_assignment(db, room, seat):
    assignment = get_assignment(db, room)
    if not contains_seat(assignment.roster, seat):
        raise Problem(404, 'unassigned_seat')
    return assignment


def remember_attempt(db, room, seat, attempt_id):
    db.execute(
        'INSERT INTO known_attempts VALUES (?, ?, ?) ON CONFLICT(attempt_id) DO NOTHING',
        (attempt_id, room, seat),
    )


def known_attempts(db, room):
    rows = db.execute('SELECT attempt_id, seat FROM known_attempts WHERE room = ?', (room,))
    return {row['attempt_id']: row['seat'] for row in rows}
