from fabric_paper_fixtures import paper_requirements, restore_pre_fee_order
from collections import defaultdict
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from app.services.fabric_procurement_parser import parse_workbook
from test_fabric_inventory_setup import act, count
from test_fabric_manual_receipts import INTAKE, manual_body, registered, supplier_record
from test_fabric_master_chase import master
from test_fabric_procurement import book, row, stored
from test_fabric_procurement_tracking import save
from test_fabric_receipt_metadata import command, correct, immutable_rows, preview
from test_fabric_receiving import receive, request
from test_fabric_subcontract import ROOT
from test_material_handover import FACTORY, client, confirmed, issuer, receipt, workbook
from test_material_handover_procurement import linked_part, send, source_book
from test_warehouse_operations import payload, post, workspace


REPORT = '/api/warehouse-operations/fabric/customer-inventory'


def customer_book(customer, header='客名', *, source_bytes=None):
    source = load_workbook(BytesIO(source_bytes or book([row(采购明细ID='CUST-01', 入库数量=0, 交货明细='')])))
    sheet = source['未回物料']
    column = sheet.max_column + 1
    sheet.cell(2, column, header)
    for index in range(3, sheet.max_row + 1):
        sheet.cell(index, column, customer)
    output = BytesIO()
    source.save(output)
    return output.getvalue()


@pytest.mark.parametrize('header', ['客户', '客名', '客户名称'])
def test_optional_customer_alias_and_blank_keep_old_identity(header):
    old = parse_workbook('old.xlsx', book([row(采购明细ID='CUST-01', 入库数量=0, 交货明细='')]))['rows'][0]
    blank = parse_workbook('blank.xlsx', customer_book('', header))['rows'][0]
    named = parse_workbook('named.xlsx', customer_book('  001号客户  ', header))['rows'][0]
    assert old['facts'] == blank['facts']
    assert named['facts']['customer_name'] == '001号客户'
    assert named['identity_key'] == old['identity_key']
    assert named['facts']['material_code'] == '000123'


def report(client, **filters):
    response = client.get(REPORT, params=dict(factory_id=FACTORY, **filters))
    assert response.status_code == 200, response.text
    return response.json()


