from uuid import uuid4
from semi_test_client import login_as
from semi_test_client import make_client
from test_semi_master import save, command, ROOT
from test_semi_rework_and_closures import submit, snapshot
from test_semi_f3_month import save as evidence, lock, download
from test_semi_batch4 import read
from test_warehouse_operations import payload, workspace
from test_semi_r4_fees import partner, view
from semi_packaging_fixture import source_submit
from decimal import Decimal

C = ROOT + '/inventory-setup/carry'
F = {'factory_id': 'huakang-c'}


def call(c, url, body, status=200):
    r = c.post(url, json=body)
    assert r.status_code == status, r.text
    return r.json()


def new(c, kind, no, **kw):
    d = command(
        kind=kind,
        source_no=no,
        source_line='001',
        source_date='2026-11-25',
        cutoff='2026-11-30',
        item_code='F3-OUT',
        item_name='虚构产物',
        process_state='待包装',
        unit='只',
        lot='LOT-' + no,
        quantity='10',
        production_no='OPEN-1000',
        part='头',
        evidence='虚构原清册逐笔核实',
        **kw,
    )
    return call(c, C, d), d


def review(c, d, approve=True, status=200):
    p = command(id=d['id'], expected_revision=d['revision'], approve=approve, reason='虚构主管逐行核实')
    return call(c, C + '/decision', p, status), p


def loc(c, id):
    return next(x for x in c.get(ROOT + '/master', params=F).json()['locations'] if x['id'] == id)


