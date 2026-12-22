from fabric_paper_fixtures import paper_requirements, restore_pre_fee_order
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from app.core.time import business_today
from test_fabric_inventory_setup import count
from test_fabric_receipt_metadata import PATH as METADATA, command as metadata_command, preview as metadata_preview, roll
from test_fabric_receipt_corrections import BASE as RECEIPTS, preview as reverse_preview
from test_fabric_subcontract_m4 import ROOT as SUBCONTRACT, named_raw_book, request as subcontract_request
from test_fabric_master_chase import master
from test_fabric_procurement import book, row, stored
from test_fabric_procurement_tracking import save
from test_fabric_customer_inventory import customer_book, report
from test_fabric_receiving import receive, request as receipt_request
from test_molding_sample_api import login_as
from test_raw_material_api import create_fixed_position_user, login_fixed_position_user
from test_warehouse_operations import payload, post, workspace
from warehouse_location_fixtures import make_client

BASE = '/api/warehouse-operations/fabric'
FACTORY = 'huakang-c'
PARAMS = dict(factory_id=FACTORY)
BOARD = BASE + '/approvals'


def active_release(number):
    from app.db import SessionLocal
    from app.models.customer_order_ledger import OrderLedgerDispatch, OrderLedgerLine
    with SessionLocal() as db:
        db.add(OrderLedgerLine(id='m5-line', factory_id=FACTORY, customer_code='M5', customer_name='客户乙',
            identity_key='M5-PRODUCTION', reference_no=number, product_no='M5-BR', quantity=100, data={},
            created_at='2026-07-01T12:00:00+08:00', updated_at='2026-07-01T12:00:00+08:00'))
        db.flush()
        db.add(OrderLedgerDispatch(id='m5-dispatch', factory_id=FACTORY, line_id='m5-line', recipient='cutting', version=1,
            snapshot={'customer_release_no': number}, actor='测试裁床', created_at='2026-07-01T12:00:00+08:00'))
        db.commit()


def role(username, level, factory=FACTORY):
    create_fixed_position_user(username, f'position_warehouse_{level}', 'pmc-warehouse', factory)


def login(client, username):
    login_fixed_position_user(client, username)


def success(response):
    assert response.status_code == 200, response.text
    return response.json()


def command(client, reason='已核对原单', **kwargs):
    return dict(**PARAMS, request_id=str(uuid4()), expected_revision=workspace(client)['revision'],
                business_date=business_today(), reason=reason) | kwargs


def propose(client, source, target, body, *, mode='SUBMIT'):
    return client.post(BOARD, json=dict(**PARAMS, source=source, target_id=target, command=body, mode=mode))


def decide(client, approval, decision='APPROVE', reason='', **kwargs):
    return client.post(f'{BOARD}/{approval}/decision', json=dict(**PARAMS, decision=decision, reason=reason), **kwargs)


def board(client, **params):
    return success(client.get(BOARD, params=PARAMS | params))


