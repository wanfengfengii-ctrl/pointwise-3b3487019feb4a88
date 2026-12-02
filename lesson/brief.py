from dataclasses import dataclass

from edition.freeze import FrozenEdition
from lesson.wire import Problem, integer, object_value, text


@dataclass(frozen=True)
class LessonBrief:
    edition_id: str
    required_beats: tuple[int, ...]


def build_lesson_brief(edition: FrozenEdition, ranges) -> LessonBrief:
    if not ranges:
        raise Problem(400, 'empty_required_scope')
    by_segment = {}
    for cue in edition.beats:
        by_segment.setdefault(cue.segment, []).append(cue)
    selected = set()
    for raw in ranges:
        section = object_value(raw)
        name = text(section, 'segment')
        start = integer(section, 'start')
        end = integer(section, 'end')
        cues = by_segment.get(name)
        if not cues or not cues[0].offset <= start <= end <= cues[-1].offset:
            raise Problem(400, 'required_range_out_of_bounds')
        matching = [cue.beat for cue in cues if start <= cue.offset <= end]
        if not matching:
            raise Problem(400, 'empty_required_range')
        selected.update(matching)
    return LessonBrief(edition.edition_id, tuple(cue.beat for cue in edition.beats if cue.beat in selected))