def test_inventory_valuation_history_filters_corrections_and_excel(client):
    supply = book([row(采购明细ID='CUST-01', 入库数量=0, 交货明细=''),
                   row(订单号='CUST-NOPRICE', 采购明细ID='CUST-02', 入库数量=0, 交货明细='', 单价='')])
    save(client, customer_book('甲客户', source_bytes=supply))

    def purchase(number, quantity, *, price=None, currency='CNY', order='CGDD001', **extra):
        source, = stored(client, located_order_no=order)['items']
        pricing = {} if price is None else dict(unit_price=price, price_unit='码', currency=currency)
        body = request(source, delivery_reference=number, delivery_quantity=quantity,
            batches=[dict(quantity=quantity, location='A01', dye_lot=number, roll_no='0001')], **pricing, **extra)
        response = receive(client, source, body)
        assert response.status_code == 200, response.text
        assert receive(client, source, body).json() == response.json()
        return response.json()

    root_receipt = purchase('000700', '12', price='2.50')
    assert root_receipt['customer_name'] == '甲客户'
    root = root_receipt['batches'][0]['id']
    purchase('000701', '5', order='CUST-NOPRICE')
    purchase('000702', '3', price='4', currency='CNY')
    zero = purchase('000703', '2', price='0')
    target = {'receipt_id': zero['id']}
    correct(client, **command(target, preview(client, **target)['revision'], customer_name=''))
    child = post(client, payload(client, 'TRANSFER', batch_id=root, location='A02', quantity='4', business_date='2026-09-18'))['id']
    issue = post(client, payload(client, 'ISSUE', batch_id=child, quantity='2', business_date='2026-09-19'))

    snapshot = immutable_rows()
    quick = {'batch_id': child}
    named = correct(client, **command(quick, preview(client, **quick)['revision'], customer_name='乙客户'))
    assert named['changes'] == [dict(field='customer_name', batch_id=root, before='甲客户', after='乙客户')]
    assert immutable_rows() == snapshot
    returned = post(client, payload(client, 'RETURN', original_id=issue['id'], location='A01', quantity='1', business_date='2026-09-20'))['id']
    assert act(client, count(client, [root]), actual='9')[0].status_code == 200

    _, headers = issuer(client)
    doc = confirmed(client, headers, workbook(
        headers=['物料编码', '物料名称', '数量', '单位', '缸号', '单价', '计价单位', '币种'],
        rows=[['006006', '测试布料', '6', '码', 'LOT-1', '5', '米', 'CNY']]), source='000704')
    send(client, doc, [receipt(amount='6')])
    handover_batch = next(batch for batch in workspace(client)['stock'] if batch['item_code'] == '006006')
    target = {'batch_id': handover_batch['id']}
    correct(client, **command(target, preview(client, **target)['revision'], customer_name='乙客户'))

    before = report(client, through='2026-09-17', search='000123')
    assert before['units'] == [dict(unit='码', quantity='22', unpriced_quantity='5', conversion_quantity='0')]
    prior = report(client, through='2026-09-19', customer='甲客户', currency='CNY')
    assert prior['groups'][0]['amount'] == '37.00'
    latest = report(client)
    groups = {(group['customer_name'], group['currency']): group for group in latest['groups']}
    assert groups['乙客户', 'CNY']['amount'] == '30.00'
    assert groups['乙客户', '']['units'][0]['unpriced_quantity'] == '6'
    assert groups['甲客户', 'CNY']['amount'] == '12.00'
    assert groups['甲客户', '']['amount'] is None
    assert groups['甲客户', '']['units'][0]['unpriced_quantity'] == '5'
    assert groups['', 'CNY']['amount'] == '0.00'
    physical = defaultdict(Decimal)
    for batch in workspace(client)['stock']:
        physical[batch['item_code'], batch['unit']] += Decimal(batch['quantity'])
    summarized = defaultdict(Decimal)
    for group in latest['groups']:
        for item in group['items']:
            summarized[item['item_code'], item['unit']] += Decimal(item['quantity'])
    assert summarized == physical
    split = report(client, customer='乙客户', search='000123', location_key='fabric-A02', currency='CNY')
    assert split['groups'][0]['amount'] == '5.00' and split['batch_count'] == 1
    assert any(batch['id'] == returned and batch['amount'] == '2.50' for batch in groups['乙客户', 'CNY']['items'][0]['batches'])
    assert report(client, customer='')['groups'][0]['customer_name'] == ''

    response = client.get(REPORT, params=dict(factory_id=FACTORY, export=True, version=latest['version']))
    assert response.status_code == 200, response.text
    sheets = load_workbook(BytesIO(response.content))
    batch_rows = {cells[13].value: cells for cells in sheets['在库批次'].iter_rows(min_row=3)}
    assert batch_rows['000700'][2].value == '000123' and batch_rows['000700'][2].data_type == 's'
    assert batch_rows['000700'][13].number_format == '@'
    assert batch_rows['000701'][8].value is None and batch_rows['000701'][6].value == 5
    assert batch_rows['000704'][8].value is None and batch_rows['000704'][6].value == 6
    assert batch_rows['000704'][7].value == 0
    assert batch_rows['000703'][8].value == 0
    assert batch_rows['000703'][0].value == '未注明客户'
    assert sheets['客户物料']['F3'].value.startswith("=SUM('在库批次'!")
    assert any(c[2].data_type == 'f' for c in sheets['客户金额'].iter_rows(min_row=3))
    assert client.get(REPORT, params=dict(factory_id=FACTORY, export=True, search='另一个筛选', version=latest['version'])).status_code == 409


def test_free_replacement_keeps_original_customer_and_value_across_bins_and_months(client):
    save(client, customer_book('蓝衣客户'))
    source = stored(client)['items'][0]
    order = receive(client, source, request(source, receipt_date='2026-10-29',
        delivery_reference='DN-RET', delivery_quantity='20', unit_price='5', currency='CNY', price_unit='码',
        batches=[dict(quantity='20', location='A01', dye_lot='原缸')]))
    assert order.status_code == 200, order.text
    root = order.json()['batches'][0]['id']

    def move(kind, day, quantity='1', **fields):
        return post(client, payload(client, kind, quantity=quantity, business_date=day, **fields))['id']

    west = move('TRANSFER', '2026-10-30', '12', batch_id=root, location='B03')
    free = move('SUPPLIER_RETURN', '2026-10-31', '4', batch_id=root, original_id=root)
    debit = move('SUPPLIER_RETURN', '2026-11-01', '6', batch_id=west, original_id=root,
                 supplier_return_policy='NO_REPLACEMENT')
    first = move('SUPPLIER_REPLACEMENT', '2026-11-02', original_id=free)
    voided = move('SUPPLIER_REPLACEMENT', '2026-11-03', '3', original_id=free)
    move('CORRECTION', '2026-11-04', original_id=voided)
    move('CORRECTION', '2026-11-05', original_id=debit)
    last = move('SUPPLIER_REPLACEMENT', '2026-11-06', '3', original_id=free)

    group, = report(client, through='2026-11-06')['groups']
    assert (group['customer_name'], group['currency'], group['amount']) == ('蓝衣客户', 'CNY', '100.00')
    assert group['units'] == [dict(unit='码', quantity='20', unpriced_quantity='0', conversion_quantity='0')]
    assert not report(client, customer='')['groups']
    batches = {row['id']: row for row in group['items'][0]['batches']}
    for replacement in (first, last):
        row = batches[replacement]
        assert row['original_batch_id'] == replacement
        assert (row['unit_price'], row['source_no'], row['source_document'], row['status']) == ('5', 'DN-RET', order.json()['id'], 'VALUED')
        assert row['price_basis']

    warehouse = '/api/warehouse-operations/fabric'
    months = [client.get(warehouse + '/monthly', params=dict(factory_id=FACTORY, month=month)).json()
              for month in ('2026-10', '2026-11')]
    assert not months[0]['totals']
    assert months[1]['totals'][0]['net_received'] == '20'
    assert all(row['accounting_month'] == '2026-11' for row in months[1]['details'])
    assert all(m['amounts_calculated'] is False for m in months)
    summary = client.get(warehouse + '/order-summary', params=dict(factory_id=FACTORY)).json()
    assert next(row['balance'] for row in summary['rows'] if row['source_line_id'] == source['id']) == '20'
    assert stored(client)['items'][0]['warehouse_received_quantity'] == '20'


