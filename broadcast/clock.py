from dataclasses import dataclass

from broadcast.session import PlaybackSession
from edition.freeze import FrozenEdition
from edition.timeline import BeatCue
from lesson.wire import Problem


@dataclass(frozen=True)
class NextCue:
    sequence: int
    cue: BeatCue
    last: bool


def next_cue(session: PlaybackSession, edition: FrozenEdition) -> NextCue:
    if session.edition_id != edition.edition_id:
        raise Problem(409, 'playback_edition_mismatch')
    if session.position >= len(edition.beats):
        raise Problem(409, 'playback_finished')
    sequence = session.position + 1
    return NextCue(sequence, edition.beats[session.position], sequence == len(edition.beats))
