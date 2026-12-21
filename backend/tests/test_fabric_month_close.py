from io import BytesIO
from zipfile import ZipFile

from openpyxl import load_workbook

from fabric_paper_fixtures import paper_requirements
from decimal import Decimal
from test_molding_sample_api import login_as
from test_warehouse_operations import BASE, payload, post, workspace
from warehouse_location_fixtures import make_client
from uuid import uuid4


MONTH = BASE + '/fabric/monthly'
FACTORY = {'factory_id': 'huakang-c'}


def test_receipt_and_same_day_issue_follow_the_later_accounting_period(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        command = dict(**FACTORY, month='2026-10', inbound_day=27, outbound_day=28,
                       hkd_to_cny='0.915', usd_to_cny='7.2', budget_amount='6000', budget_currency='CNY',
                       expected_revision=0, request_id=str(uuid4()))
        preview = client.post(MONTH + '/cutoff-preview', json=command)
        assert preview.status_code == 200, preview.text
        saved = client.post(MONTH + '/cutoff', json={**command, 'preview_token': preview.json()['token']})
        assert saved.status_code == 200, saved.text
        received = post(client, payload(client, 'RECEIPT', business_date='2026-10-28', quantity='10'))
        issued = post(client, payload(client, 'ISSUE', business_date='2026-10-28', quantity='5', batch_id=received['id']))
        assert (received['business_date'], received['accounting_month']) == ('2026-10-28', '2026-11')
        assert (issued['business_date'], issued['accounting_month']) == ('2026-10-28', '2026-11')


def test_default_cutoff_preserves_actual_date_but_books_late_intake_in_next_month(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        received = post(client, payload(client, 'RECEIPT', business_date='2026-10-29'))
        assert (received['business_date'], received.get('accounting_month')) == ('2026-10-29', '2026-11')


def confirmed(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def settings(client, month='2026-10', inbound_day=27, expected_revision=0):
    command = dict(**FACTORY, month=month, inbound_day=inbound_day, outbound_day=28,
                   hkd_to_cny='0.915', usd_to_cny='7.2', budget_amount='6000', budget_currency='CNY',
                   expected_revision=expected_revision, request_id=str(uuid4()))
    preview = confirmed(client.post(MONTH + '/cutoff-preview', json=command))
    return confirmed(client.post(MONTH + '/cutoff', json={**command, 'preview_token': preview['token']})), preview


def test_lock_review_lists_all_new_vouchers_and_price_gaps_without_posting(monkeypatch):
    from test_fabric_approvals import command, login, propose, role
    from test_fabric_procurement import book, row, stored
    from test_fabric_procurement_tracking import save
    from test_fabric_receiving import receive, request

    with make_client(monkeypatch) as client:
        role('lock-keeper', 'keeper')
        role('lock-other', 'supervisor', 'huakang-b')
        login_as(client, 'admin')
        period = dict(**FACTORY, month='2026-07')

        def read():
            return confirmed(client.get(BASE + '/fabric/month-close', params=period))

        def check(before):
            return confirmed(client.post(MONTH + '/lock-review', json={
                **period, 'position': before['lock_review']['position']}))

        batch = post(client, payload(client, 'RECEIPT', quantity='20'))
        confirmed(propose(client, 'PRICE', batch['id'], command(client, business_date='2026-07-18', unit_price='5', currency='CNY'), mode='DIRECT'))
        before = read()
        assert check(before)['vouchers'] == []
        issue = post(client, payload(client, 'ISSUE', batch_id=batch['id'], quantity='1'))
        reversal = post(client, payload(client, 'CORRECTION', original_id=issue['id'], reason='按原单撤回'))
        result = check(before)
        assert result['review']['closing_cents'] == before['lock_review']['closing_cents'] == {'CNY': '10000'}
        assert result['review']['token'] != before['lock_review']['token']
        assert [(v['kind'], v['id']) for v in result['vouchers']] == [
            ('ISSUE', issue['id']), ('CORRECTION', reversal['id'])]
        assert result['vouchers'][1]['original_id'] == issue['id']
        assert all('record=' + v['id'] in v['href'] for v in result['vouchers'])

        missing = post(client, payload(client, 'RECEIPT', quantity='3', source_no='DN-MISSING'))
        save(client, book([row(采购明细ID='CHECK-1', 订单数量=20, 交货明细='', 入库数量=0)]))
        line, = stored(client)['items']
        purchase = confirmed(receive(client, line, request(line, receipt_date='2026-07-15',
            delivery_reference='DN-CHECK', delivery_quantity='2', unit_price='5', currency='CNY',
            price_unit='码', batches=[dict(quantity='2', location='A01', dye_lot='L-1')])))
        result = check(before)
        rows = {v['id']: v for v in result['vouchers']}
        assert set(rows) == {issue['id'], reversal['id'], missing['id'], purchase['id']}
        assert 'receipt=' + purchase['id'] in rows[purchase['id']]['href']
        assert rows[purchase['id']]['source_no'] == 'DN-CHECK'
        assert [r['batch_id'] for r in result['pricing_gaps']['rows']] == [missing['id']]
        assert result['review']['closing_cents'] == {'CNY': '11000'}
        assert result['period']['revision'] == 0 and not result['period']['locked']
        refreshed = read()
        assert not check(refreshed)['vouchers']
        assert check(refreshed)['pricing_gaps']['count'] == 1
        lock = dict(**period, expected_revision=0, request_id=str(uuid4()), review_token=before['lock_review']['token'])
        assert confirmed(client.post(MONTH + '/lock', json=lock), 409)['detail']['code'] == 'FABRIC_MONTH_CHANGED'
        lock['review_token'] = refreshed['lock_review']['token']
        assert confirmed(client.post(MONTH + '/lock', json=lock), 409)['detail']['code'] == 'FABRIC_MONTH_UNPRICED'
        confirmed(propose(client, 'PRICE', missing['id'], command(client, business_date='2026-07-18', unit_price='2', currency='CNY'), mode='DIRECT'))
        assert not check(refreshed)['pricing_gaps']['count']
        assert [v['kind'] for v in check(refreshed)['vouchers']] == ['FABRIC_STOCK_POLICY']
        final = read()
        assert check(final)['vouchers'] == []
        lock['review_token'] = final['lock_review']['token']
        assert confirmed(client.post(MONTH + '/lock', json=lock))['locked']
        assert confirmed(client.post(MONTH + '/lock', json=lock))['revision'] == 1
        assert check(before)['review'] is None
        assert check(before)['vouchers'] == []
        confirmed(client.post(MONTH + '/lock-review', json={**period, 'factory_id': 'huakang-a'}), 422)
        for username in ['lock-keeper', 'lock-other']:
            login(client, username)
            confirmed(client.post(MONTH + '/lock-review', json=period), 403)


def test_lock_review_shows_actual_delivery_number_when_receipt_is_reposted(monkeypatch):
    from test_fabric_procurement import stored
    from test_fabric_receipt_corrections import original, reverse
    from test_fabric_receiving import receive, request

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        period = dict(**FACTORY, month='2026-10')
        _, receipt, _, _ = original(client)
        before = confirmed(client.get(BASE + '/fabric/month-close', params=period))
        confirmed(reverse(client, receipt)[0])
        source, = stored(client)['items']
        body = request(source, receipt_date='2026-10-10', delivery_reference='DN-001', unit_price='6',
                       price_unit='码', currency='CNY', batches=[dict(quantity='7.5', location='A01', dye_lot='00001', roll_no='00002')])
        new = confirmed(receive(client, source, body))
        result = confirmed(client.post(MONTH + '/lock-review', json={
            **period, 'position': before['lock_review']['position']}))
        voucher, = [row for row in result['vouchers'] if row['kind'] == 'RECEIPT']
        assert voucher['id'] == new['id'] and new['replaces_receipt_ids'] == [receipt['id']]
        assert voucher['source_no'] == 'DN-001'


def test_review_links_to_original_batches_and_keeps_one_row_per_workflow():
    from app.services.fabric_month_close import operation_changes

    def row(identifier, kind, **data):
        return dict(id=identifier, kind=kind, data=data, accounting_month='2026-07', business_date='2026-07-18')

    records = [row('book', 'OPENING_IMPORT'), row('start', 'OPENING', import_id='book'),
               row('replace', 'SUPPLIER_REPLACEMENT'), row('fix1', 'FABRIC_RECEIPT_METADATA', receipt_id='start'),
               row('fix2', 'FABRIC_RECEIPT_METADATA', receipt_id='replace'),
               row('issue', 'ISSUE', subcontract_order_id='order'),
               row('send', 'SUB_ACTION', order_id='order', stock_id='issue'),
               row('close', 'SUB_ACTION', order_id='order'),
               row('line1', 'STOCKTAKE', stocktake_id='count'), row('line2', 'STOCKTAKE', stocktake_id='count')]
    entries = {record['id']: record for record in records}
    result = list(operation_changes(entries, records))
    assert [item['id'] for item in result] == ['book', 'replace', 'fix1', 'fix2', 'issue', 'close', 'line1']
    links = {item['id']: item['href'] for item in result}
    assert 'view=opening&opening=book' in links['fix1']
    assert 'view=movements&record=replace' in links['fix2']
    assert 'subcontract_record=issue' in links['issue']
    assert 'subcontract_record=close' in links['close']
    assert 'view=stocktake&count=count' in links['line1']


def test_lock_review_counts_one_manual_voucher_for_two_bins_and_ignores_unrelated_later_receipt(monkeypatch):
    from test_fabric_manual_receipts import issuer, manual_body, registered, supplier_record

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        issuer(client)
        period = dict(**FACTORY, month='2026-07')
        before = confirmed(client.get(BASE + '/fabric/month-close', params={**period, 'view': 'history'}))
        manual = registered(client, manual_body(client, supplier_record(client)))
        post(client, payload(client, 'RECEIPT', business_date='2026-08-05'))
        response = client.post(MONTH + '/lock-review', json={
            **period, 'position': before['lock_review']['position']})
        assert response.headers['cache-control'] == 'no-store'
        result = confirmed(response)
        voucher, = result['vouchers']
        assert voucher['kind'] == 'FABRIC_MANUAL_RECEIPT' and 'receipt=' + manual['id'] in voucher['href']
        assert result['pricing_gaps']['count'] == 2
        assert result['pricing_gaps']['totals'] == [{'quantity': '10', 'unit': '码'}]


def archived_month(client, revision, closing):
    response = client.get(BASE + '/fabric/month-close/archive',
                          params={**FACTORY, 'month': '2026-11', 'revision': revision})
    assert response.status_code == 200, response.content[:250]
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['content-type'] == 'application/zip'
    assert f'v{revision}.zip' in response.headers['content-disposition']
    with ZipFile(BytesIO(response.content)) as pack:
        assert len(pack.namelist()) == 4
        books = [load_workbook(BytesIO(pack.read(name))) for name in pack.namelist()]
        assert {name for book in books for name in book.sheetnames} == {
            '客户金额', '凭证明细', '账期参数', '供应商数量明细', '库存状态更新', '供应商待补明细'}
        assert books[0]['客户金额']['G2'].value == closing
        assert books[0]['账期参数']['F2'].value == '已锁月'
        assert books[0]['账期参数']['G2'].value == revision
        assert books[0]['凭证明细'].max_row > 1
    return response.content


def test_open_previous_month_and_later_locked_opening_cannot_be_changed(monkeypatch):
    from test_fabric_approvals import command, propose
    from test_fabric_procurement import book, row, stored
    from test_fabric_procurement_tracking import save
    from test_fabric_receiving import receive, request

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        save(client, book([row(采购明细ID='LOCK-1', 订单数量=20, 交货明细='', 入库数量=0)]))
        line, = stored(client)['items']
        receipt = confirmed(receive(client, line, request(line, receipt_date='2026-10-16',
            delivery_reference='LOCK-ORIGINAL-DN', delivery_quantity='20', unit_price='5',
            currency='CNY', price_unit='码', batches=[dict(quantity='20', location='A01', dye_lot='L-1')])))
        batch = receipt['batches'][0]['id']
        issue = post(client, payload(client, 'ISSUE', business_date='2026-11-05', batch_id=batch, quantity='4'))
        old = post(client, payload(client, 'RECEIPT', business_date='2026-10-25'))
        settings(client, '2026-11')

        def month_action(action, revision, reason=''):
            return client.post(MONTH + '/' + action, json=dict(**FACTORY, month='2026-11',
                               expected_revision=revision, request_id=str(uuid4()), reason=reason))

        def read_november():
            response = client.get(BASE + '/fabric/month-close', params={**FACTORY, 'month': '2026-11'})
            return confirmed(response)

        lock = dict(**FACTORY, month='2026-11', expected_revision=1, request_id=str(uuid4()))
        assert confirmed(client.post(MONTH + '/lock', json=lock), 409)['detail']['code'] == 'FABRIC_MONTH_CHANGED'
        lock['review_token'] = read_november()['lock_review']['token']
        assert confirmed(client.post(MONTH + '/lock', json=lock), 409)['detail']['code'] == 'FABRIC_MONTH_UNPRICED'
        confirmed(propose(client, 'PRICE', old['id'], command(client, business_date='2026-10-26', currency='HKD', unit_price='2'), mode='DIRECT'), 422)
        confirmed(propose(client, 'PRICE', old['id'], command(client, business_date='2026-10-26', currency='CNY', unit_price='2'), mode='DIRECT'))
        lock['review_token'] = read_november()['lock_review']['token']
        status_url = MONTH + '/requests/' + lock['request_id']
        unknown = client.get(status_url, params=FACTORY)
        assert confirmed(unknown) == {'committed': False}
        assert unknown.headers['cache-control'] == 'no-store'
        assert confirmed(client.post(MONTH + '/lock', json=lock))['locked']
        assert confirmed(client.get(status_url, params=FACTORY)) == {'committed': True}
        assert confirmed(client.post(MONTH + '/lock', json=lock))['revision'] == 2
        # October: 20 × 5 + 10 × 2. November: issue 4 × 5 and reprice the remaining 16.
        original_zip = archived_month(client, 2, 100)
        locked = read_november()
        group, = locked['warehouse']
        assert (group['opening'], group['outbound'], group['closing']) == ('120.00', '20.00', '100.00')
        for day in ('2026-10-20', '2026-11-20'):
            blocked = post(client, payload(client, 'RECEIPT', business_date=day), status=409)
            assert '锁月' in blocked['detail']
            price = command(client, business_date=day, currency='CNY', unit_price='6')
            confirmed(propose(client, 'PRICE', batch, price, mode='DIRECT'), 409)
        for original in (old, issue):
            blocked = post(client, payload(client, 'CORRECTION', business_date='2026-12-06', original_id=original['id']), status=409)
            assert '锁月' in blocked['detail']
        post(client, payload(client, 'RECEIPT', business_date='2026-12-06'))
        assert read_november() == locked
        confirmed(month_action('unlock', 2), 422)
        assert not confirmed(month_action('unlock', 2, '双人核实原单单价'))['locked']
        price = command(client, business_date='2026-11-08', currency='CNY', unit_price='6')
        confirmed(propose(client, 'PRICE', batch, price, mode='DIRECT'))
        assert archived_month(client, 2, 100) == original_zip
        locked_again = dict(lock, request_id=str(uuid4()), expected_revision=3, review_token=read_november()['lock_review']['token'])
        assert confirmed(client.post(MONTH + '/lock', json=locked_again))['locked']
        group, = read_november()['warehouse']
        assert (group['adjustment'], group['closing']) == ('16.00', '116.00')
        audit = confirmed(client.get(BASE + '/fabric/month-close', params={**FACTORY, 'month': '2026-11', 'view': 'history'}))['history']
        assert [(row['action'], row['revision']) for row in audit] == [('LOCK', 4), ('UNLOCK', 3), ('LOCK', 2), ('SETTINGS', 1)]
        assert [entry.get('has_archive') for entry in audit] == [True, None, True, None]
        assert archived_month(client, 4, 116) != original_zip
        assert archived_month(client, 2, 100) == original_zip
        assert audit[1]['reason'] == '双人核实原单单价' and audit[1]['actor_name']
        # Semi dispatch remains outside the fabric month's transaction fence.
        half = post(client, payload(client, 'RECEIPT', 'semi', business_date='2026-11-16',
                                   process_state='缝制', item_code='SEMI-TEST'), 'semi')
        assert 'accounting_month' not in half


def test_cutoff_preview_lists_source_and_dependent_issue_and_detects_stale_preview(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        received = post(client, payload(client, 'RECEIPT', business_date='2026-10-28'))
        issued = post(client, payload(client, 'ISSUE', business_date='2026-10-28', quantity='5', batch_id=received['id']))
        assert received['accounting_month'] == issued['accounting_month'] == '2026-10'
        body = dict(**FACTORY, month='2026-10', inbound_day=27, outbound_day=28,
                    expected_revision=0, request_id=str(uuid4()))
        preview = confirmed(client.post(MONTH + '/cutoff-preview', json=body))
        assert {row['id'] for row in preview['affected']} == {received['id'], issued['id']}
        assert all((row['before'], row['after']) == ('2026-10', '2026-11') for row in preview['affected'])
        post(client, payload(client, 'RECEIPT', business_date='2026-10-28'))
        confirmed(client.post(MONTH + '/cutoff', json={**body, 'preview_token': preview['token']}), 409)
        current = confirmed(client.post(MONTH + '/cutoff-preview', json=body))
        updated = {**body, 'preview_token': current['token']}
        confirmed(client.post(MONTH + '/cutoff', json={**updated, 'usd_to_cny': '7.2'}), 409)
        for invalid in ('0', '-1', '7.0010001'):
            confirmed(client.post(MONTH + '/cutoff-preview', json={**body, 'usd_to_cny': invalid}), 422)
        confirmed(client.post(MONTH + '/cutoff-preview', json={**body, 'budget_currency': 'EUR'}), 422)
        changed = confirmed(client.post(MONTH + '/cutoff', json=updated))
        assert confirmed(client.post(MONTH + '/cutoff', json=updated)) == changed
        assert {row['accounting_month'] for row in confirmed(client.get(BASE + '/fabric', params=FACTORY))['documents']} == {'2026-11'}




def issue_sample_to_cutting(client, batch, clock):
    from datetime import date

    from app.api import cutting_operations
    from app.db import SessionLocal, engine
    from app.models.customer_order_ledger import OrderLedgerLine
    from app.schemas.customer_order_ledger import DispatchIn
    from app.services import customer_order_ledger, cutting_ops, cutting_orders, cutting_planning
    from test_cutting_materials import decision, request_body, send
    from test_cutting_ops import bom_body, create, material_body, state
    from test_cutting_orders import post as cutting_order, receive
    from test_cutting_planning import publish, resource, save, task
    from test_fabric_master_chase import master

    clock.setattr(cutting_operations.settings, 'cutting_ops_enabled', True)
    clock.setattr(cutting_planning, 'business_today', lambda: date(2026, 10, 31))
    OrderLedgerLine.metadata.create_all(engine, tables=[*cutting_ops.TABLES, *cutting_orders.TABLES])
    with SessionLocal() as db:
        line = OrderLedgerLine(id='line-1', factory_id='huakang-c', customer_code='6A', customer_name='客户甲',
            identity_key='M6-生产', reference_no='P001', product_no='00012', quantity=Decimal('100'),
            shipped_quantity=0, status='active', version=1, revision=1,
            data={'quantity': '100', 'requested_ship_date': '2026-10-30'}, created_at='2026-10-09', updated_at='2026-10-09')
        db.add(line)
        db.flush()
        customer_order_ledger.dispatch(db, line, DispatchIn(expected_revision=1, recipients=['cutting', 'pmc']), '模拟业务')
        db.commit()

    source = receive(client)
    material = material_body('M6-CNY')
    material['data'].update(name='晴灰色棉布', unit='码')
    bom_fields = bom_body(create(client, material))
    bom_fields['data']['requirements'][0]['unit'] = '码'
    bom = confirmed(state(client, create(client, bom_fields), 'published'))
    bound = confirmed(cutting_order(client, 'bom', expected_version=source['current']['version'], bom_id=bom['id'],
        bom_version=bom['version'], target_sets=50, quantity_basis='模拟生产单确认 50 套'))
    requisition = confirmed(cutting_order(client, 'requisition', expected_version=bound['current']['version'],
        lines=[dict(row=0, quantity='100')]))
    confirmed(cutting_order(client, 'eta', expected_version=requisition['current']['version'],
        requisition_version=requisition['current']['data']['requisition']['version'],
        batches=[dict(row=0, quantity='100', expected_date='2026-10-12', supplier='采购供应商', purchase_reference='M6-1100')]))
    machine = resource(client)
    confirmed(save(client, [task(machine)]))
    confirmed(publish(client))
    fabric = confirmed(client.post('/api/fabric-warehouse/master', json=master(code='M6-CNY', name='晴灰色棉布',
        data={'category': 'FABRIC', 'unit': '码', 'spec': '规格A', 'color': '蓝'})))
    request = send(client, 'request', request_body(client) | {'material_id': fabric['id'], 'quantity': '100'})
    issued = post(client, payload(client, 'ISSUE', business_date='2026-10-13', batch_id=batch, original_id=request['id'],
                                 quantity='100', counterparty='R01'))
    send(client, 'receive', decision(client, issued, quantity='100') | {'business_date': '2026-10-13'})
    defective = post(client, payload(client, 'RETURN', business_date='2026-10-13', original_id=issued['id'], quantity='10'))
    supplier = post(client, payload(client, 'SUPPLIER_RETURN', business_date='2026-10-14', original_id=defective['id'],
                                   batch_id=defective['id'], quantity='10'))
    replaced = post(client, payload(client, 'SUPPLIER_REPLACEMENT', business_date='2026-10-16', original_id=supplier['id'], quantity='10'))
    assert (replaced['data']['unit_price'], replaced['data']['memo_unit_price']) == ('0', '5')
    assert replaced['data']['cutting_return_id'] == defective['id'] and replaced['data']['cutting_issue_id'] == issued['id']
    return issued


def seed_month_close_sample(client, monkeypatch=None, *, single_customer=False):
    from io import BytesIO

    from openpyxl import load_workbook

    from test_fabric_approvals import command, propose
    from test_fabric_inventory_setup import act, count
    from test_fabric_master_chase import master
    from test_fabric_procurement import book, row, stored
    from test_fabric_procurement_tracking import save
    from test_fabric_receiving import receive, request
    from test_fabric_sources import add_source
    from test_fabric_subcontract_m4 import request as subcontract

    settings(client)
    settings(client, '2026-11')
    data = [
        ('M6-1100', 'M6-CNY', '晴灰色棉布', 1100, '客户甲'),
        ('M6-10', 'M6-LATE', '深蓝次月料', 10, '客户甲'),
        ('M6-SMALL', 'M6-SMALL', '浅蓝小额批次', 3, '客户甲' if single_customer else '客户乙'),
    ]
    source_book = load_workbook(BytesIO(book([row(订单号=key, 采购明细ID=key, 物料编码=code, 物料名称=name,
        订单数量=qty, 交货明细='', 入库数量=0) for key, code, name, qty, customer in data])))
    sheet = source_book['未回物料']
    customer_column = sheet.max_column + 1
    sheet.cell(2, customer_column, '客名')
    for index, (_, _, _, _, customer) in enumerate(data, 3):
        sheet.cell(index, customer_column, customer)
    raw_book = BytesIO()
    source_book.save(raw_book)
    save(client, raw_book.getvalue())

    def intake(key, date, reference, parts, quantity, price=None, currency='CNY', reason=''):
        line, = stored(client, located_order_no=key)['items']
        kwargs = dict(unit_price=price, currency=currency, price_unit='码') if price else {}
        return confirmed(receive(client, line, request(line, receipt_date=date, delivery_reference=reference,
                         delivery_quantity=quantity, batches=parts, difference_reason=reason, **kwargs)))

    def part(qty, roll):
        return dict(quantity=qty, location='A01', dye_lot='M6-LOT-' + roll, roll_no=roll)

    first = intake('M6-1100', '2026-10-03', 'M6-DN-800', [part('800', 'R1')], '800', '5')
    second = intake('M6-1100', '2026-10-10', 'M6-DN-320', [part('270', 'R2'), part('50', 'R3')], '320', reason='实收多送 20')
    assert first['amount'] == '4000.00' and second['amount'] == '1500.00'
    root = first['batches'][0]['id']
    split = next(row['id'] for row in second['batches'] if row['roll_no'] == 'R3')
    priced_roll = next(row for row in workspace(client)['stock'] if row['id'] == split)
    assert priced_roll['valuation_segments'] == {'priced_quantity': '30', 'free_quantity': '20'}

    def movement(kind, day, qty, **fields):
        return post(client, payload(client, kind, business_date=day, quantity=qty, **fields))

    returned = movement('SUPPLIER_RETURN', '2026-10-12', '4', batch_id=root, original_id=root)
    no_replacement = movement('SUPPLIER_RETURN', '2026-10-12', '2', batch_id=root, original_id=root,
                              supplier_return_policy='NO_REPLACEMENT')
    issued = issue_sample_to_cutting(client, root, monkeypatch)
    replacement = movement('SUPPLIER_REPLACEMENT', '2026-11-04', '4', original_id=returned['id'])
    assert replacement['data']['replacement_valuation']['customer_name'] == '客户甲'
    assert replacement['data']['unit_price'] == '5'

    product = confirmed(client.post('/api/fabric-warehouse/master', json=master(code='M6-LAM',
        name='换号贴合成品', data={'category': 'FABRIC', 'unit': '码'})))
    processor = confirmed(subcontract(client, '/processors', code='M6-PROC', name='华康演练贴合厂', processes=['贴合']))
    # This raw-cost-only sample has an explicitly agreed zero processing charge.
    confirmed(subcontract(client, '/quotes', processor_id=processor['id'], process='贴合',
        item_code='M6-LAM', unit='码', unit_price='0', minimum='0',
        basis='演练免加工费，按原料成本核算', effective_date='2026-10-14'))
    order = confirmed(subcontract(client, '/orders', process='贴合', processor_id=processor['id'],
        business_date='2026-10-14', due_date='2026-10-23', source_no='M6-LAMORDER',
        inputs=[], requirements=paper_requirements(client, [dict(id=root, quantity='20')]), outputs=[dict(revision=1, id=product['id'], quantity='20')]))
    path = '/orders/' + order['id'] + '/actions'
    confirmed(subcontract(client, path, kind='SEND', target_id=root, quantity='20', business_date='2026-10-14', voucher='M6-LAMSEND'))
    finished = confirmed(subcontract(client, path, kind='DELIVER_AND_RECEIVE', target_id=product['id'], quantity='18',
        received_quantity='18', business_date='2026-10-15', voucher='M6-LAMBACK', lot='M6-LAM', location_id='fabric-A01'))
    assert Decimal(finished['attribution']['shares'][0]['amounts']['CNY']) == 90
    confirmed(subcontract(client, path, kind='CLOSE', target_id=order['id'], business_date='2026-10-16', reason='余损 2 码确认'))

    common = movement('TRANSFER', '2026-10-17', '5', batch_id=root, location='A02')
    confirmed(propose(client, 'STATUS', common['id'], command(client, business_date='2026-10-17',
        status='COMMON', reason='核实需求后转用', reason_code='GENERAL_RESERVE', authorizer='验收主管',
        authorization_basis='模拟原单审批依据'), mode='DIRECT'))

    if monkeypatch is not None:
        from datetime import datetime
        from app.services import fabric_inventory_setup
        monkeypatch.setattr(fabric_inventory_setup, 'business_now', lambda: datetime(2026, 10, 18, 12))
    draft = count(client, [root])
    posted, _ = act(client, draft, actual='672', business_date='2026-10-18' if monkeypatch is not None else draft['business_date'])
    confirmed(posted)

    late = intake('M6-10', '2026-10-28', 'M6-DN-LATE', [part('10', 'R4')], '10', '5')
    late_issue = movement('ISSUE', '2026-10-28', '5', batch_id=late['batches'][0]['id'])
    assert late['accounting_month'] == late_issue['accounting_month'] == '2026-11'
    small = intake('M6-SMALL', '2026-10-24', 'M6-DN-SMALL', [part('3', 'R5')], '3', '3.35', 'CNY')
    customer, _ = add_source(client, source_type='CUSTOMER', usage='LOCAL_FACTORY', supplier='客户甲' if single_customer else '客供客户',
        material_code='M6-GIFT', material_category='ACCESSORY', unit='千克', unit_price='90', quantity='7',
        document_no='M6-客供原交接')
    source, = stored(client, purchase_id=customer['source_id'])['items']
    gift = confirmed(receive(client, source, request(source, receipt_date='2026-10-25', delivery_reference='M6-客供原交接',
        material_category='ACCESSORY', delivery_quantity='7', batches=[dict(quantity='7', location='辅料位', dye_lot='')])))
    assert (gift['amount'], gift['memo_unit_price']) == ('0.00', '90')
    return dict(receipt=first['id'], returned=returned['id'], no_replacement=no_replacement['id'], replacement=replacement['id'],
                issue=issued['id'], subcontract=order['id'], draft=draft['id'], common=common['id'], small=small['id'])


def test_manual_check_card_across_stock_budget_month_close_and_real_xlsx(monkeypatch):
    from datetime import datetime
    from decimal import Decimal
    from io import BytesIO
    from zipfile import ZipFile

    from openpyxl import load_workbook
    from test_fabric_customer_inventory import report

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        references = seed_month_close_sample(client, monkeypatch)
        close = BASE + '/fabric/month-close'

        def close_read(month, **params):
            return confirmed(client.get(close, params={**FACTORY, 'month': month, **params}))

        inventory = report(client)
        assert {(row['customer_name'], row['currency']): Decimal(row['amount']) for row in inventory['groups']
                if row['amount'] is not None and Decimal(row['amount'])} == {
                    ('客户甲', 'CNY'): Decimal('4995.00'), ('共用', 'CNY'): Decimal('25.00'), ('客户乙', 'CNY'): Decimal('10.05')}
        from app.services import fabric_dashboard
        monkeypatch.setattr(fabric_dashboard, 'business_now', lambda: datetime(2026, 10, 31, 12))
        dash = confirmed(client.get(BASE + '/fabric/dashboard-summary', params=FACTORY))
        assert dash['budget_spent'] == '5510.05'
        assert dash['receipts']['priced'] == [{'currency': 'CNY', 'amount': '5510.05'}]
        monkeypatch.setattr(fabric_dashboard, 'business_now', lambda: datetime(2026, 11, 20, 12))
        dash = confirmed(client.get(BASE + '/fabric/dashboard-summary', params=FACTORY))
        assert dash['budget_spent'] == '50.00'
        assert dash['receipts']['priced'] == [{'currency': 'CNY', 'amount': '50.00'}]

        october = close_read('2026-10')
        november = close_read('2026-11')
        keys = ('opening', 'net_inbound', 'outbound', 'adjustment', 'closing', 'check')
        expected = {
            ('客户甲', 'CNY'): (0, 5470, 510, -10, 4950, 0),
            ('共用', 'CNY'): (0, 0, 0, 25, 25, 0),
            ('客户乙', 'CNY'): (0, Decimal('10.05'), 0, 0, Decimal('10.05'), 0),
            ('全仓', 'CNY'): (0, Decimal('5480.05'), 510, 15, Decimal('4985.05'), 0),
        }
        assert {(row['customer'], row['currency']): tuple(Decimal(row[key]) for key in keys)
                for row in [*october['summary'], *october['warehouse']]} == expected
        assert next(row for row in november['warehouse'] if row['currency'] == 'CNY')['closing'] == '5030.05'
        translated = october['warehouse'][0]['translations']
        assert translated['HKD']['closing'] == '5448.14'  # 5409.84 + 27.32 + 10.98
        assert translated['USD']['closing'] == '692.37'   # 687.50 + 3.47 + 1.40
        for row in [*october['summary'], *october['warehouse']]:
            for fx in row['translations'].values():
                start, incoming, outgoing, adjustment, end = (Decimal(fx[k]) for k in keys[:5])
                assert start + incoming - outgoing + adjustment == end

        supplier = close_read('2026-10', view='supplier', from_date='2026-10-01', to_date='2026-11-05')['supplier']
        backlinks = {row['id']: row['href'] for row in supplier['records']}
        assert 'record=' + references['returned'] in backlinks[references['returned']]
        assert 'record=' + references['replacement'] in backlinks[references['replacement']]
        pending = close_read('2026-10', view='pending')['pending']['records']
        assert [(row['id'], row['quantity'], row['pending']) for row in pending] == [(references['returned'], '4', '4')]
        assert not close_read('2026-11', view='pending')['pending']['records']

        exported = client.get(close + '/export', params={**FACTORY, 'month': '2026-10', 'include_pending': 'true',
            'from_date': '2026-10-01', 'to_date': '2026-11-05'})
        assert exported.status_code == 200, exported.text
        with ZipFile(BytesIO(exported.content)) as pack:
            assert len(pack.namelist()) == 4
            def workbook(part):
                name, = [name for name in pack.namelist() if part in name]
                return load_workbook(BytesIO(pack.read(name)), data_only=True)
            customer_table = workbook('库存金额表')
            totals = list(customer_table['客户金额'].values)[1]
            assert (totals[6], totals[13], totals[19]) == (4985.05, 5448.14, 692.37)
            assert list(customer_table['账期参数'].values)[1][3:5] == (0.915, 7.2)
            assert {(row[0], row[1]): tuple(Decimal(str(amount)) for amount in row[2:8])
                    for row in list(customer_table['客户金额'].values)[1:]} == expected
            assert any(cell.hyperlink and 'receipt=' + references['receipt'] in cell.hyperlink.target
                       for (cell,) in customer_table['凭证明细'].iter_rows(min_row=2, min_col=12, max_col=12))
            stat, = list(workbook('报减值更新清单')['库存状态更新'].values)[1:]
            assert (stat[4], stat[5], stat[6], stat[8], stat[11]) == ('共用', '客户甲', '共用', 5, 25)
            sheets = workbook('数量明细表')
            quantity_rows = list(sheets['供应商数量明细'].values)[1:]
            assert sorted(row[6] for row in quantity_rows) == [-10, -4, -2, 3, 4, 10, 10, 320, 800]
            assert any(row[3] == '换货补回（不另结货款）' and row[6] == 4 for row in quantity_rows)
            assert not list(workbook('供应商待补明细')['供应商待补明细'].values)[1:]




def test_voucher_cents_split_transfer_and_out_of_order_cross_month_issue(monkeypatch):
    from datetime import datetime
    from io import BytesIO
    from zipfile import ZipFile

    from openpyxl import load_workbook
    from test_fabric_customer_inventory import customer_book, report
    from test_fabric_procurement import stored
    from test_fabric_procurement_tracking import save
    from test_fabric_receiving import receive, request

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        save(client, customer_book('分位客户'))
        batch_ids = []
        for index, quantities in enumerate([['1'], ['1'], ['1', '1'], ['2']]):
            line, = stored(client)['items']
            receipt = confirmed(receive(client, line, request(line, receipt_date='2026-10-07',
                delivery_reference=f'M6-CENTS-{index}', delivery_quantity=str(sum(map(int, quantities))),
                unit_price='0.005', price_unit='码', currency='CNY',
                batches=[dict(quantity=quantity, location='A01', dye_lot=f'CENTS-{index}', roll_no=f'R{roll}')
                         for roll, quantity in enumerate(quantities)])))
            assert receipt['amount'] == '0.01'
            batch_ids.append(receipt['batches'][0]['id'])
        post(client, payload(client, 'TRANSFER', batch_id=batch_ids[2], quantity='0.5', location='A02', business_date='2026-10-09'))
        stock, = report(client)['groups']
        assert stock['amount'] == '0.04'
        from app.services import fabric_dashboard
        monkeypatch.setattr(fabric_dashboard, 'business_now', lambda: datetime(2026, 10, 31, 12))
        dashboard = confirmed(client.get(BASE + '/fabric/dashboard-summary', params=FACTORY))
        assert dashboard['receipts']['priced'] == [{'currency': 'CNY', 'amount': '0.04'}]

        post(client, payload(client, 'ISSUE', batch_id=batch_ids[3], quantity='1', business_date='2026-11-08'))
        post(client, payload(client, 'ISSUE', batch_id=batch_ids[3], quantity='1', business_date='2026-10-28'))
        for month, expected in [('2026-10', ('0.00', '0.04', '0.01', '0.01', '0.04')),
                                ('2026-11', ('0.04', '0.00', '0.01', '0.00', '0.03'))]:
            params = {**FACTORY, 'month': month}
            response = confirmed(client.get(BASE + '/fabric/month-close', params=params))
            group, = response['summary']
            assert tuple(group[field] for field in ('opening', 'net_inbound', 'outbound', 'adjustment', 'closing')) == expected
            archive = client.get(BASE + '/fabric/month-close/export', params=params)
            assert archive.status_code == 200
            with ZipFile(BytesIO(archive.content)) as pack:
                name, = [name for name in pack.namelist() if '库存金额表' in name]
                book = load_workbook(BytesIO(pack.read(name)), data_only=True)
                assert tuple(Decimal(str(cell)) for cell in list(book['客户金额'].values)[2][2:7]) == tuple(map(Decimal, expected))
        stock, = report(client)['groups']
        assert stock['amount'] == '0.03'


def test_later_price_cannot_leak_into_backfilled_outbound(monkeypatch):
    from test_fabric_approvals import command, propose
    from test_fabric_customer_inventory import customer_book
    from test_fabric_procurement import stored
    from test_fabric_procurement_tracking import save
    from test_fabric_receiving import receive, request

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        save(client, customer_book('历史成本客户'))
        line, = stored(client)['items']
        receipt = confirmed(receive(client, line, request(line, receipt_date='2026-10-10', delivery_reference='M6-VALUATION-BASE',
            delivery_quantity='10', unit_price='5', currency='CNY', price_unit='码',
            batches=[dict(quantity='10', location='A01', dye_lot='M6-VALUATION')])))
        batch, = receipt['batches']
        confirmed(propose(client, 'PRICE', batch['id'], command(client, business_date='2026-10-29',
            unit_price='10', currency='CNY'), mode='DIRECT'))
        assert '最近一次调价' in post(client, payload(client, 'ISSUE', business_date='2026-10-28',
            batch_id=batch['id'], quantity='10'), status=409)['detail']
        actual = post(client, payload(client, 'ISSUE', business_date='2026-10-29', batch_id=batch['id'], quantity='5'))
        assert actual['accounting_month'] == '2026-11'
        table = BASE + '/fabric/month-close'
        october = confirmed(client.get(table, params={**FACTORY, 'month': '2026-10'}))['warehouse'][0]
        november = confirmed(client.get(table, params={**FACTORY, 'month': '2026-11'}))['warehouse'][0]
        assert (october['outbound'], october['closing']) == ('0.00', '50.00')
        assert tuple(november[field] for field in ('opening', 'outbound', 'adjustment', 'closing')) == ('50.00', '50.00', '50.00', '50.00')
        confirmed(propose(client, 'STATUS', batch['id'], command(client, business_date='2026-11-04',
            status='IMPAIRMENT', impairment_unit_price='8', reason='核实单价减值两元'), mode='DIRECT'))
        november = confirmed(client.get(table, params={**FACTORY, 'month': '2026-11'}))['warehouse'][0]
        assert (november['adjustment'], november['closing']) == ('40.00', '40.00')


def test_archive_and_lock_rollback_together_and_retry_once(monkeypatch):
    with make_client(monkeypatch) as client:
        from sqlalchemy import text
        from app.db import engine
        from app.services import fabric_month_close
        from app.models.fabric_periods import FabricMonthArchive

        login_as(client, 'admin')
        period = dict(**FACTORY, month='2026-10')
        read_url = BASE + '/fabric/month-close'
        token = confirmed(client.get(read_url, params=period))['lock_review']['token']
        lock = dict(**period, expected_revision=0, request_id=str(uuid4()), review_token=token)

        def failed(message):
            detail = confirmed(client.post(MONTH + '/lock', json=lock), 503)['detail']
            assert detail['code'] == 'FABRIC_ARCHIVE_NOT_SAVED'
            assert message in detail['message'] and '未锁月' in detail['message']
            assert confirmed(client.get(read_url, params=dict(**period, view='history')))['history'] == []
            assert not confirmed(client.get(MONTH + '/requests/' + lock['request_id'], params=FACTORY))['committed']

        def broken(*args, **kwargs):
            raise OSError('test export failed')

        with monkeypatch.context() as patch:
            patch.setattr(fabric_month_close, 'export_pack', broken)
            failed('生成失败')
        with engine.begin() as connection:
            connection.execute(text("""CREATE TRIGGER reject_archive BEFORE INSERT ON fabric_month_archives
                                        BEGIN SELECT RAISE(ABORT, 'failed storage'); END"""))
        failed('保存失败')
        with engine.begin() as connection:
            FabricMonthArchive.__table__.drop(connection)
        failed('尚未升级')
        with engine.begin() as connection:
            FabricMonthArchive.__table__.create(connection)
        assert confirmed(client.post(MONTH + '/lock', json=lock))['locked']
        with monkeypatch.context() as patch:
            patch.setattr(fabric_month_close, 'export_pack', broken)
            assert confirmed(client.post(MONTH + '/lock', json=lock))['revision'] == 1
            assert client.get(read_url + '/archive', params=dict(**period, revision=1)).status_code == 200
        with engine.connect() as connection:
            assert connection.scalar(text('SELECT COUNT(*) FROM fabric_month_archives')) == 1


def test_archive_permissions_identity_integrity_and_legacy_history(monkeypatch):
    from test_fabric_approvals import login, role

    with make_client(monkeypatch) as client:
        from sqlalchemy import text
        from app.db import engine

        role('archive-keeper', 'keeper')
        role('archive-other', 'supervisor', 'huakang-b')
        login_as(client, 'admin')
        period = dict(**FACTORY, month='2026-10')
        read_url = BASE + '/fabric/month-close'
        token = confirmed(client.get(read_url, params=period))['lock_review']['token']
        lock = dict(**period, expected_revision=0, request_id=str(uuid4()), review_token=token)
        assert confirmed(client.post(MONTH + '/lock', json=lock))['locked']

        def archive(**params):
            return client.get(read_url + '/archive', params={**period, 'revision': 1, **params})

        assert archive(factory_id='huakang-b').status_code == 422
        assert archive(month='2026-11').status_code == 404
        assert archive(revision=0).status_code == 422
        assert archive(revision=2).status_code == 404
        login(client, 'archive-other')
        assert archive().status_code == 403
        login(client, 'archive-keeper')
        assert archive().status_code == 200
        with engine.begin() as conn:
            conn.execute(text("UPDATE fabric_month_archives SET content = :damaged"), {'damaged': b'invalid'})
        assert '校验失败' in confirmed(archive(), 409)['detail']
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM fabric_month_archives"))
        assert '缺失' in confirmed(archive(), 409)['detail']
        with engine.begin() as conn:
            conn.execute(text("UPDATE fabric_period_events SET payload_json = '{}' WHERE action = 'LOCK'"))
        assert '未保存' in confirmed(archive(), 404)['detail']
        history = confirmed(client.get(read_url, params=dict(**period, view='history')))['history']
        assert history[0]['has_archive'] is False


def test_simultaneous_locks_keep_one_full_calendar_month_supplier_archive(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    with make_client(monkeypatch) as client:
        from sqlalchemy import text
        from app.db import engine

        login_as(client, 'admin')
        period = dict(**FACTORY, month='2026-07')
        read_url = BASE + '/fabric/month-close'
        for day, supplier, qty in [('29', '供应商甲', '2'), ('30', '供应商乙', '3')]:
            purchase = post(client, payload(client, 'RECEIPT', business_date='2026-07-' + day, quantity=qty,
                                            counterparty=supplier))
            assert purchase['accounting_month'] == '2026-08'
        view = confirmed(client.get(read_url, params=dict(**period, view='supplier', supplier='供应商甲',
                                                         from_date='2026-07-29', to_date='2026-07-29')))
        assert view['supplier']['total'] == 1
        assert view['lock_review']['inbound'] == 0
        start = Barrier(2)

        def submit(request):
            start.wait(timeout=10)
            return client.post(MONTH + '/lock', json=dict(**period, expected_revision=0,
                               review_token=view['lock_review']['token'], request_id=request))

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(submit, [str(uuid4()), str(uuid4())]))
        assert sorted(result.status_code for result in responses) == [200, 409]
        with engine.connect() as conn:
            assert conn.scalar(text('SELECT COUNT(*) FROM fabric_month_archives')) == 1
            assert conn.scalar(text('SELECT COUNT(*) FROM fabric_period_events')) == 1
        download = client.get(read_url + '/archive', params=dict(**period, revision=1))
        assert download.status_code == 200
        with ZipFile(BytesIO(download.content)) as pack:
            name, = [item for item in pack.namelist() if '供应商入库' in item]
            assert '2026-07-01 至 2026-07-31' in name
            sheet = load_workbook(BytesIO(pack.read(name)))['供应商数量明细']
            assert sorted((row[0], row[1], row[2], row[6]) for row in sheet.iter_rows(min_row=2, values_only=True)) == [
                ('2026-07-29', '2026-08', '供应商甲', 2), ('2026-07-30', '2026-08', '供应商乙', 3),
            ]
