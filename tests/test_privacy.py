"""Privacy clearing for hide-details lessons (LISTEN_PRIVACY.md).

These tests drive the real two-server HTTP fixture: the classroom board and the
seat end each run on loopback with their own SQLite files, restarts reuse the
same paths, and request boundaries can drop or capture individual calls.
"""
import json

from broadcast.history import PlayedBeat
from lesson.wire import Problem, Unavailable, connect, request_json
from tests.listening_rehearsal import DropOnce, board_offline
from tests.support import HallTests


PRIVATE_VIEW_KEYS = {'attempt_id', 'status', 'receipt_id', 'edition_id'}


class PrivacyClearTests(HallTests):
    edition_id = None

    def setUp(self):
        super().setUp()
        self.edition_id = self.sample['edition_id']

    def clear_status(self, room, seat, attempt_id, request_id):
        return self.hall.clear_listening(room, seat, attempt_id, request_id)

    def clear_body(self, room, seat, attempt_id, request_id, overrides=None):
        body = {'room': room, 'seat': seat, 'attempt_id': attempt_id, 'request_id': request_id}
        if overrides:
            body.update(overrides)
        return request_json(self.hall.seat.base, '/clear-listening', body=body)

    def seat_counts(self, attempt_id):
        with connect(self.hall.seat_path) as db:
            beats = db.execute(
                'SELECT COUNT(*) FROM heard_beats WHERE attempt_id = ?', (attempt_id,),
            ).fetchone()[0]
            intervals = db.execute(
                'SELECT COUNT(*) FROM listening_intervals WHERE attempt_id = ?', (attempt_id,),
            ).fetchone()[0]
            records = db.execute(
                'SELECT COUNT(*) FROM clear_records WHERE attempt_id = ?', (attempt_id,),
            ).fetchone()[0]
        return beats, intervals, records

    def proof_for(self, room):
        assignment = self.hall.get('/assignment', room=room)
        edition = self.hall.get('/edition', edition_id=assignment['brief']['edition_id'])
        return {
            'edition_id': edition['edition_id'],
            'required_beats': assignment['brief']['required_beats'],
            'beat_count': edition['beat_count'],
            'hide_listening_details': True,
        }

    def test_bullet_one_full_and_gap_clear_while_board_offline(self):
        cut = DropOnce('before', '/hear',
                       lambda body: body.get('seat') == 'B' and body['played']['beat'] == 2)
        self.hall.restart(seat_boundary=cut)
        opened = self.hall.open('priv-one', self.edition_id, hide=True)
        self.assertTrue(opened['hide_listening_details'])
        self.assertEqual(opened['brief']['required_beats'], [1, 2, 3, 4])
        self.hall.action('priv-one', 'A', 'A1')
        self.hall.action('priv-one', 'B', 'B1')
        for _ in range(4):
            self.hall.play('priv-one')
        self.assertIsNotNone(cut.captured)  # B's beat-2 delivery was withheld

        # Both seats hold a durable session-bound completion basis.
        with connect(self.hall.seat_path) as db:
            bases = db.execute(
                'SELECT seat, terminal, hide_details FROM completion_bases WHERE room = ? ORDER BY seat',
                ('priv-one',),
            ).fetchall()
        self.assertEqual([(row['seat'], row['terminal'], row['hide_details']) for row in bases],
                         [('A', 4, 1), ('B', 4, 1)])

        with board_offline(self.hall):
            # Board is down: clearing still succeeds at the seat end.
            status_a, body_a = self.clear_status('priv-one', 'A', 'A1', 'req-A1')
            status_b, body_b = self.clear_status('priv-one', 'B', 'B1', 'req-B1')
        self.assertEqual((status_a, body_a),
                         (200, {'request_id': 'req-A1', 'attempt_id': 'A1', 'status': 'cleared'}))
        self.assertEqual((status_b, body_b),
                         (200, {'request_id': 'req-B1', 'attempt_id': 'B1', 'status': 'cleared'}))

        # Personal beat rows and gap intervals are gone at the seat.
        self.assertEqual(self.seat_counts('A1'), (0, 0, 1))
        self.assertEqual(self.seat_counts('B1'), (0, 0, 1))
        evidence_a = self.hall.seat.evidence('priv-one', 'A', 'A1', opened['playback_id'])
        evidence_b = self.hall.seat.evidence('priv-one', 'B', 'B1', opened['playback_id'])
        self.assertEqual(evidence_a.beats, ())
        self.assertEqual(evidence_b.beats, ())
        self.assertEqual((evidence_a.verdict, evidence_a.proof_edition_id),
                         ('complete', self.edition_id))
        self.assertEqual((evidence_b.verdict, evidence_b.proof_edition_id),
                         ('incomplete', self.edition_id))
        history = self.hall.get('/history', room='priv-one')['played']
        for played in history:
            self.assertIsNone(self.hall.seat.repeat(
                'priv-one', 'A', 'A1', opened['playback_id'], played['played_id']))
            self.assertIsNone(self.hall.seat.repeat(
                'priv-one', 'B', 'B1', opened['playback_id'], played['played_id']))

        # Common broadcast history is untouched and still reads 1,2,3,4.
        self.assertEqual([item['beat'] for item in history], [1, 2, 3, 4])

        # Teacher co-sign after the board is restored: restricted views only.
        settle_a = self.hall.settle('priv-one', 'A1')
        settle_b = self.hall.settle('priv-one', 'B1')
        self.assertEqual(set(settle_a), PRIVATE_VIEW_KEYS)
        self.assertEqual(set(settle_b), PRIVATE_VIEW_KEYS)
        self.assertEqual(settle_a, {
            'attempt_id': 'A1', 'status': 'complete',
            'receipt_id': 'receipt:A1', 'edition_id': self.edition_id,
        })
        self.assertEqual(settle_b, {
            'attempt_id': 'B1', 'status': 'incomplete',
            'receipt_id': None, 'edition_id': self.edition_id,
        })
        receipt = self.hall.get('/receipt', receipt_id='receipt:A1')
        self.assertEqual(set(receipt), PRIVATE_VIEW_KEYS)
        self.assertEqual(receipt, settle_a)

        report = self.hall.post('/completion', room='priv-one')
        self.assertTrue(report['all_settled'])
        self.assertTrue(report['directory_available'])
        self.assertEqual(report['seats'], ['A', 'B'])
        self.assertEqual([row['attempt_id'] for row in report['rows']], ['A1', 'B1'])
        for row in report['rows']:
            self.assertEqual(set(row), PRIVATE_VIEW_KEYS)
        self.assertEqual([row['status'] for row in report['rows']], ['complete', 'incomplete'])

        # Board online tables carry no beat-by-beat personal detail.
        with connect(self.hall.board_path) as db:
            receipt_snapshot = db.execute(
                'SELECT snapshot FROM receipts WHERE receipt_id = ?', ('receipt:A1',),
            ).fetchone()['snapshot']
            settlement_rows = db.execute(
                "SELECT attempt_id, snapshot FROM settlements WHERE room = 'priv-one' ORDER BY attempt_id",
            ).fetchall()
        self.assertEqual(set(json.loads(receipt_snapshot)), PRIVATE_VIEW_KEYS)
        for row in settlement_rows:
            snapshot = json.loads(row['snapshot'])
            self.assertEqual(snapshot['provenance'], [])
            self.assertNotIn('beat', json.dumps(snapshot))

        # Reopen with the same database paths: original results are re-claimed.
        self.hall.restart()
        self.assertEqual(self.hall.settle('priv-one', 'A1'), settle_a)
        self.assertEqual(self.hall.get('/receipt', receipt_id='receipt:A1'), settle_a)
        status, body = self.clear_status('priv-one', 'A', 'A1', 'req-A1')
        self.assertEqual((status, body), (200, body_a))
        self.assertEqual(self.seat_counts('A1'), (0, 0, 1))

        # A successful request id bound to different parameters is a conflict.
        self.assert_problem(
            409, 'clear_request_conflict',
            self.clear_body, 'priv-one', 'A', 'A1', 'req-A1', {'attempt_id': 'A2'},
        )

    def test_bullet_two_reordered_listening_and_cross_room_isolation(self):
        cut = DropOnce('before', '/hear',
                       lambda body: body.get('seat') == 'B' and body['played']['beat'] == 2)
        self.hall.restart(seat_boundary=cut)
        opened = self.hall.open('priv-order', self.edition_id, hide=True)
        playback = opened['playback_id']
        self.hall.action('priv-order', 'A', 'A1')
        self.hall.action('priv-order', 'B', 'B1')
        for _ in range(3):
            self.hall.play('priv-order')
        # Late catch-up delivery after beat 3 was heard: actual order 1,3,2,4.
        late = self.hall.seat.hear('B', PlayedBeat(**cut.captured['played']))
        self.assertIsNotNone(late)
        self.hall.play('priv-order')
        source = self.hall.seat.evidence('priv-order', 'B', 'B1', playback)
        self.assertEqual([item.beat for item in source.beats], [1, 3, 2, 4])

        status, body = self.clear_status('priv-order', 'B', 'B1', 'req-order-B')
        self.assertEqual((status, body['status']), (200, 'cleared'))
        self.assertEqual(self.hall.seat.evidence('priv-order', 'B', 'B1', playback).verdict,
                         'incomplete')
        self.assertEqual(self.hall.settle('priv-order', 'B1')['status'], 'incomplete')

        # An same-edition room must not inherit the old room's beat-2 event.
        other = self.hall.open('priv-other', self.edition_id, hide=True)
        self.hall.action('priv-other', 'B', 'B2')
        for _ in range(4):
            self.hall.play('priv-other')
        other_evidence = self.hall.seat.evidence('priv-other', 'B', 'B2', other['playback_id'])
        self.assertEqual([item.beat for item in other_evidence.beats], [1, 2, 3, 4])
        self.assertTrue(all(item.played_id.startswith('play:priv-other:')
                            for item in other_evidence.beats))
        old_beat_two = cut.captured['played']
        self.assertFalse(old_beat_two['played_id'].startswith('play:priv-other:'))
        status, _ = self.clear_status('priv-other', 'B', 'B2', 'req-other-B')
        self.assertEqual(status, 200)
        self.assertEqual(self.hall.settle('priv-other', 'B2')['status'], 'complete')

        # Replaying the old room's beat 2 after clearance cannot rebuild rows.
        self.assertIsNone(self.hall.seat.hear('B', PlayedBeat(**old_beat_two)))
        self.assertEqual(self.seat_counts('B1'), (0, 0, 1))
        self.assertEqual(self.seat_counts('B2'), (0, 0, 1))

    def test_bullet_three_missing_basis_202_and_lost_reply_reclaim(self):
        drop_end_c = DropOnce('before', '/end', lambda body: body.get('seat') == 'C')
        self.hall.restart(seat_boundary=drop_end_c)
        opened = self.hall.open('priv-pending', self.edition_id, seats=['C', 'D'], hide=True)
        playback = opened['playback_id']
        self.hall.action('priv-pending', 'C', 'C1')
        self.hall.action('priv-pending', 'D', 'D1')
        for _ in range(4):
            self.hall.play('priv-pending')
        self.assertIsNotNone(drop_end_c.captured)

        # No credible basis for C -> 202, and the request id is not bound yet.
        status, body = self.clear_status('priv-pending', 'C', 'C1', 'req-pending-C')
        self.assertEqual(status, 202)
        self.assertEqual(body, {
            'request_id': 'req-pending-C', 'attempt_id': 'C1',
            'status': 'completion_basis_pending',
        })
        with connect(self.hall.seat_path) as db:
            self.assertEqual(db.execute(
                'SELECT COUNT(*) FROM clear_records WHERE request_id = ?',
                ('req-pending-C',),
            ).fetchone()[0], 0)
            self.assertIsNone(db.execute(
                'SELECT 1 FROM completion_bases WHERE room = ? AND seat = ?',
                ('priv-pending', 'C'),
            ).fetchone())

        # Trusted closure still missing at teacher co-sign -> pending view.
        pending = self.hall.settle('priv-pending', 'C1')
        self.assertEqual(pending, {
            'attempt_id': 'C1', 'status': 'pending',
            'receipt_id': None, 'edition_id': self.edition_id,
        })

        # The valid basis arrives (board terminal attestation redelivered).
        self.hall.seat.end('priv-pending', 'C', playback, 4, proof=self.proof_for('priv-pending'))
        basis = self.hall.seat.evidence('priv-pending', 'C', 'C1', playback)
        self.assertEqual(basis.closed_at, 4)
        self.assertEqual([item.beat for item in basis.beats], [1, 2, 3, 4])

        # Drop the successful clear response once, then reopen both ends.
        drop_clear = DropOnce('after', '/clear-listening',
                              lambda body: body.get('request_id') == 'req-pending-C')
        self.hall.restart(seat_boundary=drop_clear)
        with self.assertRaises(Unavailable):
            self.hall.clear_listening('priv-pending', 'C', 'C1', 'req-pending-C')
        with connect(self.hall.seat_path) as db:
            record = db.execute(
                'SELECT verdict, response_json FROM clear_records WHERE request_id = ?',
                ('req-pending-C',),
            ).fetchone()
        self.assertIsNotNone(record)
        self.assertEqual(record['verdict'], 'complete')
        self.assertEqual(json.loads(record['response_json']),
                         {'request_id': 'req-pending-C', 'attempt_id': 'C1', 'status': 'cleared'})

        self.hall.restart()
        # Old beat deliveries replayed after clearance cannot rebuild details.
        for played in self.hall.get('/history', room='priv-pending')['played']:
            self.assertIsNone(self.hall.seat.hear('C', PlayedBeat(**played)))
        self.assertEqual(self.seat_counts('C1'), (0, 0, 1))

        # Same number and same parameters reclaim the established result.
        status, body = self.clear_status('priv-pending', 'C', 'C1', 'req-pending-C')
        self.assertEqual((status, body), (200, {
            'request_id': 'req-pending-C', 'attempt_id': 'C1', 'status': 'cleared'}))
        status, body = self.clear_status('priv-pending', 'C', 'C1', 'req-pending-C')
        self.assertEqual((status, body), (200, {
            'request_id': 'req-pending-C', 'attempt_id': 'C1', 'status': 'cleared'}))

        # Successful number with changed parameters -> 409.
        self.assert_problem(
            409, 'clear_request_conflict',
            self.clear_body, 'priv-pending', 'C', 'C1', 'req-pending-C', {'seat': 'D'},
        )
        # Identity mismatch on a fresh number -> 409; unknown reference -> 404.
        self.assert_problem(
            409, 'attempt_conflict',
            self.clear_body, 'priv-pending', 'D', 'C1', 'req-mismatch',
        )
        self.assert_problem(
            404, 'unknown_attempt',
            self.clear_body, 'priv-pending', 'C', 'missing-attempt', 'req-unknown',
        )
        # Invalid fields -> 400.
        invalid_cases = [
            ('room', ''), ('room', 42), ('seat', None), ('attempt_id', '  '),
            ('request_id', ''), ('request_id', True),
        ]
        for key, value in invalid_cases:
            with self.subTest(field=key, value=value):
                self.assert_problem(
                    400, f'invalid_{key}',
                    self.clear_body, 'priv-pending', 'C', 'C1', 'req-invalid', {key: value},
                )
        with self.assertRaises(Problem) as caught:
            request_json(self.hall.seat.base, '/clear-listening', body={})
        self.assertEqual((caught.exception.status, caught.exception.code), (400, 'invalid_room'))

        # Teacher finally co-signs the reclaimed clearance and reads back the
        # unique first certificate through a reopen.
        settled = self.hall.settle('priv-pending', 'C1')
        self.assertEqual(settled['status'], 'complete')
        self.assertEqual(set(settled), PRIVATE_VIEW_KEYS)
        self.hall.restart()
        self.assertEqual(self.hall.settle('priv-pending', 'C1'), settled)
        self.assertEqual(self.hall.get('/receipt', receipt_id=settled['receipt_id']), settled)

        # D, whose basis was never withheld, clears and settles as complete too.
        status, _ = self.clear_status('priv-pending', 'D', 'D1', 'req-pending-D')
        self.assertEqual(status, 200)
        self.assertEqual(self.hall.settle('priv-pending', 'D1')['status'], 'complete')

    def test_second_request_id_same_attempt_keeps_verdict(self):
        opened = self.hall.open('priv-again', self.edition_id, hide=True)
        self.hall.action('priv-again', 'A', 'A1')
        for _ in range(4):
            self.hall.play('priv-again')
        status, first = self.clear_status('priv-again', 'A', 'A1', 'req-first')
        self.assertEqual((status, first['status']), (200, 'cleared'))
        self.assertEqual(self.hall.seat.evidence(
            'priv-again', 'A', 'A1', opened['playback_id']).verdict, 'complete')
        # A fresh办理号 for the same already-cleared attempt must not flip the
        # conclusion by re-adjudicating the emptied tables.
        status, second = self.clear_status('priv-again', 'A', 'A1', 'req-second')
        self.assertEqual(status, 200)
        self.assertEqual(second, {'request_id': 'req-second', 'attempt_id': 'A1', 'status': 'cleared'})
        self.assertEqual(self.hall.seat.evidence(
            'priv-again', 'A', 'A1', opened['playback_id']).verdict, 'complete')
        self.assertEqual(self.hall.settle('priv-again', 'A1')['status'], 'complete')
        self.assertEqual(self.seat_counts('A1'), (0, 0, 2))

    def test_no_basis_yet_returns_202(self):
        self.hall.open('priv-early', self.edition_id, hide=True)
        self.hall.action('priv-early', 'A', 'A1')
        status, body = self.clear_status('priv-early', 'A', 'A1', 'req-early')
        self.assertEqual(status, 202)
        self.assertEqual(body['status'], 'completion_basis_pending')
        # The legacy evidence terminal number alone must not create a basis.
        self.hall.seat.evidence('priv-early', 'A', 'A1', 'play:priv-early', terminal=1)
        status, body = self.clear_status('priv-early', 'A', 'A1', 'req-early-2')
        self.assertEqual(status, 202)

    def test_open_flag_validation_and_normal_room_unchanged(self):
        self.assert_problem(
            400, 'invalid_hide_listening_details',
            self.hall.post, '/open', room='bad-flag', edition_id=self.edition_id,
            required=[{'segment': 'opening', 'start': 1, 'end': 4}], seats=['A', 'B'],
            hide_listening_details='yes',
        )
        plain = self.hall.open('plain-room', self.edition_id)
        self.assertFalse(plain['hide_listening_details'])
        self.assertFalse(self.hall.get('/assignment', room='plain-room')['hide_listening_details'])
        forced = self.hall.post('/open', room='plain-false', edition_id=self.edition_id,
                                required=[{'segment': 'opening', 'start': 1, 'end': 4}],
                                seats=['A', 'B'], hide_listening_details=False)
        self.assertFalse(forced['hide_listening_details'])
        # /sample always opens an ordinary room.
        self.assertNotIn('hide_listening_details', self.sample)

        # The seeded sample room is ordinary: clearing is refused after the
        # genuine finish, and beat-level evidence/provenance stays available.
        self.hall.action(self.room, 'A', 'A1')
        self.hall.action(self.room, 'B', 'B1')
        for _ in range(4):
            self.hall.play(self.room)
        status, body = self.clear_status(self.room, 'A', 'A1', 'req-normal-A')
        self.assertEqual(status, 409)
        self.assertEqual(body, {'error': 'clear_not_enabled'})
        evidence = self.hall.seat.evidence(self.room, 'A', 'A1', self.playback)
        self.assertEqual([item.beat for item in evidence.beats], [1, 2, 3, 4])
        settled = self.hall.settle(self.room, 'A1')
        self.assertEqual(settled['status'], 'complete')
        self.assertIn('provenance', settled)
        self.assertEqual([item['beat'] for item in settled['provenance']], [1, 2, 3, 4])
        receipt = self.hall.get('/receipt', receipt_id=settled['receipt_id'])
        self.assertEqual(receipt, settled)
