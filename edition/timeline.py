from dataclasses import dataclass

from edition.segments import resolve_source_segment, validate_source_offset
from lesson.wire import Problem, integer, object_value, text


@dataclass(frozen=True)
class BeatCue:
    beat: int
    segment: str
    offset: int


def compile_timeline(revision, rows):
    if not rows:
        raise Problem(400, 'empty_edition')
    cues = []
    sources = {}
    last_beat = 0
    last_source = (-1, 0)
    for raw in rows:
        row = object_value(raw)
        beat = integer(row, 'beat')
        name = text(row, 'segment')
        offset = integer(row, 'offset')
        if name not in sources:
            sources[name] = resolve_source_segment(revision, name)
        source = sources[name]
        validate_source_offset(source, offset)
        source_position = (source.order, offset)
        if beat <= last_beat or source_position <= last_source:
            raise Problem(400, 'invalid_beat_order')
        cues.append(BeatCue(beat, name, offset))
        last_beat, last_source = beat, source_position
    return tuple(cues)
