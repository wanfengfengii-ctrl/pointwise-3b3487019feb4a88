from broadcast.history import PlayedBeat
from tests.support import HallTests


class ListenTests(HallTests):
    def test_pause(self):
        self.admit_both()
        first = self.hall.play(self.room)
        self.assertEqual((first['played']['beat'], first['played']['sequence']), (1, 1))
        history = self.hall.get('/history', room=self.room)
        before = [self.hear('A', 'A1'), self.hear('B', 'B1')]
        self.assertEqual(self.hall.play(self.room, 'pause')['state'], 'paused')
        self.assertEqual(self.hall.play(self.room, 'pause')['position'], 1)
        self.assertEqual(self.hall.play(self.room), {
            'state': 'paused', 'position': 1, 'played': None, 'deliveries': [],
        })
        self.assertEqual(self.hall.get('/history', room=self.room), history)
        self.assertEqual([self.hear('A', 'A1'), self.hear('B', 'B1')], before)
        self.assertEqual(self.hall.play(self.room, 'resume')['position'], 1)
        second = self.hall.play(self.room)['played']
        self.assertEqual((second['beat'], second['sequence'], second['playback_id']), (2, 2, self.playback))
        for seat, attempt in (('A', 'A1'), ('B', 'B1')):
            self.assertEqual([item.beat for item in self.hear(seat, attempt).beats], [1, 2])

    def test_resume_original_order_and_finished_reject(self):
        sparse = self.hall.post('/freeze', revision_id='night-r1', beats=[
            {'beat': 4, 'segment': 'opening', 'offset': 1},
            {'beat': 8, 'segment': 'opening', 'offset': 3},
        ])
        self.hall.open('sparse', sparse['edition_id'], required=[{'segment': 'opening', 'start': 1, 'end': 3}])
        self.hall.action('sparse', 'A', 'A-sparse')
        first = self.hall.play('sparse')['played']
        self.hall.play('sparse', 'pause')
        self.hall.play('sparse', 'resume')
        terminal = self.hall.play('sparse')
        self.assertEqual((first['beat'], terminal['played']['beat'], terminal['state']), (4, 8, 'finished'))
        for action in ('advance', 'pause', 'resume'):
            self.assert_problem(409, 'playback_finished', self.hall.play, 'sparse', action)
        self.assertEqual([item['sequence'] for item in self.hall.get('/history', room='sparse')['played']], [1, 2])
        self.assertEqual(self.hall.settle('sparse', 'A-sparse')['status'], 'complete')

    def test_read_only_history_and_duplicate_delivery(self):
        self.admit_both()
        first = self.hall.play(self.room)['played']
        self.hall.play(self.room, 'pause')
        self.hall.play(self.room, 'resume')
        second = self.hall.play(self.room)['played']
        original = self.hear('A', 'A1').beats
        retry = self.hall.seat.hear('A', PlayedBeat(**second))
        self.assertEqual(retry, original[-1])
        for _ in range(2):
            self.assertEqual(self.hall.get('/history', room=self.room)['played'], [first, second])
        self.assertEqual(self.hear('A', 'A1').beats, original)
        self.assertEqual([item.played_id for item in self.hear('B', 'B1').beats],
                         [first['played_id'], second['played_id']])

    def test_seat_identity(self):
        self.hall.action(self.room, 'A', 'A1')
        self.hall.play(self.room)
        original = self.hear('A', 'A1')
        self.assert_problem(409, 'attempt_conflict', self.hall.action, self.room, 'B', 'A1')
        self.assert_problem(409, 'attempt_conflict', self.hall.action, self.room, 'B', 'A1', 'leave')
        self.assertEqual(self.hear('A', 'A1'), original)
        self.hall.play(self.room)
        self.assertEqual([item.beat for item in self.hear('A', 'A1').beats], [1, 2])

    def test_other_room(self):
        self.hall.action(self.room, 'A', 'A1')
        self.hall.play(self.room)
        self.hall.open('other-room', self.sample['edition_id'])
        previous = self.hear('A', 'A1')
        self.assert_problem(409, 'attempt_conflict', self.hall.action, 'other-room', 'A', 'A1')
        self.assertEqual(self.hear('A', 'A1'), previous)
        self.assertEqual(self.hall.post('/completion', room='other-room')['rows'], [])

    def test_new_attempt_in_same_room_keeps_old_interval(self):
        self.hall.action(self.room, 'A', 'A1')
        self.hall.play(self.room)
        self.assert_problem(409, 'seat_occupied', self.hall.action, self.room, 'A', 'A2')
        self.hall.action(self.room, 'A', 'A1', 'leave')
        self.hall.action(self.room, 'A', 'A2')
        for _ in range(3):
            self.hall.play(self.room)
        rows = self.hall.post('/completion', room=self.room)['rows']
        self.assertEqual([(row['attempt_id'], row['status'], len(row['provenance'])) for row in rows],
                         [('A1', 'incomplete', 1), ('A2', 'incomplete', 3)])
