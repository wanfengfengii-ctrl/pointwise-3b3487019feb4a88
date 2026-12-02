"""Seat-side listening-detail clearance for hide-details sessions.

A clearance is only possible once the seat has durable, session-bound evidence
that the board actually completed the fixed broadcast for this attempt's
playback (the board's terminal ``/end`` attestation, stored as a completion
basis).  The terminal number carried by the legacy ``/evidence`` entry alone
never creates that basis, and broadcasts/documents of another room or another
playback can never qualify this attempt.

On success every beat-level personal row (heard beats and the interval gap
structure) for the attempt is deleted; only the idempotent clearance record
and a compact adjudicated conclusion survive.  Late or replayed ``/hear``
deliveries cannot recreate the details because the attempt is sealed and its
open intervals are gone.
"""
import json

from lesson.wire import Problem, Reply, encode, text
from seat.admission import get_attempt
from seat.listen import list_heard_beats


SCHEMA = '''
CREATE TABLE IF NOT EXISTS room_proofs (
    room TEXT NOT NULL,
    playback_id TEXT NOT NULL,
    edition_id TEXT NOT NULL,
    required_beats TEXT NOT NULL,
    beat_count INTEGER,
    hide_details INTEGER NOT NULL CHECK (hide_details IN (0, 1)),
    PRIMARY KEY (room, playback_id)
);
CREATE TABLE IF NOT EXISTS completion_bases (
    room TEXT NOT NULL,
    seat TEXT NOT NULL,
    playback_id TEXT NOT NULL,
    edition_id TEXT NOT NULL,
    terminal INTEGER NOT NULL CHECK (terminal > 0),
    beat_count INTEGER,
    required_beats TEXT NOT NULL,
    hide_details INTEGER NOT NULL CHECK (hide_details IN (0, 1)),
    PRIMARY KEY (room, seat, playback_id)
);
CREATE TABLE IF NOT EXISTS clear_records (
    request_id TEXT PRIMARY KEY,
    room TEXT NOT NULL,
    seat TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    params_json TEXT NOT NULL,
    response_json TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('complete', 'incomplete')),
    edition_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS clear_records_attempt ON clear_records(attempt_id);
'''


def _proof_fields(data):
    """Extract and lightly validate the fixed-proof block sent by the board."""
    edition_id = data.get('edition_id')
    if edition_id is not None and (not isinstance(edition_id, str) or not edition_id.strip()):
        raise Problem(400, 'invalid_edition_id')
    required = data.get('required_beats')
    required_beats = None
    if required is not None:
        if not isinstance(required, list) or not required or any(
            type(beat) is not int or beat < 1 for beat in required
        ):
            raise Problem(400, 'invalid_required_beats')
        required_beats = tuple(required)
    hide = data.get('hide_listening_details')
    if hide is not None and type(hide) is not bool:
        raise Problem(400, 'invalid_hide_listening_details')
    beat_count = data.get('beat_count')
    if beat_count is not None and (type(beat_count) is not int or beat_count < 1):
        raise Problem(400, 'invalid_beat_count')
    return edition_id, required_beats, hide, beat_count


def register_room_proof(db, room, playback_id, data):
    edition_id, required_beats, hide, beat_count = _proof_fields(data)
    if edition_id is None or required_beats is None or hide is None:
        return None
    required_json = encode(list(required_beats))
    hide_value = 1 if hide else 0
    existing = db.execute(
        'SELECT edition_id, required_beats, beat_count, hide_details '
        'FROM room_proofs WHERE room = ? AND playback_id = ?',
        (room, playback_id),
    ).fetchone()
    if existing is not None:
        if (existing['edition_id'], existing['required_beats'], existing['hide_details']) != (
                edition_id, required_json, hide_value):
            raise Problem(409, 'proof_conflict')
        if beat_count is not None and existing['beat_count'] != beat_count:
            db.execute(
                'UPDATE room_proofs SET beat_count = ? WHERE room = ? AND playback_id = ?',
                (beat_count, room, playback_id),
            )
        return db.execute(
            'SELECT edition_id, required_beats, beat_count, hide_details '
            'FROM room_proofs WHERE room = ? AND playback_id = ?',
            (room, playback_id),
        ).fetchone()
    db.execute(
        'INSERT INTO room_proofs (room, playback_id, edition_id, required_beats, '
        'beat_count, hide_details) VALUES (?, ?, ?, ?, ?, ?)',
        (room, playback_id, edition_id, required_json, beat_count, hide_value),
    )
    return db.execute(
        'SELECT edition_id, required_beats, beat_count, hide_details '
        'FROM room_proofs WHERE room = ? AND playback_id = ?',
        (room, playback_id),
    ).fetchone()


