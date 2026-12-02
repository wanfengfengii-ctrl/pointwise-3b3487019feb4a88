from dataclasses import dataclass

from broadcast.clock import next_cue
from broadcast.dispatch import SeatDeliveryResult, dispatch_played_beat, notify_playback_end
from broadcast.history import PlayedBeat, append_played_beat
from broadcast.session import advance_position, get_session, set_transport_state
from edition.freeze import get_frozen_edition
from lesson.wire import Problem, transaction


@dataclass(frozen=True)
class PlayResult:
    state: str
    position: int
    played: PlayedBeat | None = None
    deliveries: tuple[SeatDeliveryResult, ...] = ()


def advance_playback(db, room, seats, client):
    with transaction(db):
        session = get_session(db, room)
        if session.state == 'paused':
            return PlayResult(session.state, session.position)
        if session.state == 'finished':
            raise Problem(409, 'playback_finished')
        edition = get_frozen_edition(db, session.edition_id)
        item = next_cue(session, edition)
        played = append_played_beat(db, session, edition, item)
        session = advance_position(db, session, item.last)
    deliveries = dispatch_played_beat(client, seats, played)
    if item.last:
        notify_playback_end(client, seats, session)
    return PlayResult(session.state, session.position, played, deliveries)


def pause_playback(db, room):
    with transaction(db):
        session = set_transport_state(db, room, 'paused')
    return PlayResult(session.state, session.position)


def resume_playback(db, room):
    with transaction(db):
        session = set_transport_state(db, room, 'ready')
    return PlayResult(session.state, session.position)
