import sqlite3
from dataclasses import dataclass
from typing import Any

from cuts.orders import POST_CUT, CutOrder, load_cut_order


class CutConflict(Exception):
    """取片现场冲突，对应 HTTP 409，不落任何实事。"""


@dataclass(frozen=True)
class ClampEvent:
    seq: int
    clamp: int
    kind: str
    slot: str | None
    mark: str | None


def _positive_integer(value: Any) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError('序号、装夹号须为正整数')
    return value


def _name(value: Any) -> str:
    if not isinstance(value, str) or not value or not all(
        char.isalnum() or char in '_-' for char in value
    ):
        raise ValueError('格名和笔号须由字母、数字、下划线或连字符组成')
    return value


def parse_event(payload: Any, receipt_id: int) -> dict[str, Any]:
    """按 CUT.md 校验单个夹台事件对象，格式不合抛 ValueError（422）。"""
    if not isinstance(payload, dict):
        raise ValueError('事件须为一个 JSON 对象')
    required = ('kind', 'seq', 'receipt', 'clamp')
    if set(payload) < set(required):
        raise ValueError('事件须含 kind、seq、receipt、clamp')
    kind = payload['kind']
    if kind not in ('mount', 'read', 'cut'):
        raise ValueError('未知夹台事件类型')
    seq = _positive_integer(payload['seq'])
    clamp = _positive_integer(payload['clamp'])
    if type(payload['receipt']) is not int or payload['receipt'] <= 0:
        raise ValueError('收件号须为正整数')
    if payload['receipt'] != receipt_id:
        raise CutConflict('事件不属于本原收件')
    event: dict[str, Any] = {'kind': kind, 'seq': seq, 'clamp': clamp, 'slot': None, 'mark': None}
    if kind == 'mount':
        if set(payload) != set(required):
            raise ValueError('mount 事件只含 kind、seq、receipt、clamp')
    elif kind == 'read':
        if set(payload) != set(required) | {'slot', 'mark'}:
            raise ValueError('read 事件须另含 slot、mark')
        event['slot'] = _name(payload['slot'])
        event['mark'] = _name(payload['mark'])
    else:
        if set(payload) != set(required) | {'slot'}:
            raise ValueError('cut 事件须另含 slot')
        event['slot'] = _name(payload['slot'])
    return event


def load_events(db: sqlite3.Connection, cut_id: int) -> tuple[ClampEvent, ...]:
    rows = db.execute(
        'SELECT seq, clamp, kind, slot, mark FROM cut_events WHERE cut_id = ? ORDER BY seq',
        (cut_id,),
    )
    return tuple(ClampEvent(*row) for row in rows)


def _stored_event(db: sqlite3.Connection, cut_id: int, seq: int) -> ClampEvent | None:
    row = db.execute(
        'SELECT seq, clamp, kind, slot, mark FROM cut_events WHERE cut_id = ? AND seq = ?',
        (cut_id, seq),
    ).fetchone()
    return None if row is None else ClampEvent(*row)


def _as_tuple(event: dict[str, Any]) -> ClampEvent:
    return ClampEvent(event['seq'], event['clamp'], event['kind'], event['slot'], event['mark'])


def record_cut_event(
    db: sqlite3.Connection, cut_id: int, payload: Any
) -> tuple[CutOrder, tuple[ClampEvent, ...], ClampEvent | None]:
    """受理一个夹台事件；被挡办抛 CutConflict（409）且不落剪。"""
    with db:
        db.execute('BEGIN IMMEDIATE')
        order = load_cut_order(db, cut_id)
        event = parse_event(payload, order.receipt_id)
        prior = _stored_event(db, cut_id, event['seq'])
        if prior is not None:
            if prior == _as_tuple(event):
                return order, load_events(db, cut_id), None
            raise CutConflict('该实事序号已记录另一现场事实')

        history = load_events(db, cut_id)
        actual_cut = next((item for item in history if item.kind == 'cut'), None)
        clamp_seen = {item.clamp for item in history if item.kind == 'mount'}

        if event['kind'] == 'mount':
            if event['clamp'] in clamp_seen:
                raise CutConflict('每次装夹都须使用新的装夹号')
            if actual_cut is not None:
                raise CutConflict('实剪后被剪片已离台，不可再装夹本单')
        else:
            if event['clamp'] not in clamp_seen:
                raise CutConflict('该装夹号尚无装夹实事')
            if actual_cut is not None and event['clamp'] != actual_cut.clamp:
                raise CutConflict('实剪后只能在实剪夹次补报同次读数')

        if event['kind'] == 'read':
            if actual_cut is not None and event['slot'] == actual_cut.slot:
                raise CutConflict('剪下片已离台，不可补读剪下格')
        elif event['kind'] == 'cut':
            if actual_cut is not None:
                raise CutConflict('本单已经实剪，不可再剪')
            if not clamp_seen or event['clamp'] != max(clamp_seen):
                raise CutConflict('旧夹次的剪取请求不予落剪')
            if event['slot'] not in (order.slot_one, order.slot_two):
                raise CutConflict('剪取格须是取片单认定的同一对格之一')
            if order.policy == POST_CUT:
                pass  # 口径二：先剪，读数在剪后补齐
            else:
                pre_reads = [
                    item for item in history
                    if item.kind == 'read' and item.clamp == event['clamp']
                    and item.slot == event['slot']
                ]
                if not pre_reads:
                    raise CutConflict('当前夹次尚无剪取格的剪前读数，不准实剪')

        db.execute(
            'INSERT INTO cut_events(cut_id, seq, clamp, kind, slot, mark) VALUES (?, ?, ?, ?, ?, ?)',
            (cut_id, event['seq'], event['clamp'], event['kind'], event['slot'], event['mark']),
        )
        recorded = _as_tuple(event)
        return order, load_events(db, cut_id), recorded
