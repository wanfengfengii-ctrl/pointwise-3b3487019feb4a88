import json
from dataclasses import asdict, dataclass

from lesson.wire import Problem, encode, integer, object_value, text


SCHEMA = '''
CREATE TABLE IF NOT EXISTS recording_revisions (
    revision_id TEXT PRIMARY KEY,
    recording_id TEXT NOT NULL,
    segments TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class SegmentDeclaration:
    segment: str
    length: int


@dataclass(frozen=True)
class RecordingRevision:
    revision_id: str
    recording_id: str
    segments: tuple[SegmentDeclaration, ...]


def _read_revision(db, revision_id):
    row = db.execute(
        'SELECT * FROM recording_revisions WHERE revision_id = ?', (revision_id,)
    ).fetchone()
    if row is None:
        return None
    segments = tuple(SegmentDeclaration(**part) for part in json.loads(row['segments']))
    return RecordingRevision(row['revision_id'], row['recording_id'], segments)


def get_revision(db, revision_id):
    revision = _read_revision(db, revision_id)
    if revision is None:
        raise Problem(404, 'unknown_revision')
    return revision


def register_revision(db, revision_id, recording_id, segments):
    if not segments:
        raise Problem(400, 'empty_segments')
    declarations = []
    names = set()
    for raw in segments:
        part = object_value(raw)
        name = text(part, 'segment')
        if name in names:
            raise Problem(400, 'duplicate_segment')
        names.add(name)
        declarations.append(SegmentDeclaration(name, integer(part, 'length')))
    revision = RecordingRevision(revision_id, recording_id, tuple(declarations))
    prior = _read_revision(db, revision_id)
    if prior is not None:
        if prior != revision:
            raise Problem(409, 'revision_conflict')
        return prior
    db.execute(
        'INSERT INTO recording_revisions VALUES (?, ?, ?)',
        (revision_id, recording_id, encode([asdict(part) for part in declarations])),
    )
    return revision