def test_keep_writes_split_and_resume_original_status_on_two_reviewers(monkeypatch):
    with make_client(monkeypatch) as client:
        role('m5-keeper', 'keeper')
        role('m5-lead', 'supervisor')
        role('m5-other-lead', 'supervisor', 'huakang-b')
        role('m5-cross-manager', 'manager', 'huakang-b')
        create_fixed_position_user('m5-owner', 'position_general_manager', 'general-management', 'group')
        with __import__('app.db', fromlist=['SessionLocal']).SessionLocal() as db:
            from sqlalchemy import select
            from app.models.auth import AuthPermission, AuthRole, AuthRolePermission
            db.add(AuthRole(id='m5-finance-role', code='m5-finance', name='布料财务只读'))
            db.flush()
            for permission in db.scalars(select(AuthPermission).where(AuthPermission.code.in_((
                'fabric_operations:read', 'fabric_warehouse:read')))):
                db.add(AuthRolePermission(id=uuid4().hex, role_id='m5-finance-role', permission_id=permission.id))
            db.commit()
        create_fixed_position_user('m5-finance', 'm5-finance-role', '*', FACTORY)
        login_as(client, 'admin')
        raw = post(client, payload(client, 'RECEIPT', quantity='12', business_date='2026-07-18'))
        location = master(kind='LOCATION', code='M5-SITE', name='演练仓位', data={'warehouse': '布料一仓', 'category': 'FABRIC'})
        lock_body = {**PARAMS, 'month': '2026-10', 'expected_revision': 0, 'request_id': str(uuid4())}
        login(client, 'm5-keeper')
        assert client.post('/api/fabric-warehouse/master', json=location).status_code == 403
        assert client.post(BASE + '/subcontract/processors', json={
            **PARAMS, 'request_id': str(uuid4()), 'expected_revision': workspace(client)['revision'],
            'code': 'M5-KEEPER', 'name': '待主管建档', 'processes': ['捆条']}).status_code == 403
        assert client.post(BASE + '/monthly/lock', json=lock_body).status_code == 403
        assert client.delete(f"{BASE}/documents/{raw['id']}").status_code == 403
        draft = count(client, [raw['id']])
        body = command(client, action='POST', expected_revision=draft['revision'], confirmed=True,
                       lines=[dict(batch_id=raw['id'], actual='10', reason='盘少2码')])
        assert client.post(f"{BASE}/inventory-setup/counts/{draft['id']}", json=body).status_code == 403
        application = success(propose(client, 'COUNT', draft['id'], body))
        approval = application['approval_id']
        assert application == success(propose(client, 'COUNT', draft['id'], body))
        mine = board(client, mode='mine')['items'][0]
        assert mine['category'] == 'STOCKTAKE'
        assert mine['count_summary']['note'] == '现场盘点'
        assert mine['count_summary']['difference'] == '-2'
        assert mine['impact']['dependencies'][0]['reason'] == '盘少2码'
        assert decide(client, approval).status_code == 403
        assert workspace(client)['stock'][0]['quantity'] == '12'
        login(client, 'm5-finance')
        assert workspace(client)['permissions']['operate'] is False
        assert client.get(BASE + '/monthly', params=PARAMS | dict(month='2026-07')).status_code == 200
        assert client.get(BASE + '/monthly/requests/' + lock_body['request_id'], params=PARAMS).status_code == 403
        assert client.delete(f"{BASE}/documents/{raw['id']}").status_code == 403
        assert decide(client, approval).status_code == 403
        assert propose(client, 'COUNT', draft['id'], body).status_code == 403
        for route in ('cutoff', 'lock', 'unlock'):
            control = lock_body.copy()
            if route == 'cutoff':
                control.update(inbound_day=27, outbound_day=28)
            assert client.post(BASE + '/monthly/' + route, json=control).status_code == 403
        assert client.post(BASE + '/documents', json=payload(client, 'CORRECTION', original_id=raw['id'])).status_code == 403
        assert client.post(BASE + '/receipt-metadata', json=metadata_command({'batch_id': raw['id']}, 1,
            customer_name='伪造客户')).status_code == 403
        login(client, 'm5-owner')
        assert not workspace(client)['permissions']['operate']
        assert client.post(BASE + '/monthly/lock', json=lock_body).status_code == 403
        login(client, 'm5-other-lead')
        assert decide(client, approval).status_code == 403
        login(client, 'm5-lead')
        lead_cookie = f"rr_session={client.cookies.get('rr_session')}"
        assert workspace(client)['permissions']['correct'] is True
        stale = client.post(BASE + '/monthly/lock', json=lock_body | {'expected_revision': 1})
        assert stale.status_code == 409
        assert '请刷新后重新核对' in stale.json()['detail']
        assert client.delete(f"{BASE}/documents/{raw['id']}").status_code == 403
        success(client.post('/api/fabric-warehouse/master', json=location))
        assert board(client, mode='review')['pending'] == 1
        login(client, 'm5-cross-manager')
        manager_cookie = f"rr_session={client.cookies.get('rr_session')}"
        assert board(client, mode='review')['pending'] == 1
        start = Barrier(2)

        def attempt(cookie):
            start.wait(timeout=15)
            return decide(client, approval, headers={'Cookie': cookie})

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(attempt, (lead_cookie, manager_cookie)))
        assert sorted(response.status_code for response in results) == [200, 409], [r.text for r in results]
        winning = results.index(next(r for r in results if r.status_code == 200))
        replay = decide(client, approval, headers={'Cookie': (lead_cookie, manager_cookie)[winning]})
        assert success(replay) == success(results[winning])
        snapshot = workspace(client)
        assert snapshot['stock'][0]['quantity'] == '10'
        assert len([record for record in snapshot['documents'] if record['kind'] == 'STOCKTAKE']) == 1


