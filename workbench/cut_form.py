from html import escape
from urllib.parse import parse_qs

from cuts.orders import POLICIES, POLICY_TITLES


def render_cut_section(receipt_id: int, slots: tuple[str, ...]) -> str:
    slot_options = ''.join(
        f'<option value="{escape(slot)}">剪取格 {escape(slot)}</option>' for slot in slots
    )
    policy_options = ''.join(
        f'<option value="{policy}">{escape(POLICY_TITLES[policy])}</option>' for policy in POLICIES
    )
    return (
        '<section id="cut-entry" data-state="eligible"><h2>湿样取片</h2>'
        '<p>恰有两笔待辨且两笔在同一对格间互换，可开取片单：一格剪下做材料检验，另一格留夹。</p>'
        f'<form id="cut-form" method="post" action="/receipts/{receipt_id}/cuts">'
        f'<label>选定剪取格 <select name="slot" required>{slot_options}</select></label>'
        '<label>采用口径 <small>口径一须等当前夹次在剪取格有剪前读数才准剪；'
        '口径二可先剪，剪后凭同次留夹格读数认出剪下片。换夹前的读数不能证明换夹后的实剪。</small>'
        f'<select name="policy" required>{policy_options}</select></label>'
        '<button>开取片单</button></form></section>'
    )


def render_ineligible_cut(reason: str) -> str:
    return (
        '<section id="cut-entry" data-state="ineligible"><h2>湿样取片</h2>'
        f'<p data-kind="cut-reason">{escape(reason)}</p></section>'
    )


def parse_cut_form(body: bytes) -> tuple[str, str]:
    fields = parse_qs(
        body.decode('utf-8'), keep_blank_values=True, strict_parsing=True,
        encoding='utf-8', errors='strict', max_num_fields=2,
    )
    keys = ('slot', 'policy')
    if set(fields) != set(keys) or any(len(fields[key]) != 1 for key in keys):
        raise ValueError('取片表单须各提供一个选定剪取格和取片口径')
    return fields['slot'][0], fields['policy'][0]