def test_clerk_catalog_alias_and_stopped_receipt(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        u = save(c, 'UNIT', 'PAIR', '双', source_evidence='虚构纸单')
        save(c, 'PRODUCT', 'P-PAIR', '虚构鞋套', part='左', style_no='S1', unit_code='PAIR')
        save(
            c, 'PARTNER', 'CONTACT', '虚构来料方', partner_type='SOURCE_DEPT', contact='虚构人员', phone='000'
        )
        p = submit(c, 'SEMI_RELEASE', unit='双', quantity='700', production_no='F3-U', part='头')
        r = submit(c, 'RECEIPT', release_id=p['id'], quantity='500', unit='双')
        usage = next(
            x['usage'] for x in c.get(ROOT + '/master', params=F).json()['records'] if x['id'] == u['id']
        )
        assert (
            usage['stock_totals'] == [{'unit': '双', 'quantity': '500'}]
            and usage['unfinished'][0]['quantity'] == '200'
        )
        save(c, 'UNIT', 'PAIR', '雙', 422, id=u['id'], expected_revision=1)
        save(
            c,
            'UNIT',
            'PAIR',
            '箱',
            422,
            id=u['id'],
            expected_revision=1,
            rename_confirmed=True,
            rename_reason='虚构更名',
            impact_version=usage['version'],
        )
        u = save(
            c,
            'UNIT',
            'PAIR',
            '雙',
            id=u['id'],
            expected_revision=1,
            rename_confirmed=True,
            rename_reason='简繁同义',
            impact_version=usage['version'],
        )
        assert u['ledger_name'] == '双'
        save(c, 'UNIT', 'ANOTHER', '双', 409)
        u = call(
            c,
            ROOT + '/master',
            command(kind='UNIT', code='PAIR', name='雙', id=u['id'], expected_revision=2, status='INACTIVE'),
        )
        a = loc(c, 'semi-A01')
        call(
            c,
            ROOT + '/locations',
            command(
                id=a['id'],
                warehouse=a['warehouse'],
                code=a['code'],
                status='INACTIVE',
                expected_revision=a['revision'],
            ),
        )
        submit(c, 'RECEIPT', 422, quantity='1', unit='雙')
        submit(c, 'RECEIPT', 422, release_id=p['id'], quantity='200', unit='雙', location_id='semi-A01')
        r2 = submit(
            c,
            'RECEIPT',
            release_id=p['id'],
            quantity='200',
            unit='雙',
            location_id='semi-A02',
            source_no='F3-U-02',
        )
        stock, docs, progress = snapshot(c)
        assert sum(Decimal(x['quantity']) for x in stock.values() if x['unit'] == '双') == 700
        assert docs[r2['id']]['data']['unit'] == '双' and progress[p['id']]['received'] == '700'
        from test_semi_batch3 import create_count

        count = create_count(c, r['id'])
        assert count['lines'][0]['snapshot']['quantity'] == '500'
        move = submit(c, 'TRANSFER', batch_id=r['id'], quantity='50', location_id='semi-A02')
        assert snapshot(c)[0][move['id']]['quantity'] == '50'
        login_as(c, 'readonly')
        save(c, 'UNIT', 'NO', '个', 403)
        evidence(
            '03-停用与同义.json',
            {'usage': usage, 'stock': stock, 'release': progress[p['id']], 'moved': move},
        )


def test_six_opening_continuation_and_period(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        login_as(c, 'keeper')
        save(c, 'UNIT', 'U-P', '片')
        save(c, 'UNIT', 'U-O', '只')

        # all six balances share one verified cutoff, but separate source facts
        def draft(k, n, **kw):
            default = dict(quantity='10')
            default.update(kw)
            d = command(
                kind=k,
                source_no=n,
                source_line='001',
                source_date='2026-11-25',
                cutoff='2026-11-30',
                item_code='F3-OUT',
                item_name='虚构产物',
                process_state='待包装',
                unit='只',
                lot='LOT-' + n,
                production_no='OPEN-1000',
                part='头',
                evidence='虚构原清册逐笔核实',
            )
            d.update(default)
            row = call(c, C, d)
            assert call(c, C, d) == row
            return row

        s = draft('STOCK', 'CARRY-STOCK', quantity='400', location_id='semi-A01')
        b = draft('DEFECT', 'CARRY-BAD', quantity='5', location_id='semi-A02')
        t = draft(
            'PROCESS',
            'CARRY-TASK',
            quantity='1000',
            received='600',
            issued='200',
            partner_id=p['id'],
            inputs=[
                dict(
                    source_no='CARRY-RAW',
                    source_line='001',
                    source_date='2026-11-20',
                    item_code='RAW',
                    item_name='虚构原料',
                    process_state='车缝完成',
                    unit='片',
                    lot='RAW-LOT',
                    quantity='1000',
                    consumed='600',
                    returned='0',
                )
            ],
        )
        re = draft(
            'REWORK', 'CARRY-REWORK', quantity='100', received='20', defective='10', counterparty='虚构返修方'
        )
        pk = draft('PACK', 'CARRY-PACK', quantity='25', received='18', returned='4', counterparty='虚构包装')
        missing = draft('STOCK', 'CARRY-UNKNOWN', evidence='', location_id='semi-A01')
        assert not snapshot(c)[0]
        initial = c.get(C, params=F).json()
        assert list(initial['approval_issues']) == [missing['id']]
        assert '依据' in initial['approval_issues'][missing['id']]
        review(c, t, status=403)
        login_as(c, 'supervisor')
        review(c, missing, status=422)
        for row in (s, b, t, re, pk):
            confirmed, req = review(c, row)
            assert call(c, C + '/decision', req) == confirmed
            if row == s:
                stock_id = confirmed['original_ids'][0]
            if row == b:
                bad_id = confirmed['original_ids'][0]
            if row == t:
                task_id, send_id = confirmed['original_ids']
            if row == re:
                repair_id = confirmed['original_ids'][0]
            if row == pk:
                pack_id = confirmed['original_ids'][0]
        login_as(c, 'keeper')
        f = draft(
            'FEE', 'CARRY-FEE', quantity='600', task_id=task_id, fee_status='UNCONFIRMED', fee_amount='1200'
        )
        old = draft(
            'FEE', 'CARRY-SETTLED', quantity='100', task_id=task_id, fee_status='SETTLED', fee_amount='200'
        )
        unknown = draft(
            'FEE',
            'CARRY-FINANCE',
            quantity='10',
            task_id=task_id,
            fee_status='FINANCE_PENDING',
            fee_amount='',
        )
        login_as(c, 'supervisor')
        fee_id = review(c, f)[0]['original_ids'][0]
        review(c, old)
        review(c, unknown)
        stock, docs, _ = snapshot(c)
        assert stock[stock_id]['quantity'] == '400' and stock[bad_id]['available_quantity'] == '0'
        assert docs[task_id]['received_quantity'] == '600' and docs[send_id]['consumed_quantity'] == '600'
        fees = view(c)
        evidence('03-期初未结费用.json', fees)
        assert any(
            r['id'] == fee_id and Decimal(r['amount']) == 1200 and not r['confirmed'] for r in fees['rows']
        )
        assert not any(r['source_no'] == 'CARRY-SETTLED' for r in fees['rows'])
        assert not any(r['source_no'] == 'CARRY-FINANCE' and r['amount'] is not None for r in fees['rows'])
        from io import BytesIO
        from openpyxl import load_workbook

        exported = c.get(ROOT + '/fees/export', params={**F, 'version': fees['revision']})
        assert exported.status_code == 200
        evidence('R01-期初总额真实导出.xlsx', exported.content)
        x = {
            r[3]: r for r in list(load_workbook(BytesIO(exported.content), data_only=True).active.values)[1:]
        }
        assert (
            x['CARRY-FEE'][5] == '期初未结原报'
            and x['CARRY-FEE'][10] == 1200
            and x['CARRY-FEE'][21] == '期初原报总额'
        )
        assert (
            x['CARRY-FINANCE'][10] is None
            and x['CARRY-FINANCE'][11] == '待财务核实'
            and x['CARRY-FINANCE'][21] == '期初待财务核实'
        )

        from test_semi_r4_fees import command as fee_command

        fee_cmd, fee_result = fee_command(c, 'CONFIRM', target_id=fee_id, day='2026-11-30')
        assert (
            c.post(ROOT + '/fees', json=fee_cmd).json() == fee_result
            and Decimal(view(c)['confirmed_payable']) == 1200
        )
        evidence('03-期初未结确认.json', view(c))
        before = read(c, 'records', month='2026-11')
        evidence('03-截止余额.json', dict(stock=stock, docs=docs, period=before))
        assert before['ready_to_lock'], before
        carry_check = next(x for x in before['checks'] if x.get('destination') == 'opening')
        assert carry_check['level'] == 'FOLLOWUP' and carry_check['search'] == missing['id']
        signed_period = lock(c, '2026-11', before['verification_version'])
        original_signed = download(c, '2026-11', signed_period['archive_version'])
        evidence('03-11月签.xlsx', original_signed)
        after = c.get(C, params=F).json()
        assert after['locked_months'] == ['2026-11']
        assert '锁账' in after['approval_issues'][missing['id']]
        review(c, missing, status=409)
        # continue using same original documents, no prior historical receipts posted.
        login_as(c, 'keeper')
        body = command(
            expected_revision=workspace(c, 'semi')['revision'],
            business_date='2026-12-02',
            confirmed=True,
            processor_id=p['id'],
            paper='CARRY-NEXT-ARR',
            rows=[
                dict(
                    task_id=task_id,
                    source_line='1',
                    arrived_quantity='100',
                    point_quantity='100',
                    point_no='CARRY-NEXT-POINT',
                    point_line='1',
                    location_id='semi-A01',
                    allocations=[dict(send_id=send_id, consumed_quantity='100', output_quantity='100')],
                )
            ],
        )
        group = call(c, ROOT + '/processing-group', body)
        assert call(c, ROOT + '/processing-group', body) == group
        rep = submit(
            c,
            'REWORK_RETURN',
            original_id=repair_id,
            quantity='20',
            location_id='semi-A02',
            business_date='2026-12-02',
            source_no='CARRY-RW-NEXT',
        )
        submit(c, 'PACK_RECEIVE', 403, original_id=pack_id, quantity='3', business_date='2026-12-02')
        signed = source_submit(
            c,
            'PACK_RECEIVE',
            original_id=pack_id,
            quantity='3',
            business_date='2026-12-02',
            source_no='CARRY-PACK-NEXT',
        )
        login_as(c, 'supervisor')
        stock, docs, _ = snapshot(c)
        assert docs[task_id]['received_quantity'] == '700' and docs[send_id]['consumed_quantity'] == '700'
        assert stock[stock_id]['quantity'] == '400'
        points = [x for x in stock.values() if x['source_no'] == 'CARRY-NEXT-POINT']
        assert sum(Decimal(x['quantity']) for x in points) == 100
        assert stock[rep['id']]['quantity'] == '20' and docs[pack_id]['received_quantity'] == '21'
        assert all(
            x['data'].get('source_no') != 'CARRY-TASK' for x in docs.values() if x['kind'] == 'RECEIPT'
        )
        assert download(c, '2026-11', signed_period['archive_version']) == original_signed
        m = read(c, 'monthly', month='2026-12')
        evidence('03-续办数量月报.json', m)
        evidence('03-续办数量月报.xlsx', download(c, '2026-12'))
        rec = read(c, 'reconciliation', month='2026-12')
        evidence('03-续办原单对账.json', rec)
        evidence('03-续办原单.json', dict(stock=stock, docs=docs, group=group, sign=signed))
        exp = c.get(ROOT + '/fees/export', params={**F, 'version': view(c)['revision']})
        assert exp.status_code == 200, exp.text
        evidence('03-费用实际下载.xlsx', exp.content)
        exp = c.get(ROOT + '/documents/export', params={**F, 'version': workspace(c, 'semi')['revision']})
        assert exp.status_code == 200, exp.text
        evidence('03-收发实际下载.xlsx', exp.content)
        moves = c.get(ROOT + '/documents', params={**F, 'view': 'movements', 'page_size': 100}).json()['rows']
        assert not any(
            r['kind'] in ('TASK', 'PROCESS_SEND', 'REWORK_SEND', 'PACK_SEND')
            and r['data'].get('opening_carry')
            for r in moves
        )
        submit(c, 'CORRECTION', 409, original_id=task_id, business_date='2026-12-03')


def test_packs_actual_once_and_zero_write(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        base = payload(
            c,
            'RECEIPT',
            'semi',
            process_state='车缝完成',
            quantity='105',
            source_no='PACK-NOTES',
            receipt_packs=[
                {'kind': 'BOX', 'count': '2', 'per_pack': '40'},
                {'kind': 'BAG', 'count': '1', 'per_pack': '20'},
                {'kind': 'LOOSE', 'per_pack': '5'},
            ],
        )
        before = snapshot(c)
        call(
            c,
            ROOT + '/documents',
            {
                **base,
                'receipt_packs': [*base['receipt_packs'], {'kind': 'BOX', 'count': '1', 'per_pack': ''}],
            },
            422,
        )
        assert snapshot(c) == before
        r = call(c, ROOT + '/documents', base)
        assert call(c, ROOT + '/documents', base) == r and len(r['data']['receipt_packs']) == 3
        assert snapshot(c)[0][r['id']]['quantity'] == '105'
        prior = snapshot(c)
        bad = payload(
            c,
            'RECEIPT',
            'semi',
            process_state='车缝完成',
            quantity='106',
            source_no='PACK-DIFF',
            receipt_packs=[{'kind': 'BOX', 'count': '2', 'per_pack': '40'}],
        )
        call(c, ROOT + '/documents', bad, 422)
        assert snapshot(c) == prior
        bad['confirmed_pack_difference'] = True
        r2 = call(c, ROOT + '/documents', bad)
        assert (
            r2['data']['pack_difference_confirmed'] is True and snapshot(c)[0][r2['id']]['quantity'] == '106'
        )
        evidence('03-箱袋实点.json', dict(first=r, second=r2))
        exp = c.get(ROOT + '/documents/export', params={**F, 'version': workspace(c, 'semi')['revision']})
        assert exp.status_code == 200, exp.text
        from openpyxl import load_workbook
        from io import BytesIO

        sheet = load_workbook(BytesIO(exp.content))['箱袋实点明细']
        assert sheet.max_row == 5
        evidence('03-箱袋实点原表.xlsx', exp.content)


def test_carry_duplicate_stale_and_rejected_zero_write(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from semi_test_client import ROLES
    import importlib

    monkeypatch.setitem(ROLES, 'keeper2', ('huakang-c', ['read', 'operate'], False))
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        save(c, 'UNIT', 'Q', '只')
        d = command(
            kind='STOCK',
            source_no='OPEN-RACE',
            source_line='001',
            source_date='2026-11-20',
            cutoff='2026-11-30',
            quantity='8',
            item_code='RACE',
            item_name='虚构产品',
            process_state='待包装',
            unit='只',
            lot='RACE-LOT',
            location_id='semi-A01',
            evidence='虚构原表',
        )
        a = call(c, C, d)
        assert call(c, C, d) == a
        call(c, C, {**d, 'request_id': str(uuid4())}, 409)
        login_as(c, 'keeper2')
        call(c, C, {**d, 'request_id': str(uuid4()), 'id': a['id'], 'expected_revision': a['revision']}, 409)
        api = importlib.import_module('app.api.warehouse_operations')
        with monkeypatch.context() as role:
            role.setattr(api, 'can', lambda actor, permission, *args: permission.endswith(':read'))
            call(c, C, {**d, 'request_id': str(uuid4())}, 403)
        login_as(c, 'supervisor')
        p = command(id=a['id'], expected_revision=a['revision'], approve=True, reason='虚构实物复核')
        b = {**p, 'request_id': str(uuid4())}
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda body: c.post(C + '/decision', json=body), (p, b)))
        assert sorted(r.status_code for r in results) == [200, 409]
        assert sum(Decimal(x['quantity']) for x in snapshot(c)[0].values()) == 8
        submit(
            c,
            'RECEIPT',
            409,
            source_no=d['source_no'],
            source_line=d['source_line'],
            quantity='8',
            business_date='2026-12-01',
        )
        evidence('03-并发复核.json', [{'status': r.status_code, 'result': r.json()} for r in results])