def test_price_and_shared_status_keep_one_balanced_original_currency_transfer(monkeypatch):
    with make_client(monkeypatch) as client:
        role('m5-stockkeeper', 'keeper')
        role('m5-stocklead', 'supervisor')
        login_as(client, 'admin')
        save(client, customer_book('客户乙', source_bytes=book([row(采购明细ID='M5-RAW', 订单数量=12, 入库数量=0, 交货明细='')])))
        source = stored(client)['items'][0]
        accepted = success(receive(client, source, receipt_request(source,
            receipt_date='2026-07-18', delivery_quantity='20', delivery_reference='M5-RAW',
            unit_price='5', price_unit='码', currency='CNY', difference_reason='超到的八码免费',
            batches=[dict(quantity='20', location='A01', dye_lot='M5-01', roll_no='M5-001')])))
        batch = accepted['batches'][0]['id']
        active_release('P001')
        assert success(client.get(f'{BASE}/stock-policy/{batch}', params=PARAMS))['production']['state'] == 'IN_PRODUCTION'
        login(client, 'm5-stockkeeper')
        body = command(client, unit_price='6', currency='CNY')
        ticket = success(propose(client, 'PRICE', batch, body))['approval_id']
        assert propose(client, 'PRICE', batch, body, mode='DIRECT').status_code == 403
        assert Decimal(report(client)['groups'][0]['amount']) == 60
        login(client, 'm5-stocklead')
        assert success(decide(client, ticket))['status'] == 'APPROVED'
        assert Decimal(report(client)['groups'][0]['amount']) == 72
        login(client, 'm5-stockkeeper')
        body = command(client, status='COMMON', reason_code='URGENT_BORROWING')
        assert propose(client, 'STATUS', batch, body).status_code == 422
        body.update(authorizer='业务批准人', authorization_basis='急单借料已核实原放产')
        ticket = success(propose(client, 'STATUS', batch, body))['approval_id']
        assert report(client)['groups'][0]['customer_name'] == '客户乙'
        login(client, 'm5-stocklead')
        denied = client.post(f'{BOARD}/{ticket}/decision', json=dict(**PARAMS, decision='RETURN', reason=''))
        assert denied.status_code == 422
        assert success(decide(client, ticket, 'RETURN', '授权依据需要补齐'))['status'] == 'RETURNED'
        assert report(client)['groups'][0]['customer_name'] == '客户乙'
        login(client, 'm5-stockkeeper')
        body['request_id'] = str(uuid4())
        body['expected_revision'] = workspace(client)['revision']
        ticket = success(propose(client, 'STATUS', batch, body))['approval_id']
        login(client, 'm5-stocklead')
        assert success(decide(client, ticket))['status'] == 'APPROVED'
        after, = report(client)['groups']
        assert (after['customer_name'], Decimal(after['amount'])) == ('共用', 72)
        history = success(client.get(f'{BASE}/stock-policy/{batch}', params=PARAMS))['history'][-1]
        assert history['original_customer'] == '客户乙' and history['original_production_no'] == 'P001'
        assert history['approval_authorizer'] == '业务批准人' and history['approved_by'] == 'm5-stocklead'
        assert history['approval_id'] == ticket
        assert [(x['direction'], x['customer_name'], Decimal(x['amount'])) for x in history['account_entries']] == [
            ('TRANSFER_OUT', '客户乙', 72), ('TRANSFER_IN', '共用', 72)]


