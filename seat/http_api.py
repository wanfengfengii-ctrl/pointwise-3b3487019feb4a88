from dataclasses import asdict
from http.server import HTTPServer

from broadcast.history import PlayedBeat
from lesson.wire import (JsonHandler, Problem, connect, integer, object_value,
                         request_json, request_json_status, text, transaction)
from seat import admission, listen
from seat.admission import ListeningAttempt, bound_attempt, enter_attempt, get_active_interval, list_attempts
from seat.clearance import SCHEMA as CLEARANCE_SCHEMA, clear_listening, record_completion_basis, register_room_proof
from seat.evidence import AttemptEvidence, read_attempt_evidence
from seat.lifecycle import leave_attempt, seal_attempt
from seat.listen import HeardBeat, get_heard_beat, record_heard_beat


class SeatHttpHandler(JsonHandler):
    def route(self, method, path, data):
        if method != 'POST':
            raise Problem(404, 'unknown_route')
        with connect(self.server.database) as db, transaction(db):
            if path == '/hear':
                played = PlayedBeat(**object_value(data.get('played')))
                heard = record_heard_beat(db, text(data, 'seat'), played)
                return {'heard': asdict(heard) if heard else None}
            if path == '/attempts':
                return {'attempts': [asdict(item) for item in list_attempts(db, text(data, 'room'))]}
            if path == '/clear-listening':
                return clear_listening(db, data)
            room = text(data, 'room')
            seat = text(data, 'seat')
            playback_id = text(data, 'playback_id')
            if path == '/end':
                terminal = integer(data, 'terminal')
                for attempt in list_attempts(db, room):
                    if (attempt.seat, attempt.playback_id) == (seat, playback_id):
                        seal_attempt(db, attempt, terminal)
                record_completion_basis(db, room, seat, playback_id, terminal, data)
                return {'terminal': terminal}
            attempt_id = text(data, 'attempt_id')
            if path == '/action':
                return self.action(db, data, room, seat, playback_id, attempt_id)
            attempt = bound_attempt(db, room, seat, attempt_id, playback_id)
            if path == '/evidence':
                if data.get('terminal') is not None:
                    seal_attempt(db, attempt, integer(data, 'terminal'))
                return asdict(read_attempt_evidence(db, room, seat, attempt_id, playback_id))
            if path == '/repeat':
                heard = get_heard_beat(db, attempt_id, text(data, 'played_id'))
                return {'heard': asdict(heard) if heard else None}
            raise Problem(404, 'unknown_route')

    @staticmethod
    def action(db, data, room, seat, playback_id, attempt_id):
        action = text(data, 'action')
        if action == 'enter':
            finished = data.get('finished')
            if type(finished) is not bool:
                raise Problem(400, 'invalid_finished')
            attempt = enter_attempt(
                db, room, seat, attempt_id, playback_id, integer(data, 'position', minimum=0), finished=finished,
            )
            register_room_proof(db, room, playback_id, data)
        elif action == 'leave':
            attempt = leave_attempt(db, room, seat, attempt_id, playback_id)
        else:
            raise Problem(400, 'invalid_seat_action')
        return {**asdict(attempt), 'active': get_active_interval(db, attempt_id) is not None}


class SeatClient:
    def __init__(self, base):
        self.base = base

    def action(self, session, seat, attempt_id, action, *, proof=None):
        body = {
            'room': session.room, 'seat': seat, 'attempt_id': attempt_id,
            'playback_id': session.playback_id, 'position': session.position,
            'finished': session.state == 'finished', 'action': action,
        }
        if proof:
            body.update(proof)
        return request_json(self.base, '/action', body=body)

    def hear(self, seat, played):
        value = request_json(self.base, '/hear', body={'seat': seat, 'played': asdict(played)})['heard']
        return None if value is None else HeardBeat(**value)

    def end(self, room, seat, playback_id, terminal, *, proof=None):
        body = {
            'room': room, 'seat': seat, 'playback_id': playback_id, 'terminal': terminal,
        }
        if proof:
            body.update(proof)
        request_json(self.base, '/end', body=body)

    def clear_listening(self, room, seat, attempt_id, request_id):
        return request_json_status(self.base, '/clear-listening', body={
            'room': room, 'seat': seat, 'attempt_id': attempt_id, 'request_id': request_id,
        })

    def attempts(self, room):
        value = request_json(self.base, '/attempts', body={'room': room})
        return tuple(ListeningAttempt(**item) for item in value['attempts'])

    def evidence(self, room, seat, attempt_id, playback_id, terminal=None):
        value = request_json(self.base, '/evidence', body={
            'room': room, 'seat': seat, 'attempt_id': attempt_id, 'playback_id': playback_id, 'terminal': terminal,
        })
        value['beats'] = tuple(HeardBeat(**item) for item in value['beats'])
        return AttemptEvidence(**value)

    def repeat(self, room, seat, attempt_id, playback_id, played_id):
        value = request_json(self.base, '/repeat', body={
            'room': room, 'seat': seat, 'attempt_id': attempt_id, 'playback_id': playback_id, 'played_id': played_id,
        })['heard']
        return None if value is None else HeardBeat(**value)


def serve_seat(database, port=0, *, boundary=None):
    with connect(database) as db:
        db.executescript(admission.SCHEMA + listen.SCHEMA + CLEARANCE_SCHEMA)
    server = HTTPServer(('127.0.0.1', port), SeatHttpHandler)
    server.database = database
    server.boundary = boundary
    return server