def record_completion_basis(db, room, seat, playback_id, terminal, data):
    """Persist the board's terminal completion attestation for this seat."""
    edition_id, required_beats, hide, beat_count = _proof_fields(data)
    register_room_proof(db, room, playback_id, data)
    proof_row = db.execute(
        'SELECT edition_id, required_beats, beat_count, hide_details '
        'FROM room_proofs WHERE room = ? AND playback_id = ?',
        (room, playback_id),
    ).fetchone()
    if proof_row is not None:
        edition_id = edition_id or proof_row['edition_id']
        if required_beats is None:
            required_beats = tuple(json.loads(proof_row['required_beats']))
        if hide is None:
            hide = bool(proof_row['hide_details'])
        if beat_count is None:
            beat_count = proof_row['beat_count']
    if not edition_id or not required_beats:
        # A terminal signal without the fixed proof cannot establish a basis;
        # the legacy evidence terminal number must not silently become one.
        return None
    hide = bool(hide)
    required_json = encode(list(required_beats))
    existing = db.execute(
        'SELECT terminal, beat_count, required_beats, hide_details, edition_id '
        'FROM completion_bases WHERE room = ? AND seat = ? AND playback_id = ?',
        (room, seat, playback_id),
    ).fetchone()
    if existing is not None:
        if (existing['terminal'], existing['beat_count'], existing['required_beats'],
                existing['hide_details'], existing['edition_id']) != (
                terminal, beat_count, required_json, 1 if hide else 0, edition_id):
            raise Problem(409, 'completion_basis_conflict')
        return existing
    db.execute(
        'INSERT INTO completion_bases (room, seat, playback_id, edition_id, terminal, '
        'beat_count, required_beats, hide_details) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (room, seat, playback_id, edition_id, terminal, beat_count, required_json, 1 if hide else 0),
    )
    return db.execute(
        'SELECT * FROM completion_bases WHERE room = ? AND seat = ? AND playback_id = ?',
        (room, seat, playback_id),
    ).fetchone()


def get_completion_basis(db, room, seat, playback_id):
    return db.execute(
        'SELECT * FROM completion_bases WHERE room = ? AND seat = ? AND playback_id = ?',
        (room, seat, playback_id),
    ).fetchone()


def get_clear_record(db, request_id):
    row = db.execute('SELECT * FROM clear_records WHERE request_id = ?', (request_id,)).fetchone()
    if row is None:
        return None
    return {
        'request_id': row['request_id'],
        'room': row['room'],
        'seat': row['seat'],
        'attempt_id': row['attempt_id'],
        'params': json.loads(row['params_json']),
        'response': json.loads(row['response_json']),
        'verdict': row['verdict'],
        'edition_id': row['edition_id'],
    }


def get_clear_for_attempt(db, attempt_id):
    row = db.execute(
        'SELECT * FROM clear_records WHERE attempt_id = ? ORDER BY rowid DESC LIMIT 1',
        (attempt_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        'request_id': row['request_id'],
        'verdict': row['verdict'],
        'edition_id': row['edition_id'],
    }


def _basis_is_credible(basis):
    if basis is None:
        return False
    if basis['terminal'] < 1:
        return False
    # The terminal sequence must cover every cue of the fixed proof.  A bare
    # terminal coordinate copied from another session never reaches this row.
    if basis['beat_count'] is not None and basis['terminal'] != basis['beat_count']:
        return False
    try:
        required = json.loads(basis['required_beats'])
    except (ValueError, TypeError):
        return False
    return bool(required)


def adjudicate(db, attempt_id, required_beats):
    """Project the actual listening order onto the fixed required beat table."""
    required = tuple(required_beats)
    required_set = set(required)
    projection = tuple(heard.beat for heard in list_heard_beats(db, attempt_id)
                       if heard.beat in required_set)
    return 'complete' if projection == required else 'incomplete'


def clear_listening(db, data):
    room = text(data, 'room')
    seat = text(data, 'seat')
    attempt_id = text(data, 'attempt_id')
    request_id = text(data, 'request_id')

    prior = get_clear_record(db, request_id)
    if prior is not None:
        if (prior['params']['room'], prior['params']['seat'],
                prior['params']['attempt_id']) != (room, seat, attempt_id):
            raise Problem(409, 'clear_request_conflict')
        return prior['response']

    attempt = get_attempt(db, attempt_id)
    if attempt is None:
        raise Problem(404, 'unknown_attempt')
    if attempt.room != room or attempt.seat != seat:
        raise Problem(409, 'attempt_conflict')

    basis = get_completion_basis(db, room, seat, attempt.playback_id)
    if not _basis_is_credible(basis):
        return Reply(202, {
            'request_id': request_id,
            'attempt_id': attempt_id,
            'status': 'completion_basis_pending',
        })
    if not bool(basis['hide_details']):
        raise Problem(409, 'clear_not_enabled')

    required_beats = json.loads(basis['required_beats'])
    established = get_clear_for_attempt(db, attempt_id)
    if established is not None:
        # The details were already erased by an earlier办理号; the adjudicated
        # conclusion is the durable result and must not be re-derived from the
        # empty tables (which would falsely read as "missing beats").
        verdict = established['verdict']
        edition_id = established['edition_id']
    else:
        verdict = adjudicate(db, attempt_id, required_beats)
        edition_id = basis['edition_id']

    # Erase every beat-by-beat personal trace: heard beats and the interval
    # structure that reveals re-entry gaps.  The attempt identity row stays.
    db.execute('DELETE FROM heard_beats WHERE attempt_id = ?', (attempt_id,))
    db.execute('DELETE FROM listening_intervals WHERE attempt_id = ?', (attempt_id,))

    response = {'request_id': request_id, 'attempt_id': attempt_id, 'status': 'cleared'}
    params = {'room': room, 'seat': seat, 'attempt_id': attempt_id}
    db.execute(
        'INSERT INTO clear_records (request_id, room, seat, attempt_id, params_json, '
        'response_json, verdict, edition_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (request_id, room, seat, attempt_id, encode(params), encode(response), verdict, edition_id),
    )
    return response
