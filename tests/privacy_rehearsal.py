"""New-mode two-seat HTTP rehearsal for hidden listening details.

Runs the three joint drills from LISTEN_PRIVACY.md against real loopback HTTP
servers with separate classroom/seat SQLite files:

1. 甲 listens in order and completes; 乙 misses beat 2 delivery; the board is
   stopped before teacher sign-off; both seat-side clearances succeed while the
   board is down; after recovery 甲 is complete with a re-claimable first
   certificate and 乙 is incomplete; no beat-level personal detail survives in
   either online store or the evidence interface, while common history keeps
   1, 2, 3, 4.
2. 乙's beat 2 is caught up after beat 3 (actual order 1,3,2,4); clearance
   adjudicates incomplete; a same-edition new room cannot borrow the old room's
   beat 2.
3. Withholding the credible completion basis makes clearance return 202 and
   settle stay pending; after the basis arrives, a lost success reply plus
   reopen and old-beat replay still yields the reclaimed cleared result with
   empty details; a successful request id with changed parameters returns 409.

Run:  python3 -B -m tests.privacy_rehearsal
A failed assertion or unexpected status exits non-zero.
"""
from broadcast.history import PlayedBeat
from lesson.wire import Problem, Unavailable, connect, request_json
from tests.listening_rehearsal import DropOnce, board_offline
from tests.support import Hall, scenario


VIEW_KEYS = {'attempt_id', 'status', 'receipt_id', 'edition_id'}


def proof_for(hall, room):
    assignment = hall.get('/assignment', room=room)
    edition = hall.get('/edition', edition_id=assignment['brief']['edition_id'])
    return {
        'edition_id': edition['edition_id'],
        'required_beats': assignment['brief']['required_beats'],
        'beat_count': edition['beat_count'],
        'hide_listening_details': True,
    }


def assert_no_personal_beats(hall, room, seat, attempt_id, playback_id, played):
    with connect(hall.seat_path) as db:
        assert db.execute(
            'SELECT COUNT(*) FROM heard_beats WHERE attempt_id = ?', (attempt_id,),
        ).fetchone()[0] == 0
        assert db.execute(
            'SELECT COUNT(*) FROM listening_intervals WHERE attempt_id = ?', (attempt_id,),
        ).fetchone()[0] == 0
    evidence = hall.seat.evidence(room, seat, attempt_id, playback_id)
    assert evidence.beats == ()
    for item in played:
        assert hall.seat.repeat(room, seat, attempt_id, playback_id, item['played_id']) is None


def drill_one():
    cut = DropOnce('before', '/hear',
                   lambda body: body.get('seat') == 'B' and body['played']['beat'] == 2)
    hall = Hall()
    try:
        hall.restart(seat_boundary=cut)
        sample = hall.post('/sample')
        edition_id = sample['edition_id']
        room = 'priv-drill-one'
        opened = hall.open(room, edition_id, hide=True)
        playback = opened['playback_id']
        hall.action(room, 'A', 'A1')
        hall.action(room, 'B', 'B1')
        for _ in range(4):
            hall.play(room)
        assert cut.captured is not None
        before_a = hall.seat.evidence(room, 'A', 'A1', playback)
        before_b = hall.seat.evidence(room, 'B', 'B1', playback)
        assert [item.beat for item in before_a.beats] == [1, 2, 3, 4]
        assert [item.beat for item in before_b.beats] == [1, 3, 4]
        assert before_a.closed_at == before_b.closed_at == 4

        with board_offline(hall):
            sa, ba = hall.clear_listening(room, 'A', 'A1', 'drill1-req-A')
            sb, bb = hall.clear_listening(room, 'B', 'B1', 'drill1-req-B')
        assert (sa, ba) == (200, {'request_id': 'drill1-req-A', 'attempt_id': 'A1', 'status': 'cleared'})
        assert (sb, bb) == (200, {'request_id': 'drill1-req-B', 'attempt_id': 'B1', 'status': 'cleared'})

        history = hall.get('/history', room=room)['played']
        assert [item['beat'] for item in history] == [1, 2, 3, 4]
        assert_no_personal_beats(hall, room, 'A', 'A1', playback, history)
        assert_no_personal_beats(hall, room, 'B', 'B1', playback, history)

        alpha = hall.settle(room, 'A1')
        beta = hall.settle(room, 'B1')
        assert set(alpha) == VIEW_KEYS and set(beta) == VIEW_KEYS
        assert alpha == {'attempt_id': 'A1', 'status': 'complete',
                          'receipt_id': 'receipt:A1', 'edition_id': edition_id}
        assert beta == {'attempt_id': 'B1', 'status': 'incomplete',
                        'receipt_id': None, 'edition_id': edition_id}
        assert hall.get('/receipt', receipt_id='receipt:A1') == alpha
        report = hall.post('/completion', room=room)
        assert report['all_settled'] and report['directory_available']
        assert [row['status'] for row in report['rows']] == ['complete', 'incomplete']
        for row in report['rows']:
            assert set(row) == VIEW_KEYS

        hall.restart()
        assert hall.settle(room, 'A1') == alpha
        assert hall.get('/receipt', receipt_id=alpha['receipt_id']) == alpha
        status, body = hall.clear_listening(room, 'A', 'A1', 'drill1-req-A')
        assert (status, body) == (200, ba)
        try:
            request_json(hall.seat.base, '/clear-listening', body={
                'room': room, 'seat': 'A', 'attempt_id': 'A2', 'request_id': 'drill1-req-A'})
        except Problem as error:
            assert (error.status, error.code) == (409, 'clear_request_conflict')
        else:
            raise AssertionError('changed parameters on a successful request id must conflict')

        print('演练一：馆台停机期间两席清除成功；恢复后甲按序听全签发首执，乙漏第2拍结为未听全；明细为空，共同历史仍为 1、2、3、4。')
        scenario('PRIV.1.offline_clear',
                 {'room': room, 'hide_listening_details': True, 'B_missing_beat': 2},
                 {'A1': 'complete', 'B1': 'incomplete'},
                 {'A1': [1, 2, 3, 4], 'B1_before_clear': [1, 3, 4],
                  'history': [1, 2, 3, 4], 'seat_rows_after_clear': 0},
                 {'A1': alpha, 'B1': beta},
                 {'settle_A': alpha, 'settle_B': beta, 'completion_rows': report['rows']},
                 ['lesson/assignment.py', 'seat/clearance.py', 'seat/http_api.py',
                  'seat/evidence.py', 'cert/closeout.py', 'cert/issue.py', 'lesson/http_api.py'],
                 '停馆台前依据为本场 /end 完播 attestation；清除删除 heard_beats 与 intervals，'
                 '教师只见任次、结论、首执号和固定校样号。')
    finally:
        hall.close()


