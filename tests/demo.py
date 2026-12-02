from tests.support import Hall, scenario, summary


def main():
    hall = Hall()
    try:
        sample = hall.post('/sample')
        room = sample['room']
        hall.action(room, 'A', 'A1')
        hall.action(room, 'B', 'B1')
        shown = [hall.play(room)['played']['beat']]
        hall.action(room, 'B', 'B1', 'leave')
        hall.play(room, 'pause')
        paused = hall.play(room)
        assert paused['played'] is None and paused['position'] == 1
        hall.play(room, 'resume')
        shown.append(hall.play(room)['played']['beat'])
        hall.action(room, 'B', 'B1')
        shown.extend(hall.play(room)['played']['beat'] for _ in range(2))
        assert shown == [1, 2, 3, 4]
        actual = {
            attempt: [item.beat for item in hall.seat.evidence(room, seat, attempt, sample['playback_id']).beats]
            for seat, attempt in (('A', 'A1'), ('B', 'B1'))
        }
        expected = {'A1': [1, 2, 3, 4], 'B1': [1, 3, 4]}
        assert actual == expected
        report = hall.post('/completion', room=room)
        assert report['all_settled']
        downstream = {row['attempt_id']: summary(row) for row in report['rows']}
        wanted = {
            'A1': {'status': 'complete', 'beats': [1, 2, 3, 4], 'has_receipt': True},
            'B1': {'status': 'incomplete', 'beats': [1, 3, 4], 'has_receipt': False},
        }
        assert downstream == wanted
        alpha = report['rows'][0]
        hall.restart()
        recovered = hall.get('/receipt', receipt_id=alpha['receipt_id'])
        assert recovered == alpha
        assert hall.post('/sample') == sample
        print('甲席完听并复领原首执，乙席缺第二拍，已结为未听全。')
        scenario('V5', {'required': [1, 2, 3, 4], 'played': shown, 'B_absent': [2]}, expected, actual,
                 wanted, downstream, ['edition/timeline.py', 'broadcast/transport.py', 'seat/listen.py',
                                      'cert/eligibility.py', 'lesson/completion.py', 'cert/receipts.py'],
                 '按手工逐拍清单，甲始终在席，乙只错过第二拍。收场和首执对照这两条清单。')
    finally:
        hall.close()


if __name__ == '__main__':
    main()
