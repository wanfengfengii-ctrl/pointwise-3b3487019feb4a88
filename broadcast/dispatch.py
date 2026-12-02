from dataclasses import dataclass

from broadcast.history import PlayedBeat
from lesson.wire import Unavailable


@dataclass(frozen=True)
class SeatDeliveryResult:
    seat: str
    status: str


def dispatch_played_beat(client, seats, played: PlayedBeat):
    results = []
    for seat in seats:
        try:
            heard = client.hear(seat, played)
        except Unavailable:
            results.append(SeatDeliveryResult(seat, 'pending'))
        else:
            status = 'heard' if heard is not None else 'not_heard'
            results.append(SeatDeliveryResult(seat, status))
    return tuple(results)


def notify_playback_end(client, seats, session, proof=None):
    for seat in seats:
        try:
            client.end(session.room, seat, session.playback_id, session.position, proof=proof)
        except Unavailable:
            # A later evidence request carries the same durable terminal position.
            continue