def drill_two():
    cut = DropOnce('before', '/hear',
                   lambda body: body.get('seat') == 'B' and body['played']['beat'] == 2)
    hall = Hall()
    try:
        hall.restart(seat_boundary=cut)
        sample = hall.post('/sample')
        edition_id = sample['edition_id']
        room = 'priv-drill-two'
        opened = hall.open(room, edition_id, hide=True)
        playback = opened['playback_id']
        hall.action(room, 'A', 'A1')
        hall.action(room, 'B', 'B1')
        for _ in range(3):
            hall.play(room)
        late = hall.seat.hear('B', PlayedBeat(**cut.captured['played']))
        assert late is not None and late.attempt_id == 'B1'
        hall.play(room)
        order = hall.seat.evidence(room, 'B', 'B1', playback).beats
        assert [item.beat for item in order] == [1, 3, 2, 4]

        status, body = hall.clear_listening(room, 'B', 'B1', 'drill2-req-B')
        assert status == 200 and body['status'] == 'cleared'
        assert hall.seat.evidence(room, 'B', 'B1', playback).verdict == 'incomplete'
        assert hall.settle(room, 'B1')['status'] == 'incomplete'

        other = 'priv-drill-two-cross'
        opened_other = hall.open(other, edition_id, hide=True)
        hall.action(other, 'B', 'B2')
        for _ in range(4):
            hall.play(other)
        other_evidence = hall.seat.evidence(other, 'B', 'B2', opened_other['playback_id'])
        assert [item.beat for item in other_evidence.beats] == [1, 2, 3, 4]
        assert all(item.played_id.startswith(f'play:{other}:') for item in other_evidence.beats)
        old_beat_two = cut.captured['played']
        assert old_beat_two['played_id'] == f'play:{room}:2'
        status, _ = hall.clear_listening(other, 'B', 'B2', 'drill2-req-B2')
        assert status == 200
        cross_settled = hall.settle(other, 'B2')
        assert cross_settled['status'] == 'complete'
        assert set(cross_settled) == VIEW_KEYS

        assert hall.seat.hear('B', PlayedBeat(**old_beat_two)) is None
        with connect(hall.seat_path) as db:
            assert db.execute('SELECT COUNT(*) FROM heard_beats WHERE attempt_id = ?', ('B1',)).fetchone()[0] == 0
            assert db.execute('SELECT COUNT(*) FROM heard_beats WHERE attempt_id = ?', ('B2',)).fetchone()[0] == 0

        print('演练二：第2拍在第3拍后补到形成 1、3、2、4 乱序，清除后乙结为未听全；同版新场的第2拍不被旧场坐标充抵。')
        scenario('PRIV.2.reorder_cross_room',
                 {'B_catchup_after_beat': 3, 'actual_order': [1, 3, 2, 4],
                  'cross_room_same_coordinate': True},
                 {'B1': 'incomplete', 'B2_new_room': 'complete'},
                 {'B1_order': [1, 3, 2, 4], 'B2_order': [1, 2, 3, 4],
                  'B2_played_prefix': f'play:{other}:'},
                 {'B1': 'incomplete', 'B2': 'complete'},
                 {'settle_B1': 'incomplete', 'settle_B2': cross_settled},
                 ['seat/clearance.py', 'seat/listen.py', 'cert/eligibility.py', 'cert/closeout.py'],
                 '按实际听序过滤必听拍后与固定必听拍表逐项比较；乱序即未听全；依据按场和 playback 绑定。')
    finally:
        hall.close()


