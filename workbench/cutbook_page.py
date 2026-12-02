from html import escape

from cuts.books import CutBook
from cuts.orders import POLICY_TITLES, load_cut_order


def render_cutbook(book: CutBook, db) -> str:
    order = load_cut_order(db, book.cut_id)
    evidence = book.evidence
    rows = ''.join(
        f'<tr data-kind="cutbook-fact" data-key="{escape(key)}"><th scope="row">{escape(key)}</th>'
        f'<td>{escape(str(value))}</td></tr>'
        for key, value in (
            ('原收件', book.receipt_id),
            ('实剪格', book.actual_slot),
            ('剪下片原笔', book.cut_mark),
            ('留夹格', book.kept_slot),
            ('留夹原笔', book.kept_mark or '—'),
            ('采用口径', POLICY_TITLES[book.policy]),
            ('实剪装夹号', book.clamp),
            ('实剪事件序号', evidence.get('cut_event_seq')),
            ('依据事件序号', evidence.get('witness_seq')),
            ('依据读数', f"{evidence.get('witness_slot') or '—'}→{evidence.get('witness_mark') or '—'}"),
        )
    )
    return (
        f'<h1 id="cutbook-summary" data-cutbook="{book.book_id}" data-cut="{book.cut_id}" '
        f'data-receipt="{book.receipt_id}">取片专册 {book.book_id}</h1>'
        f'<p><a href="/cuts/{book.cut_id}">取片单 {book.cut_id}</a> · '
        f'<a href="/receipts/{book.receipt_id}">原收件 {book.receipt_id}</a> · '
        f'<a href="/sheets/{book.sheet_id}">试色单 {book.sheet_id}</a></p>'
        '<p>取片依据只归本次取片，不产生普通归位首执。</p>'
        '<h2>签发时采用的取片事实及出处</h2>'
        f'<table><thead><tr><th>事项</th><th>事实</th></tr></thead><tbody>{rows}</tbody></table>'
        '<h2>取片单认定</h2>'
        f'<p>待辨原笔：{escape(order.mark_one)}、{escape(order.mark_two)}；'
        f'互换格位：{escape(order.slot_one)}、{escape(order.slot_two)}；'
        f'选定剪取格：{escape(order.selected_slot)}</p>'
    )
