"""Operations seen through authenticated HTTP, with independently checked totals."""

from uuid import uuid4

from semi_test_client import make_client, login_as
from test_semi_f3_approvals import action, req
from test_semi_r4_fees import partner
from test_semi_rework_and_closures import snapshot, submit
from test_warehouse_operations import payload, post, workspace

ROOT = '/api/warehouse-operations/semi'
F = {'factory_id': 'huakang-c'}


def test_independent_outside_plan_requires_approval_before_split_actual_sends(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        processor = partner(c)
        login_as(c, 'keeper')
        raw = dict(item_code='S-1', item_name='绣片', process_state='车缝完成', unit='片', quantity='80')
        receipt = submit(c, 'RECEIPT', **raw)
        other = submit(c, 'RECEIPT', production_no='其他生产单', **raw)
        plan = payload(
            c,
            'TASK',
            'semi',
            task_origin='EXTERNAL',
            source_no='WW-NA-1',
            item_code='T-1',
            item_name='缝制成品',
            process_state='待包装',
            unit='只',
            quantity='25',
            purpose='缝制',
            due_date='2026-12-09',
            semi_processor_id=processor['id'],
            counterparty=processor['name'],
            planned_inputs=[dict(item_code='S-1', process_state='车缝完成', unit='片', quantity='20')],
        )
        before = snapshot(c)
        post(c, plan, 'semi', 403)
        duplicate = {**plan, 'planned_inputs': plan['planned_inputs'] * 2, 'request_id': str(uuid4())}
        req(c, 'TASK', duplicate, 422)
        req(c, 'TASK', {**plan, 'request_id': str(uuid4()), 'due_date': '2020-04-01'}, 422)
        proposed = req(c, 'TASK', plan)
        assert snapshot(c) == before
        action(c, 'decision', proposed['id'], 403, approve=True, reason='仓管无权自批')
        login_as(c, 'supervisor')
        from test_semi_f3_approvals import read

        received = next(x['data'] for x in read(c)['requests'] if x['id'] == proposed['id'])
        assert received['plan']['planned_inputs'] == plan['planned_inputs']
        assert received['plan']['due_date'] == '2026-12-09'
        assert received['plan']['item_code'] == 'T-1' and received['plan']['quantity'] == '25'
        assert not {'key', 'command', 'fingerprint'}.intersection(received)
        post(c, {**plan, 'request_id': str(uuid4())}, 'semi', 422)
        _, accepted = action(c, 'decision', proposed['id'], approve=True, reason='核清 20 片投入，产出 25 只')
        task = accepted['data']['result_id']
        stock, docs, _ = snapshot(c)
        assert stock[receipt['id']]['quantity'] == '80'
        assert docs[task]['data']['independent_plan'] and not docs[task]['data'].get('release_id')
        login_as(c, 'keeper')

        def send(raw_id, qty, status=200):
            return submit(
                c,
                'PROCESS_SEND',
                status,
                task_id=task,
                batch_id=raw_id,
                business_date='2026-12-08',
                quantity=qty,
                counterparty=processor['name'],
            )

        send(other['id'], '1', 422)
        send(receipt['id'], '12')
        send(receipt['id'], '9', 409)
        send(receipt['id'], '8')
        stock, docs, _ = snapshot(c)
        assert stock[receipt['id']]['quantity'] == '60'
        assert stock[other['id']]['quantity'] == '80'
        assert len([d for d in docs.values() if d['kind'] == 'PROCESS_SEND']) == 2
        assert docs[task]['received_quantity'] == '0'


def test_receipt_flow_exposes_matching_business_version_for_metadata_only_changes(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        submit(c, 'RECEIPT')
        before = workspace(c, 'semi')['revision']
        partner(c)
        current = workspace(c, 'semi')
        flow = c.get(ROOT + '/receipt-flow', params=F).json()
        assert current['revision'] == flow['business_revision'] == before
        assert flow['revision'] > before


def test_fee_processor_scope_filters_evidence_and_blocks_cross_vendor_changes(monkeypatch):
    from decimal import Decimal
    from test_semi_r4_fees import command, view, order, point, arrive

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        a = partner(c)
        result = c.post(
            ROOT + '/master',
            json={
                **F,
                'request_id': str(uuid4()),
                'kind': 'PARTNER',
                'code': 'EXT-R6-B',
                'name': '演练乙厂',
                'partner_type': 'EXTERNAL_PROCESSOR',
                'expected_revision': 0,
            },
        )
        assert result.status_code == 200, result.text
        b = result.json()
        tasks = []
        for vendor, number, rate, qty in [(a, 'WW-A', '2.40', '7'), (b, 'WW-B', '3.10', '8')]:
            command(
                c,
                'QUOTE',
                day='2026-08-01',
                processor_id=vendor['id'],
                item_code='00099',
                process_state='待包装',
                unit='只',
                purpose='缝制',
                amount=rate,
            )
            task, sent = order(c, vendor, number)
            arrival = arrive(c, task, qty, 'DC-' + number)
            received = point(c, task, sent, arrival, qty, '40', 'DS-' + number)
            tasks.append((task['id'], received['id']))
        ta, tb = tasks
        report = view(c, processor_id=a['id'])
        other = view(c, processor_id=b['id'])
        assert [Decimal(r['amount']) for r in report['rows']] == [Decimal('16.80')]
        assert [Decimal(r['amount']) for r in other['rows']] == [Decimal('24.80')]
        before = snapshot(c)
        claim = {
            **F,
            'action': 'DEDUCTION',
            'processor_id': a['id'],
            'task_id': tb[0],
            'request_id': str(uuid4()),
            'business_date': '2026-08-07',
            'source_no': 'PC-001',
            'amount': '2.50',
            'deduction_disposition': 'AGREED_UNCOLLECTED',
            'expected_revision': report['revision'],
            'reason': '甲厂约定抵扣，未收款',
        }
        wrong = c.post(ROOT + '/fees', json=claim)
        after_b = view(c, processor_id=b['id'])
        facts = dict(
            options=[t['source_no'] for t in report['tasks']],
            quote_factories=[q['processor'] for q in report['quotes']],
            wrong_deduction=wrong.status_code,
            b_rows=[r['amount'] for r in after_b['rows']],
        )
        assert wrong.status_code == 422, facts
        assert view(c, processor_id=a['id']) == report and after_b == other
        assert [t['id'] for t in report['tasks']] == [ta[0]]
        assert {q['processor_id'] for q in report['quotes']} == {a['id']}
        assert '演练乙厂' not in str(report['events'])
        view(c, 422, processor_id=a['id'], task_id=tb[0])
        command(c, 'DISPUTE', 422, day='2026-08-07', target_id=tb[1], processor_id=a['id'])
        claim['task_id'] = ta[0]
        saved = c.post(ROOT + '/fees', json=claim)
        assert saved.status_code == 200, saved.text
        assert c.post(ROOT + '/fees', json=claim).json() == saved.json()
        claim_id = saved.json()['id']
        command(c, 'VOID_DEDUCTION', 422, day='2026-08-08', target_id=claim_id, processor_id=b['id'])
        own = view(c, processor_id=a['id'])
        assert sum(Decimal(r['amount']) for r in own['rows']) == Decimal('14.30')
        assert view(c, processor_id=b['id'])['rows'] == other['rows']
        assert claim_id not in str(view(c, processor_id=b['id'])['events'])
        assert snapshot(c) == before
        login_as(c, 'keeper')
        compare = c.get(ROOT + '/fees/check', params={**F, 'processor_id': a['id']})
        assert compare.status_code == 200
        assert {r['processor_id'] for r in compare.json()['rows']} == {a['id']}
        assert not compare.json()['quotes']
        assert c.post(ROOT + '/fees', json=claim).status_code == 403


def test_quote_typo_is_voided_once_and_frozen_orders_keep_their_record(monkeypatch):
    from test_semi_r4_fees import view, command, order, point, arrive

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        vendor = partner(c)
        terms = dict(
            day='2026-08-01',
            processor_id=vendor['id'],
            item_code='00099',
            process_state='待包装',
            unit='只',
            purpose='缝制',
        )
        _, wrong = command(c, 'QUOTE', amount='24', **terms)
        command(c, 'VOID_QUOTE', 422, processor_id='OTHER', target_id=wrong['id'])
        cancel, result = command(c, 'VOID_QUOTE', processor_id=vendor['id'], target_id=wrong['id'])
        assert c.post(ROOT + '/fees', json=cancel).json() == result
        command(c, 'VOID_QUOTE', 409, processor_id=vendor['id'], target_id=wrong['id'])
        _, corrected = command(c, 'QUOTE', amount='2.40', **terms)
        task, sent = order(c, vendor, 'WW-FIX')
        arrival = arrive(c, task, '7', 'DC-FIX')
        point(c, task, sent, arrival, '7', '40', 'DS-FIX')
        before = view(c)
        index = {q['id']: q for q in before['quotes']}
        assert index[wrong['id']]['voided'] and not index[wrong['id']]['referenced']
        assert index[corrected['id']]['referenced'] and not index[corrected['id']]['voided']
        assert before['rows'][0]['quote_id'] == corrected['id']
        assert before['rows'][0]['amount'] == '16.80'
        command(c, 'VOID_QUOTE', 409, processor_id=vendor['id'], target_id=corrected['id'])
        assert view(c) == before
        quotes = c.get(ROOT + '/fees/quotes', params={**F, 'processor_id': vendor['id']}).json()
        assert set(quotes) == {'revision', 'quotes', 'locked_through'}
        assert quotes['locked_through'] == ''
        assert quotes['quotes'] == list(reversed(before['quotes']))
        assert c.get(ROOT + '/fees/quotes', params={**F, 'processor_id': 'other'}).json()['quotes'] == []
        login_as(c, 'keeper')
        assert c.get(ROOT + '/fees/quotes', params=F).status_code == 403
        assert c.post(ROOT + '/fees', json=cancel).status_code == 403
        assert 'VOID_QUOTE' not in c.get(ROOT + '/fees/check', params=F).text


def test_catalog_protects_used_attributes_and_previews_bins_without_a_write(monkeypatch):
    from test_semi_master import save, command

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')

        def catalog():
            return c.get(ROOT + '/master', params=F).json()

        s = save(c, 'PROCESS_STATE', 'J01', '待包庄')
        s = save(c, 'PROCESS_STATE', 'J01', '待包装', id=s['id'], expected_revision=1)
        product = save(c, 'PRODUCT', 'X01', '样件', part='前片')
        party = save(c, 'PARTNER', 'S01', '纸单一部', partner_type='SOURCE_DEPT')
        u = save(c, 'UNIT', 'ROLL', '卷卷')
        submit(
            c,
            'RECEIPT',
            item_code='X01',
            item_name='样件',
            counterparty=party['name'],
            process_state=s['name'],
            quantity='4',
            unit='卷卷',
        )
        records = {r['id']: r for r in catalog()['records']}
        for original in [s, product, party, u]:
            assert records[original['id']]['usage']['document_count'] == 1
        before = snapshot(c)
        save(c, 'PROCESS_STATE', 'J01', '车缝完成', 422, id=s['id'], expected_revision=2)
        save(c, 'PRODUCT', 'X01', '样件', 422, id=product['id'], expected_revision=1, part='后片')
        save(
            c,
            'PARTNER',
            'S01',
            '纸单一部',
            422,
            id=party['id'],
            expected_revision=1,
            partner_type='PACKAGING',
        )
        save(
            c,
            'PARTNER',
            'S01',
            '纸单分部',
            id=party['id'],
            expected_revision=1,
            partner_type='SOURCE_DEPT',
            phone='0001',
        )
        updated = next(r for r in catalog()['records'] if r['id'] == party['id'])
        assert updated['aliases'] == ['纸单一部'] and updated['usage']['document_count'] == 1
        assert updated['phone'] == '0001'

        def check(name):
            return c.get(ROOT + '/master/unit-name', params={**F, 'unit_id': u['id'], 'name': name}).json()[
                'issue'
            ]

        assert not check('卷') and check('箱')
        rename = dict(
            id=u['id'],
            expected_revision=1,
            rename_confirmed=True,
            rename_reason='纸单重字',
            impact_version=records[u['id']]['usage']['version'],
        )
        save(c, 'UNIT', 'ROLL', '箱', 422, **rename)
        changed = save(c, 'UNIT', 'ROLL', '卷', **rename)
        assert changed['ledger_name'] == '卷卷' and changed['aliases'] == ['卷卷']
        assert snapshot(c)[0] == before[0]
        url = ROOT + '/locations/bulk'
        body = command(warehouse='独立仓', bins='B001-B003')
        original = catalog()
        assert c.post(url + '/preview', json=body).json() == dict(
            warehouse='独立仓', additions=['B001', 'B002', 'B003'], existing=[]
        )
        assert original == catalog()
        assert c.post(url, json=body).json() == dict(created=3, skipped=0)
        result = c.post(url + '/preview', json={**body, 'bins': 'B003-B004'}).json()
        assert result == dict(warehouse='独立仓', additions=['B004'], existing=['B003'])
        assert c.post(url + '/preview', json={**body, 'bins': 'B003,B003'}).status_code == 422
        assert c.get(ROOT + '/fees/quotes', params=F).status_code == 403


def test_close_only_the_exact_unissued_balance_and_reopen_without_changing_stock(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        stock = submit(c, 'RECEIPT', quantity='20', production_no='SC-6')
        request = submit(c, 'REQUEST', quantity='6', production_no='SC-6')
        issue = submit(c, 'ISSUE', original_id=request['id'], batch_id=stock['id'], quantity='4')
        close = payload(
            c,
            'REQUEST_CLOSE',
            'semi',
            original_id=request['id'],
            quantity='2',
            confirmed=True,
            reason='车间撤回剩余两件',
            business_date='2026-12-08',
        )
        before = snapshot(c)
        assert before[0][stock['id']]['quantity'] == '16'
        post(c, close, 'semi', 403)
        req(c, 'REQUEST_CLOSE', {**close, 'quantity': '6'}, 409)
        req(c, 'REQUEST_CLOSE', {**close, 'confirmed': False}, 409)
        submitted = req(c, 'REQUEST_CLOSE', close)
        assert submitted['data']['quantity'] == '2'
        assert workspace(c, 'semi')['pending_request_closures'] == {request['id']: submitted['id']}
        assert snapshot(c) == before
        req(c, 'REQUEST_CLOSE', {**close, 'request_id': str(uuid4()), 'reason': '换一份申请'}, 409)
        login_as(c, 'supervisor')
        _, approved = action(c, 'decision', submitted['id'], approve=True, reason='核准关闭2件')
        closure = approved['data']['result_id']
        assert workspace(c, 'semi')['pending_request_closures'] == {}
        batches, docs, _ = snapshot(c)
        assert batches == before[0] and docs[request['id']]['closed']
        assert docs[closure]['data']['quantity'] == '2' and docs[request['id']]['issued_quantity'] == '4'
        submit(c, 'ISSUE', 409, original_id=request['id'], batch_id=stock['id'], quantity='1')
        submit(c, 'CORRECTION', 409, original_id=issue['id'], confirmed=True, business_date='2026-12-09')
        submit(c, 'CORRECTION', original_id=closure, confirmed=True, business_date='2026-12-09')
        batches, docs, _ = snapshot(c)
        assert batches == before[0] and not docs[request['id']]['closed']
        assert docs[request['id']]['issued_quantity'] == '4'
        submit(
            c,
            'ISSUE',
            409,
            original_id=request['id'],
            batch_id=stock['id'],
            quantity='1',
            business_date='2026-12-08',
        )
        bad = req(
            c,
            'REQUEST_CLOSE',
            {
                **close,
                'request_id': str(uuid4()),
                'business_date': '2026-12-10',
                'expected_revision': workspace(c, 'semi')['revision'],
            },
        )
        action(c, 'decision', bad['id'], 403, approve=True, reason='不允许自批', business_date='2026-12-10')
        login_as(c, 'keeper')
        submit(
            c,
            'ISSUE',
            original_id=request['id'],
            batch_id=stock['id'],
            quantity='2',
            business_date='2026-12-10',
        )
        assert snapshot(c)[0][stock['id']]['quantity'] == '14'
        login_as(c, 'admin')
        action(c, 'decision', bad['id'], 409, approve=True, reason='余量已过期', business_date='2026-12-10')
        assert snapshot(c)[0][stock['id']]['quantity'] == '14'


def test_calendar_month_early_lock_and_manually_verified_unlock(monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from test_semi_batch4 import read, URL
    from test_semi_f3_month import download
    from app.services import semi_inventory_setup, semi_closing
    from app.api import warehouse_operations

    def clock():
        return datetime(2026, 11, 20, 8, tzinfo=ZoneInfo('Asia/Shanghai'))

    with make_client(monkeypatch) as c:
        for module in (semi_inventory_setup, semi_closing, warehouse_operations):
            monkeypatch.setattr(module, 'business_now', clock)
        login_as(c, 'supervisor')
        submit(c, 'RECEIPT', quantity='12', business_date='2026-11-15', source_no='R6-PERIOD')
        report = read(c, 'records', month='2026-11')
        data = {
            **F,
            'month': '2026-11',
            'confirmed': True,
            'request_id': str(uuid4()),
            'expected_version': report['verification_version'],
            'note': '主管清点签认',
        }
        wrong = c.post(URL + '/lock', json=data)
        assert wrong.status_code == 409, wrong.text[:250]
        assert '提前' in wrong.text
        assert report['early_lock_required'] and report['natural_end'] == '2026-11-30'
        assert report['first_cutoff_month'] == '2026-12'
        assert not read(c, 'records', month='2026-11')['history']
        data['confirmed_early'] = True
        event = c.post(URL + '/lock', json=data)
        assert event.status_code == 200, event.text
        assert event.json()['early_lock'] is True and c.post(URL + '/lock', json=data).json() == event.json()
        old = download(c, '2026-11', event.json()['archive_version'])
        submit(c, 'RECEIPT', 409, quantity='2', business_date='2026-11-20')
        unlock = {
            **F,
            'month': '2026-11',
            'expected_lock_version': event.json()['lock_version'],
            'reason': '与财务经办人核对，本期未结未付，补录漏记两件',
            'request_id': str(uuid4()),
            'financial_status': 'UNSETTLED',
            'confirmed_unsettled': True,
        }
        for invalid in [
            {'financial_status': 'SETTLED'},
            {'financial_status': 'UNKNOWN'},
            {'confirmed_unsettled': False},
        ]:
            assert c.post(URL + '/unlock', json={**unlock, **invalid}).status_code == 409
        login_as(c, 'keeper')
        assert c.post(URL + '/unlock', json=unlock).status_code == 403
        login_as(c, 'supervisor')
        reopened = c.post(URL + '/unlock', json=unlock)
        assert reopened.status_code == 200, reopened.text
        assert reopened.json()['note'] == unlock['reason'] and not reopened.json()['financial_reference']
        assert c.post(URL + '/unlock', json=unlock).json() == reopened.json()
        submit(c, 'RECEIPT', quantity='2', business_date='2026-11-20')
        assert read(c, 'monthly', month='2026-11')['totals'][0]['closing'] == '14'
        assert download(c, '2026-11', event.json()['archive_version']) == old


def test_mixed_cutoff_cannot_be_overridden_and_last_day_is_ordinary(monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from test_semi_batch4 import read, URL
    from test_semi_f3_cutoff import rule
    from app.services import semi_inventory_setup, semi_closing
    from app.api import warehouse_operations
    from app.services.semi_period_policy import natural_end

    assert natural_end('2028-02') == '2028-02-29'
    assert natural_end('2026-02') == '2026-02-28'
    day = [11, 1]

    def clock():
        return datetime(2026, *day, 8, tzinfo=ZoneInfo('Asia/Shanghai'))

    with make_client(monkeypatch) as c:
        for module in (semi_inventory_setup, semi_closing, warehouse_operations):
            monkeypatch.setattr(module, 'business_now', clock)
        login_as(c, 'supervisor')
        assert read(c, 'records', month='2026-11')['first_cutoff_month'] == '2026-11'
        rule(c, '2026-11', 27, 0)
        rule(c, '2026-12', 0, 0)
        assert read(c, 'records', month='2026-11')['first_cutoff_month'] == '2027-01'
        rule(c, '2026-12', 28, 28, 409)
        day[:] = [11, 28]
        before = read(c, 'records', month='2026-11')
        assert not before['early_lock_required'] and not before['ready_to_lock']
        data = {
            **F,
            'month': '2026-11',
            'confirmed': True,
            'request_id': str(uuid4()),
            'expected_version': before['verification_version'],
            'note': '核对实际收发',
            'confirmed_early': True,
        }
        r = c.post(URL + '/lock', json=data)
        assert r.status_code == 409 and '截账日' in r.text
        for m, last in [(11, 30), (12, 31)]:
            day[:] = [m, last]
            month = f'2026-{m}'
            report = read(c, 'records', month=month)
            assert not report['early_lock_required'] and report['ready_to_lock']
            result = c.post(
                URL + '/lock',
                json={
                    **F,
                    'month': month,
                    'confirmed': True,
                    'request_id': str(uuid4()),
                    'expected_version': report['verification_version'],
                    'note': '月底核对收发',
                },
            )
            assert result.status_code == 200 and not result.json()['early_lock'], result.text


def test_monthly_issue_paper_line_and_server_posting_window(monkeypatch):
    from io import BytesIO
    from openpyxl import load_workbook
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from test_semi_batch4 import read
    from test_semi_f3_cutoff import rule
    from test_semi_f3_month import lock, download
    from app.services import semi_inventory_setup, semi_closing
    from app.api import warehouse_operations

    day = [11, 1]

    def clock():
        return datetime(2026, *day, 8, tzinfo=ZoneInfo('Asia/Shanghai'))

    with make_client(monkeypatch) as c:
        for module in (semi_inventory_setup, semi_closing, warehouse_operations):
            monkeypatch.setattr(module, 'business_now', clock)
        login_as(c, 'supervisor')
        rule(c, '2026-11', 27, 28)
        day[:] = [11, 29]
        src = submit(c, 'RECEIPT', quantity='20', business_date='2026-11-12', source_no='RK-1204')
        req = submit(
            c, 'REQUEST', quantity='6', business_date='2026-11-13', source_no='LL-1204', source_line='01'
        )
        submit(
            c,
            'ISSUE',
            quantity='1',
            batch_id=src['id'],
            source_no='',
            original_id=req['id'],
            business_date='2026-11-20',
        )
        assert workspace(c, 'semi')['posting_window'] is None
        signed = lock(c, '2026-11', read(c, 'records', month='2026-11')['verification_version'])
        w = workspace(c, 'semi')['posting_window']
        assert w['through'] == '2026-11' and w['starts'] == {
            'RECEIPT': '2026-11-28',
            'ISSUE': '2026-11-29',
            'NATURAL': '2026-12-01',
        }
        assert c.get(ROOT + '/documents', params={**F, 'view': 'movements'}).json()['posting_window'] == w
        assert c.get(ROOT + '/receipt-flow', params=F).json()['posting_window'] == w
        assert w['directions']['PACK_SEND'] == 'ISSUE' and w['directions']['REWORK_RETURN'] == 'RECEIPT'
        frozen = read(c, 'monthly', month='2026-11', archive_version=signed['archive_version'])
        assert frozen['totals'][0]['closing'] == '19'
        (issue,) = [d for row in frozen['rows'] for d in row['source_details'] if d['kind'] == 'ISSUE']
        assert issue['amount'] == '-1' and issue['original_voucher'] == 'LL-1204 / 01'
        raw = download(c, '2026-11', signed['archive_version'])
        book = load_workbook(BytesIO(raw), read_only=True)
        rows = list(book['归期原始明细'].values)
        assert rows[0][-1] == '关联原单' and [r[-1] for r in rows if r[6] == 'ISSUE'] == ['LL-1204 / 01']
        book.close()
        submit(c, 'ISSUE', 409, quantity='2', business_date='2026-11-28', batch_id=src['id'])
        submit(c, 'ISSUE', quantity='2', business_date='2026-11-29', batch_id=src['id'])
        assert snapshot(c)[0][src['id']]['quantity'] == '17'
        assert download(c, '2026-11', signed['archive_version']) == raw


def test_carton_mixed_sizes_store_only_the_independent_count_once(monkeypatch):
    from io import BytesIO
    from openpyxl import load_workbook
    from test_semi_batch4 import read
    from test_semi_f3_month import lock

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        packs = [
            dict(kind='CARTON', count='1', per_pack='500'),
            dict(kind='CRATE', count='1', per_pack='470'),
        ]
        body = payload(
            c,
            'RECEIPT',
            'semi',
            source_no='RK-0968',
            quantity='968',
            unit='个',
            item_code='88082',
            item_name='五角星袋',
            process_state='充棉完成',
            business_date='2026-11-12',
            receipt_packs=packs,
        )
        before = snapshot(c)
        post(c, {**body, 'receipt_packs': [dict(kind='CARTON', count='2', per_pack='')]}, 'semi', 422)
        post(c, body, 'semi', 422)
        assert snapshot(c) == before
        body['confirmed_pack_difference'] = True
        saved = post(c, body, 'semi')
        assert post(c, body, 'semi') == saved
        stocks, docs, _ = snapshot(c)
        assert list(stocks) == [saved['id']] and stocks[saved['id']]['quantity'] == '968'
        data = docs[saved['id']]['data']
        assert data['pack_difference_confirmed']
        assert [p['total'] for p in data['receipt_packs']] == ['500', '470']
        result = c.get(ROOT + '/documents/export', params={**F, 'version': workspace(c, 'semi')['revision']})
        assert result.status_code == 200, result.text
        wb = load_workbook(BytesIO(result.content), read_only=True)
        rows = list(wb['箱袋实点明细'].values)[1:]
        assert [r[3:10] for r in rows] == [
            ('纸箱', 1, 500, 500, '个', 968, '包装差已核实'),
            ('胶箱', 1, 470, 470, '个', 968, '包装差已核实'),
        ]
        wb.close()
        login_as(c, 'supervisor')
        signed = lock(c, '2026-11', read(c, 'records', month='2026-11')['verification_version'])
        frozen = read(c, 'monthly', month='2026-11', archive_version=signed['archive_version'])
        assert frozen['totals'][0]['closing'] == '968'
        assert [d['amount'] for r in frozen['rows'] for d in r['source_details']] == ['968']


def test_rework_fee_follows_actual_repairer_and_preserves_original_processing(monkeypatch):
    from decimal import Decimal
    from io import BytesIO
    from openpyxl import load_workbook
    from test_semi_r4_fees import command, view, order, point, arrive

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        a = partner(c)
        result = c.post(
            ROOT + '/master',
            json={
                **F,
                'request_id': str(uuid4()),
                'kind': 'PARTNER',
                'code': 'FIX-B',
                'name': '乙厂承修',
                'partner_type': 'EXTERNAL_PROCESSOR',
                'expected_revision': 0,
            },
        )
        assert result.status_code == 200, result.text
        b = result.json()
        command(
            c,
            'QUOTE',
            day='2026-08-01',
            processor_id=a['id'],
            item_code='00099',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='2.5',
        )
        task, raw = order(c, a, 'R6-WW-01')
        delivery = arrive(c, task, '7', 'R6-DC-01')
        original = point(c, task, raw, delivery, '7', '12', 'R6-DS-01')
        login_as(c, 'keeper')
        repair = submit(
            c,
            'REWORK_SEND',
            quantity='2',
            business_date='2026-08-07',
            batch_id=original['id'],
            source_no='R6-X-01',
            counterparty=b['name'],
        )
        back = submit(
            c,
            'REWORK_RETURN',
            quantity='2',
            business_date='2026-08-08',
            original_id=repair['id'],
            source_no='R6-H-01',
            counterparty=b['name'],
        )
        before = snapshot(c)
        assert before[0][original['id']]['quantity'] == '5' and before[0][back['id']]['quantity'] == '2'
        checked = c.get(ROOT + '/fees/check', params=F).json()
        line = next(r for r in checked['rows'] if r['id'] == back['id'])
        assert line['amount'] is None and not line['free']
        assert line['processor'] == b['name'] and line['processor_id'] == b['id'], (
            line['processor'],
            b['name'],
        )
        assert line['task_id'] == repair['id'] and line['rework_send_id'] == repair['id']
        assert before[1][back['id']]['repair_fee_anchor'] == repair['id']
        price = {
            **F,
            'request_id': str(uuid4()),
            'action': 'PRICE',
            'business_date': '2026-08-09',
            'expected_revision': checked['revision'],
            'task_id': repair['id'],
            'target_id': back['id'],
            'processor_id': b['id'],
            'amount': '12.00',
            'reason': '乙厂重做总价凭据 X-2026',
        }
        assert c.post(ROOT + '/fees', json=price).status_code == 403
        login_as(c, 'supervisor')
        assert c.post(ROOT + '/fees', json={**price, 'processor_id': a['id']}).status_code == 422
        ok = c.post(ROOT + '/fees', json=price)
        assert ok.status_code == 200, ok.text
        assert c.post(ROOT + '/fees', json=price).json() == ok.json()
        assert snapshot(c) == before
        own = view(c, processor_id=a['id'])
        assert [(r['source_no'], r['amount']) for r in own['rows']] == [('R6-DS-01', '17.50')]
        assert view(c, task_id=task['id'])['known_signed_amount'] == '17.50'
        second = view(c, processor_id=b['id'])
        assert [(r['source_no'], r['amount'], r['fee_total_basis']) for r in second['rows']] == [
            ('R6-H-01', '12.00', True)
        ]
        assert view(c, task_id=repair['id'])['tasks'][0]['kind'] == 'REWORK_SEND'
        assert Decimal(view(c)['known_signed_amount']) == Decimal('29.50')
        export = c.get(
            ROOT + '/fees/export', params={**F, 'processor_id': b['id'], 'version': second['revision']}
        )
        assert export.status_code == 200, export.text
        wb = load_workbook(BytesIO(export.content), read_only=True)
        row = list(wb.active.values)[1]
        assert row[1:4] == ('R6-X-01', b['name'], 'R6-H-01') and row[9:11] == (None, 12)
        wb.close()
        command(c, 'CONFIRM', target_id=back['id'], day='2026-08-10')
        assert Decimal(view(c, processor_id=a['id'])['confirmed_payable']) == 0
        assert Decimal(view(c, processor_id=b['id'])['confirmed_payable']) == 12
        submit(c, 'CORRECTION', 409, original_id=back['id'], business_date='2026-08-11')
        assert snapshot(c) == before
        command(c, 'UNCONFIRM', target_id=back['id'], day='2026-08-12')
        submit(c, 'CORRECTION', original_id=back['id'], business_date='2026-08-13')
        assert Decimal(view(c, processor_id=b['id'])['known_signed_amount']) == 0
        assert [(r['source_no'], r['amount']) for r in view(c, processor_id=a['id'])['rows']] == [
            ('R6-DS-01', '17.50')
        ]
        assert snapshot(c)[0][original['id']]['quantity'] == '5'


def test_standalone_rework_fee_uses_only_explicit_external_party_and_free_evidence(monkeypatch):
    from test_semi_r4_fees import command, view

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        a = partner(c)
        internal = c.post(
            ROOT + '/master',
            json={
                **F,
                'request_id': str(uuid4()),
                'kind': 'PARTNER',
                'code': 'R6-IN',
                'name': '缝制车间',
                'partner_type': 'INTERNAL_WORKSHOP',
                'expected_revision': 0,
            },
        ).json()
        login_as(c, 'keeper')
        defect = submit(
            c, 'DEFECT_RETURN', quantity='8', source_no='NC-01', lot='D-01', counterparty='包装一组'
        )
        initial = snapshot(c)
        submit(
            c,
            'REWORK_SEND',
            422,
            quantity='2',
            batch_id=defect['id'],
            counterparty=internal['name'],
            semi_processor_id=a['id'],
        )
        assert snapshot(c) == initial
        receipts = []
        for i, org in enumerate([a, internal, {'name': '未核对纸单单位', 'id': ''}]):
            send = submit(
                c,
                'REWORK_SEND',
                quantity='2',
                batch_id=defect['id'],
                source_no='FIX-' + str(i),
                counterparty=org['name'],
                semi_processor_id=org['id'],
            )
            ret = submit(c, 'REWORK_RETURN', quantity='2', original_id=send['id'], source_no='BACK-' + str(i))
            receipts.append((send['id'], ret['id']))
        stock, documents, _ = snapshot(c)
        assert stock[defect['id']]['quantity'] == '2'
        assert all(stock[ret]['quantity'] == '2' for _, ret in receipts)
        assert documents[receipts[0][1]]['repair_fee_anchor'] == receipts[0][0]
        assert documents[receipts[1][1]]['repair_party_internal']
        assert all('repair_fee_anchor' not in documents[ret] for _, ret in receipts[1:])
        login_as(c, 'supervisor')
        report = view(c)
        assert report['pending_count'] == 1 and [x['id'] for x in report['rows']] == [receipts[0][1]]
        command(c, 'FREE_REWORK', 422, target_id=receipts[2][1], amount='0', free=True)
        command(c, 'FREE_REWORK', target_id=receipts[0][1], processor_id=a['id'], amount='0', free=True)
        (line,) = view(c)['rows']
        assert line['amount'] == '0.00' and line['free'] and line['task_no'] == 'FIX-0'
        assert snapshot(c)[0] == stock


def test_original_production_survives_repair_and_packing_without_a_release(monkeypatch):
    from decimal import Decimal
    from semi_packaging_fixture import source_submit

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        bad = submit(
            c,
            'DEFECT_RETURN',
            source_no='D-22',
            lot='DEF-R6',
            item_code='R6-X',
            item_name='小兔鞋套',
            quantity='5',
            production_no='SC-1125',
            counterparty='包装组',
        )
        sent = submit(
            c, 'REWORK_SEND', source_no='SX-22', quantity='3', batch_id=bad['id'], counterparty='返工组'
        )
        good = submit(
            c,
            'REWORK_RETURN',
            source_no='FX-22',
            quantity='2',
            original_id=sent['id'],
            production_no='不得覆盖原生产单',
        )
        again = submit(
            c,
            'REWORK_RETURN',
            source_no='FX-23',
            quantity='1',
            original_id=sent['id'],
            batch_bucket='DEFECT_PENDING',
        )
        stock, docs, _ = snapshot(c)
        assert [stock[d['id']]['quantity'] for d in (bad, good, again)] == ['2', '2', '1']
        assert [stock[d['id']]['available_quantity'] for d in (bad, good, again)] == ['0', '2', '0']
        assert [docs[d['id']]['data']['production_no'] for d in (bad, sent, good, again)] == ['SC-1125'] * 4
        assert all(
            stock[d['id']]['production_no'] == 'SC-1125' and not stock[d['id']].get('release_id')
            for d in (bad, good, again)
        )
        wrong = submit(
            c,
            'REQUEST',
            quantity='1',
            source_no='LL-22',
            production_no='',
            counterparty='包装组',
            item_code='R6-X',
            item_name='小兔鞋套',
        )
        submit(
            c, 'ISSUE', 422, quantity='1', batch_id=good['id'], original_id=wrong['id'], counterparty='包装组'
        )
        pack = submit(c, 'PACK_SEND', quantity='2', batch_id=good['id'], counterparty='包装组')
        source_submit(c, 'PACK_RECEIVE', original_id=pack['id'], quantity='1', responsible_person='包装一组')
        defect = submit(c, 'DEFECT_RETURN', original_id=pack['id'], quantity='1')
        refund = submit(c, 'RETURN', original_id=pack['id'], quantity='1')
        stock, docs, _ = snapshot(c)
        assert [docs[d['id']]['data']['production_no'] for d in (pack, defect, refund)] == ['SC-1125'] * 3
        assert [stock[d['id']]['production_no'] for d in (defect, refund)] == ['SC-1125'] * 2
        assert sum(Decimal(r['quantity']) for r in stock.values()) == 5


def test_unused_quote_before_a_later_lock_is_read_only_until_reopened(monkeypatch):
    from test_semi_r4_fees import command
    from test_semi_f3_month import lock
    from test_semi_batch4 import read, URL

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        processor = partner(c)
        _, quote = command(
            c,
            'QUOTE',
            amount='0.90',
            day='2026-08-01',
            processor_id=processor['id'],
            item_code='010',
            process_state='待包装',
            unit='只',
            purpose='印花',
        )
        submit(c, 'RECEIPT', quantity='2', business_date='2026-09-15', source_no='R6-QLOCK')
        version = read(c, 'records', month='2026-09')['verification_version']
        signed = lock(c, '2026-09', version)

        def prices():
            return c.get(ROOT + '/fees/quotes', params={**F, 'processor_id': processor['id']}).json()

        protected = prices()
        assert protected['locked_through'] == '2026-09'
        assert protected['quotes'][0]['locked'] and not protected['quotes'][0]['referenced']
        command(c, 'VOID_QUOTE', 409, day='2026-10-15', processor_id=processor['id'], target_id=quote['id'])
        assert prices() == protected
        reopened = c.post(
            URL + '/unlock',
            json={
                **F,
                'request_id': str(uuid4()),
                'month': '2026-09',
                'reason': '核对原报价，财务确认未结',
                'expected_lock_version': signed['lock_version'],
                'financial_status': 'UNSETTLED',
                'confirmed_unsettled': True,
            },
        )
        assert reopened.status_code == 200, reopened.text
        assert not prices()['quotes'][0]['locked']
        command(c, 'VOID_QUOTE', day='2026-10-15', processor_id=processor['id'], target_id=quote['id'])
        assert prices()['quotes'][0]['voided']


def test_same_delivery_normalized_across_clerks_without_merging_distinct_source_numbers(monkeypatch):
    from test_semi_receipt04 import act, line, state, FLOW

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        row = {**line(), 'reported_quantity': '24', 'actual_quantity': '24', 'difference_reason': ''}
        saved, request = act(c, 'delivery', paper='RK-0012', sender='车缝甲', rows=[row])
        assert c.post(FLOW + '/delivery', json=request).json() == saved
        login_as(c, 'supervisor')
        before = snapshot(c)
        for paper, sender in [
            ('ＲＫ-００１２', '车缝甲'),
            ('rk-0012', '车缝甲'),
            ('RK- 0012', '车缝甲'),
            ('ＲＫ-００１２', '车缝 甲'),
        ]:
            response = c.post(
                FLOW + '/delivery',
                json={
                    **request,
                    'paper': paper,
                    'sender': sender,
                    'expected_revision': state(c)['revision'],
                    'request_id': str(uuid4()),
                    'rows': [{**row, 'line': '2'}],
                },
            )
            physical = sum(int(b['quantity']) for b in snapshot(c)[0].values())
            assert (response.status_code, physical) == (409, 24), (
                paper,
                sender,
                response.status_code,
                physical,
            )
            assert snapshot(c) == before
        act(c, 'delivery', paper='RK-012', sender='车缝甲', rows=[row])
        assert sum(int(b['quantity']) for b in snapshot(c)[0].values()) == 48
        raw = snapshot(c)[1][saved['data']['document_ids'][0]]
        assert raw['data']['source_no'] == 'RK-0012'


def test_shortage_never_accepts_capacity_released_by_a_future_reversal(monkeypatch):
    from test_semi_receipt04 import act, line, state, FLOW

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        out, _ = act(
            c,
            'delivery',
            paper='SHORT-800',
            sender='车缝甲',
            day='2026-08-01',
            rows=[{**line(), 'actual_quantity': '780', 'difference_reason': '少收20'}],
        )
        root = out['data']['document_ids'][0]
        row = {
            **line(),
            'reported_quantity': '20',
            'actual_quantity': '20',
            'difference_reason': '',
            'supplement_of': root,
        }
        prior, _ = act(c, 'delivery', paper='EXTRA-20', sender='车缝甲', day='2026-08-03', rows=[row])
        supplement = prior['data']['document_ids'][0]
        assert snapshot(c)[1][root]['supplement_pending'] == '0'
        submit(
            c,
            'CORRECTION',
            original_id=supplement,
            business_date='2026-08-08',
            confirmed=True,
            reason='复核未实际到货',
        )
        before = snapshot(c)
        assert before[1][root]['supplement_pending'] == '20'
        body = {
            **F,
            'request_id': str(uuid4()),
            'expected_revision': state(c)['revision'],
            'confirmed': True,
            'business_date': '2026-08-05',
            'paper': 'EXTRA-LATE',
            'sender': '车缝甲',
            'rows': [row],
        }
        attempted = c.post(FLOW + '/delivery', json=body)
        assert attempted.status_code == 409, (attempted.status_code, '8月5日累计补送40只，高于原短收20只')
        assert snapshot(c) == before
        act(c, 'delivery', paper='EXTRA-LATE', sender='车缝甲', day='2026-08-09', rows=[row])
        stock, docs, _ = snapshot(c)
        assert sum(int(b['quantity']) for b in stock.values()) == 800
        assert docs[root]['supplement_pending'] == '0'


def test_mixed_repair_delivery_keeps_the_identity_reviewed_before_the_first_line(monkeypatch):
    from test_semi_receipt04 import act, line, release, state, FLOW

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        plan = release(c, 'R6-PLAN')
        root = submit(
            c,
            'RECEIPT',
            business_date='2026-08-02',
            item_code='F2-P',
            item_name='虚构产品',
            process_state='车缝完成',
            unit='只',
            release_id=plan['id'],
            quantity='700',
            source_no='FIRST700',
        )
        send = submit(
            c,
            'REWORK_SEND',
            business_date='2026-08-03',
            batch_id=root['id'],
            quantity='200',
            counterparty='前道甲',
            source_no='SEND200',
        )
        repair = {
            **line(),
            'reported_quantity': '200',
            'actual_quantity': '200',
            'difference_reason': '',
            'receipt_class': 'REWORK',
            'production_no': 'R6-PLAN',
        }
        second = {**repair, 'line': '2', 'actual_quantity': '1', 'reported_quantity': '1'}
        before = snapshot(c)
        body = {
            **F,
            'request_id': str(uuid4()),
            'expected_revision': state(c)['revision'],
            'confirmed': True,
            'business_date': '2026-08-05',
            'paper': 'R6-OVER-R',
            'sender': '前道甲',
            'rows': [repair, second],
        }
        attempted = c.post(FLOW + '/delivery', json=body)
        physical = sum(int(b['quantity']) for b in snapshot(c)[0].values())
        assert (attempted.status_code, physical) == (409, 500), (attempted.status_code, physical)
        assert snapshot(c) == before
        other = submit(
            c,
            'REWORK_SEND',
            business_date='2026-08-04',
            batch_id=root['id'],
            quantity='15',
            counterparty='前道甲',
            source_no='SEND15',
        )
        # Two possible originals before filing. The first explicit selection must not silently
        # turn the next unmatched row into a definitive charge against the other one.
        body_rows = [{**repair, 'original_id': send['id']}, second]
        result, _ = act(c, 'delivery', paper='R6-MULTI', sender='前道甲', day='2026-08-05', rows=body_rows)
        assert [r['kind'] for r in result['data']['lines']] == ['REWORK', 'REWORK_UNLINKED']
        stock, docs, _ = snapshot(c)
        assert docs[other['id']].get('received_quantity', '0') == '0'
        assert docs[send['id']]['received_quantity'] == '200'
        assert sum(int(b['quantity']) for b in stock.values()) == 686


def test_repair_party_comes_from_the_dispatch_and_a_grouped_delivery_cannot_be_reentered(monkeypatch):
    from test_semi_receipt04 import act, line

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        root = submit(
            c,
            'RECEIPT',
            business_date='2026-08-02',
            item_code='F2-P',
            item_name='虚构产品',
            process_state='车缝完成',
            unit='只',
            quantity='100',
            source_no='FIRST-100',
        )
        send = submit(
            c,
            'REWORK_SEND',
            business_date='2026-08-03',
            batch_id=root['id'],
            quantity='20',
            counterparty='前道甲',
            source_no='SEND-20',
        )
        login_as(c, 'keeper')
        act(
            c,
            'delivery',
            paper='R6-FX-010',
            sender='前道甲',
            rows=[{**line(), 'actual_quantity': '5', 'reported_quantity': '5', 'difference_reason': ''}],
        )
        before = snapshot(c)
        base = dict(
            original_id=send['id'], quantity='5', business_date='2026-08-10', counterparty='', source_line='2'
        )
        submit(c, 'REWORK_RETURN', 409, source_no='Ｒ６-ＦＸ-０１０', **base)
        assert snapshot(c) == before
        submit(c, 'REWORK_RETURN', source_no='R6-FX-10', **base)
        submit(c, 'REWORK_RETURN', 409, source_no='r6-FX- 10', **base)
        stock, docs, _ = snapshot(c)
        assert sum(int(b['quantity']) for b in stock.values()) == 90
        assert docs[send['id']]['received_quantity'] == '5'


def test_opening_fee_evidence_visibility_is_consistent_before_search_and_paging(monkeypatch):
    from semi_test_client import ROLES
    from test_semi_f3_opening03 import C, call, new, review
    from test_semi_master import command, save

    monkeypatch.setitem(ROLES, 'clerk2', ('huakang-c', ['read', 'operate'], False))
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        processor = partner(c)
        login_as(c, 'keeper')
        save(c, 'UNIT', 'U-P', '片')
        save(c, 'UNIT', 'U-O', '只')
        processing, _ = new(
            c,
            'PROCESS',
            'OLD-P',
            received='5',
            issued='2',
            partner_id=processor['id'],
            inputs=[
                dict(
                    source_no='RAW-P',
                    source_line='001',
                    source_date='2026-11-20',
                    item_code='RAW',
                    item_name='绣片',
                    process_state='车缝完成',
                    unit='片',
                    lot='RAW',
                    quantity='12',
                    consumed='8',
                    returned='0',
                )
            ],
        )
        login_as(c, 'supervisor')
        task_id = review(c, processing)[0]['original_ids'][0]
        login_as(c, 'keeper')
        evidence, decision = '原账未结123.45', '复核原报123.45'
        item = call(
            c,
            C,
            command(
                kind='FEE',
                source_no='FEE-P',
                source_line='001',
                source_date='2026-11-25',
                cutoff='2026-11-30',
                quantity='5',
                task_id=task_id,
                fee_status='UNCONFIRMED',
                fee_amount='123.45',
                evidence=evidence,
            ),
        )
        login_as(c, 'supervisor')
        call(
            c,
            C + '/decision',
            command(id=item['id'], expected_revision=item['revision'], approve=True, reason=decision),
        )

        def get(url, **params):
            res = c.get(url, params={**F, **params})
            assert res.status_code == 200, res.text
            return res.json()

        docs = ROOT + '/documents'
        for actor in ('supervisor', 'keeper'):
            login_as(c, actor)
            original = next(r for r in get(C)['rows'] if r['id'] == item['id'])
            assert original['fee_amount'] == '123.45' and original['evidence'] == evidence
        login_as(c, 'supervisor')
        assert get(docs, search=evidence)['total'] >= 1
        assert get(docs, search=decision, focus=True)['total'] == 1
        for actor in ('readonly', 'clerk2'):
            login_as(c, actor)
            original = next(r for r in get(C)['rows'] if r['id'] == item['id'])
            activity = get(docs, search='FEE-P')
            assert original['fee_amount'] == '' and evidence not in original['evidence']
            assert {r['kind'] for r in activity['rows']} >= {'F3_CARRY_DRAFT', 'F3_CARRY_DECISION'}
            assert '123.45' not in str(activity), (actor, [r['data']['reason'] for r in activity['rows']])
            assert '123.45' not in str(original)
            assert '123.45' not in str(get(ROOT))
            result = get(docs, search='123.45', page_size=1)
            assert result['total'] == result['focus_total'] == 0
            assert get(docs, search='123.45', focus=True)['rows'] == []
            assert get(docs, search='虚构原清册逐笔核实')['total'] >= 1
        login_as(c, 'supervisor')
        assert get(docs, search=decision)['total'] == 1
        assert next(r for r in get(C)['rows'] if r['id'] == item['id'])['decision_reason'] == decision

        # A keeper still reconciles posted payable items via the dedicated live bill,
        # without permission to look up the price list or a signed historical bill.
        from io import BytesIO
        from openpyxl import load_workbook

        login_as(c, 'clerk2')
        fee = ROOT + '/fees'
        for route in ('', '/quotes', '/export'):
            assert c.get(fee + route, params={**F, 'version': 0}).status_code == 403
        live = get(fee + '/check')
        assert live['quotes'] == []
        assert not any(e['kind'] in ('SEMI_FEE_QUOTE', 'SEMI_FEE_VOID_QUOTE') for e in live['events'])
        assert live['permissions'] == {'read': False, 'maintain': False, 'confirm': False, 'compare': True}
        row = next(r for r in live['rows'] if r['source_no'] == 'FEE-P')
        assert row['amount'] == '123.45' and row['price_basis'] == evidence and not row['confirmed']
        assert decision not in str(live)
        response = c.get(fee + '/check/export', params={**F, 'version': live['revision']})
        assert response.status_code == 200
        book = load_workbook(BytesIO(response.content), read_only=True)
        try:
            detail = next(r for r in book['加工费用明细'].values if r[3] == 'FEE-P')
            assert detail[10] == 123.45 and detail[12] == evidence
            assert all(decision not in str(row) for sheet in book for row in sheet.values)
        finally:
            book.close()
        login_as(c, 'readonly')
        for route in ('/check', '/check/export', '/quotes', '/export', ''):
            assert c.get(fee + route, params={**F, 'version': live['revision']}).status_code == 403


def test_draft_price_exposes_only_its_own_terms_and_matches_the_frozen_unit_price(monkeypatch):
    from test_semi_r4_fees import command, order, arrive, point, view

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        processor = partner(c)
        key = dict(processor_id=processor['id'], item_code='00099', process_state='待包装', unit='只')
        command(c, 'QUOTE', **key, purpose='缝制', amount='0.8', day='2026-08-01')
        command(c, 'QUOTE', **key, purpose='缝制', amount='2.345', day='2026-08-02')
        command(c, 'QUOTE', **key, purpose='缝制', amount='5', day='2026-08-04')
        command(c, 'QUOTE', **key, purpose='修剪', amount='0', free=True, day='2026-08-01')
        _, wrong = command(c, 'QUOTE', **key, purpose='停用项目', amount='12', day='2026-08-01')
        command(c, 'VOID_QUOTE', processor_id=processor['id'], target_id=wrong['id'], day='2026-08-02')
        command(c, 'QUOTE', **{**key, 'unit': '片'}, purpose='隔离工序', amount='3.88', day='2026-08-01')
        before = view(c)
        data = {**F, **key, 'business_date': '2026-08-03', 'quantity': '25', 'purpose': '缝制'}

        def estimate(status=200, **changes):
            response = c.post(ROOT + '/fees/task-estimate', json={**data, **changes})
            assert response.status_code == status, response.text
            if status == 200:
                assert response.headers['Cache-Control'] == 'no-store'
            return response.json()

        for actor in ('other', 'readonly'):
            login_as(c, actor)
            estimate(403)
        login_as(c, 'keeper')
        estimate(422, factory_id='huakang-d')
        estimate(422, processor_id='not-found')
        estimate(422, rate='12')
        estimate(422, quantity='-1')
        assert c.get(ROOT + '/fees/quotes', params=F).status_code == 403
        expected = {'purposes': sorted(['缝制', '修剪']), 'rate': '2.345', 'free': False, 'total': '58.63'}
        assert estimate() == expected
        assert estimate(purpose='  缝制 ') == expected
        assert estimate(purpose='修剪') == {**expected, 'rate': '0', 'free': True, 'total': '0.00'}
        assert estimate(purpose='缝') == {**expected, 'rate': None, 'total': None}
        assert estimate(quantity='0.000001')['total'] is None
        assert estimate(item_code='00098')['purposes'] == []
        assert estimate(business_date='2026-08-04')['total'] == '125.00'
        login_as(c, 'supervisor')
        assert view(c) == before
        task, sent = order(c, processor, 'R6-WW-PRICE')
        a = arrive(c, task, '25', 'R6-DC-PRICE')
        row = point(c, task, sent, a, '25', '40', 'R6-DS-PRICE')
        actual = next(r for r in view(c)['rows'] if r['id'] == row['id'])
        assert (actual['rate'], actual['amount']) == (expected['rate'], expected['total'])


def test_group_count_cannot_steal_another_arrival_line_on_the_same_order(monkeypatch):
    from test_semi_r4_fees import command, order, arrive, point, view

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        processor = partner(c)
        command(
            c,
            'QUOTE',
            day='2026-08-01',
            processor_id=processor['id'],
            item_code='00099',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='2.40',
        )
        task, send = order(c, processor, 'WW-SAME')
        first = arrive(c, task, '7', 'TH-001')
        second = arrive(c, task, '8', 'TH-002')
        before = workspace(c, 'semi')['revision']
        submit(
            c,
            'PROCESS_RETURN',
            409,
            business_date='2026-08-06',
            task_id=task['id'],
            arrival_id=first['id'],
            original_id=send['id'],
            quantity='7',
            consumed_quantity='',
            source_no='ＴＨ-００２',
            source_line='１',
            counterparty=processor['name'],
            processing_allocations=[dict(send_id=send['id'], consumed_quantity='12', output_quantity='7')],
        )
        assert workspace(c, 'semi')['revision'] == before
        assert view(c)['rows'] == []
        point(c, task, send, first, '7', '12', 'TH-001')
        point(c, task, send, second, '8', '12', 'TH-002')
        _, docs, _ = snapshot(c)
        assert docs[first['id']]['received_quantity'] == '7'
        assert docs[second['id']]['received_quantity'] == '8'
        assert docs[send['id']]['input_pending_quantity'] == '16'
        assert [r['amount'] for r in view(c)['rows']] == ['16.80', '19.20']


def test_new_arrival_cannot_reuse_an_independent_point_line(monkeypatch):
    from test_semi_r4_fees import order, arrive, point

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        processor = partner(c)
        task, send = order(c, processor, 'WW-COUNT')
        first = arrive(c, task, '7', 'TH-101')
        point(c, task, send, first, '7', '12', 'DS-102')
        before = workspace(c, 'semi')['revision']
        submit(
            c,
            'PROCESS_ARRIVAL',
            409,
            business_date='2026-08-07',
            task_id=task['id'],
            quantity='8',
            source_no='ＤＳ-１０２',
            source_line='１',
            counterparty=processor['name'],
        )
        assert workspace(c, 'semi')['revision'] == before
        submit(
            c,
            'PROCESS_ARRIVAL',
            business_date='2026-08-07',
            task_id=task['id'],
            quantity='8',
            source_no='DS-102',
            source_line='2',
            counterparty=processor['name'],
        )
        _, docs, _ = snapshot(c)
        assert docs[task['id']]['received_quantity'] == '7'
        assert docs[send['id']]['input_pending_quantity'] == '28'


def test_signed_paper_is_unique_when_full_width_spacing_or_actor_changes(monkeypatch):
    from semi_packaging_fixture import source_submit

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        receipt = submit(c, 'RECEIPT', quantity='800', business_date='2026-11-29')
        send = submit(c, 'PACK_SEND', batch_id=receipt['id'], quantity='800', business_date='2026-11-30')
        common = dict(original_id=send['id'], business_date='2026-12-01', quantity='180')
        source_submit(c, 'PACK_RECEIVE', source_no='BQ-001', source_line='01', **common)
        before = workspace(c, 'semi')['revision']
        source_submit(c, 'PACK_RECEIVE', 409, source_no='ＢＱ- ００１', source_line='０１', **common)
        assert workspace(c, 'semi')['revision'] == before
        source_submit(
            c, 'PACK_RECEIVE', source_no='BQ-001', source_line='02', **{**common, 'quantity': '600'}
        )
        stock, docs, _ = snapshot(c)
        assert docs[send['id']]['received_quantity'] == '780'
        assert int(stock[receipt['id']]['quantity']) == 0


def test_packing_paper_tracks_real_returns_without_increasing_pending_after_defects(monkeypatch):
    from semi_packaging_fixture import source_submit
    from test_semi_batch4 import read

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        receipt = submit(c, 'RECEIPT', quantity='800', business_date='2026-11-29')
        send = submit(c, 'PACK_SEND', batch_id=receipt['id'], quantity='800', business_date='2026-11-30')
        common = dict(original_id=send['id'], business_date='2026-12-01')
        source_submit(c, 'PACK_RECEIVE', quantity='600', **common)
        source_submit(c, 'PACK_RECEIVE', quantity='180', **common)
        ordinary = submit(c, 'RETURN', quantity='5', source_no='WT-01', source_line='01', **common)
        before = workspace(c, 'semi')['revision']
        login_as(c, 'supervisor')
        submit(c, 'RETURN', 409, quantity='5', source_no='ＷＴ- ０１', source_line='０１', **common)
        assert workspace(c, 'semi')['revision'] == before
        notice = source_submit(c, 'PACK_RETURN_NOTICE', quantity='30', pack_return_class='DEFECT', **common)
        bad = submit(
            c,
            'DEFECT_RETURN',
            quantity='30',
            source_no='TF-01',
            source_line='1',
            pack_return_notice_id=notice['id'],
            **common,
        )
        submit(c, 'DEFECT_RETURN', 409, quantity='30', source_no='ＴＦ- ０１', source_line='１', **common)
        stock, docs, _ = snapshot(c)
        pack = docs[send['id']]
        assert 800 - int(pack['received_quantity']) - int(pack['returned_quantity']) == 15
        assert int(pack['received_quantity']) - int(pack['defect_returned_quantity']) == 750
        assert docs[notice['id']]['actual_returned'] == '30'
        assert int(stock[ordinary['id']]['quantity']) == 5
        assert int(stock[bad['id']]['quantity']) == 30 and int(stock[bad['id']]['available_quantity']) == 0
        assert sum(int(b['quantity']) for b in stock.values()) == 35
        assert sum(int(r['closing']) for r in read(c, 'monthly', month='2026-12')['totals']) == 35
        submit(c, 'CORRECTION', original_id=ordinary['id'], business_date='2026-12-03')
        submit(c, 'RETURN', 409, quantity='5', source_no='WT-01', source_line='01', **common)
        submit(
            c,
            'RETURN',
            quantity='5',
            source_no='WT-01',
            source_line='01',
            original_id=send['id'],
            business_date='2026-12-04',
        )
        assert sum(int(b['quantity']) for b in snapshot(c)[0].values()) == 35


def test_attribution_approval_requires_someone_other_than_the_applicant(monkeypatch):
    from test_semi_receipt04 import release, act, line, progress, state

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        a = release(c, 'PLAN-A', quantity='5100')
        b = release(c, 'PLAN-B', quantity='2420')
        returned, _ = act(
            c,
            'delivery',
            paper='RK-100',
            sender='车间甲',
            rows=[
                line(release_id=a['id'])
                | {'actual_quantity': '500', 'reported_quantity': '500', 'difference_reason': ''}
            ],
        )
        original = returned['data']['document_ids'][0]
        request, _ = act(
            c,
            'attribution',
            original_id=original,
            reason='误挂同料生产单',
            evidence='交接单原件第 4 页',
            allocations=[{'release_id': b['id'], 'quantity': '500'}],
        )
        before = state(c)['revision']
        act(c, 'decision', 403, original_id=request['id'], approve=True, reason='不能本人申请并复核')
        assert state(c)['revision'] == before
        assert state(c)['requests'][0]['mine'] is True
        assert progress(c, a)['received'] == '500' and progress(c, b)['received'] == '0'
        login_as(c, 'admin')
        assert state(c)['requests'][0]['mine'] is False
        act(c, 'decision', original_id=request['id'], approve=True, reason='核对原交接纸单')
        assert progress(c, a)['pending_receipt'] == '5100'
        assert progress(c, b)['pending_receipt'] == '1920'
        assert sum(int(r['quantity']) for r in snapshot(c)[0].values()) == 500


def test_attribution_feedback_returns_only_the_decision_for_that_request(monkeypatch):
    from test_semi_receipt04 import release, act, line, progress, state

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        a = release(c, 'R6-P1', quantity='142')
        b = release(c, 'R6-P2', quantity='96')
        login_as(c, 'keeper')
        returned, _ = act(
            c,
            'delivery',
            paper='RK-GS',
            sender='车缝一组',
            rows=[
                line(release_id=a['id'])
                | {'actual_quantity': '32', 'reported_quantity': '32', 'difference_reason': ''}
            ],
        )
        original = returned['data']['document_ids'][0]
        requests = []
        for approved, note in [(False, '请注明附件页次'), (True, '已核对第 4 页')]:
            login_as(c, 'keeper')
            request, _ = act(
                c,
                'attribution',
                original_id=original,
                reason='更正错挂',
                evidence='交接单第 4 页' if approved else '交接单',
                allocations=[{'release_id': b['id'], 'quantity': '32'}],
            )
            requests.append(request['id'])
            login_as(c, 'supervisor')
            act(c, 'decision', original_id=request['id'], approve=approved, reason=note)
            login_as(c, 'keeper')
            current = next(r for r in state(c)['requests'] if r['id'] == request['id'])
            assert current['decision']['reason'] == note
            assert current['decision']['actor_name'] == '隔离模拟 supervisor'
            assert current['decision']['business_date'] == '2026-08-09'
            assert 'actor_id' not in current['decision']
            assert progress(c, a)['received'] == ('0' if approved else '32')
            assert progress(c, b)['received'] == ('32' if approved else '0')
            assert sum(int(r['quantity']) for r in snapshot(c)[0].values()) == 32
        indexed = {r['id']: r for r in state(c)['requests']}
        assert indexed[requests[0]]['decision']['reason'] == '请注明附件页次'
        assert indexed[requests[1]]['decision']['reason'] == '已核对第 4 页'

        # A search for the attachment follows only its own application and
        # decision. Keep the business evidence usable across pages and roles.
        def page(**params):
            result = c.get(ROOT + '/documents', params={**F, **params})
            assert result.status_code == 200, result.text
            return result.json()

        moved = page(view='movements', kind='RECEIPT', page_size=1)
        assert moved['total'] == 1
        assert moved['rows'][0]['id'] == original
        link = moved['rows'][0]['data']['release_link_id']
        assert any(r['id'] == link and r['kind'] == 'F2_ATTRIBUTION' for r in moved['related'])
        assert page(view='movements', search='RK-GS')['total'] == 1
        decisions = page(search='ＲＫ－ＧＳ 交接单第4页', kind='F2_ATTRIBUTION_DECISION', focus=True)
        assert decisions['total'] == decisions['focus_total'] == 1
        assert decisions['rows'][0]['data']['original_id'] == requests[1]
        assert decisions['rows'][0]['data']['reason'] == '已核对第 4 页'
        assert page(kind='F2_ATTRIBUTION_DECISION', search='交接单第 4 页 请注明')['total'] == 0
        assert page(kind='F2_ATTRIBUTION_REQUEST', search='Ｒ６－Ｐ２')['total'] == 2
        assert page(kind='F2_ATTRIBUTION', search='R6-P1 R6-P2')['total'] == 1


def check_correction(client, original, day='2026-07-21', status=200, **params):
    response = client.get(
        ROOT + '/correction-check',
        params={
            **F,
            'original_id': original['id'],
            'business_date': day,
            **params,
        },
    )
    assert response.status_code == status, response.text
    return response.json()


def test_correction_check_previews_real_balances_and_exact_dependencies_without_posting(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'keeper')
        source = submit(client, 'RECEIPT', source_no='RK-42', quantity='80')
        check_correction(client, source, status=403)
        login_as(client, 'supervisor')
        check_correction(client, source, status=422, factory_id='other')
        before = workspace(client, 'semi')
        assert not check_correction(client, source, day='2026-07-17')['allowed']
        check = check_correction(client, source)
        assert check['allowed'] and check['revision'] == before['revision']
        assert check['original_id'] == source['id'] and check['business_date'] == '2026-07-21'
        assert check['changes'] == [
            {
                'location': before['stock'][0]['location'],
                'from_quantity': '80',
                'to_quantity': '0',
                'unit': '件',
                'item_code': '00012',
            }
        ]
        assert workspace(client, 'semi') == before
        a = submit(
            client,
            'ISSUE',
            source_no='CK-42',
            batch_id=source['id'],
            quantity='25',
            business_date='2026-07-19',
        )
        b = submit(
            client,
            'TRANSFER',
            source_no='DC-42',
            batch_id=source['id'],
            quantity='12',
            location='A02',
            business_date='2026-07-20',
        )
        other = submit(client, 'RECEIPT', source_no='RK-OTHER', quantity='52')
        before = workspace(client, 'semi')
        blocked = check_correction(client, source)
        assert not blocked['allowed'] and blocked['changes'] == [] and blocked['message']
        assert {row['id'] for row in blocked['related']} == {a['id'], b['id']}
        assert other['id'] not in str(blocked)
        assert all({'kind', 'voucher', 'date'} <= row.keys() for row in blocked['related'])
        transfer = check_correction(client, b)
        assert transfer['allowed']
        assert {(r['from_quantity'], r['to_quantity']) for r in transfer['changes']} == {
            ('43', '55'),
            ('12', '0'),
        }
        assert workspace(client, 'semi') == before
        submit(client, 'CORRECTION', 409, original_id=source['id'], business_date='2026-07-21')
        submit(client, 'CORRECTION', original_id=b['id'], business_date='2026-07-21')
        assert [row['id'] for row in check_correction(client, source)['related']] == [a['id']]
        assert check_correction(client, a)['changes'][0]['to_quantity'] == '80'
        submit(client, 'CORRECTION', original_id=a['id'], business_date='2026-07-21')
        assert not check_correction(client, source, day='2026-07-20')['allowed']
        assert check_correction(client, source)['allowed']
        assert snapshot(client)[0][source['id']]['quantity'] == '80'
        login_as(client, 'readonly')
        check_correction(client, source, status=403)


def test_unexecutable_repair_correction_cannot_enter_the_supervisor_queue(monkeypatch):
    from test_semi_f3_approvals import read

    with make_client(monkeypatch) as client:
        login_as(client, 'supervisor')
        receipt = submit(client, 'RECEIPT', quantity='48')
        repair = submit(client, 'REWORK_SEND', batch_id=receipt['id'], quantity='12', source_no='SX-42')
        returned = submit(client, 'REWORK_RETURN', original_id=repair['id'], quantity='7', source_no='FX-42')
        login_as(client, 'keeper')
        correction = payload(
            client,
            'CORRECTION',
            'semi',
            original_id=repair['id'],
            business_date='2026-07-21',
            confirmed=True,
            reason='核对原单',
        )
        before = read(client)
        req(client, 'CORRECTION', correction, 409)
        check = check_correction(client, repair)
        assert check['requires_review'] and not check['allowed']
        assert [r['id'] for r in check['related']] == [returned['id']]
        assert read(client) == before
        assert check_correction(client, returned)['allowed']
        assert check_correction(client, returned)['requires_review']
        review = req(
            client, 'CORRECTION', {**correction, 'original_id': returned['id'], 'request_id': str(uuid4())}
        )
        # Draft quantity and item metadata do not override the actual return.
        assert correction['quantity'] == '10' and review['data']['quantity'] == '7'
        assert review['data']['source_no'] == 'FX-42'
        assert snapshot(client)[0][returned['id']]['quantity'] == '7'
        login_as(client, 'supervisor')
        action(client, 'decision', review['id'], approve=True, reason='已核对原返修回仓')
        assert snapshot(client)[1][returned['id']]['reversed']
        assert check_correction(client, repair)['allowed']


def two_external_tasks(c, rate='2.3002'):
    from test_semi_r4_fees import command, order, arrive, point

    login_as(c, 'supervisor')
    processor = partner(c)
    quote = dict(
        processor_id=processor['id'], item_code='00099', process_state='待包装', unit='只', purpose='缝制'
    )
    command(c, 'QUOTE', day='2026-08-01', amount='2', **quote)
    old, sent = order(c, processor, 'WW-43-A')
    command(c, 'QUOTE', day='2026-08-04', amount=rate, **quote)
    target = submit(
        c,
        'TASK',
        business_date='2026-08-04',
        source_no='WW-43-B',
        source_line='02',
        source_version='V1',
        task_origin='EXTERNAL',
        semi_processor_id=processor['id'],
        counterparty=processor['name'],
        release_id=old['data']['release_id'],
        item_code='00099',
        item_name='虚构产物',
        process_state='待包装',
        unit='只',
        quantity='25',
        purpose='缝制',
        due_date='2026-08-20',
        planned_inputs=[dict(item_code='00017', process_state='车缝完成', unit='片', quantity='40')],
    )
    arrival = arrive(c, old, '25', 'DC-43')
    received = point(c, old, sent, arrival, '25', '40', 'DS-43')
    submit(c, 'ISSUE', business_date='2026-08-07', batch_id=received['id'], quantity='15', source_no='LY-43')
    submit(
        c,
        'TRANSFER',
        business_date='2026-08-07',
        batch_id=received['id'],
        quantity='3',
        source_no='TC-43',
        location='A02',
    )
    return old, target, received


def test_external_attribution_rounds_like_the_actual_fee_and_detects_later_issues(monkeypatch):
    from test_semi_r4_fees import view
    from test_semi_receipt04 import act, state

    with make_client(monkeypatch) as c:
        old, target, received = two_external_tasks(c)
        login_as(c, 'keeper')
        proposal = dict(
            original_id=received['id'],
            target_task_id=target['id'],
            reason='挂错委外明细',
            evidence='43 号原料交接',
        )
        request, _ = act(c, 'outside-attribution', **proposal)
        assert 'new_amount' not in request['data']
        login_as(c, 'supervisor')
        review = next(r for r in state(c)['requests'] if r['id'] == request['id'])
        # At 2.3002 per unit, 25 units cost 57.505. Both the application
        # and the fee ledger use commercial rounding to the nearest cent.
        assert review['data']['new_amount'] == '57.51'
        assert not review.get('stale')
        login_as(c, 'keeper')
        submit(
            c,
            'ISSUE',
            business_date='2026-08-10',
            batch_id=received['id'],
            quantity='1',
            source_no='LY-43-LATE',
        )
        login_as(c, 'supervisor')
        changed = next(r for r in state(c)['requests'] if r['id'] == request['id'])
        assert changed.get('stale') is True
        assert changed['current_quantities'] == {'issued': '16', 'on_hand': '9'}
        assert changed['data']['impact']['issued'] == '15' and changed['data']['impact']['on_hand'] == '10'
        act(
            c,
            'decision',
            409,
            day='2026-08-11',
            original_id=request['id'],
            approve=True,
            reason='原影响范围有变',
        )
        assert view(c)['known_signed_amount'] == '50.00'
        act(
            c,
            'decision',
            day='2026-08-11',
            original_id=request['id'],
            approve=False,
            reason='补核后来领用的一只',
        )
        login_as(c, 'keeper')
        request, _ = act(c, 'outside-attribution', day='2026-08-12', **proposal)
        login_as(c, 'supervisor')
        act(c, 'decision', day='2026-08-13', original_id=request['id'], approve=True, reason='重新核对')
        stock, docs, _ = snapshot(c)
        assert docs[old['id']]['received_quantity'] == '0' and docs[target['id']]['received_quantity'] == '25'
        assert stock[received['id']]['quantity'] == '6'
        assert sum(int(row['quantity']) for row in stock.values() if row['item_code'] == '00099') == 9
        assert view(c)['known_signed_amount'] == '57.51'
        assert view(c)['confirmed_payable'] == '0'


def test_external_attribution_check_is_scoped_to_the_operating_account_and_exact_sources(monkeypatch):
    from test_semi_receipt04 import state

    with make_client(monkeypatch) as c:
        old, target, received = two_external_tasks(c)
        query = {
            **F,
            'original_id': received['id'],
            'target_task_id': target['id'],
            'business_date': '2026-08-08',
        }
        path = ROOT + '/receipt-flow/outside-check'
        for actor in ('readonly', 'other'):
            login_as(c, actor)
            assert c.get(path, params=query).status_code == 403
        login_as(c, 'keeper')
        before = state(c)
        assert c.get(path, params={**query, 'target_task_id': old['id']}).status_code == 422
        response = c.get(path, params=query)
        assert response.status_code == 200, response.text
        facts = response.json()
        assert facts['revision'] == before['revision']
        assert facts['before_amount'] == '50.00' and facts['new_amount'] == '57.51'
        assert facts['rate'] == '2.3002' and facts['before_rate'] == '2'
        assert 'quote_id' not in facts and 'outside_digest' not in facts
        impact = facts['impact']
        assert impact['previous']['planned'] == '25' and impact['previous']['after'] == '0'
        assert impact['target']['after'] == '25' and impact['target']['line'] == '02'
        assert impact['issued'] == '15' and impact['on_hand'] == '10'
        assert {doc['paper'] for doc in impact['movements']} == {
            'SEND-WW-43-A',
            'DC-43',
            'DS-43',
            'LY-43',
            'TC-43',
        }
        assert {row['quantity'] for row in impact['balances']} == {'7', '3'}
        assert state(c) == before


def test_matching_labels_keep_paper_lines_and_parts_through_transfer_and_count(monkeypatch):
    from test_semi_batch3 import action as count_action, create_count_on, inventory
    from test_semi_master import save

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        save(c, 'UNIT', 'PCE', '片')
        for item, part in [('PT-01', '左耳'), ('PT-02', '右耳')]:
            save(c, 'PRODUCT', item, '配套耳片', unit_code='PCE', part=part, style_no='X-101')
        login_as(c, 'keeper')

        def receive(code, line):
            return submit(
                c,
                'RECEIPT',
                item_name='配套耳片',
                item_code=code,
                quantity='20',
                source_no='RK-1204',
                production_no='SC-1204',
                source_line=line,
                unit='片',
            )['id']

        left = receive('PT-01', '001')
        right = receive('PT-02', '002')
        extra = receive('PT-01', '003')
        shift = submit(
            c, 'TRANSFER', batch_id=extra, source_no='DC-47', source_line='1', quantity='7', location='A02'
        )['id']
        stock = snapshot(c)[0]
        expected = {
            left: ('001', '左耳', '20'),
            right: ('002', '右耳', '20'),
            extra: ('003', '左耳', '13'),
            shift: ('003', '左耳', '7'),
        }

        def check(lines):
            for identifier, (line, part, quantity) in expected.items():
                batch = lines[identifier]
                assert batch['quantity'] == quantity and batch['source_no'] == 'RK-1204'
                assert batch.get('semi_origin') == {'line': line, 'part': part}

        check(stock)
        check({item['id']: item for item in inventory(c)['batches']})
        doc = create_count_on(c, '2026-07-21', *expected)
        check({r['batch_id']: r['snapshot'] for r in doc['lines']})
        lines = [dict(batch_id=i, actual=qty, reason='') for i, (_, _, qty) in expected.items()]
        pending = count_action(c, doc, 'SUBMIT', lines=lines)
        assert pending['status'] == 'PENDING'
        login_as(c, 'supervisor')
        saved = count_action(c, pending, 'POST', lines=lines)
        assert saved['status'] == 'POSTED' and not saved.get('review_pending')
        assert all(row['difference'] == '0' for row in saved['lines'])
        assert not inventory(c)['counts'][0]['changed_batch_ids']
        check(snapshot(c)[0])


def test_opening_preview_compares_part(monkeypatch):
    from test_semi_batch3 import opening_row, template, content, upload, confirm, inventory
    from test_semi_master import save

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        save(c, 'UNIT', 'EA', '件')
        save(c, 'PRODUCT', '0007', '测试车衣', part='头', unit_code='EA')
        wrong = opening_row()
        wrong[11] = '尾'
        content_wrong = content(template(c), [wrong])
        blocked = upload(c, 'preview', content_wrong)
        assert blocked['error_count'] == 1 and '部位' in ' '.join(blocked['rows'][0]['errors'])
        confirm(c, content_wrong, blocked, 422)
        assert inventory(c)['openings'] == []


def test_opening_keeps_zero_new_out_of_import_history(monkeypatch):
    from test_semi_batch3 import opening_row, template, content, upload, confirm, inventory

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        one = content(template(c), [opening_row()])
        preview = upload(c, 'preview', one)
        request = str(uuid4())
        result = confirm(c, one, preview, request_id=request)
        assert result['new_count'] == 1 and result['batch_no']
        assert confirm(c, one, preview, request_id=request) == result
        before = inventory(c)
        repeat = upload(c, 'preview', one)
        assert (repeat['new_count'], repeat['skip_count']) == (0, 1)
        unchanged = confirm(c, one, repeat)
        assert unchanged['new_count'] == 0
        assert inventory(c) == before
        assert not unchanged['batch_no']
        match = content(template(c), [opening_row(), opening_row(line='0002', lot='0043')])
        partial = upload(c, 'preview', match)
        assert (partial['new_count'], partial['skip_count']) == (1, 1)
        confirm(c, match, partial)
        assert len(inventory(c)['openings']) == 2
        assert sum(int(b['quantity']) for b in snapshot(c)[0].values()) == 20


def test_opening_carry_keeps_known_part_and_unit_consistent_and_rejects_disguised_source(monkeypatch):
    from test_semi_f3_opening_repair01 import D1, draft, act
    from test_semi_f3_opening03 import C
    from test_semi_master import save

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        save(c, 'UNIT', 'EA', '件')
        save(c, 'UNIT', 'PAIR', '双')
        save(c, 'PRODUCT', '0007', '测试车衣', part='头', unit_code='EA')
        for index, (override, issue) in enumerate(
            [({'part': '尾'}, '部位'), ({'unit': '双'}, '原单位'), ({'item_name': '车裤'}, '名称')]
        ):
            login_as(c, 'keeper')
            d = draft(c, 'OPEN-ERR-' + str(index), D1, 'LOT-1', **override)
            login_as(c, 'supervisor')
            check = c.get(C, params=F).json()
            assert issue in check['approval_issues'].get(d['id'], '')
            assert issue in act(c, d, status=422)['detail']
            assert not snapshot(c)[0]
            act(c, d, False)
        login_as(c, 'keeper')
        d = draft(c, 'OPEN-48', D1, 'LOT-1', part='头')
        login_as(c, 'supervisor')
        act(c, d)
        login_as(c, 'keeper')
        draft(c, 'ＯＰＥＮ - ４８', D1, 'LOT-2', 409, part='头')
        assert len(snapshot(c)[0]) == 1


def test_opening_and_stocktake_queries_are_independent_and_permission_scoped(monkeypatch):
    from test_semi_batch3 import (
        opening_row,
        template,
        content,
        upload,
        confirm,
        inventory,
        create_count_on,
        URL,
    )

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        sheet = content(template(c), [opening_row()])
        confirm(c, sheet, upload(c, 'preview', sheet))
        create_count_on(c, '2026-07-22', *snapshot(c)[0])
        login_as(c, 'keeper')
        full = inventory(c)
        opening = c.get(URL, params={**F, 'section': 'opening'}).json()
        counts = c.get(URL, params={**F, 'section': 'counts'}).json()
        for view in (opening, counts):
            for field in ['permissions', 'cutoff_state', 'locked_months']:
                assert view[field] == full[field]
        assert opening['batches'] == opening['counts'] == [] and opening['openings'] == full['openings']
        assert (
            counts['openings'] == []
            and counts['counts'] == full['counts']
            and counts['batches'] == full['batches']
        )
        assert c.get(URL, params={**F, 'section': 'other'}).status_code == 422
        assert c.get(URL, params={'factory_id': 'huakang-b', 'section': 'opening'}).status_code in {
            403,
            404,
            422,
        }


def test_unsettled_clue_amounts_and_reasons_stay_private_after_void_and_in_log_filter(monkeypatch):
    from semi_test_client import ROLES

    monkeypatch.setitem(ROLES, 'clerk2', ('huakang-c', ['read', 'operate'], False))
    from test_semi_f3_opening03 import call
    from test_semi_master import command

    url = ROOT + '/inventory-setup/unfinished'
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        base = dict(source_no='F48-001', source_date='2026-11-29', cutoff='2026-11-30', source_line='001')
        fee = call(
            c,
            url,
            command(**base, kind='UNSETTLED_FEE', quantity='432.17', unit='元', reason='原清册参考432.17元'),
        )
        physical = call(
            c,
            url,
            command(
                **{**base, 'source_line': '002'}, kind='PACK_WAIT', quantity='6', unit='片', reason='待签六片'
            ),
        )

        def read(role, void=False):
            login_as(c, role)
            result = c.get(url, params=F).json()['rows']
            pending = next(r for r in result if r['evidence_id'] == fee['evidence_id'])
            packing = next(r for r in result if r['evidence_id'] == physical['evidence_id'])
            assert packing['quantity'] == '6' and packing['reason'] == '待签六片'
            assert pending['status'] == ('VOID' if void else 'PENDING_VERIFY')

            def log(search):
                r = c.get(
                    ROOT + '/documents', params={**F, 'view': 'activity', 'search': search, 'page_size': 1}
                )
                assert r.status_code == 200, r.text
                return r.json()

            if role == 'supervisor':
                assert pending['quantity'] == '432.17'
                if void:
                    assert pending['void_reason'] == '复核后432.17无需另挂'
                assert log('432.17')['total'] == (2 if void else 1)
            else:
                assert '432.17' not in str(result)
                assert pending['quantity'] == pending['unit'] == ''
                assert log('432.17')['total'] == 0
                assert '432.17' not in str(log('F48-001'))
                assert log('待签六片')['total'] == 1

        for role in ['keeper', 'readonly', 'supervisor']:
            read(role)
        call(c, url + '/void', command(evidence_id=fee['evidence_id'], reason='复核后432.17无需另挂'))
        for role in ['clerk2', 'keeper', 'readonly', 'supervisor']:
            read(role, True)
        assert not snapshot(c)[0]


def test_unfinished_original_paper_normalization_respects_different_rows(monkeypatch):
    from test_semi_f3_opening03 import call
    from test_semi_master import command

    url = ROOT + '/inventory-setup/unfinished'
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        base = dict(
            source_date='2026-11-29',
            cutoff='2026-11-30',
            kind='REWORK_OUT',
            quantity='6',
            unit='片',
            reason='返修欠回',
        )
        call(c, url, command(**base, source_no='F48-02', source_line='001'))
        call(c, url, command(**base, source_no='ｆ４８ - ０２', source_line='００１'), 409)
        call(c, url, command(**base, source_no='F48-02', source_line='002'))
        assert len(c.get(url, params=F).json()['rows']) == 2
        assert not snapshot(c)[0]


def test_master_identity_cannot_fork_on_paper_width_or_stray_spaces(monkeypatch):
    from test_semi_master import save, command

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        save(c, 'PRODUCT', 'PT-01', '左耳')
        save(c, 'PRODUCT', 'ＰＴ－０１', '右耳', 409)
        save(c, 'PRODUCT', 'pt - 01', '右耳', 409)
        save(c, 'PRODUCT', 'PT-1', '耳仔')
        save(c, 'UNIT', 'PR', '双')
        save(c, 'UNIT', 'P R', '套', 409)
        save(c, 'PROCESS_STATE', 'SF', '车缝Ａ')
        save(c, 'PROCESS_STATE', 'SF2', '车 缝 a', 409)
        save(c, 'PARTNER', 'F001', '天悦Ａ厂', partner_type='EXTERNAL_PROCESSOR')
        save(c, 'PARTNER', 'F002', '天悦 a 厂', 409, partner_type='EXTERNAL_PROCESSOR')
        save(c, 'PARTNER', 'F003', '天悦 a 厂', partner_type='SOURCE_DEPT')
        save(c, 'PROCESS_STATE', 'GX-0２', '绣花结束')
        assert c.post(ROOT + '/master/process-states/presets', json=command()).status_code == 409
        assert workspace(c, 'semi')['revision'] == 0


def test_one_location_per_physical_bin_with_inactive_history_retained(monkeypatch):
    from test_semi_master import command

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        url = ROOT + '/locations'
        original = c.post(
            url, json=command(warehouse='成品A库', code='a01', status='INACTIVE', expected_revision=0)
        )
        assert original.status_code == 200, original.text
        normalized = c.post(url, json=command(warehouse='成品A库', code='Ａ０１', expected_revision=0))
        assert normalized.status_code == 409, normalized.text
        wrong = c.post(url + '/bulk', json=command(warehouse='成品 Ａ 库', bins='A01-A02'))
        assert wrong.status_code == 409, wrong.text
        assert c.post(url + '/bulk', json=command(warehouse='成品A库', bins='Ａ０１－Ａ０２')).json() == {
            'created': 1,
            'skipped': 1,
        }
        assert c.post(url + '/bulk', json=command(warehouse='成品A库', bins='A02,Ａ０２')).status_code == 422
        assert c.post(url + '/bulk', json=command(warehouse='成品B库', bins='A01-A02')).json() == {
            'created': 2,
            'skipped': 0,
        }
        data = c.get(ROOT + '/master', params=F).json()['locations']
        assert len([r for r in data if r['warehouse'].startswith('成品')]) == 4
        assert next(r for r in data if r['id'] == original.json()['id'])['status'] == 'INACTIVE'


def test_planned_raw_product_and_process_must_not_use_inactive_records(monkeypatch):
    from test_semi_master import command

    with make_client(monkeypatch) as c:
        login_as(c, 'admin')
        for kind, code, name in [('PRODUCT', 'RT-01', '布片'), ('PROCESS_STATE', 'RFIN', '印花完成')]:
            response = c.post(
                ROOT + '/master',
                json=command(kind=kind, code=code, name=name, status='INACTIVE', expected_revision=0),
            )
            assert response.status_code == 200, response.text
        processor = partner(c)
        before = snapshot(c)
        for code, process in [('RT-01', '裁片回仓'), ('RT-02', '印花 完成')]:
            plan = payload(
                c,
                'TASK',
                'semi',
                task_origin='EXTERNAL',
                confirmed=True,
                semi_processor_id=processor['id'],
                counterparty=processor['name'],
                purpose='缝制',
                due_date='2026-12-09',
                item_code='OK-01',
                item_name='产出成品',
                process_state='加工',
                unit='只',
                quantity='2',
                planned_inputs=[dict(item_code=code, process_state=process, unit='片', quantity='6')],
            )
            response = post(c, plan, 'semi', 422)
            assert '停用' in str(response), response
            login_as(c, 'keeper')
            proposal = {**plan, 'request_id': str(uuid4()), 'confirmed': False}
            req(c, 'TASK', proposal, 422)
            login_as(c, 'admin')
        resp = post(
            c,
            payload(
                c,
                'RECEIPT',
                'semi',
                item_code='ＲＴ－０１',
                item_name='布片',
                process_state='裁片回仓',
                unit='片',
                quantity='6',
            ),
            'semi',
            422,
        )
        assert '停用' in str(resp), resp
        assert snapshot(c) == before


def test_known_product_part_must_match_new_paper_or_selected_release(monkeypatch):
    from test_semi_master import save

    with make_client(monkeypatch) as c:
        login_as(c, 'admin')
        save(c, 'PRODUCT', 'PT-01', '配套耳片', part='左耳')
        row = dict(item_code='PT-01', item_name='配套耳片', production_no='SC-008', quantity='16', unit='片')
        before = snapshot(c)
        from test_semi_receipt04 import act, line

        slip = {
            **line(),
            'item_code': 'PT-01',
            'item_name': '配套耳片',
            'unit': '片',
            'part': '右耳',
            'reported_quantity': '16',
            'actual_quantity': '16',
            'origin': 'PRODUCTION',
        }
        reply, _ = act(c, 'delivery', 422, paper='RK-008', sender='甲', rows=[slip])
        assert '部位' in str(reply)
        submit(c, 'SEMI_RELEASE', 422, **row, part='右耳')
        assert snapshot(c) == before
        release = submit(c, 'SEMI_RELEASE', **row, part='左耳')
        act(c, 'delivery', 422, paper='RK-008', sender='甲', rows=[{**slip, 'release_id': release['id']}])
        saved = submit(c, 'RECEIPT', **row, release_id=release['id'])
        stock, _, progress = snapshot(c)
        assert stock[saved['id']]['quantity'] == '16' and progress[release['id']]['received'] == '16'


def test_import_uses_product_part_and_inactive_material_checks_like_desk(monkeypatch):
    from test_semi_master import save, command
    from test_semi_release_import import WPS, workbook, upload
    from test_semi_batch3 import opening_row, template, content, upload as opening

    with make_client(monkeypatch) as c:
        login_as(c, 'admin')
        save(c, 'PRODUCT', 'PT-01', '配套耳片', part='左耳')
        raw = workbook(WPS, [['008', 'ＰＴ－ ０１', '配套耳片', '右耳', '009', 16]])
        wrong = upload(c, 'preview', raw, unit='片')
        assert wrong['rows'][0]['action'] == 'ERROR' and '部位' in str(wrong['rows'][0]['errors']), wrong
        for kind, code, name in [
            ('PRODUCT', 'RT-01', '车衣'),
            ('PROCESS_STATE', 'S01', '印花完成'),
            ('UNIT', 'EA', '件'),
        ]:
            response = c.post(
                ROOT + '/master',
                json=command(kind=kind, code=code, name=name, status='INACTIVE', expected_revision=0),
            )
            assert response.status_code == 200, response.text
        raw = workbook(WPS, [['009', 'ＲＴ －01', '车衣', '头', '009', 19]])
        bad = upload(c, 'preview', raw, process_state='印 花完成', unit='Ｅ Ａ')
        row = opening_row(code='ＲＴ －01', name='车衣')
        row[3:5] = ['印 花完成', 'Ｅ Ａ']
        wrong_opening = opening(c, 'preview', content(template(c), [row]))
        for result in (bad, wrong_opening):
            assert result['rows'][0]['action'] == 'ERROR', result
            assert ' '.join(result['rows'][0]['errors']).count('停用') >= 3, result
        assert snapshot(c) == ({}, {}, {})


def test_release_normalized_source_keeps_original_line_and_never_releases_twice(monkeypatch):
    from test_semi_release_import import WPS, workbook, upload

    with make_client(monkeypatch) as c:
        login_as(c, 'admin')
        row = dict(
            production_no='SC-119',
            item_code='PT-01',
            item_name='耳片',
            part='左耳',
            label_code='001',
            quantity='16',
        )
        original = submit(c, 'SEMI_RELEASE', source_no='FC-119', source_line='01', **row)
        before = snapshot(c)
        alias = dict(source_no='ＦＣ －１１９', source_line='０ １')
        submit(c, 'SEMI_RELEASE', 409, **row, **alias)
        raw = workbook(
            [*WPS, '来源明细编号'],
            [['SC-119', 'PT-01', '耳片', '左耳', '001', 16, None, None, None, alias['source_line']]],
        )
        result = upload(c, 'preview', raw, source_no=alias['source_no'])
        assert result['rows'][0]['action'] == 'SKIP', result
        assert snapshot(c) == before
        submit(c, 'CORRECTION', original_id=original['id'], confirmed=True, business_date='2026-07-22')
        submit(c, 'SEMI_RELEASE', 409, business_date='2026-07-21', **row, **alias)
        new = submit(c, 'SEMI_RELEASE', business_date='2026-07-22', **row, **alias)
        assert new['data']['replaces_id'] == original['id']
        submit(c, 'SEMI_RELEASE', source_no='FC-119', source_line='1', **row)
        assert len(snapshot(c)[2]) >= 2


def realloc_fixture(c, first_use='24'):
    from test_semi_f3_processing import actual_setup
    from test_semi_r4_fees import arrive

    login_as(c, 'supervisor')
    processor = partner(c)
    task, raw = actual_setup(c, processor, 'WA-62', raw_quantity='50', planned='40')
    login_as(c, 'keeper')

    def dispatch(no, qty):
        return submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=task['id'],
            batch_id=raw['id'],
            quantity=qty,
            counterparty=processor['name'],
            source_no=no,
        )

    a, b = dispatch('WA-A', '24'), dispatch('WA-B', '16')

    def split(x, y):
        return [
            dict(send_id=a['id'], consumed_quantity=x, output_quantity='4'),
            dict(send_id=b['id'], consumed_quantity=y, output_quantity='3'),
        ]

    arrival = arrive(c, task, '9', 'WA-DH')
    first = submit(
        c,
        'PROCESS_RETURN',
        business_date='2026-08-06',
        task_id=task['id'],
        arrival_id=arrival['id'],
        original_id=a['id'],
        quantity='7',
        consumed_quantity='',
        source_no='WA-PT1',
        counterparty=processor['name'],
        processing_allocations=split(first_use, '4'),
    )

    def change(x, y):
        return payload(
            c,
            'PROCESS_REALLOCATE',
            'semi',
            original_id=first['id'],
            business_date='2026-08-08',
            reason='复核两笔原发的实际投入',
            processing_allocations=split(x, y),
        )

    return task, a, b, arrival, first, change


def test_reallocation_respects_zero_input_followup_before_request_and_at_approval(monkeypatch):
    from test_semi_r4_fees import point

    with make_client(monkeypatch) as c:
        task, a, b, delivery, first, change = realloc_fixture(c)
        # A can supply a subsequent zero-input point only because the first point used all 24.
        pending = req(c, 'REALLOCATE', change('16', '12'))
        second = point(c, task, a, delivery, '2', '0', 'WA-PT2', day='2026-08-07')
        login_as(c, 'supervisor')
        before = snapshot(c)
        _, failure = action(
            c,
            'decision',
            pending['id'],
            409,
            approve=True,
            reason='点收之后重新核实',
            business_date='2026-08-08',
        )
        assert '原单或库存已变化' in failure['detail']
        assert snapshot(c) == before
        action(c, 'decision', pending['id'], approve=False, reason='保留原发核销', business_date='2026-08-08')
        login_as(c, 'keeper')
        failure = req(c, 'REALLOCATE', change('16', '12'), 409)
        assert '零耗' in failure['detail']['message'] and 'WA-PT2' in failure['detail']['message']
        stock, docs, _ = snapshot(c)
        assert [docs[t['id']]['input_pending_quantity'] for t in (a, b)] == ['0', '12']
        assert [stock[t['id']]['quantity'] for t in (first, second)] == ['7', '2']
        assert docs[task['id']]['received_quantity'] == '9'


def test_reallocation_cannot_create_a_zero_input_point_without_an_earlier_clearance(monkeypatch):
    with make_client(monkeypatch) as c:
        _, _, _, _, _, change = realloc_fixture(c, '8')
        before = snapshot(c)
        failure = req(c, 'REALLOCATE', change('12', '0'), 409)
        assert '零耗' in failure['detail']
        assert snapshot(c) == before
        proposal = change('7', '5')
        proposal['processing_allocations'].reverse()
        approved = req(c, 'REALLOCATE', proposal)
        login_as(c, 'supervisor')
        action(c, 'decision', approved['id'], approve=True, reason='有效调整', business_date='2026-08-08')
        assert snapshot(c)[0] == before[0]


def test_production_change_keeps_issues_on_their_request_and_rechecks_post_application_issues(monkeypatch):
    from test_semi_receipt04 import release, act, line, progress, state

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        a, b = release(c, 'P-A'), release(c, 'P-B')
        delivery, _ = act(
            c,
            'delivery',
            paper='REC-63',
            sender='前道甲',
            rows=[
                line(release_id=a['id'])
                | dict(actual_quantity='500', reported_quantity='500', difference_reason='')
            ],
        )
        receipt = delivery['data']['document_ids'][0]
        fields = dict(
            item_code='F2-P',
            item_name='虚构产品',
            unit='只',
            process_state='车缝完成',
            business_date='2026-08-10',
            counterparty='车间甲',
        )
        request = submit(c, 'REQUEST', **fields, quantity='450', production_no='P-A', source_no='LL-63')
        correction = dict(
            original_id=receipt,
            allocations=[dict(release_id=b['id'], quantity='500')],
            reason='同料更正',
            evidence='正式更正凭证',
        )
        first, _ = act(c, 'attribution', day='2026-08-10', **correction)

        def issue(q, n):
            return submit(
                c,
                'ISSUE',
                **fields,
                quantity=q,
                source_no='CK-63-' + n,
                batch_id=receipt,
                original_id=request['id'],
            )

        issued = issue('300', '1')
        login_as(c, 'supervisor')
        saved = snapshot(c)
        row = next(x for x in state(c)['requests'] if x['id'] == first['id'])
        assert row.get('stale') and 'lineage_digest' not in row['data']
        act(c, 'decision', 409, day='2026-08-11', original_id=first['id'], approve=True, reason='重核')
        assert snapshot(c) == saved
        act(c, 'decision', day='2026-08-11', original_id=first['id'], approve=False, reason='新增领料')
        login_as(c, 'keeper')
        conflict, _ = act(c, 'attribution', 409, day='2026-08-11', **correction)
        assert '领料申请' in str(conflict) and 'LL-63' in str(conflict)
        issue('100', '2')
        issue('50', '3')
        submit(c, 'RETURN', **fields, quantity='20', original_id=issued['id'], source_no='TL-63')
        stock, docs, _ = snapshot(c)
        assert docs[request['id']]['issued_quantity'] == '450'
        assert docs[issued['id']]['data']['production_no'] == 'P-A'
        assert sum(int(x['quantity']) for x in stock.values()) == 70
        assert progress(c, a)['received'] == '500' and progress(c, b)['received'] == '0'


def test_first_attribution_respects_paper_order_and_specification_and_supplements_inherit_source(monkeypatch):
    from test_semi_receipt04 import release, act, line, progress

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        a, b = release(c, 'P-A'), release(c, 'P-B')

        def receive(no, row, expected=200):
            r, _ = act(c, 'delivery', expected, paper=no, sender='前道甲', rows=[row])
            if expected == 200:
                return r['data']['document_ids'][0]

        def match(original, target, expected=200):
            result, _ = act(
                c,
                'attribution',
                expected,
                original_id=original,
                allocations=[dict(release_id=target['id'], quantity='50')],
                evidence='原交接凭证',
                reason='据交接单关联合同明细',
            )
            return result

        plain = line(production_no='P-A') | dict(
            actual_quantity='50', reported_quantity='50', difference_reason=''
        )
        r = receive('R-63', plain)
        assert match(r, b)['data']['status'] == 'PENDING'
        assert progress(c, b)['received'] == '0'
        mismatch = receive('R-63-X', plain | dict(item_name='不同规格'))
        match(mismatch, a, 422)
        original = receive(
            'R-63-S', line(release_id=a['id']) | dict(reported_quantity='100', actual_quantity='95')
        )
        child = line(supplement_of=original) | dict(
            reported_quantity='5', actual_quantity='5', difference_reason=''
        )
        for key, val in [
            ('part', '手'),
            ('origin', 'PURCHASE'),
            ('customer_ref', '其他客户'),
            ('price_ref', '其他计价'),
            ('item_name', '不同规格'),
            ('production_no', 'P-B'),
        ]:
            receive('R-63-BAD', child | {key: val}, 422)
        child_id = receive('R-63-OK', child | dict(part='', customer_ref='', price_ref=''))
        root, saved = [snapshot(c)[1][k]['data'] for k in (original, child_id)]
        for key in (
            'part',
            'customer_ref',
            'price_ref',
            'item_name',
            'receipt_origin',
            'production_no',
            'release_id',
        ):
            assert root[key] == saved[key]
        assert progress(c, a)['received'] == '100'


def test_full_reversal_releases_only_that_partys_handover_on_the_reversal_day(monkeypatch):
    from test_semi_receipt04 import act, line

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')

        def enter(sender='甲组', day='2026-08-09', status=200, split=False):
            rows = [line() | dict(reported_quantity='90', actual_quantity='90', difference_reason='')]
            if split:
                rows.append(rows[0] | dict(line='2', reported_quantity='10', actual_quantity='10'))
            return act(c, 'delivery', status, day=day, sender=sender, paper='P-100', rows=rows)[0]

        group = enter(split=True)
        ids = group['data']['document_ids']
        enter(status=409)
        other = enter('乙组')
        assert not snapshot(c)[1][other['data']['document_ids'][0]]['data'].get('replaces_id')
        login_as(c, 'supervisor')
        for i, original in enumerate(ids):
            submit(
                c, 'CORRECTION', business_date='2026-08-10', original_id=original, reason='整张交接原单需改正'
            )
            if i == 0:
                enter(day='2026-08-10', status=409)
        login_as(c, 'keeper')
        enter(status=409)
        new = enter(day='2026-08-10')
        enter(day='2026-08-11', status=409)
        enter('乙组', day='2026-08-11', status=409)
        stock, docs, _ = snapshot(c)
        assert docs[new['data']['document_ids'][0]]['data']['replaces_id'] == ids[0]
        assert sum(int(b['quantity']) for b in stock.values()) == 180


def test_issue_and_return_guard_explicit_papers_per_source_across_people_and_reversal_dates(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        a = submit(c, 'RECEIPT', quantity='500')
        b = submit(c, 'RECEIPT', quantity='100')

        def move(kind, status=200, **fields):
            body = payload(c, kind, 'semi', **{'business_date': '2026-08-12', 'source_line': '1', **fields})
            result = c.post(ROOT + '/documents', json=body)
            assert result.status_code == status, result.text
            return result.json()

        first = dict(batch_id=a['id'], source_no='CK-01', counterparty='后道甲', quantity='80')
        issue = move('ISSUE', **first)
        login_as(c, 'supervisor')
        move('ISSUE', 409, **(first | dict(source_no='ＣＫ- 01', source_line='１')))
        assert snapshot(c)[0][a['id']]['quantity'] == '420'
        move('ISSUE', **first, source_line='2')
        second = move('ISSUE', **(first | dict(batch_id=b['id'])))
        back = dict(original_id=issue['id'], quantity='20', source_no='TL-01')
        receipt = move('RETURN', **back)
        login_as(c, 'keeper')
        move('RETURN', 409, **(back | dict(source_no='tl-01')))
        move('RETURN', **(back | dict(original_id=second['id'])))
        login_as(c, 'supervisor')
        submit(
            c, 'CORRECTION', business_date='2026-08-13', original_id=receipt['id'], reason='实退原单数量改正'
        )
        move('RETURN', 409, **back)
        move('RETURN', **back, business_date='2026-08-13')
        stock, docs, _ = snapshot(c)
        assert docs[issue['id']]['returned_quantity'] == '20'
        assert sum(int(x['quantity']) for x in stock.values()) == 400


def test_release_import_uncertain_line_identity_never_creates_or_silently_drops_a_plan(monkeypatch):
    from test_semi_release_import import WPS, workbook, upload

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        headers = [*WPS, '来源明细编号']
        base = ['S-A', 'PT-01', '耳片', '左耳', '001', 100, None, None, None]
        other = ['S-B', *base[1:]]
        independent = [*base[:3], '右耳', *base[4:]]
        first = workbook(headers, [[*base, 'A1'], [*other, None]])
        view = upload(c, 'preview', first)
        upload(c, 'apply', first, token=view['token'], request_id=str(uuid4()), confirmed=True)
        for raw in (workbook(WPS, [base]), workbook(headers, [[*other, 'B1']])):
            check = upload(c, 'preview', raw)
            assert check['new_count'] == 0 and check['rows'][0]['action'] == 'CONFLICT'
        mix = workbook(headers, [[*base, 'A1'], [*base, None], [*independent, 'A2']])
        check = upload(c, 'preview', mix)
        assert check['new_count'] == 1 and check['rows'][1]['action'] == 'CONFLICT'
        upload(c, 'apply', mix, token=check['token'], request_id=str(uuid4()), confirmed=True)
        assert sum(int(p['pending_receipt']) for p in snapshot(c)[2].values()) == 300
        dup = workbook(WPS, [base, base, independent])
        check = upload(c, 'preview', dup, source_no='NEW-65')
        assert [r['action'] for r in check['rows']] == ['CONFLICT', 'CONFLICT', 'NEW']
        numbered = workbook(headers, [[*base, '1'], [*base, '2']])
        assert upload(c, 'preview', numbered, source_no='NEW-65')['new_count'] == 2


def test_reduced_and_withdrawn_production_does_not_rewrite_stock_or_stop_real_deliveries(monkeypatch):
    from test_semi_receipt04 import act, release, line, progress

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        plan = release(c, 'P-65')

        def receive(paper, q):
            result, _ = act(
                c,
                'delivery',
                paper=paper,
                sender='甲组',
                rows=[
                    line(release_id=plan['id'])
                    | dict(actual_quantity=q, reported_quantity=q, difference_reason='')
                ],
            )
            return result['data']['document_ids'][0]

        source = receive('RK-65-A', '900')
        submit(c, 'PACK_SEND', business_date='2026-08-09', batch_id=source, quantity='800', source_no='PK-65')
        stock = snapshot(c)[0]
        assert stock[source]['quantity'] == '100'
        for quantity, previous in [('700', '1000'), ('0', '700')]:
            command = dict(release_id=plan['id'], quantity=quantity, reason='按放产部门正式通知')
            act(c, 'plan', 422, evidence=' ', **command)
            act(c, 'plan', evidence='正式凭证 FC-65-' + quantity, **command)
            status = progress(c, plan)
            assert status['previous_plan'] == previous and status['received'] == '900'
            assert status['extra_received'] == str(900 - int(quantity))
            assert snapshot(c)[0] == stock
        receive('RK-65-B', '100')
        assert progress(c, plan)['received'] == '1000'
        assert sum(int(x['quantity']) for x in snapshot(c)[0].values()) == 200


def test_import_plan_change_below_receipts_requires_formal_evidence_not_a_second_approval(monkeypatch):
    from test_semi_release_import import WPS, workbook, upload
    from test_semi_receipt04 import progress

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')

        def book(q):
            return workbook(
                [*WPS, '来源明细编号'], [['P-65', 'PT-01', '耳片', '左耳', '001', q, None, None, None, 'A1']]
            )

        zero = upload(c, 'preview', book(0))
        assert zero['error_count'] == 1 and zero['new_count'] == 0
        first = book(1000)
        view = upload(c, 'preview', first)
        upload(c, 'apply', first, token=view['token'], request_id=str(uuid4()), confirmed=True)
        plan = next(r for r in snapshot(c)[1].values() if r['kind'] == 'SEMI_RELEASE')
        identity = {
            k: plan['data'][k] for k in ('production_no', 'item_code', 'item_name', 'unit', 'process_state')
        }
        assert identity['production_no'] == 'P-65' and identity['item_code'] == 'PT-01'
        submit(
            c,
            'RECEIPT',
            release_id=plan['id'],
            quantity='900',
            business_date='2026-08-08',
            source_no='RK-65',
            **identity,
        )
        for qty in (700, 0):
            raw = book(qty)
            change = upload(c, 'preview', raw)
            line = change['rows'][0]
            assert line['action'] == 'CHANGE' and line['received'] == '900' and line['notice']
            options = dict(
                phase='CHANGE',
                selected_row=line['row_number'],
                token=change['token'],
                request_id=str(uuid4()),
                confirmed=True,
            )
            upload(c, 'apply', raw, status=422, **options)
            upload(c, 'apply', raw, evidence='上游批准通知 ' + str(qty), **options)
            assert upload(c, 'preview', raw)['skip_count'] == 1
            assert progress(c, plan)['extra_received'] == str(900 - qty)
            assert sum(int(x['quantity']) for x in snapshot(c)[0].values()) == 900


def test_regular_issue_requires_identical_spec_and_legacy_receipt_needs_attribution(monkeypatch):
    from test_semi_rework_and_closures import release

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        plan = release(c)
        receipt = submit(c, 'RECEIPT', item_name='左耳 10cm', quantity='100')
        issue = dict(batch_id=receipt['id'], quantity='30', counterparty='车间甲')
        wrong = submit(c, 'REQUEST', quantity='50', item_name='左耳 20cm', counterparty='车间甲')
        right = submit(c, 'REQUEST', quantity='50', item_name='左耳 10cm', counterparty='车间甲')
        prior = snapshot(c)
        submit(c, 'ISSUE', 422, original_id=wrong['id'], **issue)
        assert snapshot(c) == prior
        submit(c, 'ISSUE', original_id=right['id'], **issue)
        before = snapshot(c)
        assert before[0][receipt['id']]['quantity'] == '70'
        assert before[1][right['id']]['issued_quantity'] == '30'
        submit(c, 'RELEASE_LINK', 409, original_id=receipt['id'], release_id=plan['id'], quantity='')
        assert snapshot(c) == before


def test_retired_unit_remains_available_only_for_the_original_short_delivery(monkeypatch):
    from test_semi_master import ROOT, save, command
    from test_semi_receipt04 import act, line

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        unit = save(c, 'UNIT', 'EA', '只')
        base = line() | dict(actual_quantity='95', reported_quantity='100', difference_reason='欠5只')
        order, _ = act(c, 'delivery', paper='D66-A', sender='前道甲', rows=[base])
        first = order['data']['document_ids'][0]
        assert (
            c.post(
                ROOT + '/master',
                json=command(
                    kind='UNIT', code='EA', name='只', id=unit['id'], expected_revision=1, status='INACTIVE'
                ),
            ).status_code
            == 200
        )
        tail = base | dict(actual_quantity='5', reported_quantity='5', difference_reason='')
        act(c, 'delivery', 422, paper='D66-B', sender='前道甲', rows=[tail])
        linked = tail | dict(supplement_of=first)
        act(c, 'delivery', paper='D66-B', sender='前道甲', rows=[linked])
        act(c, 'delivery', 409, paper='D66-C', sender='前道甲', rows=[linked])
        assert sum(int(r['quantity']) for r in snapshot(c)[0].values()) == 100


def test_later_lock_cannot_strand_earlier_count_but_real_deferral_releases_its_origin(monkeypatch):
    from test_semi_batch3 import create_count_on, action as count, lines
    from test_semi_batch4 import period, read

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        x, y = [submit(c, 'RECEIPT', quantity=q, business_date='2026-08-02') for q in ('25', '50')]
        day = '2026-08-29'
        a, b = [create_count_on(c, day, r['id']) for r in (x, y)]
        a = count(c, a, 'SUBMIT', business_date=day, lines=lines(a, ['24']))
        login_as(c, 'supervisor')

        def check(month, expected):
            value = read(c, 'records', month=month)
            period(
                c,
                'lock',
                409 if expected else 200,
                month=month,
                confirmed=True,
                confirmed_early=True,
                expected_version=value['verification_version'],
                note='核对期末',
            )
            assert value['metrics']['drafts'] == sum(m == month for m in expected.values())
            assert value['metrics']['prior_drafts'] == sum(m < month for m in expected.values())
            assert value['ready_to_lock'] == (not expected)
            assert {d['count_no']: d['blocking_month'] for d in value['unfinished_counts']} == expected
            assert not any(d['historical_mismatch'] for d in value['unfinished_counts'])

        check('2026-09', {a['count_no']: '2026-08', b['count_no']: '2026-08'})
        count(c, b, 'DEFER', business_date=day, reason='确实从未实盘，下月处理')
        check('2026-08', {a['count_no']: '2026-08'})
        count(c, a, 'POST', business_date=day, review_pending=True)
        check('2026-08', {})
        check('2026-09', {b['count_no']: '2026-09'})
        assert snapshot(c)[0][x['id']]['quantity'] == '24'


def test_reversed_count_line_requires_explicit_removal_and_preserves_other_actuals(monkeypatch):
    from test_semi_batch3 import create_count_on, action as count, lines, inventory

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        day = '2026-08-29'
        x, y = [submit(c, 'RECEIPT', quantity=q, business_date='2026-08-02') for q in ('25', '50')]
        d = create_count_on(c, day, x['id'], y['id'])
        d = count(c, d, 'SAVE', business_date=day, lines=lines(d, ['25', '51']))
        login_as(c, 'supervisor')
        submit(c, 'CORRECTION', original_id=x['id'], reason='原单重复录入', business_date=day)
        login_as(c, 'keeper')
        count(c, d, 'REFRESH', 409, business_date=day)
        assert inventory(c)['counts'][0]['reversed_batch_ids'] == [x['id']]
        count(c, d, 'REFRESH', 409, business_date=day, remove_reversed_ids=[y['id']])
        count(c, d, 'SAVE', 422, business_date=day, remove_reversed_ids=[x['id']])
        r = count(c, d, 'REFRESH', business_date=day, remove_reversed_ids=[x['id']])
        assert r['count_no'] == d['count_no'] and r['lines'] == [d['lines'][1]]
        assert r['events'][-1]['removed_lines'] == [d['lines'][0]]
        assert snapshot(c)[0][y['id']]['quantity'] == '50'
        sent = count(c, r, 'SUBMIT', business_date=day, lines=lines(r, ['51']))
        login_as(c, 'supervisor')
        count(c, sent, 'POST', business_date=day)
        assert snapshot(c)[0][y['id']]['quantity'] == '51'


def test_borrow_limit_per_target_includes_unresolved_and_issued_across_requests_and_source_orders(
    monkeypatch,
):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        fields = dict(item_code='E-01', item_name='左耳 10cm', unit='个', business_date='2026-11-20')
        a, b = [submit(c, 'RECEIPT', **fields, quantity='1500', production_no=k) for k in ('甲', '乙')]
        x, y = [submit(c, 'REQUEST', **fields, quantity=q, production_no='丙') for q in ('600', '400')]

        def apply(order, stock, n, status=200):
            cmd = payload(
                c,
                'ISSUE',
                'semi',
                **(fields | {'business_date': '2026-12-08'}),
                process_state='车缝完成',
                original_id=order['id'],
                batch_id=stock['id'],
                quantity=str(n),
                reason='同料小额借用',
            )
            return req(c, 'BORROW', cmd, status)

        def decide(request, ok=True):
            login_as(c, 'supervisor')
            action(c, 'decision', request['id'], approve=ok, reason='核对借用原申请')
            login_as(c, 'keeper')

        first = apply(x, a, 40)
        assert '10' in apply(y, b, 40, 409)['detail']
        decide(first, False)
        first = apply(x, a, 40)
        decide(first)
        apply(x, b, 11, 409)
        assert snapshot(c)[0][a['id']]['quantity'] == '1500'
        action(c, 'execute', first['id'])
        apply(x, b, 40, 409)
        apply(y, b, 500, 409)
        final = apply(y, b, 10)
        decide(final)
        action(c, 'execute', final['id'])
        stock, docs, _ = snapshot(c)
        assert stock[a['id']]['quantity'] == '1460' and stock[b['id']]['quantity'] == '1490'
        assert [docs[k['id']]['issued_quantity'] for k in (x, y)] == ['40', '10']
        apply(x, b, 1, 409)
        z = submit(c, 'REQUEST', **fields, quantity='100', production_no='丁')
        apply(z, b, 6, 409)
        assert apply(z, b, 5)['data']['borrow_window']['limit'] == '5'


def test_order_price_covers_split_and_future_receipts_and_preserves_statement_dispute_dates(monkeypatch):
    from test_semi_r4_fees import order, arrive, point, command, view

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        t, source = order(c, p, 'WW-69')
        arr = arrive(c, t, '35', 'DH-69')
        x = point(c, t, source, arr, '7', '16', 'X69')
        y = point(c, t, source, arr, '2', '4', 'Y69')
        _, price = command(c, 'PRICE', target_id=x['id'], amount='2.35', day='2026-08-08')
        a = view(c)
        assert [r['rate'] for r in a['rows']] == ['2.35', '2.35']
        assert set(price['data']['result']['target_ids']) == {x['id'], y['id']}
        command(c, 'PRICE', 409, target_id=y['id'], amount='2.45', day='2026-08-09')
        z = point(c, t, source, arr, '26', '20', 'Z69', day='2026-08-10')
        report = view(c)
        assert [r['billable_quantity'] for r in report['rows']] == ['7', '2', '16']
        assert [r['amount'] for r in report['rows']] == ['16.45', '4.70', '37.60']
        assert report['known_signed_amount'] == '58.75'
        command(
            c,
            'STATEMENT_CHECK',
            day='2026-08-12',
            source_no='V-69',
            processor_id=p['id'],
            date_from='2026-08-01',
            date_to='2026-08-11',
            supplier_total='58.75',
            statement_lines=[
                dict(
                    id=r['id'],
                    supplier_amount=r['amount'],
                    disputed=r['id'] == y['id'],
                    reason='第二次点收需核对',
                )
                for r in report['rows']
            ],
        )
        command(c, 'RESOLVE_DISPUTE', 409, target_id=y['id'], day='2026-08-11')
        command(c, 'RESOLVE_DISPUTE', target_id=y['id'], day='2026-08-13')
        assert not any(r['disputed'] for r in view(c)['rows'])
        assert snapshot(c)[0][z['id']]['quantity'] == '26'


def test_statement_dispute_cannot_be_resolved_before_its_check(monkeypatch):
    from test_semi_r4_fees import order, arrive, point, command, view

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        t, source = order(c, p, 'WW-69D')
        arr = arrive(c, t, '7', 'DH-69D')
        x = point(c, t, source, arr, '7', '16', 'X69D')
        command(c, 'PRICE', target_id=x['id'], amount='2.35', day='2026-08-08')
        command(
            c,
            'STATEMENT_CHECK',
            day='2026-08-12',
            source_no='V-69D',
            processor_id=p['id'],
            date_from='2026-08-01',
            date_to='2026-08-11',
            supplier_total='16.45',
            statement_lines=[dict(id=x['id'], supplier_amount='16.45', disputed=True, reason='补核')],
        )
        command(c, 'RESOLVE_DISPUTE', 409, target_id=x['id'], day='2026-08-11')
        assert view(c)['disputed_amount'] == '16.45'
        command(c, 'RESOLVE_DISPUTE', target_id=x['id'], day='2026-08-12')
        assert not view(c)['rows'][0]['disputed']


def split_bill_entries(rate='2.305', one=False):
    def row(i, kind, day, **facts):
        return dict(
            id=i,
            kind=kind,
            actor_name='核对员',
            business_date=day,
            data=({'result': facts} if kind.startswith('SEMI_FEE_') else facts),
        )

    task = row(
        'ww',
        'TASK',
        '2026-08-01',
        source_no='WW-70',
        quantity='1000',
        task_origin='EXTERNAL',
        unit='只',
        item_code='WW-OUT',
        item_name='虚构产出',
        processor_snapshot={'id': 'vendor'},
        counterparty='虚构厂',
    )
    quote = row('rate', 'SEMI_FEE_SNAPSHOT', '2026-08-01', fee_task_id='ww', rate=rate, quote_id='original')
    receipts = [
        ('X', '2026-08-29', '7', '7'),
        ('Y', '2026-08-30', '2', '2'),
        ('Z', '2026-09-01', '1001', '991'),
    ]
    if one:
        receipts = [('A', '2026-09-01', '1010', '1000')]
    pts = [
        row(
            key,
            'PROCESS_RETURN',
            day,
            source_no='DS-' + key,
            source_line='1',
            task_id='ww',
            arrival_id='DH-' + key,
            quantity=q,
            fee_billable_quantity=b,
        )
        for key, day, q, b in receipts
    ]
    return {r['id']: r for r in [task, quote, *pts]}, row


def check_bill(
    entries,
    create,
    amounts,
    total,
    label='S70',
    start='2026-08-01',
    end='2026-09-02',
    day='2026-09-03',
    check=True,
    confirm=True,
):
    from app.services import semi_fee_statements as bills
    from app.schemas.semi_fees import FeeCommand

    command = dict(
        factory_id='huakang-c', business_date=day, reason='虚构核价依据', expected_revision=len(entries)
    )
    if check:
        req = FeeCommand(
            **command,
            request_id=uuid4(),
            action='STATEMENT_CHECK',
            processor_id='vendor',
            date_from=start,
            date_to=end,
            source_no=label,
            supplier_total=total,
            statement_lines=[
                dict(id=k, **(a if isinstance(a, dict) else {'supplier_amount': a}))
                for k, a in amounts.items()
            ],
        )
        entries[label] = create(label, 'SEMI_FEE_STATEMENT_CHECK', day, **bills.prepare(entries, req, day))
    if confirm:
        decision = FeeCommand(**command, request_id=uuid4(), action='STATEMENT_CONFIRM', target_id=label)
        entries[label + 'C'] = create(
            label + 'C', 'SEMI_FEE_STATEMENT_CONFIRM', day, **bills.prepare(entries, decision, day)
        )


def test_order_rounds_cumulative_points_once_and_archives_effective_amounts_only(monkeypatch):
    from app.services import semi_fees as fees
    from decimal import Decimal

    split, row = split_bill_entries()
    single, _ = split_bill_entries(one=True)
    # 7 x 2.305 -> 16.14, 9 x 2.305 -> 20.75, 1000 x 2.305 -> 2305.00.
    amounts = dict(X='16.14', Y='4.61', Z='2284.25')
    projected = fees.projected(split)
    assert {r['id']: r['amount'] for r in projected} == amounts
    assert [r['inventory_value'] for r in projected] == ['16.14', '4.61', '2307.31']
    assert (
        fees.summarize(projected)['known_signed_amount'] == fees.projected(single)[0]['amount'] == '2305.00'
    )
    check_bill(split, row, amounts, '2305.00')
    totals = [
        fees.freeze_archive(split, m, m, 7)['report']['confirmed_payable'] for m in ('2026-08', '2026-09')
    ]
    assert totals == ['20.75', '2284.25']
    assert sum(map(Decimal, totals)) == Decimal('2305')
    unconfirmed, _ = split_bill_entries()
    unconfirmed['Z']['reversed'] = True
    unconfirmed['rev'] = row('rev', 'CORRECTION', '2026-09-02', original_id='Z')
    unconfirmed['Z2'] = {**unconfirmed['Z'], 'id': 'Z2', 'reversed': False, 'business_date': '2026-09-03'}
    again = fees.projected(unconfirmed)
    assert [r['amount'] for r in again] == ['16.14', '4.61', '2284.25', '-2284.25', '2284.25']
    assert fees.summarize(again)['known_signed_amount'] == '2305.00'
    tiny, _ = split_bill_entries('0.0001')
    first = fees.projected(tiny)[0]
    assert first['amount'] is None and not first['free']


def test_monthly_archives_include_cross_period_version_and_apply_credit_once_on_cutoff(monkeypatch):
    from app.services import semi_fees as fees
    from openpyxl import load_workbook
    from io import BytesIO
    from base64 import b64decode

    entries, row = split_bill_entries('2.35')
    check_bill(entries, row, dict(X='16.45', Y='4.70', Z='2328.85'), '2350.00', label='S71-CROSS')
    for month, due in [('2026-08', '21.15'), ('2026-09', '2328.85')]:
        archive = fees.freeze_archive(entries, month, month, 7)
        report = archive['report']
        assert report['confirmed_payable'] == due
        assert [s['source_no'] for s in report['statements']] == ['S71-CROSS']
        s = report['statements'][0]
        assert (
            s['confirmed_amount'] == '2350.00' and s['scope_confirmed_amount'] == due and s['partial_scope']
        )
        book = load_workbook(BytesIO(b64decode(archive['xlsx'])), data_only=True)
        assert 'S71-CROSS' in [c.value for r in book['账单版本'] for c in r]
    for start in ('2026-08-31', '2026-09-01'):
        entries, row = split_bill_entries('2.35')
        check_bill(entries, row, dict(X='16.45', Y='4.70'), '21.15', end='2026-08-30', day='2026-08-30')
        entries['credit'] = row(
            'credit',
            'SEMI_FEE_DEDUCTION',
            '2026-08-31',
            fee_task_id='ww',
            amount='5.00',
            source_no='DC-71',
            reason='原单约定抵扣',
            deduction_disposition='AGREED_UNCOLLECTED',
        )
        check_bill(entries, row, dict(Z='2328.85', credit='-5.00'), '2323.85', label='S71', start=start)
        assert [
            fees.freeze_archive(entries, k, k, 10)['report']['confirmed_payable']
            for k in ('2026-08', '2026-09')
        ] == ['21.15', '2323.85']
        credit = next(r for r in fees.projected(entries) if r['id'] == 'credit')
        assert credit['business_date'] == '2026-08-31' and credit['application_date'] == '2026-09-02'


def test_excess_report_requires_explicit_agreement_and_never_raises_order_payable(monkeypatch):
    import pytest
    from fastapi import HTTPException
    from app.services import semi_fees as fees
    from openpyxl import load_workbook
    from io import BytesIO

    entries, row = split_bill_entries('2', one=True)
    excess = dict(supplier_amount='2020', disputed=True, reason='双方签单认可原约定，仅多报20元待核')
    check_bill(entries, row, dict(A=excess), '2020', confirm=False)
    with pytest.raises(HTTPException):
        check_bill(entries, row, {}, '2020', check=False)
    assert fees.summarize(fees.projected(entries))['disputed_amount'] == '2000.00'
    entries, row = split_bill_entries('2', one=True)
    for changes in (
        dict(agreed_amount='2020'),
        dict(agreed_amount='1800'),
        dict(disputed=False),
        dict(reason=''),
        dict(supplier_amount='1999'),
        dict(supplier_amount='2000'),
    ):
        part = excess | dict(agreed_amount='2000') | changes
        with pytest.raises(HTTPException):
            check_bill(entries, row, dict(A=part), part['supplier_amount'], confirm=False)
    approved = excess | dict(agreed_amount='2000')
    check_bill(entries, row, dict(A=approved), '2020', confirm=False)
    facts = fees.projected(entries)
    waiting = fees.summarize(facts)
    assert waiting['disputed_amount'] == '20.00' and waiting['undisputed_unconfirmed'] == '2000.00'
    assert facts[0]['disputed'] and not facts[0]['confirmed']
    check_bill(entries, row, {}, '2020', check=False)
    report = fees.freeze_archive(entries, '2026-09', 'sign', 6)['report']
    assert report['confirmed_payable'] == report['known_signed_amount'] == '2000.00'
    assert report['disputed_amount'] == '20.00' and float(report['undisputed_unconfirmed']) == 0
    line = report['rows'][0]
    assert line['confirmed'] and line['disputed'] and line['supplier_amount'] == '2020.00'
    assert line['agreed_amount'] == '2000.00' and line['held_excess'] == '20.00'
    assert line['quantity'] == '1010' and line['billable_quantity'] == '1000'
    assert report['statements'][0]['lines'][0]['status'] == 'EXCESS_DISPUTED'
    book = load_workbook(BytesIO(fees.workbook(report)), data_only=True)
    ws = book['加工费用明细']
    assert next(cell.value for cell, head in zip(ws[2], ws[1]) if head.value == '仅挂多报差额（元）') == 20
    with pytest.raises(HTTPException):
        check_bill(entries, row, dict(A=approved), '2020', label='OTHER')
    entries['resolve'] = row(
        'resolve', 'SEMI_FEE_RESOLVE_DISPUTE', '2026-09-04', target_id='A', reason='厂方撤回多报的20元'
    )
    now = fees.projected(entries)
    assert fees.summarize(now)['confirmed_payable'] == '2000.00' and not now[0]['disputed']
    assert float(fees.summarize(now)['disputed_amount']) == 0
    assert report['disputed_amount'] == '20.00'


def test_partly_agreed_bill_stays_in_dashboard_and_close_until_supervisor_resolves(monkeypatch):
    from test_semi_r4_fees import order, arrive, point, command, view
    from test_semi_batch4 import read

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        party = partner(c)
        t, source = order(c, party, 'WW-72')
        arr = arrive(c, t, '30', 'DH-72')
        pt = point(c, t, source, arr, '30', '40', 'DS-72')
        command(c, 'PRICE', target_id=pt['id'], amount='2', day='2026-08-08')
        login_as(c, 'keeper')

        def handle(action, status=200, day='2026-08-10', **params):
            revision = c.get(ROOT + '/fees/check', params=F).json()['revision']
            response = c.post(
                ROOT + '/fees',
                json=dict(
                    **F,
                    request_id=str(uuid4()),
                    expected_revision=revision,
                    action=action,
                    business_date=day,
                    reason='双方签认差额',
                    **params,
                ),
            )
            assert response.status_code == status, response.text
            return response.json()

        bill = handle(
            'STATEMENT_CHECK',
            source_no='B-72',
            processor_id=party['id'],
            date_from='2026-08-01',
            date_to='2026-08-10',
            supplier_total='60',
            statement_lines=[
                dict(
                    id=pt['id'],
                    supplier_amount='60',
                    disputed=True,
                    agreed_amount='50',
                    reason='双方签认只算原25只，多报5只先挂起',
                )
            ],
        )
        handle('STATEMENT_CONFIRM', 403, target_id=bill['id'], day='2026-08-11')
        login_as(c, 'supervisor')
        command(c, 'STATEMENT_CONFIRM', target_id=bill['id'], day='2026-08-11')
        state = view(c)
        assert state['disputed_amount'] == '10.00' and state['confirmed_payable'] == '50.00'

        def todo():
            summary = workspace(c, 'semi', include_order_progress=True)['semi_summary']
            reminders = [
                r for r in read(c, 'records', month='2026-08')['checks'] if r['id'] == 'FEE:' + pt['id']
            ]
            return summary['fee_disputes'], [r['level'] for r in reminders]

        assert todo() == (1, ['FOLLOWUP'])
        command(c, 'RESOLVE_DISPUTE', 409, target_id=pt['id'], day='2026-08-10')
        command(c, 'RESOLVE_DISPUTE', target_id=pt['id'], day='2026-08-12', reason='已撤回多报')
        assert todo() == (0, [])
        assert view(c)['confirmed_payable'] == '50.00' and snapshot(c)[0][pt['id']]['quantity'] == '30'


def test_document_part_comes_from_the_paper_or_the_catalog_at_posting_only(monkeypatch):
    from test_semi_master import save

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        save(c, 'UNIT', 'PCE', '片')

        def paper(kind, code, order, line='01'):
            return submit(
                c,
                kind,
                item_code=code,
                item_name='配套耳片',
                production_no='SC-1204',
                unit='片',
                quantity='6',
                source_no=order,
                source_line=line,
            )['id']

        old = paper('REQUEST', 'HIS-1', 'LL-101')
        old_stock = paper('RECEIPT', 'HIS-1', 'RK-101')
        for code, part in [('PT-01', '左耳'), ('PT-02', '右耳'), ('HIS-1', '尾部')]:
            save(c, 'PRODUCT', code, '配套耳片', unit_code='PCE', part=part, style_no='X-101')
        login_as(c, 'keeper')
        left = paper('REQUEST', 'PT-01', 'LL-1204')
        right = paper('REQUEST', 'PT-02', 'LL-1204', '02')
        received = paper('RECEIPT', 'PT-02', 'RK-050')
        shifted = submit(
            c, 'TRANSFER', batch_id=received, source_no='DC-47', source_line='1', quantity='4', location='A02'
        )['id']
        stock, docs, _ = snapshot(c)
        assert not docs[old].get('semi_part') and not docs[old_stock].get('semi_part')
        assert docs[left].get('semi_part') == '左耳'
        assert docs[right].get('semi_part') == '右耳'
        assert docs[received].get('semi_part') == docs[shifted].get('semi_part') == '右耳'
        assert not docs[left]['data'].get('part')
        assert [stock[received]['quantity'], stock[shifted]['quantity']] == ['2', '4']
        for view in ('movements', 'activity'):

            def records(search):
                result = c.get(ROOT + '/documents', params={**F, 'view': view, 'search': search})
                assert result.status_code == 200, result.text
                return result.json()

            all_rows = records('')
            by_id = {r['id']: r for r in all_rows['rows']}
            assert by_id[received]['semi_part'] == by_id[shifted]['semi_part'] == '右耳'
            assert not by_id[old_stock].get('semi_part')
            assert records('HIS-1 尾部')['total'] == 0
            assert records('PT-02 左耳')['total'] == 0
            found = records('RK-050 右耳')
            assert {r['id'] for r in found['rows']} == {received, shifted}
            if view == 'activity':
                assert {r['id'] for r in records('LL-1204 左耳')['rows']} == {left}
                assert not by_id[old].get('semi_part')
        from io import BytesIO
        from openpyxl import load_workbook

        download = c.get(
            ROOT + '/documents/export', params={**F, 'version': all_rows['revision'], 'search': 'RK-050 右耳'}
        )
        assert download.status_code == 200
        result = list(load_workbook(BytesIO(download.content), data_only=True)['收发记录'].values)
        assert len(result) == 3
        assert [r[result[0].index('部位')] for r in result[1:]] == ['右耳', '右耳']


def test_output_received_is_recognizable_without_forcing_task_closure(monkeypatch):
    from test_semi_batch4 import read, export, DAY

    with make_client(monkeypatch) as c:
        login_as(c, 'admin')
        raw = submit(c, 'RECEIPT', source_no='加工面料', unit='片', quantity='20', business_date=DAY)
        task = submit(
            c,
            'TASK',
            item_code='0021',
            unit='只',
            quantity='5',
            source_no='WW-31-B',
            source_line='1',
            business_date=DAY,
        )
        sent = submit(
            c, 'PROCESS_SEND', task_id=task['id'], batch_id=raw['id'], quantity='10', business_date=DAY
        )
        submit(
            c,
            'PROCESS_RETURN',
            original_id=sent['id'],
            quantity='5',
            consumed_quantity='8',
            business_date=DAY,
        )
        pending = read(c, 'reconciliation')['tasks'][0]
        assert pending['status_name'] == '产出已收齐 · 投入待核'
        assert pending['inputs'][0]['pending'] == '2'
        submit(c, 'RETURN', original_id=sent['id'], quantity='2', business_date=DAY)
        report = read(c, 'reconciliation')
        row = report['tasks'][0]
        assert (row['status_name'], row['status'], row['pending_output']) == ('产出已收齐', 'OPEN', '0')
        assert row['inputs'][0]['pending'] == '0'
        assert not snapshot(c)[1][task['id']].get('closed')
        sheet = export(c, 'reconciliation', version=report['version'])['加工交接对账']
        assert any(cell.value == '产出已收齐' for row in sheet for cell in row)


def test_order_reversal_preserves_each_later_allocation_across_months():
    from app.services import semi_fees as fees
    from fastapi import HTTPException
    import pytest

    entries, row = split_bill_entries()
    prototype = entries['X']
    for identifier in ('X', 'Y', 'Z'):
        del entries[identifier]
    for index in range(1, 5):
        name = 'DS-' + str(index)
        entries[name] = {
            **prototype,
            'id': name,
            'sequence': index + 2,
            'business_date': '2026-08-10' if index < 4 else '2026-09-02',
            'data': {
                **prototype['data'],
                'source_no': name,
                'arrival_id': 'DH-' + str(index),
                'quantity': '1',
                'fee_billable_quantity': '1',
            },
        }

    def correction(index, day='2026-09-06'):
        return row('red-' + str(index), 'CORRECTION', day, original_id='DS-' + str(index))

    def undo(index):
        event = correction(index)
        fees.guard_quantity_correction(entries, event)
        entries[event['data']['original_id']]['reversed'] = True
        entries[event['id']] = event

    def active():
        return [r['amount'] for r in fees.projected(entries) if r['kind'] == 'NORMAL' and not r['reversed']]

    # 1 / 2 / 3 / 4 pieces cumulatively cost 2.31 / 4.61 / 6.92 / 9.22.
    assert active() == ['2.31', '2.30', '2.31', '2.30']
    # Removing the second still leaves a valid TOTAL of 6.92, but would move a
    # cent between August and September. It also breaks a later undo of DS-4.
    for date in ['2026-08-12', '2026-09-06']:
        with pytest.raises(HTTPException, match='尾差') as exc:
            fees.guard_quantity_correction(entries, correction(2, date))
        assert exc.value.status_code == 409
    undo(4)
    undo(3)
    assert active() == ['2.31', '2.30']
    assert fees.summarize(fees.projected(entries))['known_signed_amount'] == '4.61'
    undo(2)
    undo(1)
    assert active() == []

    # Same plan at an exact two-place rate has no allocation dependencies.
    entries['rate']['data']['result']['rate'] = '2.30'
    for i in range(1, 5):
        del entries['red-' + str(i)]
        entries['DS-' + str(i)]['reversed'] = False
    undo(2)
    undo(4)
    assert active() == ['2.30', '2.30']


def test_independent_and_linked_stock_papers_do_not_lose_identity_when_a_line_is_omitted(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        root = submit(c, 'RECEIPT', quantity='500')

        def move(kind, fields, status=200, **options):
            body = payload(
                c, kind, 'semi', **{'business_date': '2026-08-12', 'source_line': '', **fields, **options}
            )
            result = c.post(ROOT + '/documents', json=body)
            assert result.status_code == status, result.text
            return result.json()

        issued = dict(batch_id=root['id'], source_no='CK-01', counterparty='后道甲', quantity='80')
        issue = move('ISSUE', issued)
        returned = dict(original_id=issue['id'], quantity='20', source_no='TL-01')
        move('RETURN', returned)
        login_as(c, 'supervisor')
        for kind, facts in [('ISSUE', issued), ('RETURN', returned)]:
            move(kind, facts, 409, source_no=facts['source_no'].lower())
            move(kind, facts, 409, source_line='1')
        stock, docs, _ = snapshot(c)
        assert docs[issue['id']]['returned_quantity'] == '20'
        assert sum(int(r['quantity']) for r in stock.values()) == 440
        for _ in range(2):
            move('ISSUE', issued, quantity='1', source_no='')
        assert sum(int(r['quantity']) for r in snapshot(c)[0].values()) == 438

        defect = dict(
            source_no='BL-01',
            source_line='1',
            counterparty='包装一组',
            quantity='7',
            item_code='BL-07',
            item_name='虚构不良',
            process_state='车缝完成',
            unit='只',
        )
        saved = move('DEFECT_RETURN', defect)
        login_as(c, 'keeper')
        move('DEFECT_RETURN', defect, 409, source_no='ＢＬ- 01', source_line='１')
        move('DEFECT_RETURN', defect, 409, source_line='')
        move('DEFECT_RETURN', defect, source_line='2')
        move('DEFECT_RETURN', defect, counterparty='包装二组')
        login_as(c, 'supervisor')
        submit(
            c,
            'CORRECTION',
            business_date='2026-08-13',
            original_id=saved['id'],
            reason='签收人核实第一行有误',
        )
        move('DEFECT_RETURN', defect, 409)
        move('DEFECT_RETURN', defect, business_date='2026-08-13')
        assert sum(int(r['quantity']) for r in snapshot(c)[0].values() if r['item_code'] == 'BL-07') == 21


def test_release_plan_replay_after_void_checks_alternate_line_identity_and_actual_date(monkeypatch):
    from test_semi_release_import import WPS, workbook, upload

    with make_client(monkeypatch) as c:
        for no, explicit in [('RL-A', True), ('RL-B', False)]:
            login_as(c, 'keeper')
            base = ['P-' + no, 'PT-01', '耳片', '左耳', '001', 100, None, None, None]
            numbered = workbook([*WPS, '来源明细编号'], [[*base, 'L1']])
            standard = workbook(WPS, [base])
            original, alternate = (numbered, standard) if explicit else (standard, numbered)

            def preview(raw, day='2026-08-01', apply=False):
                options = dict(source_no=no, business_date=day)
                view = upload(c, 'preview', raw, **options)
                if apply:
                    upload(
                        c,
                        'apply',
                        raw,
                        token=view['token'],
                        confirmed=True,
                        request_id=str(uuid4()),
                        **options,
                    )
                return view['rows'][0]

            assert preview(original, apply=True)['action'] == 'NEW'
            plan = next(
                r
                for r in snapshot(c)[1].values()
                if r['kind'] == 'SEMI_RELEASE' and r['data']['source_no'] == no
            )
            login_as(c, 'supervisor')
            submit(
                c, 'CORRECTION', business_date='2026-08-12', original_id=plan['id'], reason='核实放产单号误录'
            )
            login_as(c, 'keeper')
            assert preview(original)['action'] == 'CONFLICT'
            assert preview(alternate)['action'] == 'CONFLICT'
            if explicit:
                distinct = workbook([*WPS, '来源明细编号'], [[*base, 'L2']])
                assert preview(distinct)['action'] == 'NEW'
            assert preview(alternate, day='2026-08-12', apply=True)['action'] == 'NEW'
        assert sum(int(p['pending_receipt']) for p in snapshot(c)[2].values()) == 200


def test_late_receipt_cannot_reverse_before_an_inherited_order_price(monkeypatch):
    from test_semi_r4_fees import order, arrive, point, command, view

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        factory = partner(c)
        task, sent = order(c, factory, 'WW-94')
        arrival = arrive(c, task, '9', 'DH-94')
        first = point(c, task, sent, arrival, '7', '16', 'P-1')
        command(c, 'PRICE', target_id=first['id'], amount='2.35', day='2026-08-20')
        later = point(c, task, sent, arrival, '2', '4', 'P-2', day='2026-08-13')
        assert view(c)['rows'][-1]['price_date'] == '2026-08-20'
        reversal = payload(c, 'CORRECTION', 'semi', original_id=later['id'], business_date='2026-08-14')
        rejected = c.post(ROOT + '/documents', json=reversal)
        assert rejected.status_code == 409 and '核价' in rejected.text
        assert view(c)['known_signed_amount'] == '21.15'
        submit(
            c, 'CORRECTION', original_id=later['id'], business_date='2026-08-20', reason='查明第二笔点收重复'
        )
        assert view(c)['known_signed_amount'] == '16.45'


def test_partial_paper_line_reissue_preserves_active_siblings_and_their_downstream_issues(monkeypatch):
    from test_semi_receipt04 import act, line, state, FLOW

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')

        def item(n, amount):
            return line() | dict(
                line=n,
                actual_quantity=str(amount),
                reported_quantity=str(amount),
                difference_reason='',
                auto_line=True,
            )

        def post_group(rows, status=200, day='2026-08-10', **extra):
            return act(
                c,
                'delivery',
                status,
                day=day,
                **({'sender': '前道甲', 'paper': 'RK-SAME', 'rows': rows} | extra),
            )

        def undo(identifier, day):
            login_as(c, 'supervisor')
            submit(c, 'CORRECTION', business_date=day, original_id=identifier, reason='按纸单核对，实点录错')
            login_as(c, 'keeper')

        def by_id(group):
            return next(r for r in state(c)['deliveries'] if r['id'] == group['id'])

        first = item('1', 90)
        second = item('2', 40)
        group, _ = post_group([first, second], day='2026-08-09')
        a, b = group['data']['document_ids']
        issue = submit(c, 'ISSUE', business_date='2026-08-10', batch_id=b, quantity='35', source_no='CK-B')
        undo(a, '2026-08-10')
        assert sum(int(s['quantity']) for s in snapshot(c)[0].values()) == 5
        row = item('1', 100)
        for bad in [[row], [row, second], [item('3', 100)]]:
            post_group(bad, 409)
        original = by_id(group)
        assert original['reissue_options'] == [{'id': a, 'line': '1', 'reversed_on': '2026-08-10'}]
        for lines, extra in [
            ([row], {'day': '2026-08-09'}),
            ([row], {'sender': '前道乙'}),
            ([row], {'paper': 'RK-Z'}),
            ([second], {}),
            ([item('3', 100)], {}),
            ([row, second], {}),
            ([row | {'item_code': 'SOME-OTHER'}], {}),
        ]:
            post_group(lines, 409, replace_receipt_id=a, **extra)
        post_group([second], 409, replace_receipt_id=b)
        new, sent = post_group([row], replace_receipt_id=a)
        replaced = new['data']['document_ids'][0]
        assert new['data']['replace_receipt_id'] == a
        assert c.post(FLOW + '/delivery', json=sent).json()['id'] == new['id']
        assert by_id(group)['reissue_options'] == []
        post_group([row], 409, replace_receipt_id=a)
        stock, docs, _ = snapshot(c)
        assert stock[replaced]['quantity'] == '100' and stock[b]['quantity'] == '5'
        assert not docs[issue['id']].get('reversed') and docs[issue['id']]['data']['batch_id'] == b
        assert sum(int(s['quantity']) for s in stock.values()) == 105
        undo(replaced, '2026-08-11')
        assert by_id(group)['reissue_options'] == [{'id': replaced, 'line': '1', 'reversed_on': '2026-08-11'}]
        post_group([row], 409, day='2026-08-11', replace_receipt_id=a)
        post_group([row], 409, replace_receipt_id=replaced)
        post_group([row], day='2026-08-11', replace_receipt_id=replaced)
        assert sum(int(s['quantity']) for s in snapshot(c)[0].values()) == 105


def test_independent_defect_and_opening_release_references_match_specification_and_unlocked_period(
    monkeypatch,
):
    from test_semi_batch3 import content, template, opening_row, upload, confirm
    from test_semi_batch4 import read as month
    from test_semi_f3_month import lock

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        facts = dict(unit='件', item_code='0007', item_name='衣身 10cm', process_state='车缝完成')
        plan = submit(
            c,
            'SEMI_RELEASE',
            source_no='P-01',
            business_date='2026-08-01',
            part='头',
            label_code='008',
            production_no='P-01',
            quantity='100',
            **facts,
        )
        rows = [
            opening_row(line=str(i), lot='L' + str(i), name=name)
            for i, name in [(1, '衣身 10cm'), (2, '衣身 20cm'), (3, '衣身 10cm')]
        ]
        data = content(template(c), rows)
        cfg = dict(cutoff_date='2026-08-02', source_no='OPEN-98')
        preview = upload(c, 'preview', data, **cfg)
        confirm(c, data, preview, **cfg)
        openings = {r['data']['lot']: r['id'] for r in snapshot(c)[1].values() if r['kind'] == 'OPENING'}
        login_as(c, 'keeper')

        def link(key, status, day='2026-08-05'):
            body = payload(
                c,
                'RELEASE_LINK',
                'semi',
                original_id=key,
                release_id=plan['id'],
                business_date=day,
                reason='核实实物标签与原生产计划',
            )
            result = c.post(ROOT + '/documents', json=body)
            assert result.status_code == status, result.text
            if status == 422:
                assert '规格' in result.text

        def defect(n, name, status=200, **extra):
            body = payload(
                c,
                'DEFECT_RETURN',
                'semi',
                business_date='2026-08-03',
                lot='D' + str(n),
                source_no='BL-' + str(n),
                source_line='1',
                quantity='5',
                **(facts | dict(item_name=name) | extra),
            )
            response = c.post(ROOT + '/documents', json=body)
            assert response.status_code == status, response.text
            return response.json().get('id')

        link(openings['L1'], 200)
        link(openings['L2'], 422)
        right, wrong = defect(1, '衣身 10cm'), defect(2, '衣身 20cm')
        late = defect(3, '衣身 10cm')
        link(right, 200)
        link(wrong, 422)
        defect(4, '衣身 20cm', 422, release_id=plan['id'])
        assert not snapshot(c)[1][wrong]['data'].get('release_id')
        login_as(c, 'supervisor')
        lock(c, '2026-08', month(c, 'records', month='2026-08')['verification_version'])
        signed = month(c, 'monthly', month='2026-08')
        login_as(c, 'keeper')
        for key in (openings['L3'], late):
            link(key, 409, '2026-09-02')
            assert not snapshot(c)[1][key]['data'].get('release_id')
        login_as(c, 'supervisor')
        assert month(c, 'monthly', month='2026-08') == signed


def test_release_progress_never_groups_two_original_specifications_or_known_parts():
    from app.services.semi_order_progress import add_quantities
    from decimal import Decimal

    grouped = {}
    for name, part, quantity in [
        ('耳片 10cm', '左耳', 8),
        ('耳片 20cm', '左耳', 7),
        ('耳片 10cm', '右耳', 5),
    ]:
        add_quantities(
            grouped,
            dict(item_code='007', item_name=name, part=part, unit='片', process_state='车缝完成'),
            quantity=Decimal(quantity),
        )
    assert {(r['item_name'], r['part']): r['quantity'] for r in grouped.values()} == {
        ('耳片 10cm', '左耳'): '8',
        ('耳片 20cm', '左耳'): '7',
        ('耳片 10cm', '右耳'): '5',
    }


def test_partial_issue_attribution_lists_actual_returns_locations_and_frozen_request(monkeypatch):
    from test_semi_receipt04 import FLOW, act, line, release, state, progress

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        first, target = release(c, 'P-A'), release(c, 'P-B')
        goods = line() | dict(
            actual_quantity='500', reported_quantity='500', difference_reason='', release_id=first['id']
        )

        def receive(paper):
            return act(c, 'delivery', paper=paper, sender='前道甲', rows=[goods])[0]['data']['document_ids'][
                0
            ]

        source = receive('RK-100')
        unrelated = receive('RK-101')
        spec = dict(
            unit='只',
            item_name='虚构产品',
            item_code='F2-P',
            business_date='2026-08-10',
            process_state='车缝完成',
        )
        moved = submit(c, 'TRANSFER', batch_id=source, quantity='150', location='A02', **spec)
        issued = submit(c, 'ISSUE', batch_id=source, quantity='100', source_no='FA-100', **spec)
        returned = submit(c, 'RETURN', original_id=issued['id'], quantity='20', source_no='TL-20', **spec)
        submit(c, 'ISSUE', batch_id=moved['id'], quantity='35', source_no='FA-35', **spec)
        submit(c, 'ISSUE', batch_id=unrelated, quantity='97', source_no='FA-OTHER', **spec)

        def propose():
            row, _ = act(
                c,
                'attribution',
                day='2026-08-11',
                original_id=source,
                allocations=[dict(release_id=target['id'], quantity='500')],
                reason='错记订单核对同料',
                evidence='纸面收发正确',
            )
            assert row['data']['status'] == 'PENDING'
            return row['id']

        def pending(key):
            return next(row for row in state(c)['requests'] if row['id'] == key)

        def decide(key, approve, status=200):
            act(
                c,
                'decision',
                status=status,
                day='2026-08-12',
                original_id=key,
                reason='核对原签领凭证',
                approve=approve,
            )

        def preview():
            return c.get(FLOW, params=F | dict(receipt_id=source)).json()['ordinary_impact']

        initial = preview()
        assert initial['quantity'] == '500' and initial['unit'] == '只'
        assert (initial['outgoing'], initial['returned'], initial['issued'], initial['on_hand']) == (
            '135',
            '20',
            '115',
            '385',
        )
        assert [m['paper'] for m in initial['movements'] if m['kind'] != 'TRANSFER'] == [
            'FA-100',
            'TL-20',
            'FA-35',
        ]
        assert sorted(int(b['quantity']) for b in initial['balances']) == [20, 115, 250]
        assert len({b['location'] for b in initial['balances']}) == 2
        assert all(b['location'] and b['paper'] for b in initial['balances'] if b['kind'] != 'TRANSFER')
        key = propose()
        login_as(c, 'supervisor')
        assert pending(key)['data']['ordinary_impact'] == initial
        login_as(c, 'keeper')
        submit(
            c,
            'ISSUE',
            batch_id=returned['id'],
            quantity='5',
            source_no='FA-5',
            **(spec | dict(business_date='2026-08-11')),
        )
        current = preview()
        assert current['issued'] == '120' and current['on_hand'] == '380'
        login_as(c, 'supervisor')
        old = pending(key)
        assert old['stale'] and old['current_quantities'] == dict(issued='120', on_hand='380')
        assert old['data']['ordinary_impact'] == initial
        decide(key, True, 409)
        decide(key, False)
        login_as(c, 'keeper')
        new = propose()
        login_as(c, 'supervisor')
        assert pending(new)['data']['ordinary_impact'] == current
        decide(new, True)
        stock, _, _ = snapshot(c)
        assert [stock[k]['quantity'] for k in (source, moved['id'], returned['id'], unrelated)] == [
            '250',
            '115',
            '15',
            '403',
        ]
        assert progress(c, first)['received'] == '500' and progress(c, target)['received'] == '500'
        assert pending(key)['data']['ordinary_impact'] == initial
        assert pending(new)['data']['ordinary_impact'] == current


def test_release_progress_preserves_original_part_across_stock_transfer_and_rework():
    from app.services.semi_order_progress import order_progress
    from app.services.semi_handoffs import DEFECT

    item = dict(item_code='P', item_name='配套耳片', process_state='车缝完成', unit='片', release_id='plan')
    entries = {
        'plan': dict(
            id='plan', kind='SEMI_RELEASE', data=dict(item, release_id='', quantity='40', part='左耳')
        ),
        'defect': dict(id='defect', kind='DEFECT_RETURN', data=dict(item, quantity='12')),
        'move': dict(id='move', kind='TRANSFER', data=dict(item, quantity='4')),
        'rework': dict(
            id='rework',
            kind='REWORK_SEND',
            data=dict(item, quantity='5'),
            received_quantity='1',
            closed_quantity='0',
        ),
    }
    stock = {
        'defect': dict(item, quantity='3', batch_bucket=DEFECT, semi_origin={'part': '左耳'}),
        'move': dict(item, quantity='4', batch_bucket=DEFECT, semi_origin={'part': '左耳'}),
    }
    group = order_progress(
        stock, entries, document_parts={'defect': '左耳', 'move': '左耳', 'rework': '左耳'}
    )[0]['rework']
    assert len(group) == 1
    assert (
        group[0]['part'],
        group[0]['defect_returned'],
        group[0]['defect_stock'],
        group[0]['rework_sent'],
        group[0]['rework_returned'],
        group[0]['rework_pending'],
    ) == ('左耳', '12', '7', '5', '1', '4')
    assert not any('part' in row['data'] for key, row in entries.items() if key != 'plan')


def test_reissue_one_corrected_rework_line_inherits_release_only_from_the_original_send(monkeypatch):
    from test_semi_receipt04 import FLOW, act, line, progress, release, state

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        order = release(c, 'MIX')
        original = submit(
            c,
            'RECEIPT',
            business_date='2026-08-02',
            item_code='F2-P',
            item_name='虚构产品',
            process_state='车缝完成',
            unit='只',
            release_id=order['id'],
            quantity='700',
            source_no='FIRST700',
        )
        sent = submit(
            c,
            'REWORK_SEND',
            business_date='2026-08-03',
            batch_id=original['id'],
            quantity='200',
            counterparty='前道甲',
            source_no='SEND200',
        )
        line1 = line() | dict(
            reported_quantity='300',
            actual_quantity='300',
            difference_reason='',
            release_id=order['id'],
            production_no='MIX',
            auto_line=True,
        )
        line2 = line() | dict(
            line='2',
            reported_quantity='180',
            actual_quantity='180',
            difference_reason='',
            receipt_class='REWORK',
            production_no='MIX',
            auto_line=True,
        )
        login_as(c, 'keeper')
        group, _ = act(c, 'delivery', paper='MIX-OLD', sender='前道甲', rows=[line1, line2])
        first, second = group['data']['document_ids']
        issue = submit(
            c, 'ISSUE', business_date='2026-08-10', quantity='35', batch_id=first, source_no='CK-35'
        )
        login_as(c, 'supervisor')
        submit(
            c, 'CORRECTION', business_date='2026-08-10', original_id=second, reason='第二行误录180，原签领200'
        )
        login_as(c, 'keeper')
        stock, docs, _ = snapshot(c)
        assert sum(int(b['quantity']) for b in stock.values()) == 765
        assert docs[second]['data']['release_id'] == order['id']
        assert docs[second]['data']['original_id'] == sent['id']
        assert docs[sent['id']]['received_quantity'] == '0'
        assert state(c)['deliveries'][0]['reissue_options'][0]['id'] == second

        def retry(row, status=200):
            return act(
                c,
                'delivery',
                status,
                day='2026-08-10',
                paper='MIX-OLD',
                sender='前道甲',
                replace_receipt_id=second,
                rows=[row],
            )

        fixed = line2 | dict(original_id=sent['id'], reported_quantity='200', actual_quantity='200')
        retry(fixed | dict(original_id=''), 409)
        retry(fixed | dict(original_id=first), 409)
        retry(fixed | dict(receipt_class='NORMAL', release_id=order['id'], original_id=''), 409)
        retry(fixed | dict(reported_quantity='201', actual_quantity='201'), 409)
        result, body = retry(fixed)
        assert c.post(FLOW + '/delivery', json=body).json()['id'] == result['id']
        retry(fixed, 409)
        stock, docs, _ = snapshot(c)
        posted = result['data']['document_ids'][0]
        assert sum(int(b['quantity']) for b in stock.values()) == 965
        assert [stock[b]['quantity'] for b in [original['id'], first, posted]] == ['500', '265', '200']
        assert docs[posted]['kind'] == 'REWORK_RETURN' and docs[posted]['data']['original_id'] == sent['id']
        assert (
            docs[posted]['data']['release_id'] == order['id']
            and docs[sent['id']]['received_quantity'] == '200'
        )
        assert docs[second]['reversed'] and not docs[issue['id']].get('reversed')
        assert progress(c, order)['received'] == '1000'
        assert all(not g.get('reissue_options') for g in state(c)['deliveries'])


def test_retired_unit_may_be_reused_only_on_verified_original_voided_paper_line(monkeypatch):
    from test_semi_master import ROOT, save, command
    from test_semi_receipt04 import act, line

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        unit = save(c, 'UNIT', 'EA', '只')
        first = line() | dict(
            actual_quantity='90', reported_quantity='90', difference_reason='', auto_line=True
        )
        second = first | dict(line='2', actual_quantity='40', reported_quantity='40')
        group, _ = act(c, 'delivery', paper='RK-PART', sender='前道甲', rows=[first, second])
        a, b = group['data']['document_ids']
        submit(c, 'ISSUE', business_date='2026-08-10', batch_id=b, quantity='35', source_no='CK-PART')
        login_as(c, 'supervisor')
        submit(c, 'CORRECTION', business_date='2026-08-10', original_id=a, reason='第一行实际100')
        login_as(c, 'keeper')
        assert (
            c.post(
                ROOT + '/master',
                json=command(
                    kind='UNIT', code='EA', name='只', id=unit['id'], expected_revision=1, status='INACTIVE'
                ),
            ).status_code
            == 200
        )
        fixed = first | dict(reported_quantity='100', actual_quantity='100')

        def receive(body, status, **kwargs):
            return act(c, 'delivery', status, day='2026-08-10', sender='前道甲', rows=[body], **kwargs)

        receive(fixed, 422, paper='RK-NEW')
        receive(fixed, 409, paper='RK-NEW', replace_receipt_id=a)
        receive(fixed | dict(unit='个'), 409, paper='RK-PART', replace_receipt_id=a)
        receive(fixed, 200, paper='RK-PART', replace_receipt_id=a)
        receive(fixed, 422, paper='RK-NEW')
        stock, docs, _ = snapshot(c)
        assert stock[b]['quantity'] == '5' and docs[a]['reversed']
        assert sum(int(r['quantity']) for r in stock.values()) == 105


def test_defect_same_paper_across_standalone_and_packaging_is_checked_before_adding_stock(monkeypatch):
    from semi_packaging_fixture import source_submit
    from test_semi_receipt04 import act, line, release

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        from test_semi_master import save

        pack = save(c, 'PARTNER', 'PK001', '包装甲组', partner_type='PACKAGING')
        save(c, 'PARTNER', 'PK002', '包装乙组', partner_type='PACKAGING')
        plan = release(c, 'P-D', '100')
        mixed = line() | dict(
            actual_quantity='100',
            reported_quantity='100',
            difference_reason='',
            release_id=plan['id'],
            lot='D-001',
        )
        received, _ = act(c, 'delivery', paper='RK-D', sender='前道甲', rows=[mixed])
        batch = received['data']['document_ids'][0]

        def ship(no):
            sent = submit(
                c,
                'PACK_SEND',
                batch_id=batch,
                quantity='50',
                source_no=no,
                counterparty='包装甲组',
                business_date='2026-08-11',
            )
            source_submit(
                c, 'PACK_RECEIVE', quantity='50', original_id=sent['id'], business_date='2026-08-12'
            )
            return sent['id']

        first, second = ship('PC-D-1'), ship('PC-D-2')

        def register(row, source='', status=200, party='包装甲组', day='2026-08-13'):
            fields = dict(
                source_no='BL-D',
                source_line=row,
                quantity='7',
                lot='D-001',
                counterparty=party,
                business_date=day,
                item_code='F2-P',
                item_name='虚构产品',
                unit='只',
                process_state='车缝完成',
            )
            if source:
                fields['original_id'] = source
            else:
                fields['release_id'] = plan['id']
            body = payload(c, 'DEFECT_RETURN', 'semi', **fields)
            res = c.post(ROOT + '/documents', json=body)
            assert res.status_code == status, res.text
            return res.json().get('id')

        independent = register('1', party='PK001')
        login_as(c, 'supervisor')
        register('1', first, 409)
        register('2', first)
        login_as(c, 'keeper')
        register('2', status=409)
        save(
            c, 'PARTNER', 'PK001', '包装甲一组', id=pack['id'], expected_revision=1, partner_type='PACKAGING'
        )
        register('2', status=409, party='包装甲一组')
        register('1', status=409, party='包装甲一组')
        register('2', status=409, party='ＰＫ 001')
        stock, docs, _ = snapshot(c)
        assert sum(int(s['quantity']) for s in stock.values()) == 14
        assert docs[first]['defect_returned_quantity'] == '7'
        # A line can have two specifically identified source dispatches,
        # or the same local paper number can be used by an unrelated party.
        register('2', second)
        register('1', party='包装乙组')
        login_as(c, 'supervisor')
        submit(
            c,
            'CORRECTION',
            original_id=independent,
            business_date='2026-08-14',
            reason='找到包装发出原单，按原行更正',
        )
        register('1', first, 409)
        register('1', first, day='2026-08-14')
        stock, docs, _ = snapshot(c)
        assert sum(int(s['quantity']) for s in stock.values()) == 28
        assert (
            docs[first]['defect_returned_quantity'] == '14'
            and docs[second]['defect_returned_quantity'] == '7'
        )


def test_receipt_paper_tracks_issuer_across_aliases_without_renaming_history(monkeypatch):
    from test_semi_receipt04 import act, line
    from test_semi_master import save

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')

        def partner(code, name, **kw):
            return save(c, 'PARTNER', code, name, partner_type='SOURCE_DEPT', **kw)

        orig = partner('CD001', '前道甲')
        partner('CD002', '前道乙')

        def receive(name, expected=200):
            row = line() | dict(actual_quantity='70', reported_quantity='70', difference_reason='')
            return act(c, 'delivery', expected, paper='RK-100', sender=name, rows=[row])

        first = receive('前道甲')[0]['data']['document_ids'][0]
        renamed = partner('CD001', '甲一组', id=orig['id'], expected_revision=1)
        partner('CD001', '前道甲一组', id=orig['id'], expected_revision=renamed['revision'])
        login_as(c, 'supervisor')
        for name in ['前道甲一组', '甲一组', 'ＣＤ ００１', '前道甲']:
            receive(name, 409)
        receive('前道乙')
        stock, docs, _ = snapshot(c)
        assert docs[first]['data']['counterparty'] == '前道甲'
        assert sum(int(s['quantity']) for s in stock.values()) == 140


def test_repair_party_rename_preserves_the_original_dispatch_and_defective_balance(monkeypatch):
    from test_semi_master import save
    from test_semi_receipt04 import act, line, progress, release

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        party = save(c, 'PARTNER', 'IN-A', '车缝一组', partner_type='INTERNAL_WORKSHOP')
        save(c, 'PARTNER', 'IN-B', '车缝二组', partner_type='INTERNAL_WORKSHOP')
        plan = release(c, 'M-110')
        original = submit(
            c,
            'RECEIPT',
            business_date='2026-08-02',
            item_code='F2-P',
            item_name='虚构产品',
            process_state='车缝完成',
            unit='只',
            release_id=plan['id'],
            quantity='80',
            source_no='FIRST80',
        )
        sent = submit(
            c,
            'REWORK_SEND',
            business_date='2026-08-03',
            batch_id=original['id'],
            quantity='12',
            counterparty='车缝一组',
            source_no='FX12',
        )
        save(
            c,
            'PARTNER',
            'IN-A',
            '车缝甲组',
            partner_type='INTERNAL_WORKSHOP',
            id=party['id'],
            expected_revision=1,
        )
        repair = line() | dict(
            reported_quantity='12',
            actual_quantity='12',
            difference_reason='',
            receipt_class='REWORK',
            original_id=sent['id'],
            production_no='M-110',
            still_defective=True,
        )
        act(c, 'delivery', 422, paper='FX-RECEIPT', sender='车缝二组', rows=[repair])
        saved, _ = act(c, 'delivery', paper='FX-RECEIPT', sender='车缝甲组', rows=[repair])
        receipt = saved['data']['document_ids'][0]
        stock, docs, _ = snapshot(c)
        assert docs[sent['id']]['data']['counterparty'] == '车缝一组'
        assert docs[sent['id']]['received_quantity'] == '12'
        assert stock[receipt]['batch_bucket'] == 'DEFECT_PENDING'
        assert stock[original['id']]['quantity'] == '68' and stock[receipt]['quantity'] == '12'
        assert progress(c, plan)['received'] == '80'
        submit(
            c,
            'ISSUE',
            409,
            business_date='2026-08-10',
            quantity='1',
            batch_id=receipt,
            source_no='DO-NOT-ISSUE',
        )
