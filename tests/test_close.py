from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from broadcast.history import PlayedBeat
from broadcast.session import get_session
from cert.eligibility import evaluate_eligibility
from lesson.assignment import get_assignment
from lesson.wire import Unavailable, connect
from tests.support import HallTests, beats, scenario, summary


class LastBeatBoundary:
    def __init__(self, phase):
        self.phase = phase
        self.interrupted = False

    def __call__(self, phase, path, data):
        if (phase, path, data.get('seat')) == (self.phase, '/hear', 'A') and data['played']['beat'] == 4:
            self.interrupted = True
            return True
        return self.interrupted and path == '/evidence' and data.get('attempt_id') == 'A1' and phase == 'before'


class CloseTests(HallTests):
    def play_gap(self):
        self.admit_both()
        first = self.hall.play(self.room)['played']
        self.hall.action(self.room, 'B', 'B1', 'leave')
        second = self.hall.play(self.room)['played']
        self.hall.action(self.room, 'B', 'B1')
        third = self.hall.play(self.room)['played']
        last = self.hall.play(self.room)
        return [first, second, third, last['played']], last['deliveries']

    def test_reentry_gap(self):
        played, _ = self.play_gap()
        report = self.hall.post('/completion', room=self.room)
        self.assertTrue(report['all_settled'])
        alpha, beta = report['rows']
        self.assertEqual((alpha['attempt_id'], beta['attempt_id']), ('A1', 'B1'))
        self.assertEqual(summary(alpha), {'status': 'complete', 'beats': [1, 2, 3, 4], 'has_receipt': True})
        self.assertEqual(summary(beta), {'status': 'incomplete', 'beats': [1, 3, 4], 'has_receipt': False})
        self.assertEqual(alpha['provenance'], played)
        self.assertEqual(beta['provenance'], [played[0], played[2], played[3]])
        intervals = [row.interval_id for row in self.hear('B', 'B1').beats]
        self.assertNotEqual(intervals[0], intervals[1])
        self.assertEqual(intervals[1], intervals[2])

    def test_zero_heard(self):
        self.admit_both()
        self.hall.action(self.room, 'B', 'B1', 'leave')
        self.hall.action(self.room, 'B', 'B1', 'leave')
        early = self.hall.settle(self.room, 'B1')
        self.assertEqual(summary(early), {'status': 'pending', 'beats': [], 'has_receipt': False})
        for _ in range(4):
            self.hall.play(self.room)
        result = self.hall.settle(self.room, 'B1')
        self.assertEqual(summary(result), {'status': 'incomplete', 'beats': [], 'has_receipt': False})
        self.assert_problem(409, 'attempt_closed', self.hall.action, self.room, 'B', 'B1')
        self.assertEqual(self.hall.settle(self.room, 'A1')['status'], 'complete')

    def test_required_order(self):
        required = [{'segment': 'opening', 'start': 4, 'end': 4}, {'segment': 'opening', 'start': 1, 'end': 1}]
        opened = self.hall.open('order', self.sample['edition_id'], required=required)
        self.assertEqual(opened['brief']['required_beats'], [1, 4])
        self.hall.action('order', 'A', 'A-order')
        for _ in range(4):
            self.hall.play('order')
        source = self.hall.seat.evidence('order', 'A', 'A-order', opened['playback_id'])
        self.assertEqual([item.beat for item in source.beats], [1, 2, 3, 4])
        self.assertEqual(self.hall.settle('order', 'A-order')['status'], 'complete')
        reverse = tuple(replace(item, heard_order=index) for index, item in enumerate(reversed(source.beats), 1))
        with connect(self.hall.board_path) as db:
            decision = evaluate_eligibility(db, get_assignment(db, 'order'), get_session(db, 'order'),
                                            'A', 'A-order', replace(source, beats=reverse))
        self.assertEqual(decision.status, 'incomplete')
        self.assertEqual([item.beat for item in decision.provenance], [4, 3, 2, 1])

    def test_last_reply_loss(self):
        self._last_beat_interruption('after')

    def test_before_hear(self):
        self._last_beat_interruption('before')

    def _last_beat_interruption(self, phase):
        boundary = LastBeatBoundary(phase)
        self.hall.restart(seat_boundary=boundary)
        first, deliveries = self.play_gap()
        self.assertEqual(deliveries, [{'seat': 'A', 'status': 'pending'}, {'seat': 'B', 'status': 'heard'}])
        before = self.hall.post('/completion', room=self.room)
        found_before = {row['attempt_id']: summary(row) for row in before['rows']}
        expected_before = {
            'A1': {'status': 'pending', 'beats': [], 'has_receipt': False},
            'B1': {'status': 'incomplete', 'beats': [1, 3, 4], 'has_receipt': False},
        }
        self.assertEqual(found_before, expected_before, 'JOINT_LISTENING_SETTLEMENT first closeout')
        self.assertFalse(before['all_settled'])
        self.hall.restart()
        self.assertEqual(self.hall.get('/history', room=self.room)['played'], first)
        after = self.hall.post('/completion', room=self.room)
        found_after = {row['attempt_id']: summary(row) for row in after['rows']}
        expected_alpha = {'status': 'complete', 'beats': [1, 2, 3, 4], 'has_receipt': True}
        if phase == 'before':
            expected_alpha = {'status': 'incomplete', 'beats': [1, 2, 3], 'has_receipt': False}
        expected_after = {'A1': expected_alpha, 'B1': expected_before['B1']}
        self.assertEqual(found_after, expected_after, 'JOINT_LISTENING_SETTLEMENT recovered closeout')
        self.assertTrue(after['all_settled'])
        alpha, beta = after['rows']
        self.assertEqual(alpha['provenance'], first if phase == 'after' else first[:3])
        self.assertEqual(beta, before['rows'][1])
        self.assertEqual(self.hall.settle(self.room, 'A1'), alpha)
        self.assertEqual(self.hall.settle(self.room, 'B1'), beta)
        if phase == 'after':
            self.assertEqual(self.hall.get('/receipt', receipt_id=alpha['receipt_id']), alpha)
        else:
            self.assert_problem(404, 'unknown_receipt', self.hall.get, '/receipt', receipt_id='receipt:A1')
        actual = {}
        for seat, attempt in (('A', 'A1'), ('B', 'B1')):
            evidence = self.hear(seat, attempt)
            self.assertEqual(evidence.closed_at, 4)
            actual[attempt] = [item.beat for item in evidence.beats]
        expected = {'A1': expected_alpha['beats'], 'B1': [1, 3, 4]}
        self.assertEqual(actual, expected)
        case = 'V6.joint_incident' if phase == 'after' else 'V6.before_hear'
        scenario(case, {'played': [1, 2, 3, 4], 'B_absent': [2], 'A_disconnect': phase}, expected, actual,
                 {'first': expected_before, 'reopened': expected_after},
                 {'first': found_before, 'reopened': found_after},
                 ['broadcast/dispatch.py', 'seat/http_api.py', 'seat/listen.py', 'seat/evidence.py',
                  'cert/eligibility.py', 'cert/closeout.py', 'lesson/completion.py'],
                 '手工沿进退席和末拍断点列出实听。末拍提交前后分别为三拍和四拍，乙都漏第二拍。')

    def test_repeat_report(self):
        played, _ = self.play_gap()
        self.hall.restart()
        original = self.hear('A', 'A1')
        for _ in range(2):
            result = self.hall.seat.repeat(self.room, 'A', 'A1', self.playback, played[-1]['played_id'])
            self.assertEqual(result, original.beats[-1])
        self.assertIsNone(self.hall.seat.repeat(self.room, 'B', 'B1', self.playback, played[1]['played_id']))
        self.assertIsNone(self.hall.seat.hear('B', PlayedBeat(**played[1])))
        self.assertEqual(self.hear('A', 'A1'), original)
        self.assertEqual(beats(self.hall.settle(self.room, 'B1')), [1, 3, 4])

    def test_lost_end_notification_can_be_reconciled(self):
        def lose_end(phase, path, data):
            return (phase, path, data.get('seat')) == ('before', '/end', 'A')

        self.hall.restart(seat_boundary=lose_end)
        self.admit_both()
        for _ in range(4):
            self.hall.play(self.room)
        self.assertIsNone(self.hear('A', 'A1').closed_at)
        self.assertEqual(self.hear('B', 'B1').closed_at, 4)
        self.hall.restart()
        self.assertEqual(self.hall.settle(self.room, 'A1')['status'], 'complete')
        self.assertEqual(self.hear('A', 'A1').closed_at, 4)

    def test_replay_receipt(self):
        lose_response = {'armed': True}

        def lose_settle(phase, path, data):
            if (phase, path, data.get('attempt_id')) == ('after', '/settle', 'A1') and lose_response['armed']:
                lose_response['armed'] = False
                return True
            return False

        self.hall.restart(board_boundary=lose_settle)
        played, _ = self.play_gap()
        with self.assertRaises(Unavailable):
            self.hall.settle(self.room, 'A1')
        original = self.hall.get('/receipt', receipt_id='receipt:A1')
        self.assertEqual(original['provenance'], played)
        self.hall.open('next-room', self.sample['edition_id'])
        self.hall.action('next-room', 'A', 'A2')
        for _ in range(4):
            self.hall.play('next-room')
        new = self.hall.settle('next-room', 'A2')
        self.assertNotEqual(new['provenance'], original['provenance'])
        self.hall.restart()
        self.assertEqual(self.hall.get('/receipt', receipt_id=original['receipt_id']), original)
        self.assertEqual(self.hall.settle(self.room, 'A1'), original)
        self.assert_problem(404, 'unknown_receipt', self.hall.get, '/receipt', receipt_id='missing')

    def test_concurrent_resettle(self):
        self.hall.action(self.room, 'A', 'A1')
        for _ in range(4):
            self.hall.play(self.room)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.hall.settle, self.room, 'A1')
            second = pool.submit(self.hall.settle, self.room, 'A1')
            settled = first.result()
            self.assertEqual(settled, second.result())
        self.assertEqual(settled['status'], 'complete')
        self.assertEqual(self.hall.get('/receipt', receipt_id=settled['receipt_id']), settled)
        with connect(self.hall.board_path) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM receipts').fetchone()[0], 1)

    def test_fresh_attempt(self):
        self.play_gap()
        original = self.hall.settle(self.room, 'B1')
        self.assertEqual(summary(original), {'status': 'incomplete', 'beats': [1, 3, 4], 'has_receipt': False})
        self.hall.open('repeat-room', self.sample['edition_id'])
        self.assert_problem(409, 'attempt_conflict', self.hall.action, 'repeat-room', 'B', 'B1')
        self.hall.action('repeat-room', 'B', 'B2')
        for _ in range(4):
            self.hall.play('repeat-room')
        new = self.hall.settle('repeat-room', 'B2')
        self.assertEqual(summary(new), {'status': 'complete', 'beats': [1, 2, 3, 4], 'has_receipt': True})
        self.hall.restart()
        old_report = self.hall.post('/completion', room=self.room)
        new_report = self.hall.post('/completion', room='repeat-room')
        self.assertEqual(old_report['rows'][1], original)
        self.assertEqual(new_report['rows'], [new])
        self.assertEqual(self.hall.settle(self.room, 'B1'), original)
        self.assertEqual(self.hall.get('/receipt', receipt_id=new['receipt_id']), new)
