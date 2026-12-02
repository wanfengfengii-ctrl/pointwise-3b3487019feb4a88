import json
from dataclasses import asdict, dataclass
from pathlib import Path

from edition.freeze import freeze_edition
from edition.revisions import register_revision
from lesson.assignment import open_lesson
from lesson.wire import encode, transaction


SCHEMA = '''
CREATE TABLE IF NOT EXISTS sample_days (
    sample_key TEXT PRIMARY KEY,
    references_json TEXT NOT NULL
);
'''
SAMPLE_FILE = Path(__file__).resolve().parents[1] / 'samples' / 'four-beats.json'


@dataclass(frozen=True)
class SampleDay:
    sample_key: str
    revision_id: str
    edition_id: str
    room: str
    playback_id: str
    seats: tuple[str, str]


def initialize_sample_day(db):
    data = json.loads(SAMPLE_FILE.read_text(encoding='utf-8'))
    key = data['sample_key']
    with transaction(db):
        row = db.execute('SELECT references_json FROM sample_days WHERE sample_key = ?', (key,)).fetchone()
        if row is not None:
            fields = json.loads(row['references_json'])
            fields['seats'] = tuple(fields['seats'])
            return SampleDay(**fields)
        revision = register_revision(db, **data['revision'])
        edition = freeze_edition(db, revision.revision_id, data['beats'])
        assignment = open_lesson(db, data['room'], edition.edition_id, data['required'], data['seats'])
        sample = SampleDay(key, revision.revision_id, edition.edition_id, assignment.room,
                           assignment.playback_id, assignment.roster.seats)
        db.execute('INSERT INTO sample_days VALUES (?, ?)', (key, encode(asdict(sample))))
        return sample
