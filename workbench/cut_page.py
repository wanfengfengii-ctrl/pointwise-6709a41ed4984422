import json
import sqlite3
from html import escape
from urllib.parse import parse_qs

from cuts.books import CutBook, cut_book_for_order
from cuts.events import ClampEvent, load_events
from cuts.orders import POLICY_TITLES, load_cut_order
from cuts.status import CutStatus, build_status


def view_cut(db: sqlite3.Connection, cut_id: int, conflict: str | None = None) -> str:
    order = load_cut_order(db, cut_id)
    events = load_events(db, cut_id)
    book = cut_book_for_order(db, cut_id)
    status = build_status(db, order, events, signed=book is not None)
    return render_cut_page(status, events, book, conflict)


def parse_event_form(body: bytes) -> object:
    fields = parse_qs(
        body.decode('utf-8'), keep_blank_values=True, strict_parsing=True,
        encoding='utf-8', errors='strict', max_num_fields=1,
    )
    if set(fields) != {'event'} or len(fields['event']) != 1:
        raise ValueError('请提交一个名为 event 的夹台事件 JSON 对象')
    try:
        return json.loads(fields['event'][0])
    except json.JSONDecodeError as error:
        raise ValueError(f'事件 JSON 第 {error.lineno} 行格式无效') from error


def _event_rows(events: tuple[ClampEvent, ...]) -> str:
    if not events:
        return '<p data-kind="empty-events">尚无夹台事件。</p>'
    rows = ''.join(
        f'<tr data-kind="clamp-event" data-seq="{event.seq}" data-clamp="{event.clamp}" '
        f'data-event-kind="{escape(event.kind)}" data-slot="{escape(event.slot or "")}" '
        f'data-mark="{escape(event.mark or "")}"><td>{event.seq}</td><td>{event.clamp}</td>'
        f'<td>{escape(event.kind)}</td><td>{escape(event.slot or "—")}</td>'
        f'<td>{escape(event.mark or "—")}</td></tr>'
        for event in events
    )
    return (
        '<table><thead><tr><th>实事序号</th><th>装夹号</th><th>类型</th>'
        f'<th>格</th><th>笔号</th></tr></thead><tbody>{rows}</tbody></table>'
    )


def render_cut_page(
    status: CutStatus, events: tuple[ClampEvent, ...], book: CutBook | None,
    conflict: str | None = None,
) -> str:
    order = status.order
    policy_title = POLICY_TITLES[order.policy]
    banner = (
        f'<p id="cut-conflict" data-state="conflict">{escape(conflict)}</p>'
        if conflict is not None else ''
    )
    current = '未装夹' if status.current_clamp is None else str(status.current_clamp)
    if status.actual_cut is None:
        cut_state = 'none'
        cut_state_text = '未实剪'
        actual_slot = '—'
    else:
        actual_slot = status.actual_cut.slot
        cut_state = 'correct' if status.cut_correct else 'wrong'
        cut_state_text = '剪对' if status.cut_correct else '剪错'
    reasons = ''.join(
        f'<li data-kind="pending-reason">{escape(reason)}</li>' for reason in status.reasons
    ) or '<li data-kind="pending-reason">无待核事项</li>'
    evidence = status.evidence
    evidence_lines = [
        f'<li>现场依据状态：{escape(evidence.blocker or "已齐")}</li>',
        f'<li>认出剪下片原笔：{escape(evidence.cut_mark or "—")}</li>',
    ]
    if order.policy == 'post_cut':
        evidence_lines.append(f'<li>留夹原笔：{escape(evidence.kept_mark or "—")}</li>')
    if evidence.witness is not None:
        witness = evidence.witness
        evidence_lines.append(
            f'<li>依据事件：序号 {witness.seq}，装夹 {witness.clamp}，'
            f'{escape(witness.slot or "")}→{escape(witness.mark or "")}</li>'
        )
    book_link = ''
    if book is not None:
        book_link = (
            f'<p><a id="cutbook-link" href="/cutbooks/{book.book_id}">取片专册 {book.book_id}</a></p>'
        )
    sign_form = (
        f'<form id="cutbook-form" method="post" action="/cuts/{order.cut_id}/books">'
        '<button>确认签专册</button></form>'
        if status.can_sign else ''
    )
    return (
        f'<h1 id="cut-summary" data-cut="{order.cut_id}" data-receipt="{order.receipt_id}" '
        f'data-policy="{escape(order.policy)}">取片单 {order.cut_id}</h1>'
        f'<p><a href="/receipts/{order.receipt_id}">原收件 {order.receipt_id}</a> · '
        f'<a href="/sheets/{order.sheet_id}">试色单 {order.sheet_id}</a></p>{banner}'
        '<section id="cut-policy"><h2>采用口径</h2>'
        f'<p data-policy="{escape(order.policy)}">{escape(policy_title)}</p>'
        '<p>换夹前的读数不能证明换夹后的实剪；旧夹次的剪取请求返回 409 且不落剪。'
        '实剪后被剪片离台，不可补读或再剪，剪错格也算已剪。</p></section>'
        '<section id="cut-pair"><h2>认定的两笔与两格</h2>'
        f'<p>待辨原笔：{escape(order.mark_one)}、{escape(order.mark_two)}；'
        f'互换格位：{escape(order.slot_one)}、{escape(order.slot_two)}</p>'
        f'<p>选定剪取格：<span data-kind="selected-slot">{escape(order.selected_slot)}</span>；'
        f'留夹格：<span data-kind="kept-slot">{escape(order.kept_slot)}</span></p></section>'
        '<section id="cut-status"><h2>现场状态</h2>'
        f'<p>当前夹次：<span id="current-clamp" data-kind="current-clamp">{escape(current)}</span></p>'
        f'<p>实剪状态：<span id="actual-cut" data-kind="actual-cut" data-state="{escape(cut_state)}">'
        f'{escape(cut_state_text)}（实剪格 {escape(actual_slot)}）</span></p>'
        f'<p>可剪资格：<span id="can-cut" data-kind="can-cut" data-state="{"true" if status.can_cut else "false"}">'
        f'{"可剪" if status.can_cut else "不可剪"}</span> · '
        f'可签资格：<span id="can-sign" data-kind="can-sign" data-state="{"true" if status.can_sign else "false"}">'
        f'{"可签专册" if status.can_sign else "不可签专册"}</span></p>'
        f'<h3>待核原因</h3><ul id="cut-reasons">{reasons}</ul>'
        f'<h3>现场依据</h3><ul id="cut-evidence">{"".join(evidence_lines)}</ul>{book_link}{sign_form}'
        '</section>'
        '<section id="clamp-events"><h2>夹台事件</h2>'
        '<form id="event-form" method="post" '
        f'action="/cuts/{order.cut_id}/events">'
        '<label>单个夹台事件 JSON <small>含 kind、seq、receipt、clamp；read 另含 slot、mark，'
        'cut 另含 slot。</small>'
        '<textarea name="event" rows="5" required></textarea></label>'
        '<button>提交事件</button></form>'
        f'{_event_rows(events)}</section>'
    )
