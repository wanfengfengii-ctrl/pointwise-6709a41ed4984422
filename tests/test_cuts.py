import json
from contextlib import closing
from urllib.parse import urlencode

from samples.clamp_fixture import exercise
from tests.support import FORM_TYPE, WorkbenchTests
from workbench.application import connect_workspace


class CutTests(WorkbenchTests):
    def setUp(self):
        super().setUp()
        self.sheet = self.issue()

    def make_two_receipts(self):
        first = self.receive(self.sheet, 'overlap')
        second = self.receive(self.sheet, 'all_pending')
        first_path, _ = first
        second_path, _ = second
        first_id = int(self.receipt_id(first_path))
        second_id = int(self.receipt_id(second_path))
        return first_id, second_id

    def open_cut(self, receipt_id: int, slot: str = 'A', policy: str = 'pre_cut'):
        path = f'/receipts/{receipt_id}'
        page = self.get_page(path)
        form = page.forms['cut-form']
        body = urlencode({'slot': slot, 'policy': policy}).encode('ascii')
        reply = self.call('POST', form.action, body, FORM_TYPE)
        self.assertEqual(reply.status, 303, reply.body)
        cut_path = reply.headers['location']
        return cut_path, self.get_page(cut_path)

    def event(self, cut_path: str, event: dict, expected: int = 200):
        body = urlencode({'event': json.dumps(event, ensure_ascii=False)}).encode('utf-8')
        reply = self.call('POST', f'{cut_path}/events', body, FORM_TYPE)
        self.assertEqual(reply.status, expected, reply.body)
        return reply

    def fixture_events(self, first_id: int, second_id: int, cut_at: str = 'A'):
        return exercise(first_id, second_id, cut_at)

    def table_counts(self) -> dict[str, int]:
        names = (
            'photos', 'original_marks', 'first_placements', 'confirmations',
            'books', 'book_entries', 'cut_orders', 'cut_events', 'cut_books',
        )
        with closing(connect_workspace(self.path)) as db:
            return {name: db.execute(f'SELECT count(*) FROM {name}').fetchone()[0] for name in names}

    def test_pre_cut_policy_full_flow_and_cutbook(self):
        first_id, second_id = self.make_two_receipts()
        receipt_page = self.get_page(f'/receipts/{first_id}')
        self.assertEqual(receipt_page.elements['cut-entry']['data-state'], 'eligible')
        cut_path, cut_page = self.open_cut(first_id, 'A', 'pre_cut')
        self.assertEqual(cut_page.elements['cut-summary']['data-policy'], 'pre_cut')
        self.assertEqual(cut_page.rows.get('clamp-event', []), [])
        before = self.table_counts()

        events = self.fixture_events(first_id, second_id)
        # 夹台事件逐行报入；属于另一收件的读数对本单返回 409。
        for event in events:
            if event['receipt'] != first_id:
                self.event(cut_path, event, 409)
                continue
            self.event(cut_path, event)

        page = self.get_page(cut_path)
        # 实剪格为 A，与选定格一致；当前夹次是第三次装夹。
        actual = [row for row in page.rows['clamp-event'] if row['data-event-kind'] == 'cut']
        self.assertEqual(len(actual), 1)
        self.assertEqual(actual[0]['data-slot'], 'A')
        self.assertNotIn('cut-conflict', page.elements)
        self.assertEqual(page.elements['can-cut']['data-state'], 'false')
        self.assertEqual(page.elements['can-sign']['data-state'], 'true')
        # 取片不产生普通首执。
        after = self.table_counts()
        self.assertEqual(after['first_placements'], before['first_placements'])
        self.assertEqual(after['confirmations'], before['confirmations'])
        self.assertEqual(after['cut_orders'], 1)
        self.assertEqual(after['cut_events'], 7)  # 9 个样例事件中 1 个属另一收件被挡、不落实事

        sign = self.call('POST', f'{cut_path}/books', b'', FORM_TYPE)
        self.assertEqual(sign.status, 303, sign.body)
        book_path = sign.headers['location']
        book = self.get_page(book_path)
        book_id = int(book.elements['cutbook-summary']['data-cutbook'])
        self.assertEqual(book_path, f'/cutbooks/{book_id}')
        with closing(connect_workspace(self.path)) as db:
            saved = db.execute(
                '''SELECT receipt_id, actual_slot, cut_mark, kept_slot, kept_mark, policy
                   FROM cut_books WHERE book_id = ?''',
                (book_id,),
            ).fetchone()
        self.assertEqual(saved, (first_id, 'A', 'X', 'B', None, 'pre_cut'))
        # 每单至多一册：重复签册不新增。
        before_books = self.table_counts()
        again = self.call('POST', f'{cut_path}/books', b'', FORM_TYPE)
        self.assertEqual(again.status, 303)
        self.assertEqual(again.headers['location'], book_path)
        self.assertEqual(self.table_counts(), before_books)

        # 普通册只收 Z→C，不含取片的 X/Y。
        _, normal_book = self.seal(self.sheet)
        self.assertEqual(normal_book.pairs('book-entry'), [['Z', 'C']])

        # 重开后凭专册号查原收件、实剪格、剪下片原笔、留夹格及现场依据。
        self.reopen()
        reloaded = self.get_page(book_path)
        self.assertEqual(reloaded.elements['cutbook-summary']['data-cutbook'], str(book_id))
        with closing(connect_workspace(self.path)) as db:
            reloaded_row = db.execute(
                '''SELECT receipt_id, actual_slot, cut_mark, kept_slot, evidence_json
                   FROM cut_books WHERE book_id = ?''',
                (book_id,),
            ).fetchone()
        self.assertEqual(reloaded_row[:4], (first_id, 'A', 'X', 'B'))
        evidence = json.loads(reloaded_row[4])
        self.assertEqual(evidence['policy'], 'pre_cut')
        self.assertEqual(evidence['witness_slot'], 'A')
        self.assertEqual(evidence['witness_mark'], 'X')
        self.assertEqual(evidence['actual_slot'], 'A')

    def test_post_cut_policy_identifies_by_kept_slot_reading(self):
        first_id, second_id = self.make_two_receipts()
        cut_path, _ = self.open_cut(first_id, 'A', 'post_cut')
        events = self.fixture_events(first_id, second_id)
        for event in events:
            if event['receipt'] != first_id:
                self.event(cut_path, event, 409)
            else:
                self.event(cut_path, event)
        page = self.get_page(cut_path)
        self.assertEqual(page.elements['can-sign']['data-state'], 'true')
        reply = self.call('POST', f'{cut_path}/books', b'', FORM_TYPE)
        self.assertEqual(reply.status, 303)
        with closing(connect_workspace(self.path)) as db:
            row = db.execute(
                'SELECT actual_slot, cut_mark, kept_slot, kept_mark, evidence_json FROM cut_books'
            ).fetchone()
        self.assertEqual(row[:4], ('A', 'X', 'B', 'Y'))
        evidence = json.loads(row[4])
        # 口径二依据的是剪后（seq 9）的留夹格读数，而不是剪前同值的 seq 7。
        self.assertEqual(evidence['witness_seq'], 9)
        self.assertEqual(evidence['witness_slot'], 'B')
        self.assertEqual(evidence['witness_mark'], 'Y')
        self.assertEqual(evidence['cut_mark'], 'X')

    def test_post_cut_waits_for_post_cut_reading_before_signing(self):
        first_id, second_id = self.make_two_receipts()
        cut_path, _ = self.open_cut(first_id, 'A', 'post_cut')
        events = self.fixture_events(first_id, second_id)
        # 只报到实剪（fixture 第 8 个事件）为止；其中夹着另一收件的读数，对本单 409。
        for event in events[:7]:
            expected = 409 if event['receipt'] != first_id else 200
            self.event(cut_path, event, expected)
        self.event(cut_path, events[7])
        page = self.get_page(cut_path)
        self.assertEqual(page.elements['can-sign']['data-state'], 'false')
        blocked = self.call('POST', f'{cut_path}/books', b'', FORM_TYPE)
        self.assertEqual(blocked.status, 409)
        before = self.table_counts()
        self.assertEqual(before['cut_books'], 0)
        # 同次留夹格剪后读数（fixture 末个事件）补齐后可签。
        last = events[-1]
        self.assertGreater(last['seq'], events[7]['seq'])
        self.event(cut_path, last)
        signed = self.call('POST', f'{cut_path}/books', b'', FORM_TYPE)
        self.assertEqual(signed.status, 303)

    def test_wrong_slot_counts_as_cut_and_no_cutbook(self):
        first_id, second_id = self.make_two_receipts()
        cut_path, _ = self.open_cut(first_id, 'A', 'pre_cut')
        events = self.fixture_events(first_id, second_id, cut_at='B')
        for event in events:
            if event['receipt'] != first_id:
                self.event(cut_path, event, 409)
            else:
                self.event(cut_path, event)
        page = self.get_page(cut_path)
        self.assertEqual(page.elements['actual-cut']['data-state'], 'wrong')
        self.assertEqual(page.elements['can-sign']['data-state'], 'false')
        # 签册 409，不新增专册。
        blocked = self.call('POST', f'{cut_path}/books', b'', FORM_TYPE)
        self.assertEqual(blocked.status, 409)
        self.assertEqual(self.table_counts()['cut_books'], 0)
        # 不可再剪。
        another_cut = {
            'kind': 'cut', 'seq': 20, 'receipt': first_id, 'clamp': events[-1]['clamp'], 'slot': 'A',
        }
        self.event(cut_path, another_cut, 409)
        # 剪下片离台，不可补读剪下格。
        read_cut = {
            'kind': 'read', 'seq': 21, 'receipt': first_id, 'clamp': events[-1]['clamp'],
            'slot': 'B', 'mark': 'Y',
        }
        self.event(cut_path, read_cut, 409)

    def test_old_clamp_cut_refused_and_pre_cut_gate(self):
        first_id, second_id = self.make_two_receipts()
        cut_path, _ = self.open_cut(first_id, 'A', 'pre_cut')
        events = self.fixture_events(first_id, second_id)
        # events[0]/[1]：夹次 1 装夹与读数；events[2]：另一收件装夹（挡）；
        # events[3]：另一收件读数（挡）；events[4]：本收件重新上夹（夹次 3）。
        self.event(cut_path, events[0])
        self.event(cut_path, events[1])
        self.event(cut_path, events[2], 409)
        self.event(cut_path, events[3], 409)
        self.event(cut_path, events[4])
        # 重新上夹后，旧夹次（clamp 1）的剪取请求返回 409 且不落剪。
        stale_cut = {'kind': 'cut', 'seq': 10, 'receipt': first_id, 'clamp': 1, 'slot': 'A'}
        self.event(cut_path, stale_cut, 409)
        self.assertEqual(
            [row for row in self.get_page(cut_path).rows['clamp-event']
             if row['data-event-kind'] == 'cut'],
            [],
        )
        # 当前夹次还没有剪取格读数时，口径一也不准剪。
        current_cut = {'kind': 'cut', 'seq': 11, 'receipt': first_id,
                       'clamp': events[4]['clamp'], 'slot': 'A'}
        self.event(cut_path, current_cut, 409)
        # 补齐当前夹次剪前读数（fixture 的两次 read）后获准实剪。
        self.event(cut_path, events[5])
        self.event(cut_path, events[6])
        allowed = dict(current_cut, seq=12)
        self.event(cut_path, allowed, 200)

    def test_cut_form_eligibility_and_conflicts(self):
        # 固定单（X=A）不满足两笔待辨，开单 422。
        path, _ = self.receive(self.sheet, 'fixed')
        fixed_id = int(self.receipt_id(path))
        fixed_page = self.get_page(path)
        self.assertEqual(fixed_page.elements['cut-entry']['data-state'], 'ineligible')
        before = self.table_counts()
        reply = self.call(
            'POST', f'/receipts/{fixed_id}/cuts',
            urlencode({'slot': 'A', 'policy': 'pre_cut'}).encode(), FORM_TYPE,
        )
        self.assertEqual(reply.status, 422)
        self.assertEqual(self.table_counts(), before)

        first_id, _ = self.make_two_receipts()
        # 格式错误：缺口径。
        bad = self.call(
            'POST', f'/receipts/{first_id}/cuts',
            urlencode({'slot': 'A'}).encode(), FORM_TYPE,
        )
        self.assertEqual(bad.status, 422)
        # 格不在这对格内。
        foreign = self.call(
            'POST', f'/receipts/{first_id}/cuts',
            urlencode({'slot': 'C', 'policy': 'pre_cut'}).encode(), FORM_TYPE,
        )
        self.assertEqual(foreign.status, 422)
        cut_path, _ = self.open_cut(first_id)
        # 同一收件重复开单。
        duplicate = self.call(
            'POST', f'/receipts/{first_id}/cuts',
            urlencode({'slot': 'A', 'policy': 'pre_cut'}).encode(), FORM_TYPE,
        )
        self.assertEqual(duplicate.status, 422)
        # 未知收件 404。
        unknown = self.call(
            'POST', '/receipts/999/cuts',
            urlencode({'slot': 'A', 'policy': 'pre_cut'}).encode(), FORM_TYPE,
        )
        self.assertEqual(unknown.status, 404)
        # 未知取片单 404、未知专册 404。
        self.assertEqual(self.call('GET', '/cuts/999').status, 404)
        self.assertEqual(self.call('GET', '/cutbooks/999').status, 404)
        self.assertTrue(cut_path.startswith('/cuts/'))

    def test_event_format_and_business_errors(self):
        first_id, second_id = self.make_two_receipts()
        cut_path, _ = self.open_cut(first_id)
        mount = {'kind': 'mount', 'seq': 1, 'receipt': first_id, 'clamp': 1}
        self.event(cut_path, mount)
        # 格式错误：缺字段、额外字段、坏 JSON 均 422。
        malformed = [
            {'kind': 'read', 'seq': 2, 'receipt': first_id},  # 缺 clamp/slot/mark
            {'kind': 'mount', 'seq': 3, 'receipt': first_id, 'clamp': 2, 'slot': 'A'},
            {'kind': 'read', 'seq': 4, 'receipt': first_id, 'clamp': 1, 'slot': 'A'},  # 缺 mark
            {'kind': 'cut', 'seq': 5, 'receipt': first_id, 'clamp': 1, 'slot': 'A', 'mark': 'X'},
            {'kind': 'dance', 'seq': 6, 'receipt': first_id, 'clamp': 1},
            {'kind': 'mount', 'seq': '7', 'receipt': first_id, 'clamp': 2},
        ]
        before = self.table_counts()
        for event in malformed:
            self.event(cut_path, event, 422)
        bad_json = self.call(
            'POST', f'{cut_path}/events', b'event=%7Bnot-json', FORM_TYPE,
        )
        self.assertEqual(bad_json.status, 422)
        self.assertEqual(self.table_counts(), before)
        # 同序号实事冲突 409；原样重报 200。
        read = {'kind': 'read', 'seq': 2, 'receipt': first_id, 'clamp': 1, 'slot': 'A', 'mark': 'X'}
        self.event(cut_path, read, 200)
        self.event(cut_path, read, 200)
        conflict = dict(read, mark='Y')
        self.event(cut_path, conflict, 409)
        # 未装夹的装夹号。
        ghost = {'kind': 'read', 'seq': 8, 'receipt': first_id, 'clamp': 9, 'slot': 'A', 'mark': 'X'}
        self.event(cut_path, ghost, 409)
        # 重复装夹号。
        self.event(cut_path, dict(mount, seq=9), 409)

    def test_second_receipt_independent_and_normal_flow_intact(self):
        first_id, second_id = self.make_two_receipts()
        first_cut, _ = self.open_cut(first_id, 'A', 'pre_cut')
        second_cut, _ = self.open_cut(second_id, 'A', 'post_cut')
        first_events = self.fixture_events(first_id, second_id)
        for event in first_events:
            if event['receipt'] == first_id:
                self.event(first_cut, event)
            else:
                # 第二收件的事件不能进第一收件的单。
                self.event(first_cut, event, 409)
        # 第二收件自己的单可独立报事件。
        own_mount = {'kind': 'mount', 'seq': 1, 'receipt': second_id, 'clamp': 7}
        self.event(second_cut, own_mount, 200)
        # 普通补辨照常办理，其结果不代作取片读数。
        receipt_page = self.get_page(f'/receipts/{first_id}')
        confirm_form = receipt_page.forms['confirm-Y']
        confirmed = self.confirm(confirm_form, 'B')
        self.assertEqual(confirmed.status, 200)
        self.assertEqual(confirmed.page.placements(), {'X': 'A', 'Y': 'B', 'Z': 'C'})
        # 已开过的取片单及其事件仍可查，且取片未被补辨改动。
        cut_page = self.get_page(first_cut)
        self.assertEqual(cut_page.elements['cut-summary']['data-receipt'], str(first_id))
        # 普通封册照常。
        _, book = self.seal(self.sheet)
        self.assertEqual(
            sorted(mark for mark, _ in book.pairs('book-entry')),
            ['X', 'Y', 'Z'],
        )

    def test_post_cut_policy_allows_cut_without_pre_reading(self):
        first_id, _ = self.make_two_receipts()
        cut_path, _ = self.open_cut(first_id, 'A', 'post_cut')
        # 口径二：装上即可先剪，不要求剪前读数。
        self.event(cut_path, {'kind': 'mount', 'seq': 1, 'receipt': first_id, 'clamp': 1})
        cut = {'kind': 'cut', 'seq': 4, 'receipt': first_id, 'clamp': 1, 'slot': 'A'}
        self.event(cut_path, cut, 200)  # 序号允许空缺
        page = self.get_page(cut_path)
        self.assertEqual(page.elements['actual-cut']['data-state'], 'correct')
        self.assertEqual(page.elements['can-sign']['data-state'], 'false')
        # 剪后同次留夹格读数认出留夹原笔 Y，从而剪下片为 X。
        self.event(cut_path, {'kind': 'read', 'seq': 9, 'receipt': first_id, 'clamp': 1,
                              'slot': 'B', 'mark': 'Y'})
        self.assertEqual(self.get_page(cut_path).elements['can-sign']['data-state'], 'true')

    def test_ambiguous_or_foreign_reading_blocks_cutbook(self):
        first_id, _ = self.make_two_receipts()
        cut_path, _ = self.open_cut(first_id, 'A', 'pre_cut')
        self.event(cut_path, {'kind': 'mount', 'seq': 1, 'receipt': first_id, 'clamp': 1})
        # 同一剪取格两次读数笔号不一致，无法唯一认出剪下片。
        self.event(cut_path, {'kind': 'read', 'seq': 2, 'receipt': first_id, 'clamp': 1,
                              'slot': 'A', 'mark': 'X'})
        self.event(cut_path, {'kind': 'read', 'seq': 3, 'receipt': first_id, 'clamp': 1,
                              'slot': 'A', 'mark': 'Y'})
        self.event(cut_path, {'kind': 'cut', 'seq': 4, 'receipt': first_id, 'clamp': 1, 'slot': 'A'})
        blocked = self.call('POST', f'{cut_path}/books', b'', FORM_TYPE)
        self.assertEqual(blocked.status, 409)
        self.assertEqual(self.table_counts()['cut_books'], 0)

    def test_foreign_mark_reading_blocks_cutbook(self):
        first_id, second_id = self.make_two_receipts()
        cut_path, _ = self.open_cut(second_id, 'A', 'pre_cut')
        self.event(cut_path, {'kind': 'mount', 'seq': 1, 'receipt': second_id, 'clamp': 2})
        self.event(cut_path, {'kind': 'read', 'seq': 2, 'receipt': second_id, 'clamp': 2,
                              'slot': 'A', 'mark': 'Z'})  # Z 不在本单待辨原笔 X/Y 中
        self.event(cut_path, {'kind': 'cut', 'seq': 3, 'receipt': second_id, 'clamp': 2, 'slot': 'A'})
        blocked = self.call('POST', f'{cut_path}/books', b'', FORM_TYPE)
        self.assertEqual(blocked.status, 409)
        self.assertEqual(self.table_counts()['cut_books'], 0)
