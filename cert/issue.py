import json
from dataclasses import asdict, dataclass

from broadcast.history import PlayedBeat
from cert.eligibility import EligibilityDecision
from cert.receipts import store_receipt
from lesson.wire import encode, transaction


SCHEMA = '''
CREATE TABLE IF NOT EXISTS settlements (
    room TEXT NOT NULL REFERENCES lesson_assignments(room),
    attempt_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('complete', 'incomplete')),
    receipt_id TEXT REFERENCES receipts(receipt_id),
    snapshot TEXT NOT NULL,
    CHECK ((status = 'complete') = (receipt_id IS NOT NULL)),
    PRIMARY KEY (room, attempt_id)
);
'''


@dataclass(frozen=True)
class AttemptSettlement:
    room: str
    attempt_id: str
    seat: str | None
    playback_id: str
    status: str
    provenance: tuple[PlayedBeat, ...]
    receipt_id: str | None


# Teacher-facing fields for hide-details sessions only.  No provenance, no
# per-beat order, no seat/playback internals beyond the fixed proof number.
PRIVACY_VIEW_FIELDS = ('attempt_id', 'status', 'receipt_id', 'edition_id')


def public_settlement_view(result: AttemptSettlement, edition_id: str) -> dict:
    return {
        'attempt_id': result.attempt_id,
        'status': result.status,
        'receipt_id': result.receipt_id,
        'edition_id': edition_id,
    }


def get_settlement(db, room, attempt_id):
    row = db.execute(
        'SELECT snapshot FROM settlements WHERE room = ? AND attempt_id = ?', (room, attempt_id),
    ).fetchone()
    if row is None:
        return None
    fields = json.loads(row['snapshot'])
    fields['provenance'] = tuple(PlayedBeat(**item) for item in fields.get('provenance', ()))
    # Redacted hide-details snapshots carry proof markers outside the dataclass.
    fields.pop('edition_id', None)
    fields.pop('privacy_redacted', None)
    return AttemptSettlement(**fields)


def record_settlement(db, assignment, seat, attempt_id, decision: EligibilityDecision):
    if decision.status not in ('complete', 'incomplete'):
        raise ValueError('A formal settlement requires a terminal decision')
    with transaction(db):
        prior = get_settlement(db, assignment.room, attempt_id)
        if prior is not None:
            return prior
        receipt_id = f'receipt:{attempt_id}' if decision.status == 'complete' else None
        result = AttemptSettlement(
            assignment.room, attempt_id, seat, assignment.playback_id,
            decision.status, decision.provenance, receipt_id,
        )
        if getattr(assignment, 'hide_listening_details', False):
            edition_id = assignment.brief.edition_id
            public = public_settlement_view(result, edition_id)
            # The receipt readback is the teacher's first-certificate record:
            # it stores exactly the four allowed fields.
            if receipt_id is not None:
                store_receipt(db, receipt_id, assignment.room, attempt_id, public)
            # The settlement row keeps business keys for the completion roster
            # but never any beat-level personal provenance.
            stored = {**asdict(result), 'edition_id': edition_id, 'privacy_redacted': True}
            stored['provenance'] = []
            db.execute(
                'INSERT INTO settlements VALUES (?, ?, ?, ?, ?)',
                (assignment.room, attempt_id, decision.status, receipt_id, encode(stored)),
            )
            return result
        snapshot = asdict(result)
        if receipt_id is not None:
            store_receipt(db, receipt_id, assignment.room, attempt_id, snapshot)
        db.execute(
            'INSERT INTO settlements VALUES (?, ?, ?, ?, ?)',
            (assignment.room, attempt_id, decision.status, receipt_id, encode(snapshot)),
        )
        return result
