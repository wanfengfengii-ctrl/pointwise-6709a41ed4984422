import json
import sqlite3
from dataclasses import dataclass

from cuts.events import load_events
from cuts.orders import POLICY_TITLES, load_cut_order
from cuts.status import build_status


class CutBookConflict(Exception):
    """签册冲突，对应 HTTP 409，不新增专册。"""


@dataclass(frozen=True)
class CutBook:
    book_id: int
    cut_id: int
    receipt_id: int
    sheet_id: int
    actual_slot: str
    cut_mark: str
    kept_slot: str
    kept_mark: str | None
    policy: str
    clamp: int
    evidence: dict


def sign_cut_book(db: sqlite3.Connection, cut_id: int) -> CutBook:
    with db:
        db.execute('BEGIN IMMEDIATE')
        order = load_cut_order(db, cut_id)
        existing = db.execute(
            'SELECT book_id FROM cut_books WHERE cut_id = ?', (cut_id,)
        ).fetchone()
        if existing is not None:
            return load_cut_book(db, existing[0])
        events = load_events(db, cut_id)
        status = build_status(db, order, events)
        if status.actual_cut is None:
            raise CutBookConflict('本单尚未实剪，不能签专册')
        if not status.cut_correct:
            raise CutBookConflict('剪错格不能签专册，且不可再剪')
        if status.evidence.blocker is not None:
            raise CutBookConflict(f'签册缺证：{status.evidence.blocker}')
        actual = status.actual_cut
        evidence_info = status.evidence
        witness = evidence_info.witness
        evidence = {
            'policy': order.policy,
            'policy_title': POLICY_TITLES[order.policy],
            'clamp': actual.clamp,
            'actual_slot': actual.slot,
            'cut_event_seq': actual.seq,
            'witness_seq': witness.seq if witness is not None else None,
            'witness_kind': witness.kind if witness is not None else None,
            'witness_slot': witness.slot if witness is not None else None,
            'witness_mark': witness.mark if witness is not None else None,
            'cut_mark': evidence_info.cut_mark,
            'kept_mark': evidence_info.kept_mark,
        }
        cursor = db.execute(
            '''INSERT INTO cut_books(cut_id, receipt_id, actual_slot, cut_mark, kept_slot,
                                     kept_mark, policy, clamp, evidence_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (cut_id, order.receipt_id, actual.slot, evidence_info.cut_mark, order.kept_slot,
             evidence_info.kept_mark, order.policy, actual.clamp,
             json.dumps(evidence, ensure_ascii=False)),
        )
        book_id = cursor.lastrowid
    return load_cut_book(db, book_id)


def load_cut_book(db: sqlite3.Connection, book_id: int) -> CutBook:
    row = db.execute(
        '''SELECT book_id, cut_id, receipt_id, actual_slot, cut_mark, kept_slot,
                  kept_mark, policy, clamp, evidence_json
           FROM cut_books WHERE book_id = ?''',
        (book_id,),
    ).fetchone()
    if row is None:
        raise KeyError('找不到取片专册')
    (book_id, cut_id, receipt_id, actual_slot, cut_mark, kept_slot,
     kept_mark, policy, clamp, evidence_json) = row
    order = load_cut_order(db, cut_id)
    return CutBook(book_id, cut_id, receipt_id, order.sheet_id, actual_slot, cut_mark,
                   kept_slot, kept_mark, policy, clamp, json.loads(evidence_json))


def cut_book_for_order(db: sqlite3.Connection, cut_id: int) -> CutBook | None:
    row = db.execute(
        'SELECT book_id FROM cut_books WHERE cut_id = ?', (cut_id,)
    ).fetchone()
    return None if row is None else load_cut_book(db, row[0])
