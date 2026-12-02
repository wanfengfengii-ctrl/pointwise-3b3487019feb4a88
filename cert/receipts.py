import json
from dataclasses import dataclass

from lesson.wire import Problem, encode


SCHEMA = '''
CREATE TABLE IF NOT EXISTS receipts (
    receipt_id TEXT PRIMARY KEY,
    room TEXT NOT NULL REFERENCES lesson_assignments(room),
    attempt_id TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    UNIQUE (room, attempt_id)
);
'''


@dataclass(frozen=True)
class Receipt:
    receipt_id: str
    settlement: dict


def store_receipt(db, receipt_id, room, attempt_id, settlement):
    db.execute(
        'INSERT INTO receipts VALUES (?, ?, ?, ?)',
        (receipt_id, room, attempt_id, encode(settlement)),
    )
    return Receipt(receipt_id, settlement)


def get_receipt(db, receipt_id):
    row = db.execute('SELECT snapshot FROM receipts WHERE receipt_id = ?', (receipt_id,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_receipt')
    return Receipt(receipt_id, json.loads(row['snapshot']))