def drill_three():
    drop_end = DropOnce('before', '/end', lambda body: body.get('seat') == 'C')
    hall = Hall()
    try:
        hall.restart(seat_boundary=drop_end)
        sample = hall.post('/sample')
        edition_id = sample['edition_id']
        room = 'priv-drill-three'
        opened = hall.open(room, edition_id, seats=['C', 'D'], hide=True)
        playback = opened['playback_id']
        hall.action(room, 'C', 'C1')
        hall.action(room, 'D', 'D1')
        for _ in range(4):
            hall.play(room)
        assert drop_end.captured is not None

        status, body = hall.clear_listening(room, 'C', 'C1', 'drill3-req-C')
        assert status == 202
        assert body == {'request_id': 'drill3-req-C', 'attempt_id': 'C1',
                        'status': 'completion_basis_pending'}
        pending = hall.settle(room, 'C1')
        assert pending == {'attempt_id': 'C1', 'status': 'pending',
                          'receipt_id': None, 'edition_id': edition_id}

        # Credible basis arrives via the board terminal attestation.
        hall.seat.end(room, 'C', playback, 4, proof=proof_for(hall, room))
        evidence = hall.seat.evidence(room, 'C', 'C1', playback)
        assert evidence.closed_at == 4 and [item.beat for item in evidence.beats] == [1, 2, 3, 4]

        drop_reply = DropOnce('after', '/clear-listening',
                              lambda body: body.get('request_id') == 'drill3-req-C')
        hall.restart(seat_boundary=drop_reply)
        try:
            hall.clear_listening(room, 'C', 'C1', 'drill3-req-C')
        except Unavailable:
            pass
        else:
            raise AssertionError('the dropped success reply should surface as unavailable')
        with connect(hall.seat_path) as db:
            record = db.execute(
                'SELECT verdict, response_json FROM clear_records WHERE request_id = ?',
                ('drill3-req-C',),
            ).fetchone()
        assert record is not None and record['verdict'] == 'complete'

        hall.restart()
        for played in hall.get('/history', room=room)['played']:
            assert hall.seat.hear('C', PlayedBeat(**played)) is None
        status, body = hall.clear_listening(room, 'C', 'C1', 'drill3-req-C')
        assert status == 200 and body == {'request_id': 'drill3-req-C', 'attempt_id': 'C1',
                                          'status': 'cleared'}
        status, body_again = hall.clear_listening(room, 'C', 'C1', 'drill3-req-C')
        assert (status, body_again) == (200, body)

        try:
            request_json(hall.seat.base, '/clear-listening', body={
                'room': room, 'seat': 'D', 'attempt_id': 'C1', 'request_id': 'drill3-req-C'})
        except Problem as error:
            assert (error.status, error.code) == (409, 'clear_request_conflict')
        else:
            raise AssertionError('reusing a successful number with changed params must 409')

        settled = hall.settle(room, 'C1')
        assert settled['status'] == 'complete' and set(settled) == VIEW_KEYS
        hall.restart()
        assert hall.settle(room, 'C1') == settled
        assert hall.get('/receipt', receipt_id=settled['receipt_id']) == settled

        status_d, _ = hall.clear_listening(room, 'D', 'D1', 'drill3-req-D')
        assert status_d == 200
        assert hall.settle(room, 'D1')['status'] == 'complete'

        print('演练三：缺可信完播依据时清除 202、核签 pending；依据到齐后失答重开、旧拍重投均不能重建明细，'
              '同号同参领回 cleared 原结果，改参 409。')
        scenario('PRIV.3.pending_reclaim',
                 {'basis_withheld': '/end C', 'first_clear_status': 202, 'pending_settle': True,
                  'lost_success_reply': True, 'restart': True, 'old_beat_replay': True},
                 {'clear_after_basis': 'cleared', 'C1_settle': 'complete', 'param_change': 409},
                 {'reclaimed_body': body, 'detail_rows_after_replay': 0,
                  'receipt_readback': settled},
                 {'first_clear': 202, 'pending_settle_status': 'pending', 'final_settle_status': 'complete'},
                 {'first_clear': status, 'pending_settle': pending, 'final_settle': settled,
                  'reclaim': body},
                 ['seat/clearance.py', 'seat/http_api.py', 'cert/closeout.py',
                  'cert/issue.py', 'lesson/wire.py'],
                 '202 不绑定办理号；成功记录持久化于席端库，失答和重开后同号同参返回同一响应。')
    finally:
        hall.close()


def main():
    drill_one()
    drill_two()
    drill_three()
    print('PRIVACY_REHEARSAL_PASS 三场隐去明细两席 HTTP 演练全部通过。', flush=True)


if __name__ == '__main__':
    main()
