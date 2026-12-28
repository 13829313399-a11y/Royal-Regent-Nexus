"""Factory-scoped live-account intake, using generated Excel and a fresh database."""
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook

from app.services import fabric_cutover_workbook as model
from test_molding_sample_api import login_as
from warehouse_location_fixtures import make_client

BASE = '/api/warehouse-operations/fabric'
CUTOVER = BASE + '/cutover'
FACTORY = {'factory_id': 'huakang-c'}
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def success(response):
    assert response.status_code == 200, response.text
    return response.json()


def sample():
    return [
        (model.UNIT, 'unit-001', dict(code='旧账码', name='码')),
        (model.MATERIAL, 'item-001', dict(code='CUT-RAW', name='甲坯布', category='布料', unit='旧账码')),
        (model.MATERIAL, 'item-002', dict(code='CUT-FINISH', name='甲贴合布', category='布料', unit='旧账码')),
        (model.SUPPLIER, 'supplier-001', dict(code='CUT-SUP', name='演练供方')),
        (model.PROCESSOR, 'processor-001', dict(code='CUT-MILL', name='演练贴合厂', processes='贴合')),
        (model.LOCATION, 'place-001', dict(code='CUT-A01', name='切账实物位', warehouse='演练布料仓', category='布料')),
        (model.OPENING, 'stock-001', dict(code='CUT-RAW', place='CUT-A01', quantity='12', lot='C1', roll='001',
            source_type='采购部采购', usage='本厂用', status='正常', customer='客户甲', release='C-01', voucher='旧入库01', supplier='CUT-SUP',
            price_kind='计价', price='5', currency='CNY')),
        (model.OPENING, 'stock-002', dict(code='CUT-RAW', place='CUT-A01', quantity='2', lot='C1', roll='002',
            source_type='客供物料', usage='发印尼', status='无单', customer='客户甲', voucher='旧客供01',
            price_kind='仅备注', price='5', currency='CNY')),
        (model.IN_TRANSIT, 'purchase-001', dict(code='CUT-RAW', supplier='CUT-SUP', voucher='OLD-PO', line='001',
            source_type='采购部采购', usage='本厂用', quantity='30', ordered='100', received='70', price='5', currency='CNY', expected='2026-11-06', customer='客户甲')),
        (model.IN_TRANSIT, 'purchase-002', dict(code='CUT-RAW', supplier='CUT-SUP', voucher='OLD-LOCAL', line='001',
            source_type='仓内自采', usage='发印尼', quantity='8', price='5', currency='CNY', expected='2026-11-06', customer='客户甲')),
        (model.SUBCONTRACT, 'sub-001', dict(processor='CUT-MILL', process='贴合', voucher='OLD-SUB', send_voucher='OLD-SEND',
            code='CUT-RAW', output='CUT-FINISH', raw='3', quantity='2', uncounted='1', expected='2026-11-06',
            customer='客户甲', release='C-01', price_kind='计价', price='5', currency='CNY')),
        (model.SUBCONTRACT, 'sub-002', dict(processor='CUT-MILL', process='贴合', voucher='OLD-SUB',
            output='CUT-RAW', raw='0', quantity='1', uncounted='0', expected='2026-11-06', customer='客户甲')),
        (model.MATERIAL, 'item-003', dict(code='CUT-NOPRICE', name='甲辅料', category='辅料', unit='旧账码')),
        (model.OPENING, 'stock-003', dict(code='CUT-NOPRICE', place='辅料位', quantity='1',
            source_type='客供物料', usage='本厂用', status='无单', customer='客户甲', voucher='旧客供辅料',
            price_kind='仅备注', price='5', currency='CNY')),
        (model.CHECKLIST, 'review-001', dict(kind='已退待补', voucher='旧退账清01', quantity='0',
            resolution='旧账已清', reference='旧结清01', remark='补回已在旧账核销')),
        (model.CHECKLIST, 'return-001', dict(kind='已退待补', voucher='旧退02', quantity='2',
            resolution='期初承接', reference='旧入库依据02', code='CUT-RAW', supplier='CUT-SUP', customer='客户甲',
            price_kind='计价', price='5', currency='CNY', remark='旧账已扣仓内库存')),
    ]


