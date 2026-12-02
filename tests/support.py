import json
import tempfile
import unittest
from pathlib import Path
from threading import Thread

from lesson.http_api import serve_classroom
from lesson.wire import Problem, request_json
from seat.http_api import SeatClient, serve_seat


class Hall:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.board_path = root / 'classroom.sqlite'
        self.seat_path = root / 'seat.sqlite'
        self.servers = []
        try:
            self.start()
        except BaseException:
            self.close()
            raise

    def _start(self, server):
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        worker.start()
        self.servers.append((server, worker))
        return f'http://127.0.0.1:{server.server_port}'

    def start(self, *, seat_boundary=None, board_boundary=None):
        self.seat = SeatClient(self._start(serve_seat(self.seat_path, boundary=seat_boundary)))
        board = serve_classroom(self.board_path, self.seat, boundary=board_boundary)
        self.base = self._start(board)

    def stop(self):
        while self.servers:
            server, worker = self.servers.pop()
            server.shutdown()
            worker.join()
            server.server_close()

    def restart(self, **boundaries):
        self.stop()
        self.start(**boundaries)

    def close(self):
        self.stop()
        self.temp.cleanup()

    def post(self, path, **body):
        return request_json(self.base, path, body=body)

    def get(self, path, **query):
        return request_json(self.base, path, query=query)

    def open(self, room, edition_id, required=None, seats=None, hide=False):
        if required is None:
            required = [{'segment': 'opening', 'start': 1, 'end': 4}]
        if seats is None:
            seats = ['A', 'B']
        body = {'room': room, 'edition_id': edition_id, 'required': required, 'seats': seats}
        if hide:
            body['hide_listening_details'] = True
        return self.post('/open', **body)

    def clear_listening(self, room, seat, attempt_id, request_id):
        return self.seat.clear_listening(room, seat, attempt_id, request_id)

    def action(self, room, seat, attempt_id, action='enter'):
        return self.post('/seat-action', room=room, seat=seat, attempt_id=attempt_id, action=action)

    def play(self, room, action='advance'):
        return self.post('/play', room=room, action=action)

    def settle(self, room, attempt_id):
        return self.post('/settle', room=room, attempt_id=attempt_id)


class HallTests(unittest.TestCase):
    def setUp(self):
        self.hall = Hall()
        self.addCleanup(self.hall.close)
        self.sample = self.hall.post('/sample')
        self.room = self.sample['room']
        self.playback = self.sample['playback_id']

    def assert_problem(self, status, code, call, *args, **kwargs):
        with self.assertRaises(Problem) as caught:
            call(*args, **kwargs)
        self.assertEqual((caught.exception.status, caught.exception.code), (status, code))

    def admit_both(self):
        self.hall.action(self.room, 'A', 'A1')
        self.hall.action(self.room, 'B', 'B1')

    def hear(self, seat, attempt_id):
        return self.hall.seat.evidence(self.room, seat, attempt_id, self.playback)


def beats(result):
    return [item['beat'] for item in result['provenance']]


def summary(result):
    return {'status': result['status'], 'beats': beats(result), 'has_receipt': result['receipt_id'] is not None}


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    evidence = {
        'case_id': case_id,
        'input': inputs,
        'expected': expected,
        'actual': actual,
        'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': code_paths,
        'oracle': oracle,
    }
    print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, sort_keys=True), flush=True)