def test_original_receipt_issue_metadata_and_carried_approvals_share_one_board(monkeypatch):
    from test_fabric_receipt_corrections import original
    from test_fabric_receipt_history import history

    with make_client(monkeypatch) as client:
        role('board-keeper', 'keeper')
        role('board-lead', 'supervisor')
        login_as(client, 'admin')
        raw = post(client, payload(client, 'RECEIPT', quantity='100', roll_no='ROLL-100'))['id']
        tail = post(client, payload(client, 'RECEIPT', quantity='60', roll_no='ROLL-60'))['id']
        ask = post(client, payload(client, 'REQUEST', quantity='80'))['id']
        issue = post(client, payload(client, 'ISSUE', original_id=ask, batch_id=raw, quantity='30'))['id']
        _, receipt, _, _ = original(client)
        material = success(client.post('/api/fabric-warehouse/master', json=master(
            code='M5-BOARD-LAM', name='演练贴合布', data={'category': 'FABRIC', 'unit': '码'})))
        processor = success(subcontract_request(client, '/processors', code='M5-BOARD', name='演练加工厂', processes=['贴合']))
        order = success(subcontract_request(client, '/orders', process='贴合', processor_id=processor['id'],
            business_date=business_today(), due_date=business_today(), source_no='ENG-APPROVAL', inputs=[], requirements=paper_requirements(client, [dict(id=raw, quantity='10')]),
            outputs=[dict(revision=1, id=material['id'], quantity='10')]))
        order_id = order['id']
        order_path = '/orders/' + order_id + '/actions'
        success(subcontract_request(client, order_path, kind='SEND', target_id=raw, quantity='10',
            voucher='M5发料', business_date=business_today()))

        login(client, 'board-keeper')
        movement = payload(client, 'CORRECTION', original_id=issue, confirmed=True)
        assert client.post(BASE + '/documents', json=movement).status_code == 403
        issue_ticket = success(propose(client, 'MOVEMENT', issue, movement))['approval_id']
        received = receipt['id']
        revision = reverse_preview(client, receipt)['expected_revision']
        reversal = command(client, expected_revision=revision, confirmed=True)
        assert client.post(RECEIPTS + '/receipts/' + received + '/reverse', json=reversal).status_code == 403
        incoming = success(propose(client, 'RECEIPT', received, reversal))['approval_id']
        receipt_batch = receipt['batches'][0]['id']
        target = {'batch_id': receipt_batch}
        meta = metadata_command(target, metadata_preview(client, **target)['revision'],
            customer_name='更正后客户', batches=[roll(receipt_batch, 'M5-更正缸号', 'M5-新卷号')])
        assert client.post(METADATA, json=meta).status_code == 403
        metadata_ticket = success(propose(client, 'METADATA', receipt_batch, meta))['approval_id']
        over = command(client, approval_action='SUBMIT',
            items=[dict(original_id=ask, batch_id=tail, mode='WHOLE', quantity='60')])
        roll_ticket = success(client.post(BASE + '/roll-issues', json=over))['approval']['id']
        loss = success(subcontract_request(client, order_path, kind='CLOSE', target_id=order_id,
            business_date=business_today(), reason='核对未回数量按尾差结案', approval_action='SUBMIT'))['approval']['id']
        assert {row['id']: row['category'] for row in board(client, mode='mine')['items']} == {
            roll_ticket: 'ROLL_ISSUE', issue_ticket: 'CORRECTION', incoming: 'CORRECTION',
            loss: 'SUBCONTRACT_LOSS', metadata_ticket: 'VALUATION'}
        views = {row['id']: row for row in board(client, mode='mine')['items']}
        assert views[roll_ticket]['impact']['requests'][0]['percentage'] == '12.5'
        assert views[loss]['impact']['shortfalls'][0]['quantity'] == '10'
        assert {row['id']: row['quantity'] for row in workspace(client)['stock']}[tail] == '60'

        login(client, 'board-lead')
        assert success(decide(client, roll_ticket))['status'] == 'APPROVED'
        assert success(decide(client, issue_ticket, 'RETURN', '原单复核无误'))['status'] == 'RETURNED'
        assert success(decide(client, incoming, 'RETURN', '原实物数量无误'))['status'] == 'RETURNED'
        assert success(decide(client, metadata_ticket))['status'] == 'APPROVED'
        assert success(decide(client, loss))['status'] == 'APPROVED'
        latest = workspace(client)
        assert {(row['id'], row['quantity']) for row in latest['stock']} >= {(raw, '60'), (tail, '0')}
        receipt_now, = history(client, receipt_id=received)['items']
        assert not receipt_now['reversed'] and receipt_now['batches'][0]['dye_lot'] == 'M5-更正缸号'
        closure = success(client.get(SUBCONTRACT, params=PARAMS))['orders'][0]['closure']
        assert closure['approval_id'] == loss
        approved = board(client, mode='audit')['items']
        assert {item['id'] for item in approved} == {roll_ticket, metadata_ticket, loss}
        assert all(item['target_id'] and item['effect_ids'] for item in approved)

        direct = payload(client, 'CORRECTION', original_id=issue, confirmed=True, business_date=business_today())
        posting = post(client, direct)
        assert post(client, direct) == posting
        audit = next(item for item in board(client, mode='audit')['items'] if item['target_id'] == issue)
        assert audit['direct'] and audit['effect_ids'] == [posting['id']]
        assert next(row for row in workspace(client)['stock'] if row['id'] == raw)['quantity'] == '90'