def workbook(template, rows, extra_manifest=(), *, omitted=()):
    book = load_workbook(BytesIO(template))
    for index, (sheet, identity, values) in enumerate(rows, start=2):
        data = dict(source_id=identity, factory='huakang-c', old_sheet='脱敏旧账', old_row=index) | values
        book[sheet].append([data.get(key, '') for key in model.HEADERS[sheet]])
        if identity not in omitted:
            book[model.MANIFEST].append([identity, sheet])
    for identity, sheet in extra_manifest:
        book[model.MANIFEST].append([identity, sheet])
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def upload(client, action, content, fields, **params):
    return client.post(CUTOVER + '/' + action, data=fields | params, files={'file': ('演练活账.xlsx', content, XLSX)})


def context():
    return FACTORY | dict(cutoff='2026-11-01', source_no='旧账十一月', request_id=str(uuid4()))


def test_cutover_reports_manifest_errors_across_pages_and_never_partially_writes(monkeypatch):
    with make_client(monkeypatch) as client:
        from test_fabric_approvals import login, role
        role('cutover-keeper', 'keeper')
        role('cutover-other-site', 'supervisor', 'huakang-b')
        for account in ('cutover-keeper', 'cutover-other-site'):
            login(client, account)
            assert client.get(CUTOVER + '/template', params=FACTORY).status_code == 403
            assert upload(client, 'preview', b'placeholder', context()).status_code == 403
        login_as(client, 'admin')
        assert client.get(CUTOVER + '/template', params={'factory_id': 'huakang-b'}).status_code == 403
        template = client.get(CUTOVER + '/template', params=FACTORY)
        assert template.status_code == 200
        rows = sample()
        invalid = [
            (model.OPENING, 'bad-fx', rows[6][2] | {'roll': '005', 'currency': 'USD'}),
            (model.OPENING, 'bad-zero', rows[6][2] | {'roll': '003', 'quantity': '0'}),
            (model.OPENING, 'bad-cross', rows[6][2] | {'roll': '004', 'factory': 'huakang-b'}),
            (model.IN_TRANSIT, 'stock-002', rows[8][2] | {'line': '002', 'quantity': '-1'}),
            (model.SUBCONTRACT, 'missing-details', rows[10][2] | {'voucher': ''}),
        ]
        content = workbook(template.content, rows + invalid, [('missing-data', model.IN_TRANSIT)], omitted=('missing-details',))
        fields = context()
        first = success(upload(client, 'preview', content, fields, page=1, size=4))
        all_rows = first['rows'][:]
        for page in range(2, (first['visible_total'] + 3) // 4 + 1):
            view = success(upload(client, 'preview', content, fields, page=page, size=4))
            assert first['token'] == view['token']
            all_rows.extend(view['rows'])
        assert {(entry['sheet'], entry['source_id']) for entry in all_rows if entry['action'] == 'ERROR'} >= {
            (model.OPENING, 'bad-fx'), (model.OPENING, 'bad-zero'), (model.OPENING, 'bad-cross'), (model.OPENING, 'stock-002'),
            (model.IN_TRANSIT, 'stock-002'), (model.SUBCONTRACT, 'missing-details'), (model.MANIFEST, 'missing-data'),
        }
        assert all(entry['row'] > 1 for entry in all_rows if entry['action'] == 'ERROR')
        failed = upload(client, 'apply', content, fields, token=first['token'], confirmations=list(model.CHECK_KINDS))
        assert failed.status_code == 422, failed.text
        assert not success(client.get(CUTOVER, params=FACTORY))['history']
        from test_warehouse_operations import workspace
        assert workspace(client)['stock'] == []
        assert not success(client.get(BASE + '/subcontract', params=FACTORY))['orders']


def test_cutover_atomic_post_replay_and_native_read_paths(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        template = client.get(CUTOVER + '/template', params=FACTORY)
        content = workbook(template.content, sample())
        fields = context()
        preview = success(upload(client, 'preview', content, fields))
        assert preview['error_count'] == 0, preview['rows']
        assert preview['visible_total'] == len(sample())
        assert success(client.get(CUTOVER + '/requests/' + fields['request_id'], params=FACTORY)) == {'id': None}
        args = dict(token=preview['token'], confirmations=list(model.CHECK_KINDS))
        result = success(upload(client, 'apply', content, fields, **args))
        assert success(upload(client, 'apply', content, fields, **args)) == result
        assert success(client.get(CUTOVER + '/requests/' + fields['request_id'], params=FACTORY)) == {'id': result['id']}
        persisted = success(client.get(CUTOVER + '/batches/' + result['id'], params=FACTORY))
        assert {row['source_id'] for row in persisted['rows']} == {row[1] for row in sample()}
        assert all(row['old_sheet'] and int(row['old_row']) >= 2 for row in persisted['rows'])
        assert upload(client, 'apply', content, fields | {'source_no': '另一套账'}, **args).status_code == 409
        from test_warehouse_operations import workspace
        stock = sorted((row for row in workspace(client)['stock'] if row['roll_no']), key=lambda row: row['roll_no'])
        assert [(row['roll_no'], row['quantity'], row['physical_roll'], row['inventory_status']) for row in stock] == [
            ('001', '12', True, 'NORMAL'), ('002', '2', True, 'UNASSIGNED'),
        ]
        assert stock[1]['usage'] == 'INDONESIA' and stock[1]['pricing']['memo_unit_price'] == '5'
        order, = success(client.get(BASE + '/subcontract', params=FACTORY))['orders']
        assert order['customer_name'] == '客户甲'
        assert order['outputs'][0]['undelivered'] == '2'
        assert order['outputs'][0]['uncounted'] == '1'
        assert {row['item_code'] for row in order['outputs']} == {'CUT-RAW', 'CUT-FINISH'}
        other = [batch for batch in workspace(client)['stock'] if batch['item_code'] == 'CUT-NOPRICE']
        assert len(other) == 1 and other[0]['valuation_segments']['priced_quantity'] == '0'
        summary = success(client.get(BASE + '/month-close', params=FACTORY | {'month': '2026-11'}))
        cny, = summary['warehouse']
        assert (cny['opening'], cny['net_inbound'], cny['outbound'], cny['closing']) == ('60.00', '0.00', '0.00', '60.00')
        from test_fabric_procurement import stored
        assert sorted(item['facts']['ordered_quantity'] for item in stored(client)['items']) == ['30', '8']
        from test_fabric_procurement import book, row
        from test_fabric_procurement_tracking import save
        save(client, book([row(订单号='OLD-PO', 采购明细ID='001', 供应商='演练供方', 物料编码='CUT-RAW', 物料名称='甲坯布',
                               订单数量=105, 入库数量=70, 交货明细='')]))
        pending, = stored(client, located_order_no='OLD-PO')['items']
        assert pending['facts']['ordered_quantity'] == '35'
        assert pending['facts']['reported_received_quantity'] == '0'
        assert pending['facts']['cutover_received'] == '70'
        from test_fabric_subcontract_m4 import request as subcontract
        receipt = next(entry for entry in order['events'] if entry['kind'] == 'DELIVER')
        sent = next(entry for entry in order['events'] if entry['kind'] == 'SEND')
        assert sent['returnable'] == '0'
        place, = [row['target'] for row in persisted['rows'] if row['source_id'] == 'place-001']
        no_raw = subcontract(client, '/orders/' + order['id'] + '/actions', kind='RAW_RETURN', target_id=sent['id'],
            business_date='2026-11-04', quantity='1', voucher='在外已消耗的原料不可退', location_id=place, lot='CUT-RAW')
        assert no_raw.status_code == 409 and '可退数量' in no_raw.json()['detail'], no_raw.text
        received = success(subcontract(client, '/orders/' + order['id'] + '/actions',
            kind='RECEIVE', target_id=receipt['id'], business_date='2026-11-04', quantity='1', voucher='切账后实际点收',
            location_id=place, lot='CUT-LAM',
            allocations=[dict(send_id=sent['id'], quantity='1', output_quantity='1')]))
        assert received['attribution']['shares'][0]['amounts'] == {'CNY': '5'}
        from test_warehouse_operations import payload, post
        carry, = [row for row in persisted['rows'] if row['source_id'] == 'return-001']
        replacement = post(client, payload(client, 'SUPPLIER_REPLACEMENT', original_id=carry['target'],
            business_date='2026-11-07', quantity='2', location='CUT-A01', location_id=place, lot='原单实际补回'))
        assert replacement['data']['replacement_valuation']['customer_name'] == '客户甲'
        assert replacement['data']['unit_price'] == '5'
        summary = success(client.get(BASE + '/month-close', params=FACTORY | {'month': '2026-11'}))
        cny, = summary['warehouse']
        assert (cny['opening'], cny['net_inbound'], cny['outbound'], cny['closing']) == ('60.00', '15.00', '0.00', '75.00')
        assert not success(client.get(BASE + '/month-close', params=FACTORY | {'month': '2026-11', 'view': 'pending'}))['pending']['records']
        duplicate = sample()[-1]
        repeated = (duplicate[0], 'return-duplicate', duplicate[2] | {'voucher': carry['target']})
        blocked = success(upload(client, 'preview', workbook(template.content, [repeated]),
                                 context() | {'source_no': '重复承接排查'}))
        assert '不能重复承接' in ' '.join(blocked['rows'][0]['errors'])
        raw_stock = next(row['target'] for row in persisted['rows'] if row['source_id'] == 'stock-001')
        actions = '/orders/' + order['id'] + '/actions'
        from test_fabric_subcontract import legacy_input
        assert subcontract(client, actions, kind='SELECT', target_id=raw_stock,
                           business_date='2026-11-09', quantity='1').status_code == 409
        legacy_input(client, order, raw_stock, '1', '2026-11-09', select_batch=True)
        new_send = success(subcontract(client, actions, kind='SEND', target_id=raw_stock,
            business_date='2026-11-09', quantity='1', voucher='本期实际发料'))
        latest, = success(client.get(BASE + '/subcontract', params=FACTORY))['orders']
        new_send_id, = [event['id'] for event in latest['events'] if event.get('stock_id') == new_send['stock_id']]
        output = order['outputs'][0]['id']
        success(subcontract(client, actions, kind='DELIVER_AND_RECEIVE', target_id=output,
            quantity='2', received_quantity='2', business_date='2026-11-10', voucher='混合成本点收',
            location_id=place, lot='CUT-MIX',
            allocations=[dict(send_id=sent['id'], quantity='1', output_quantity='1'),
                         dict(send_id=new_send_id, quantity='1', output_quantity='1')]))
        settled = success(client.get(BASE + '/month-close', params=FACTORY | {'month': '2026-11'}))
        cny, = settled['warehouse']
        assert (cny['opening'], cny['net_inbound'], cny['outbound'], cny['closing']) == ('60.00', '20.00', '0.00', '80.00')


def test_cutover_raw_return_deduplicates_per_send_and_allows_partial_returns(monkeypatch):
    from test_fabric_subcontract import ROOT
    from test_warehouse_operations import workspace

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        rows = sample()
        original = next(values for _, key, values in rows if key == 'sub-001')
        original['raw_outside'] = '2'
        rows.append((model.SUBCONTRACT, 'sub-003', original | dict(
            send_voucher='OLD-SEND-2', raw='1', raw_outside='1', quantity='0', uncounted='0')))
        sheet = workbook(client.get(CUTOVER + '/template', params=FACTORY).content, rows)
        fields = context()
        preview = success(upload(client, 'preview', sheet, fields))
        success(upload(client, 'apply', sheet, fields, token=preview['token'], confirmations=list(model.CHECK_KINDS)))

        def read():
            return success(client.get(ROOT, params=FACTORY))

        state = read()
        order, = state['orders']
        path = ROOT + '/orders/' + order['id'] + '/actions'
        sends = {e['voucher']: e['id'] for e in order['events'] if e['kind'] == 'SEND'}
        target = sends['OLD-SEND']
        first = dict(**FACTORY, expected_revision=state['revision'], request_id=str(uuid4()),
                     kind='RAW_RETURN', target_id=target, voucher='退料01', quantity='1',
                     business_date='2026-11-04', location_id='fabric-A01', lot='R1')

        def submit(**changes):
            fresh = dict(expected_revision=read()['revision'], request_id=str(uuid4()))
            return client.post(path, json=first | fresh | changes)

        saved = success(client.post(path, json=first))
        assert success(client.post(path, json=first)) == saved
        after = read()
        stock = workspace(client)['stock']
        assert next(b['quantity'] for b in stock if b['id'] == saved['stock_id']) == '1'
        assert next(e['returnable'] for e in after['orders'][0]['events'] if e['id'] == target) == '1'

        for changes in ({}, dict(quantity='0.5', lot='R2', location_id='fabric-A02', business_date='2026-11-05')):
            duplicate = submit(**changes)
            assert duplicate.status_code == 409 and '已登记' in duplicate.json()['detail'], duplicate.text
        assert read()['revision'] == after['revision']
        assert workspace(client)['stock'] == stock

        # A second voucher for the same send and a second send on the same voucher are both valid.
        second = success(submit(voucher='退料02'))
        other = success(submit(target_id=sends['OLD-SEND-2']))
        excess = submit(voucher='退料03')
        assert excess.status_code == 409 and '可退数量' in excess.json()['detail'], excess.text
        final, = read()['orders']
        assert all(e['returnable'] == '0' for e in final['events'] if e['kind'] == 'SEND')
        line = next(row for row in final['inputs'] if row['source_no'] == 'OLD-SEND')
        assert (line['returned'], line['net_sent']) == ('2', '1')
        ids = {r['stock_id'] for r in (saved, second, other)}
        assert [b['quantity'] for b in workspace(client)['stock'] if b['id'] in ids] == ['1', '1', '1']

        event = next(e for e in final['events'] if e.get('stock_id') == saved['stock_id'])
        success(submit(kind='VOID', target_id=event['id'], voucher='更正01', reason='退回批次更正'))
        success(submit(lot='R3'))
        repeated = submit()
        assert repeated.status_code == 409 and '已登记' in repeated.json()['detail'], repeated.text


def test_single_customer_cutover_to_locked_month_with_real_purchasing_and_issue(monkeypatch):
    from decimal import Decimal
    from zipfile import ZipFile

    from test_fabric_approvals import login, role
    from test_fabric_month_close import seed_month_close_sample
    from test_fabric_procurement import stored
    from test_fabric_receiving import receive, request
    from test_fabric_sources import add_source
    from test_fabric_spools import body as spool
    from test_warehouse_operations import payload, post, workspace

    with make_client(monkeypatch) as client:
        role('pilot-keeper', 'keeper')
        role('pilot-lead', 'supervisor')
        login_as(client, 'admin')
        template = client.get(CUTOVER + '/template', params=FACTORY)
        data = workbook(template.content, sample()[:-1])
        fields = context()
        preview = success(upload(client, 'preview', data, fields))
        cutover = success(upload(client, 'apply', data, fields, token=preview['token'],
                                 confirmations=list(model.CHECK_KINDS)))
        assert cutover['totals']['NEW'] >= 10
        native = seed_month_close_sample(client, monkeypatch, single_customer=True)
        local, _ = add_source(client, material_code='M6-CNY', material_name='晴灰色棉布',
            material_category='FABRIC', unit='码', supplier='演练供方', usage='INDONESIA',
            quantity='24', unit_price='5', currency='CNY', expected_date='2026-11-10', document_no='客户甲试跑自采')
        incoming, = stored(client, purchase_id=local['source_id'])['items']
        delivered = success(receive(client, incoming, request(incoming, delivery_quantity='24',
            receipt_date='2026-11-10', delivery_reference='PILOT-LOCAL', unit_price='5', price_unit='码', currency='CNY',
            batches=[dict(quantity='11', location='A01', dye_lot='PILOT-LOCAL', roll_no='001'),
                     dict(quantity='13', location='A01', dye_lot='PILOT-LOCAL', roll_no='002')])))
        assert delivered['amount'] == '120.00'
        requisitions = [post(client, payload(client, 'REQUEST', business_date='2026-11-10',
            item_code='M6-CNY', item_name='晴灰色棉布', quantity='10', counterparty='裁床')) for _ in range(2)]
        login(client, 'pilot-keeper')
        cmd = lambda original, batch: FACTORY | dict(request_id=str(uuid4()), business_date='2026-11-11',
            expected_revision=workspace(client)['revision'], reason='试跑整卷尾差',
            items=[dict(original_id=original['id'], batch_id=batch['id'], mode='WHOLE', quantity=batch['quantity'])])
        first, second = sorted(delivered['batches'], key=lambda batch: batch['roll_no'])
        lower = success(client.post(BASE + '/roll-issues', json=cmd(requisitions[0], first)))
        assert lower['documents'][0]['data']['fabric_over_issue']['percentage'] == '10'
        higher = cmd(requisitions[1], second)
        assert client.post(BASE + '/roll-issues', json=higher).status_code == 409
        pending = success(client.post(BASE + '/roll-issues', json=higher | {'approval_action': 'SUBMIT'}))
        assert pending['documents'] == [] and pending['approval']['status'] == 'PENDING'
        login(client, 'pilot-lead')
        approved = success(client.post(BASE + '/issue-approvals/' + pending['approval']['id'],
                                       json=FACTORY | {'decision': 'APPROVE'}))
        assert len(approved['documents']) == 1
        success(client.post(BASE + '/spools', json=spool(business_date='2026-11-11', quantity=9)))
        success(client.post(BASE + '/spools', json=spool(business_date='2026-11-12', direction='RETURN', quantity=4)))
        assert success(client.get(BASE + '/spools', params=FACTORY))['outstanding'] == 5
        query = FACTORY | {'month': '2026-11'}
        before = success(client.get(BASE + '/month-close', params=query))
        currencies = {row['currency']: row for row in before['warehouse']}
        assert currencies['CNY']['closing'] == '5090.05'
        for row in [*before['summary'], *before['warehouse']]:
            assert Decimal(row['opening']) + Decimal(row['net_inbound']) - Decimal(row['outbound']) + Decimal(row['adjustment']) == Decimal(row['closing'])
        output = client.get(BASE + '/month-close/export', params=query)
        assert output.status_code == 200, output.text
        with ZipFile(BytesIO(output.content)) as pack:
            assert len(pack.namelist()) == 3
            values = [load_workbook(BytesIO(pack.read(name)), data_only=True) for name in pack.namelist()]
        summary_book, = [book for book in values if '客户金额' in book.sheetnames]
        assert any(row[:2] == ('全仓', 'CNY') and row[6] == 5090.05 for row in summary_book['客户金额'].values)
        statuses, = [book for book in values if '库存状态更新' in book.sheetnames]
        assert next(statuses['库存状态更新'].values)[-2:] == ('依据', '原凭证')
        suppliers, = [book for book in values if '供应商数量明细' in book.sheetnames]
        assert any(row[0:2] == ('2026-11-04', '2026-11') and str(row[3]).startswith('换货补回')
                   and row[4] == 'M6-CNY' and row[6] == 4 for row in suppliers['供应商数量明细'].values)
        result = success(client.post(BASE + '/monthly/lock', json=query | dict(
            expected_revision=before['period']['revision'], request_id=str(uuid4()), review_token=before['lock_review']['token'])))
        assert result['locked']
        assert client.post(BASE + '/documents', json=payload(client, 'CORRECTION', original_id=native['issue'],
            business_date='2026-12-01')).status_code == 409
        locked = success(client.get(BASE + '/month-close', params=query))
        assert locked['warehouse'] == before['warehouse'] and locked['period']['locked']