def test_new_receipts_read_customer_from_purchase_including_explicit_shared(client):
    save(client, customer_book('采购客户'))
    source = stored(client)['items'][0]
    forged = request(source, customer_name='另一个客户')
    assert receive(client, source, forged).status_code == 422
    batch = {'factory_id': FACTORY, 'request_id': str(uuid4()), 'receipt_date': '2026-09-16', 'delivery_reference': '000905',
             'confirmed': True, 'items': [dict(source_line_id=source['id'], expected_source_revision=source['revision'],
                 expected_receipt_count=0, material_category='FABRIC', delivery_quantity='2', customer_name='批量客户',
                 batches=[dict(quantity='2', location='A01', location_id='fabric-A01', dye_lot='CUST-BATCH')])]}
    response = client.post('/api/fabric-warehouse/procurement/receipts/batch', json=batch)
    assert response.status_code == 422, response.text
    del batch['items'][0]['customer_name']
    response = client.post('/api/fabric-warehouse/procurement/receipts/batch', json=batch)
    assert response.status_code == 200, response.text
    assert response.json()['receipts'][0]['customer_name'] == '采购客户'
    assert client.post('/api/fabric-warehouse/procurement/receipts/batch', json=batch).json() == response.json()

    save(client, customer_book('共用', source_bytes=source_book()))
    _, headers = issuer(client)
    doc = confirmed(client, headers)
    part = linked_part(client, doc, amount='2')
    send(client, doc, [{**part, 'customer_name': '另一个客户'}], status=422)
    send(client, doc, [part])
    assert report(client, customer='共用')['groups'][0]['units'][0]['quantity'] == '2'
    assert report(client, customer='')['groups'] == []


def test_pending_receipt_link_updates_children_but_respects_explicit_correction(client):
    from test_material_handover import BASE
    save(client, customer_book('采购原客名', source_bytes=source_book()))
    issuer(client)
    body = manual_body(client, supplier_record(client))
    assert client.post(INTAKE, json={**body, 'customer_name': '手填客户'}).status_code == 422
    manual = registered(client, body)
    assert manual['customer_name'] == ''
    first, second = [row['id'] for row in manual['batches']]
    child = post(client, payload(client, 'TRANSFER', batch_id=first, location='A02', quantity='1'))['id']
    target = {'batch_id': second}
    correct(client, **command(target, preview(client, **target)['revision'], customer_name='主管已更正'))
    route = BASE + f'/receipts/{first}'
    review = client.get(route + '/purchase-review', params={'factory_id': FACTORY}).json()
    choice, = review['sources']
    linked = client.post(route + '/purchase-link', json=dict(factory_id=FACTORY, request_id=str(uuid4()),
        expected_revision=review['expected_revision'], operation_ids=review['operation_ids'],
        purchase_source_id=choice['id'], expected_source_revision=choice['revision'], expected_receipt_count=choice['receipt_count']))
    assert linked.status_code == 200, linked.text
    stock = {row['id']: row for row in workspace(client)['stock']}
    assert {stock[key]['customer_name'] for key in (first, child)} == {'采购原客名'}
    assert stock[second]['customer_name'] == '主管已更正'
    assert report(client, customer='采购原客名')['batch_count'] == 2
    assert report(client, customer='采购原客名', through=manual['receipt_date'])['batch_count'] == 0
    receipt_target = {'receipt_id': manual['id']}
    assert preview(client, **receipt_target)['customer_name'] == '采购原客名'