def test_supplier_replacement_keeps_the_owner_and_price_frozen_at_return(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        save(client, named_raw_book('M5-RETURN'))
        batches = {}
        for src in stored(client)['items']:
            code = src['facts']['material_code']
            row_result = success(receive(client, src, receipt_request(src,
                delivery_reference=code, receipt_date='2026-07-18', delivery_quantity='10',
                unit_price='5', currency='CNY', price_unit='码',
                batches=[dict(quantity='10', location='A01', dye_lot=code, roll_no=code)])))
            batches[code[-1]] = row_result['batches'][0]['id']

        def change(source, batch, **fields):
            return success(propose(client, source, batch, command(client, **fields), mode='DIRECT'))

        def supplier_return(batch):
            return post(client, payload(client, 'SUPPLIER_RETURN', batch_id=batch, original_id=batch,
                quantity='4', business_date=business_today()))['id']

        def replace(return_id):
            return post(client, payload(client, 'SUPPLIER_REPLACEMENT', original_id=return_id, quantity='4',
                lot='补回缸', roll_no=return_id, business_date=business_today()))['id']

        def common(batch):
            return change('STATUS', batch, status='COMMON', reason_code='URGENT_BORROWING',
                authorizer='主管', authorization_basis='业务紧急调拨书')

        first, second = batches['A'], batches['B']
        before_transfer = supplier_return(first)
        common(first)
        assert client.post(BASE + '/documents', json=payload(client, 'CORRECTION', original_id=before_transfer,
            business_date=business_today(), confirmed=True)).status_code == 409
        restored_old = replace(before_transfer)
        change('PRICE', second, unit_price='6', currency='CNY')
        common(second)
        restored_shared = replace(supplier_return(second))
        policy = lambda identifier: success(client.get(f'{BASE}/stock-policy/{identifier}', params=PARAMS))
        original = policy(restored_old)
        continued = policy(restored_shared)
        assert (original['customer_name'], original['valuation'][0]['amount']) == ('客户A', '20.00')
        assert (continued['customer_name'], continued['valuation'][0]['amount']) == ('共用', '24.00')
        assert continued['history'][-1]['original_customer'] == '客户B'
        assert continued['history'][-1]['account_entries'][0]['amount'] == '60.00'
        shared, named = sorted(report(client)['groups'], key=lambda row: row['customer_name'])
        assert (shared['customer_name'], Decimal(shared['amount'])) == ('共用', 90)
        assert (named['customer_name'], Decimal(named['amount'])) == ('客户A', 20)


def test_priced_manual_receipt_cannot_bypass_review_by_linking_purchase(monkeypatch):
    from test_fabric_manual_receipts import manual_body, registered, supplier_record
    from test_material_handover import BASE as HANDOVER, issuer

    with make_client(monkeypatch) as client:
        role('source-keeper', 'keeper')
        role('source-lead', 'supervisor')
        login_as(client, 'admin')
        save(client, book([row(供应商='测试供应商', 物料编码='01-01-00001', 物料名称='测试布料',
            订单数量=6, 入库数量=0, 交货明细='', 采购明细ID='M5-PAID-CAP')]))
        issuer(client)
        rec = registered(client, manual_body(client, supplier_record(client), unit_price='8.505', price_unit='码', currency='CNY',
            batches=[dict(quantity='10', location='A01', location_id='fabric-A01', dye_lot='M5-LINK', roll_no='M5-R1')]))
        original = rec['operation_id']
        url = f'{HANDOVER}/receipts/{original}'
        login(client, 'source-keeper')
        details = success(client.get(url + '/purchase-review', params=PARAMS))
        choice, = details['sources']
        body = dict(**PARAMS, request_id=str(uuid4()), expected_revision=details['expected_revision'],
            operation_ids=details['operation_ids'], purchase_source_id=choice['id'],
            expected_source_revision=choice['revision'], expected_receipt_count=choice['receipt_count'],
            difference_reason='经确认超订四码赠送')
        preview = url + '/purchase-link/preview'
        before = board(client, mode='mine')
        assert success(client.post(preview, json=body))['needs_review'] is True
        assert success(client.get(url + '/purchase-review', params=PARAMS)) == details
        assert board(client, mode='mine') == before
        assert client.post(preview, json=body | {'expected_revision': 999}).status_code == 409
        assert client.post(url + '/purchase-link', json=body).status_code == 403
        assert Decimal(report(client)['groups'][0]['amount']) == Decimal('85.05')
        ticket = success(propose(client, 'PURCHASE_LINK', original, body | {'review_reason': '核对有效计价额度6码'}))['approval_id']
        assert Decimal(report(client)['groups'][0]['amount']) == Decimal('85.05')
        login(client, 'source-lead')
        assert success(decide(client, ticket))['status'] == 'APPROVED'
        assert Decimal(report(client)['groups'][0]['amount']) == Decimal('51.03')


def test_binding_repair_keeps_existing_common_ownership_and_value(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        save(client, customer_book('客户乙', source_bytes=book([row(采购明细ID='M5-BIND', 订单数量=10, 入库数量=0, 交货明细='')])))
        source, = stored(client)['items']
        raw = success(receive(client, source, receipt_request(source, receipt_date='2026-07-18',
            delivery_quantity='10', delivery_reference='M5-BIND-RAW', batches=[
                dict(quantity='10', location='A01', dye_lot='M5-BIND', roll_no='M5-BIND-01')])))['batches'][0]['id']
        material = success(client.post('/api/fabric-warehouse/master', json=master(
            code='M5-BIND-OUTPUT', name='演练捆条成品', data={'category': 'FABRIC', 'unit': '码'})))
        processor = success(subcontract_request(client, '/processors', code='M5-BIND', name='演练捆条厂', processes=['捆条']))
        order = success(subcontract_request(client, '/orders', process='捆条', processor_id=processor['id'],
            business_date=business_today(), due_date=business_today(), source_no='ENG-APPROVAL', inputs=[], requirements=paper_requirements(client, [dict(id=raw, quantity='10')]),
            outputs=[dict(revision=1, id=material['id'], quantity='10')]))
        # Pre-fee binding receipts allowed a manual finished-goods price.
        order = restore_pre_fee_order(order)
        path = '/orders/' + order['id'] + '/actions'

        def action(kind, target_id, quantity, **fields):
            fields.setdefault('voucher', uuid4().hex)
            return subcontract_request(client, path, kind=kind, target_id=target_id, quantity=quantity,
                business_date=business_today(), **fields)

        success(action('SEND', raw, '10', voucher='M5原料发出'))
        def event_id(voucher):
            shown, = success(client.get(SUBCONTRACT, params=PARAMS))['orders']
            return next(row['id'] for row in shown['events'] if row['voucher'] == voucher)

        success(action('DELIVER', material['id'], '10', voucher='M5首回仓'))
        first = success(action('RECEIVE', event_id('M5首回仓'), '10', location_id='fabric-A01', lot='M5首次回仓'))['stock_id']
        success(propose(client, 'PRICE', first, command(client, unit_price='5', currency='CNY'), mode='DIRECT'))
        success(propose(client, 'STATUS', first, command(client, status='COMMON', reason_code='URGENT_BORROWING',
            authorizer='业务主管', authorization_basis='生产批准凭证'), mode='DIRECT'))
        success(action('REWORK', first, '4', voucher='M5退修', reason='返厂重新捆条'))
        success(action('DELIVER', material['id'], '4', voucher='M5回修到货'))
        delivery = event_id('M5回修到货')
        fields = dict(location_id='fabric-A01', lot='M5回修缸')
        no_source = action('RECEIVE', delivery, '4', **fields)
        assert no_source.status_code == 422 and '请选择原退修凭证' in no_source.json()['detail']
        result = success(action('RECEIVE', delivery, '4', rework_id=event_id('M5退修'), **fields))
        batch = success(client.get(f"{BASE}/stock-policy/{result['stock_id']}", params=PARAMS))
        assert (batch['customer_name'], batch['valuation'][0]['amount'], batch['history'][-1]['original_customer']) == (
            '共用', '20.00', '客户乙')
        group, = report(client)['groups']
        assert (group['customer_name'], Decimal(group['units'][0]['quantity']), Decimal(group['amount'])) == ('共用', 10, 50)
