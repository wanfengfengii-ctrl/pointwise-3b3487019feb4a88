import argparse
from dataclasses import asdict
from http.server import HTTPServer
from pathlib import Path
from threading import Thread

from broadcast import history, session
from broadcast.history import list_played_beats
from broadcast.session import get_session
from broadcast.transport import advance_playback, pause_playback, resume_playback
from cert import issue, receipts
from cert.closeout import settle_attempt
from cert.issue import public_settlement_view
from cert.receipts import get_receipt
from edition import freeze, revisions
from edition.freeze import freeze_edition, get_frozen_edition
from edition.revisions import get_revision, register_revision
from lesson import assignment, sample_day
from lesson.assignment import (ensure_assignment_columns, get_assignment,
                              get_seat_assignment, open_lesson,
                              privacy_proof, remember_attempt)
from lesson.completion import build_completion_report
from lesson.sample_day import initialize_sample_day
from lesson.wire import JsonHandler, Problem, array, connect, text, transaction
from seat.http_api import SeatClient, serve_seat


class ClassroomHttpHandler(JsonHandler):
    def route(self, method, path, data):
        with connect(self.server.database) as db:
            if method == 'GET':
                return self.read(db, path, data)
            if path in ('/revision', '/freeze', '/open'):
                with transaction(db):
                    return self.prepare(db, path, data)
            if path == '/sample':
                return asdict(initialize_sample_day(db))
            if path in ('/seat-action', '/play', '/settle', '/completion'):
                return self.classroom_action(db, path, data)
            raise Problem(404, 'unknown_route')

    @staticmethod
    def read(db, path, data):
        if path == '/revision':
            return asdict(get_revision(db, text(data, 'revision_id')))
        if path == '/edition':
            return get_frozen_edition(db, text(data, 'edition_id')).response()
        if path == '/assignment':
            return asdict(get_assignment(db, text(data, 'room')))
        if path == '/receipt':
            return get_receipt(db, text(data, 'receipt_id')).settlement
        if path == '/history':
            room = text(data, 'room')
            get_session(db, room)
            return {'played': [asdict(item) for item in list_played_beats(db, room)]}
        raise Problem(404, 'unknown_route')

    @staticmethod
    def prepare(db, path, data):
        if path == '/open':
            hide = data.get('hide_listening_details', False)
            if type(hide) is not bool:
                raise Problem(400, 'invalid_hide_listening_details')
            result = open_lesson(db, text(data, 'room'), text(data, 'edition_id'),
                                 array(data, 'required'), array(data, 'seats'),
                                 hide_listening_details=hide)
            return asdict(result)
        revision_id = text(data, 'revision_id')
        if path == '/revision':
            return asdict(register_revision(db, revision_id, text(data, 'recording_id'), array(data, 'segments')))
        return freeze_edition(db, revision_id, array(data, 'beats')).response()

    def classroom_action(self, db, path, data):
        room = text(data, 'room')
        client = self.server.seat_client
        if path == '/settle':
            result = settle_attempt(db, client, room, text(data, 'attempt_id'))
            assignment = get_assignment(db, room)
            if assignment.hide_listening_details:
                return public_settlement_view(result, assignment.brief.edition_id)
            return asdict(result)
        if path == '/completion':
            report = build_completion_report(db, client, room)
            assignment = get_assignment(db, room)
            payload = asdict(report)
            if assignment.hide_listening_details:
                payload['rows'] = [
                    public_settlement_view(row, assignment.brief.edition_id)
                    for row in report.rows
                ]
            return payload
        action = text(data, 'action')
        if path == '/seat-action':
            seat = text(data, 'seat')
            attempt_id = text(data, 'attempt_id')
            assignment = get_seat_assignment(db, room, seat)
            result = client.action(get_session(db, room), seat, attempt_id, action,
                                  proof=privacy_proof(assignment))
            with transaction(db):
                remember_attempt(db, room, seat, attempt_id)
            return result
        if action == 'advance':
            seats = get_assignment(db, room).roster.seats
            return asdict(advance_playback(db, room, seats, client))
        if action == 'pause':
            return asdict(pause_playback(db, room))
        if action == 'resume':
            return asdict(resume_playback(db, room))
        raise Problem(400, 'invalid_play_action')


def serve_classroom(database, seat_client, port=0, *, boundary=None):
    with connect(database) as db:
        db.executescript(''.join((revisions.SCHEMA, freeze.SCHEMA, session.SCHEMA, history.SCHEMA,
                                  assignment.SCHEMA, receipts.SCHEMA, issue.SCHEMA, sample_day.SCHEMA)))
        ensure_assignment_columns(db)
    server = HTTPServer(('127.0.0.1', port), ClassroomHttpHandler)
    server.database = database
    server.seat_client = seat_client
    server.boundary = boundary
    return server


def main():
    parser = argparse.ArgumentParser(description='槐桥读剧馆共听服务')
    parser.add_argument('--board', type=Path, required=True)
    parser.add_argument('--seat', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args()
    if args.board.resolve() == args.seat.resolve():
        parser.error('馆台与席端需要各自的数据库文件')
    with serve_seat(args.seat) as seat_server:
        client = SeatClient(f'http://127.0.0.1:{seat_server.server_port}')
        with serve_classroom(args.board, client, args.port) as board_server:
            worker = Thread(target=seat_server.serve_forever)
            worker.start()
            try:
                print(f'馆台 http://127.0.0.1:{board_server.server_port}', flush=True)
                print(f'席端 http://127.0.0.1:{seat_server.server_port}', flush=True)
                board_server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                seat_server.shutdown()
                worker.join()


if __name__ == '__main__':
    main()