def test_unmatched_handover_is_available_for_later_customer_attribution(client):
    from test_material_handover import BASE
    _, headers = issuer(client)
    doc = confirmed(client, headers)
    send(client, doc, [receipt(amount='2')])
    batch, = workspace(client)['stock']
    assert not batch['customer_name']
    save(client, customer_book('后到采购客名', source_bytes=source_book()))
    route = BASE + f"/receipts/{batch['id']}"
    response = client.get(route + '/purchase-review', params={'factory_id': FACTORY})
    assert response.status_code == 200, response.text
    review = response.json()
    choice, = review['sources']
    response = client.post(route + '/purchase-link', json=dict(factory_id=FACTORY, request_id=str(uuid4()),
        expected_revision=review['expected_revision'], operation_ids=review['operation_ids'],
        purchase_source_id=choice['id'], expected_source_revision=choice['revision'], expected_receipt_count=choice['receipt_count']))
    assert response.status_code == 200, response.text
    assert report(client, customer='后到采购客名')['units'][0]['quantity'] == '2'


def test_subcontract_inherits_only_unanimous_nonblank_original_batches(client):
    issuer(client)
    manual = registered(client, manual_body(client, supplier_record(client)))
    a, b = [row['id'] for row in manual['batches']]
    target = {'batch_id': a}
    correct(client, **command(target, preview(client, **target)['revision'], customer_name='委外客户'))

    def sub(path, *, status=200, **body):
        revision = client.get(ROOT, params={'factory_id': FACTORY}).json()['revision']
        result = client.post(ROOT + path, json=dict(factory_id=FACTORY, request_id=str(uuid4()), expected_revision=revision, **body))
        assert result.status_code == status, result.text
        return result.json()

    processor = sub('/processors', code='CUST', name='客户测试加工厂', processes=['捆条'])
    output = client.post('/api/fabric-warehouse/master', json=master(code='000429', name='测试捆条',
        data={'category': 'ACCESSORY', 'unit': '码'})).json()
    day = '2026-09-18'
    base = dict(process='捆条', processor_id=processor['id'], business_date=day, due_date=day, source_no='ENG-CUSTOMER',
                outputs=[{'revision': 1, 'id': output['id'], 'quantity': '4'}])
    sub('/orders', status=422, inputs=[], customer_name='手填', **base)
    posted = []
    for index, ids in enumerate(([a], [a, b], [], [a])):
        order = sub('/orders', inputs=[], requirements=paper_requirements(client, [{'id': key, 'quantity': '1'} for key in (ids or [a])]), **base)
        # Old unallocated receipts inherit only unanimous named owners.
        order = restore_pre_fee_order(order)
        action = f"/orders/{order['id']}/actions"
        if index < 3:
            for key in ids:
                sub(action, kind='SEND', target_id=key, quantity='1', business_date=day, voucher=f'RAW-{index}-{key}')
        receipt_body = dict(kind='DELIVER_AND_RECEIVE', target_id=output['id'], quantity='4', received_quantity='4',
            business_date=day, voucher=f'00090{index}', location_id='fabric-辅料位')
        sub(action, status=422, customer_name='手填', **receipt_body)
        posted.append(sub(action, **receipt_body))
    target = {'batch_id': b}
    correct(client, **command(target, preview(client, **target)['revision'], customer_name='另一个客户'))
    mixed = sub('/orders', inputs=[], requirements=paper_requirements(client, [{'id': key, 'quantity': '1'} for key in (a, b)]), **base)
    mixed = restore_pre_fee_order(mixed)
    mixed_action = f"/orders/{mixed['id']}/actions"
    for key in (a, b):
        sub(mixed_action, kind='SEND', target_id=key, quantity='1', business_date=day, voucher=f'RAW-MIX-{key}')
    posted.append(sub(mixed_action, kind='DELIVER_AND_RECEIVE', target_id=output['id'], quantity='4',
        received_quantity='4', business_date=day, voucher='000910', location_id='fabric-辅料位'))
    stock = {row['id']: row for row in workspace(client)['stock']}
    assert [stock[row['stock_id']]['customer_name'] for row in posted] == ['委外客户', '', '', '', '']
    assert not report(client, customer='委外客户')['groups'][0]['amount']
    post(client, payload(client, 'RECEIPT', 'semi', unit='件', process_state='车缝完成', customer_name=''),
         'semi', status=422)
    assert workspace(client, 'semi')['stock'] == []
