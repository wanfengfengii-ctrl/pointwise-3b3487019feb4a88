from dataclasses import dataclass

from edition.revisions import RecordingRevision
from lesson.wire import Problem


@dataclass(frozen=True)
class SourceSegment:
    segment: str
    length: int
    order: int


def resolve_source_segment(revision: RecordingRevision, name: str) -> SourceSegment:
    for order, declaration in enumerate(revision.segments):
        if declaration.segment == name:
            return SourceSegment(name, declaration.length, order)
    raise Problem(400, 'unknown_source_segment')


def validate_source_offset(source: SourceSegment, offset: int) -> None:
    if type(offset) is not int or not 1 <= offset <= source.length:
        raise Problem(400, 'source_offset_out_of_range')
