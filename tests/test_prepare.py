from tests.support import HallTests, scenario


class PrepareTests(HallTests):
    def test_frozen_edition(self):
        opening = self.hall.get('/edition', edition_id=self.sample['edition_id'])
        assignment = self.hall.get('/assignment', room=self.room)
        self.hall.post('/revision', revision_id='night-r2', recording_id='night-reading',
                       segments=[{'segment': 'opening', 'length': 5}])
        corrected = self.hall.post('/freeze', revision_id='night-r2', beats=[
            {'beat': 1, 'segment': 'opening', 'offset': 5},
        ])
        self.assertEqual(corrected['revision_id'], 'night-r2')
        self.assertEqual(corrected['beats'], [{'beat': 1, 'segment': 'opening', 'offset': 5}])
        self.assertEqual(self.hall.get('/edition', edition_id=opening['edition_id']), opening)
        self.assertEqual(self.hall.get('/assignment', room=self.room), assignment)
        original = self.hall.get('/revision', revision_id='night-r1')
        self.assertEqual(original['segments'], [{'segment': 'opening', 'length': 4}])
        self.assertEqual([(cue['beat'], cue['segment'], cue['offset']) for cue in opening['beats']],
                         [(1, 'opening', 1), (2, 'opening', 2), (3, 'opening', 3), (4, 'opening', 4)])
        self.assert_problem(409, 'revision_conflict', self.hall.post, '/revision',
                            revision_id='night-r1', recording_id='night-reading',
                            segments=[{'segment': 'opening', 'length': 5}])
        played = self.hall.play(self.room)['played']
        self.assertEqual((played['revision_id'], played['offset']), ('night-r1', 1))

    def test_empty_edition(self):
        self.assert_problem(400, 'empty_edition', self.hall.post, '/freeze',
                            revision_id=self.sample['revision_id'], beats=[])
        self.assert_problem(404, 'unknown_edition', self.hall.get, '/edition', edition_id='edition-2')
        valid = self.hall.post('/freeze', revision_id=self.sample['revision_id'], beats=[
            {'beat': 3, 'segment': 'opening', 'offset': 3},
        ])
        self.assertEqual((valid['edition_id'], valid['beat_count']), ('edition-2', 1))

    def test_invalid_source(self):
        for cue, error in (
            ({'beat': 1, 'segment': 'absent', 'offset': 1}, 'unknown_source_segment'),
            ({'beat': 1, 'segment': 'opening', 'offset': 5}, 'source_offset_out_of_range'),
            ({'beat': True, 'segment': 'opening', 'offset': 1}, 'invalid_beat'),
        ):
            with self.subTest(cue=cue):
                self.assert_problem(400, error, self.hall.post, '/freeze', revision_id='night-r1', beats=[cue])
        self.assert_problem(404, 'unknown_revision', self.hall.post, '/freeze',
                            revision_id='absent', beats=[{'beat': 1, 'segment': 'opening', 'offset': 1}])
        self.assert_problem(404, 'unknown_edition', self.hall.get, '/edition', edition_id='edition-2')

    def test_invalid_order(self):
        self.hall.post('/revision', revision_id='ordered', recording_id='night-reading',
                       segments=[{'segment': 'z', 'length': 3}, {'segment': 'a', 'length': 2}])
        cases = [((2, 'z', 1), (1, 'z', 2)), ((1, 'a', 1), (2, 'z', 1)),
                 ((1, 'z', 2), (2, 'z', 1)), ((1, 'z', 1), (1, 'a', 1))]
        for case in cases:
            with self.subTest(case=case):
                rows = [dict(zip(('beat', 'segment', 'offset'), item)) for item in case]
                self.assert_problem(400, 'invalid_beat_order', self.hall.post, '/freeze',
                                    revision_id='ordered', beats=rows)

    def test_required_scope(self):
        ranges = [{'segment': 'opening', 'start': 3, 'end': 4},
                  {'segment': 'opening', 'start': 1, 'end': 1},
                  {'segment': 'opening', 'start': 4, 'end': 4}]
        assignment = self.hall.open('projected', self.sample['edition_id'], required=ranges)
        actual = assignment['brief']['required_beats']
        self.assertEqual(actual, [1, 3, 4])
        self.assertEqual(assignment['roster']['seats'], ['A', 'B'])
        self.hall.action('projected', 'B', 'B-projected')
        self.hall.play('projected')
        self.hall.action('projected', 'B', 'B-projected', 'leave')
        self.hall.play('projected')
        self.hall.action('projected', 'B', 'B-projected')
        self.hall.play('projected')
        self.hall.play('projected')
        result = self.hall.settle('projected', 'B-projected')
        downstream = {'status': result['status'], 'receipt': result['receipt_id'] is not None}
        expected = {'status': 'complete', 'receipt': True}
        self.assertEqual(downstream, expected)
        scenario('V1.required_scope', {'ranges': ranges, 'heard': [1, 3, 4]}, [1, 3, 4], actual,
                 expected, downstream, ['lesson/brief.py', 'cert/eligibility.py', 'cert/issue.py'],
                 '手工取两个范围的并集并按 1、2、3、4 读出 1、3、4。缺第二拍仍满足指定范围。')

    def test_open_invalid(self):
        self.assert_problem(404, 'unknown_edition', self.hall.open, 'invalid', 'missing')
        self.assert_problem(400, 'required_range_out_of_bounds', self.hall.open, 'invalid', self.sample['edition_id'],
                            required=[{'segment': 'opening', 'start': 1, 'end': 5}])
        self.assert_problem(400, 'duplicate_seat', self.hall.open, 'invalid', self.sample['edition_id'], seats=['A', 'A'])
        self.assert_problem(404, 'unknown_room', self.hall.get, '/history', room='invalid')
        self.hall.open('invalid', self.sample['edition_id'])
        self.assertEqual(self.hall.get('/history', room='invalid')['played'], [])

    def test_seed_repeat(self):
        self.hall.post('/revision', revision_id='night-correction', recording_id='night-reading',
                       segments=[{'segment': 'opening', 'length': 6}])
        self.hall.open('extra', self.sample['edition_id'])
        self.hall.action(self.room, 'A', 'A1')
        for _ in range(4):
            self.hall.play(self.room)
        signed = self.hall.settle(self.room, 'A1')
        self.assertEqual(signed['status'], 'complete')
        self.hall.restart()
        self.assertEqual(self.hall.post('/sample'), self.sample)
        revised = self.hall.get('/revision', revision_id='night-correction')
        self.assertEqual(revised['segments'][0]['length'], 6)
        self.assertEqual(self.hall.get('/assignment', room='extra')['room'], 'extra')
        self.assertEqual(self.hall.get('/receipt', receipt_id=signed['receipt_id']), signed)
        self.assertEqual(len(self.hall.get('/history', room=self.room)['played']), 4)
