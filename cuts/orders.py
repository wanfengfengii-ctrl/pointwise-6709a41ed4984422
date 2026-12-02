import sqlite3
from dataclasses import dataclass

from intake.receipts import load_receipt
from placement.assignments import analyze_assignments
from placement.candidates import restrict_candidates
from placement.ledger import load_first_placements

# 口径一：剪前凭当前夹次在剪取格的读数才准剪。
PRE_CUT = 'pre_cut'
# 口径二：先剪，再凭同次留夹格读数认出剪下片。
POST_CUT = 'post_cut'
POLICIES = (PRE_CUT, POST_CUT)
POLICY_TITLES = {
    PRE_CUT: '剪前凭当前夹次剪取格读数',
    POST_CUT: '先剪再凭同次留夹格读数认出剪下片',
}


@dataclass(frozen=True)
class CutOrder:
    cut_id: int
    receipt_id: int
    sheet_id: int
    policy: str
    selected_slot: str
    kept_slot: str
    slot_one: str
    slot_two: str
    mark_one: str
    mark_two: str


def init_cut_schema(db: sqlite3.Connection) -> None:
    db.executescript('''
        CREATE TABLE IF NOT EXISTS cut_orders (
            cut_id INTEGER PRIMARY KEY,
            receipt_id INTEGER NOT NULL UNIQUE REFERENCES photos(receipt_id),
            sheet_id INTEGER NOT NULL REFERENCES sheets(sheet_id),
            policy TEXT NOT NULL CHECK (policy IN ('pre_cut', 'post_cut')),
            selected_slot TEXT NOT NULL,
            kept_slot TEXT NOT NULL,
            slot_one TEXT NOT NULL,
            slot_two TEXT NOT NULL,
            mark_one TEXT NOT NULL,
            mark_two TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS cut_events (
            cut_id INTEGER NOT NULL REFERENCES cut_orders(cut_id),
            seq INTEGER NOT NULL CHECK (seq > 0),
            clamp INTEGER NOT NULL CHECK (clamp > 0),
            kind TEXT NOT NULL CHECK (kind IN ('mount', 'read', 'cut')),
            slot TEXT,
            mark TEXT,
            PRIMARY KEY (cut_id, seq)
        );
        CREATE TABLE IF NOT EXISTS cut_books (
            book_id INTEGER PRIMARY KEY,
            cut_id INTEGER NOT NULL UNIQUE REFERENCES cut_orders(cut_id),
            receipt_id INTEGER NOT NULL REFERENCES photos(receipt_id),
            actual_slot TEXT NOT NULL,
            cut_mark TEXT NOT NULL,
            kept_slot TEXT NOT NULL,
            kept_mark TEXT,
            policy TEXT NOT NULL,
            clamp INTEGER NOT NULL,
            evidence_json TEXT NOT NULL
        );
    ''')


def pending_pair(db: sqlite3.Connection, receipt_id: int) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """开单资格：恰有两笔待辨，且两笔可达位是同一对格（两格各有一笔）。"""
    receipt = load_receipt(db, receipt_id)
    placed = load_first_placements(db, receipt_id)
    fixed = {row.mark: row.slot for row in placed}
    analysis = analyze_assignments(restrict_candidates(receipt.candidates, fixed))
    pending = tuple((mark, options) for mark, options in analysis.reachable if len(options) > 1)
    if len(pending) != 2:
        return None
    first, second = pending
    if len(first[1]) != 2 or len(second[1]) != 2:
        return None
    pair_one = set(first[1])
    if pair_one != set(second[1]):
        return None
    marks = tuple(sorted((first[0], second[0])))
    slots = tuple(sorted(pair_one))
    return marks, slots


def open_cut_order(
    db: sqlite3.Connection, receipt_id: int, selected_slot: str, policy: str
) -> CutOrder:
    if not isinstance(policy, str) or policy not in POLICIES:
        raise ValueError('请选择一种取片口径')
    if not isinstance(selected_slot, str) or not selected_slot.strip():
        raise ValueError('请选择选定剪取格')
    with db:
        db.execute('BEGIN IMMEDIATE')
        pair = pending_pair(db, receipt_id)
        if pair is None:
            raise ValueError('当前收件不满足恰有两笔待辨、两笔在同一对格间互换的开单条件')
        marks, slots = pair
        if selected_slot not in slots:
            raise ValueError('选定剪取格须是这对待辨格之一')
        existing = db.execute(
            'SELECT cut_id FROM cut_orders WHERE receipt_id = ?', (receipt_id,)
        ).fetchone()
        if existing is not None:
            raise ValueError('该收件已开过取片单')
        kept_slot = next(slot for slot in slots if slot != selected_slot)
        cursor = db.execute(
            '''INSERT INTO cut_orders(receipt_id, sheet_id, policy, selected_slot, kept_slot,
                                      slot_one, slot_two, mark_one, mark_two)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (receipt_id, load_receipt(db, receipt_id).sheet_id, policy, selected_slot, kept_slot,
             slots[0], slots[1], marks[0], marks[1]),
        )
        cut_id = cursor.lastrowid
    return load_cut_order(db, cut_id)


def load_cut_order(db: sqlite3.Connection, cut_id: int) -> CutOrder:
    row = db.execute(
        '''SELECT cut_id, receipt_id, sheet_id, policy, selected_slot, kept_slot,
                  slot_one, slot_two, mark_one, mark_two
           FROM cut_orders WHERE cut_id = ?''',
        (cut_id,),
    ).fetchone()
    if row is None:
        raise KeyError('找不到取片单')
    return CutOrder(*row)
