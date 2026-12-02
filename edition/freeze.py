import json
from dataclasses import asdict, dataclass

from edition.revisions import get_revision
from edition.timeline import BeatCue, compile_timeline
from lesson.wire import Problem, encode


SCHEMA = '''
CREATE TABLE IF NOT EXISTS frozen_editions (
    number INTEGER PRIMARY KEY,
    edition_id TEXT GENERATED ALWAYS AS ('edition-' || number) STORED UNIQUE,
    revision_id TEXT NOT NULL REFERENCES recording_revisions(revision_id),
    beats TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class FrozenEdition:
    edition_id: str
    revision_id: str
    beats: tuple[BeatCue, ...]

    def response(self):
        return {**asdict(self), 'beat_count': len(self.beats)}


def freeze_edition(db, revision_id, rows):
    revision = get_revision(db, revision_id)
    beats = compile_timeline(revision, rows)
    row = db.execute(
        'INSERT INTO frozen_editions(revision_id, beats) VALUES (?, ?) RETURNING edition_id',
        (revision_id, encode([asdict(cue) for cue in beats])),
    ).fetchone()
    return FrozenEdition(row['edition_id'], revision_id, beats)


def get_frozen_edition(db, edition_id):
    row = db.execute(
        'SELECT * FROM frozen_editions WHERE edition_id = ?', (edition_id,)
    ).fetchone()
    if row is None:
        raise Problem(404, 'unknown_edition')
    beats = tuple(BeatCue(**item) for item in json.loads(row['beats']))
    return FrozenEdition(edition_id, row['revision_id'], beats)
