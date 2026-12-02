from contextlib import contextmanager
from copy import deepcopy
from urllib.parse import urlsplit

from broadcast.history import PlayedBeat
from lesson.http_api import serve_classroom
from lesson.wire import Unavailable
from tests.support import Hall


class DropOnce:
    def __init__(self, phase, path, matches):
        self.phase = phase
        self.path = path
        self.matches = matches
        self.captured = None

    def __call__(self, phase, path, body):
        if self.captured is None and (phase, path) == (self.phase, self.path) and self.matches(body):
            self.captured = deepcopy(body)
            return True
        return False


@contextmanager
def board_offline(hall):
    server, worker = hall.servers.pop()
    assert server.server_port == urlsplit(hall.base).port
    server.shutdown()
    worker.join()
    server.server_close()
    try:
        yield hall.seat.base
    finally:
        board = serve_classroom(hall.board_path, hall.seat, boundary=server.boundary)
        hall.base = hall._start(board)


def main():
    cut = DropOnce('before', '/hear', lambda body: body.get('seat') == 'B' and body['played']['beat'] == 2)
    hall = Hall()
    try:
        hall.restart(seat_boundary=cut)
        sample = hall.post('/sample')
        room, playback_id = sample['room'], sample['playback_id']
        hall.action(room, 'A', 'A1')
        hall.action(room, 'B', 'B1')
        for _ in range(3):
            hall.play(room)
        assert cut.captured is not None
        delivered = hall.seat.hear('B', PlayedBeat(**cut.captured['played']))
        assert delivered is not None and delivered.attempt_id == 'B1'
        hall.play(room)
        with board_offline(hall):
            try:
                hall.get('/history', room=room)
            except Unavailable:
                pass
            else:
                raise AssertionError('The classroom was reachable during the outage')
            a = hall.seat.evidence(room, 'A', 'A1', playback_id)
            b = hall.seat.evidence(room, 'B', 'B1', playback_id)
            assert a.closed_at == b.closed_at == 4
            assert [item.beat for item in a.beats] == [1, 2, 3, 4]
            assert [item.beat for item in b.beats] == [1, 3, 2, 4]
        assert hall.settle(room, 'A1')['status'] == 'complete'
        assert hall.settle(room, 'B1')['status'] == 'incomplete'
        print('普通场恢复后核签：A1 按序听全，B1 拍数相同但乱序，未听全。')
    finally:
        hall.close()


if __name__ == '__main__':
    main()
