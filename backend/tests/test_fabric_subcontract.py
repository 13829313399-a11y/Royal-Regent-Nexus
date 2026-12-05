from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import select

from test_fabric_master_chase import master
from test_molding_sample_api import login_as
from test_warehouse_operations import payload, post, workspace
from warehouse_location_fixtures import make_client


ROOT = '/api/warehouse-operations/fabric/subcontract'
FACTORY = 'huakang-c'
DAY = '2026-07-18'


def test_subcontract_stock_receipts_and_audited_corrections(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        def view():
            resp = client.get(ROOT, params={'factory_id': FACTORY})
            assert resp.status_code == 200, resp.text
            return resp.json()
        def command(path, data, status=200):
            body = dict(factory_id=FACTORY, expected_revision=view()['revision'], request_id=str(uuid4()), **data)
            response = client.post(ROOT + path, json=body)
            assert response.status_code == status, response.text
            if status == 200:
                assert client.post(ROOT + path, json=body).json() == response.json()
            return response.json()
        raw = post(client, payload(client, 'RECEIPT', quantity='30'))
        product = client.post('/api/fabric-warehouse/master', json=master(code='BIND', name='捆条', data={'category':'ACCESSORY','unit':'条'})).json()
        factory = command('/processors', dict(code='JG1', name='本地测试厂', processes=['捆条', '电绣']))
        catalog = client.get(ROOT + '/processors', params={'factory_id':FACTORY})
        assert catalog.status_code == 200 and catalog.json()['processors'] == [factory]
        assert 'stock' not in catalog.json()
        plan = dict(process='捆条', processor_id=factory['id'], business_date=DAY, due_date=DAY,
                    inputs=[{'id': raw['id'], 'quantity':'30'}], outputs=[{'id':product['id'], 'quantity':'1000'}])
        command('/orders', {**plan, 'process':'电绣'}, 409)
        order = command('/orders', plan)
        assert workspace(client)['stock'][0]['quantity'] == '30'
        path = '/orders/' + order['id'] + '/actions'
        def act(kind, target, qty, status=200, **kwargs):
            return command(path, dict(kind=kind, target_id=target, quantity=qty, voucher=uuid4().hex,
                                      business_date=DAY, **kwargs), status)
        def current():
            return view()['orders'][0]
        act('SOURCE', order['id'], None)
        assert current()['source_no']
        act('SOURCE', order['id'], None, 409)
        act('SEND', raw['id'], '10')
        sent = current()['events'][-1]
        act('SIGN', sent['id'], '11', 409)
        act('SIGN', sent['id'], '10')
        act('VOID', sent['id'], None, 409, reason='有后续签收')
        act('DELIVER', product['id'], '600')
        delivery = current()['events'][-1]
        act('RECEIVE', delivery['id'], '601', 409, location_id='fabric-辅料位')
        act('RECEIVE', delivery['id'], '600', 422, location_id='fabric-A01')
        receive_body = dict(kind='RECEIVE', target_id=delivery['id'], quantity='500', voucher='回仓-1',
                            business_date=DAY, location_id='fabric-辅料位')
        received = command(path, receive_body)
        command(path, receive_body, 409)
        act('RECEIVE', delivery['id'], '100', location_id='fabric-辅料位')
        act('ISSUE', raw['id'], '1', 409, recipient='裁床', destination='裁床')
        response = act('ISSUE', received['stock_id'], '250', recipient='裁床', destination='裁床一组')
        check = current()
        assert [(r['outstanding'],r['undelivered'],r['uncounted'],r['available']) for r in check['outputs']] == [('400','400','0','350')]
        generic = payload(client, 'CORRECTION', original_id=response['stock_id'])
        post(client, generic, status=422)
        act('VOID', check['events'][-1]['id'], None, reason='领用数量录错')
        assert current()['outputs'][0]['available'] == '600'
        relocated = post(client, payload(client, 'TRANSFER', batch_id=received['stock_id'], location='辅料位', quantity='2'), status=422)
        assert relocated['detail']
        # Two clients cannot post two debits against the same observed balance.
        revision = view()['revision']
        def compete(_):
            body = dict(kind='ISSUE', target_id=received['stock_id'], quantity='400', business_date=DAY,
                        recipient='裁床', destination='裁床', voucher=uuid4().hex, factory_id=FACTORY,
                        expected_revision=revision, request_id=str(uuid4()))
            return client.post(ROOT + path, json=body).status_code
        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(compete, range(2))) == [200,409]
        assert current()['outputs'][0]['available'] == '200'
        other = post(client, payload(client, 'ISSUE', batch_id=received['stock_id'], quantity='10', source_no='仓单-12'))
        assert current()['outputs'][0]['available'] == '190'
        assert current()['other_movements'][-1]['voucher'] == '仓单-12'
        returned = post(client, payload(client, 'RETURN', original_id=other['id'], quantity='4',
                                        location_id='fabric-辅料位', source_no='退单-1'))
        assert current()['outputs'][0]['available'] == '194'
        assert returned['id'] in {b['id'] for b in current()['batches']}
        from test_fabric_order_summary import report
        for term in (order['id'].lower(), factory['name'], '委外回仓', current()['source_no']):
            result = report(client, search=term)
            rows = [r for r in result['rows'] if r['subcontract_order_id'] == order['id']]
            assert rows and all(not r['linked'] and r['subcontract_source_no'] == current()['source_no'] for r in rows)
            assert any(r['label'] == '委外回仓' and r['id'] == received['stock_id'] for r in result['details'])
        assert not report(client, search='stock_change')['rows']
        month = client.get('/api/warehouse-operations/fabric/monthly', params={'factory_id':FACTORY,'month':'2026-07'}).json()
        assert {'processor-in:'+factory['id'], 'processor-out:'+factory['id']} <= {p['key'] for p in month['parties']}
        history = client.get('/api/fabric-warehouse/procurement/receipts',
                             params={'factory_id':FACTORY,'unified':'true','channel':'SUBCONTRACT'})
        assert history.status_code == 200, history.text
        assert {r['subcontract_order_id'] for r in history.json()['items']} == {order['id']}
        assert client.get(ROOT, params={'factory_id':'huakang-b'}).status_code in (403,422)
        import importlib
        router = importlib.import_module('app.api.warehouse_operations')
        monkeypatch.setattr(router, 'can', lambda actor, permission, *args: permission == 'fabric_operations:read')
        assert view()['can_operate'] is False
        command('/orders', plan, 403)
        monkeypatch.setattr(router, 'can', lambda actor, permission, *args: permission in {'fabric_warehouse:read','fabric_warehouse:import'})
        assert client.get(ROOT, params={'factory_id':FACTORY}).status_code == 403
        assert client.get(ROOT+'/processors', params={'factory_id':FACTORY}).json()['can_manage']


def test_combined_receipt_is_atomic_idempotent_and_individually_correctable(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')

        def view():
            response = client.get(ROOT, params={'factory_id': FACTORY})
            assert response.status_code == 200, response.text
            return response.json()

        def command(**fields):
            return dict(factory_id=FACTORY, expected_revision=view()['revision'], request_id=str(uuid4()), **fields)

        def submit(path, body, status=200):
            response = client.post(ROOT + path, json=body)
            assert response.status_code == status, response.text
            return response.json()

        material = client.post('/api/fabric-warehouse/master', json=master(
            code='RIBBON', name='捆条', data={'category': 'ACCESSORY', 'unit': '米'}))
        assert material.status_code == 200, material.text
        item_id = material.json()['id']
        processor = submit('/processors', command(code='P1', name='测试厂', processes=['捆条']))
        order = submit('/orders', command(process='捆条', processor_id=processor['id'], business_date=DAY,
            due_date=DAY, inputs=[], outputs=[{'id': item_id, 'quantity': '100'}]))
        path = '/orders/' + order['id'] + '/actions'
        receipt = command(kind='DELIVER_AND_RECEIVE', target_id=item_id, business_date=DAY,
            voucher='送货单-1', quantity='60', received_quantity='55', location_id='fabric-辅料位',
            lot='C01', roll_no='R1')
        before = view()
        from app.db import SessionLocal
        from app.services import fabric_procurement, fabric_subcontract

        def factory_revision():
            with SessionLocal() as db:
                return fabric_procurement.revision(db)

        original_revision = factory_revision()
        for fields, status in [
            ({'received_quantity': None}, 422),
            ({'received_quantity': '0'}, 422),
            ({'received_quantity': '61'}, 409),
            ({'location_id': 'fabric-A01'}, 422),
            ({'quantity': '101'}, 409),
            ({'expected_revision': before['revision'] - 1}, 409),
        ]:
            submit(path, {**receipt, **fields}, status)
            assert view() == before

        # Verify that even a failure after the stock movement was flushed is fully rolled back.
        append_entry = fabric_subcontract.append_entry

        def fail_receipt(db, actor, kind, facts, *args):
            if facts['kind'] == 'RECEIVE':
                assert facts['stock_id']
                raise RuntimeError('receipt journal write failed')
            return append_entry(db, actor, kind, facts, *args)

        with monkeypatch.context() as patch:
            patch.setattr(fabric_subcontract, 'append_entry', fail_receipt)
            with pytest.raises(RuntimeError, match='receipt journal write failed'):
                client.post(ROOT + path, json=receipt)
        assert view() == before
        assert factory_revision() == original_revision

        # Concurrent retries of the same request must see the same committed receipt.
        with ThreadPoolExecutor(2) as pool:
            first, retry = pool.map(lambda _: submit(path, receipt), range(2))
        assert first == retry
        after = view()
        saved = after['orders'][0]
        delivery, received = saved['events']
        assert [(e['kind'], e['quantity'], e['voucher']) for e in saved['events']] == [
            ('DELIVER', '60', '送货单-1'), ('RECEIVE', '55', '送货单-1')]
        assert received['target_id'] == first['target_id'] == delivery['id']
        assert delivery['remaining'] == '5'
        assert {batch['id'] for batch in saved['batches']} == {first['stock_id']}
        assert [(b['lot'], b['roll_no'], b['available']) for b in after['stock']] == [('C01', 'R1', '55')]
        product = saved['outputs'][0]
        assert (product['undelivered'], product['uncounted'], product['available']) == ('40', '5', '55')
        assert after['revision'] == before['revision'] + 3
        assert factory_revision() == original_revision + 1
        submit(path, {**receipt, 'received_quantity': '54'}, 409)
        fresh_id = str(uuid4())
        submit(path, {**receipt, 'request_id': fresh_id, 'expected_revision': after['revision']}, 409)
        assert view() == after

        def correct(event_id, status=200):
            return submit(path, command(kind='VOID', target_id=event_id, voucher=uuid4().hex,
                business_date=DAY, reason='测试更正'), status)

        correct(delivery['id'], 409)
        def close_command(**changes):
            return command(**{**dict(kind='CLOSE', target_id=order['id'], business_date=DAY, reason='双方确认尾数损耗'), **changes})

        submit(path, close_command(), 409)  # Five delivered units still await counting.
        top_up = command(kind='RECEIVE', target_id=delivery['id'], quantity='5',
            location_id='fabric-辅料位', voucher='补点收', business_date=DAY)
        extra = submit(path, top_up)
        # A retry of a receipt submitted before the combined command existed uses this exact hash.
        from app.models.warehouse_operations import WarehouseOperation
        with SessionLocal() as db:
            row = db.scalars(select(WarehouseOperation).where(WarehouseOperation.request_id == top_up['request_id'])).one()
            legacy_body = {**top_up, 'lot': '', 'roll_no': '', 'recipient': '', 'destination': '', 'reason': ''}
            assert row.request_hash == fabric_subcontract.wh.digest([row.kind, order['id'], row.actor_id, legacy_body])
        topped_up = view()['orders'][0]
        assert topped_up['outputs'][0]['uncounted'] == '0'
        assert topped_up['outputs'][0]['available'] == '60'
        assert submit(path, receipt) == first
        correct(received['id'])
        assert view()['orders'][0]['outputs'][0]['available'] == '5'
        correct(delivery['id'], 409)
        correct(next(e['id'] for e in topped_up['events'] if e.get('stock_id') == extra['stock_id']))
        correct(delivery['id'])
        final = view()['orders'][0]
        assert not final['batches']
        assert final['outputs'][0]['undelivered'] == '100'
        assert {(e['kind'], e['voided']) for e in final['events']} == {
            ('RECEIVE', True), ('DELIVER', True), ('VOID', False)}

        batch = submit(path, {**receipt, **command(), 'received_quantity': '60', 'voucher': '更正后送货'})
        submit(path, close_command(reason=''), 422)
        submit(path, close_command(target_id=item_id), 422)
        close = close_command()
        closed = submit(path, close)
        assert submit(path, close) == closed
        closed_order = view()['orders'][0]
        closure = closed_order['closure']
        assert closure['actor'] and closure['business_date'] == DAY and closure['reason'] == close['reason']
        assert closure['shortfalls'] == [dict(output_id=item_id, item_name='捆条', unit='米', quantity='40')]
        assert [closed_order['outputs'][0][k] for k in ('received','available','outstanding','undelivered','closed_shortfall')] == ['60','60','0','0','40']
        submit(path, close_command(), 409)
        submit(path, {**receipt, **command()}, 409)
        correct(next(e['id'] for e in closed_order['events'] if e.get('stock_id') == batch['stock_id']), 409)
        issue = submit(path, command(kind='ISSUE', target_id=batch['stock_id'], quantity='2', business_date=DAY,
                                    voucher='领用', recipient='裁床', destination='裁床一组'))
        issued_order = view()['orders'][0]
        assert issued_order['outputs'][0]['available'] == '58' and issued_order['closure']
        correct(next(e['id'] for e in issued_order['events'] if e.get('stock_id') == issue['stock_id']))
        correct(closure['id'])
        assert view()['orders'][0]['outputs'][0]['undelivered'] == '40'


def test_exception_vouchers_share_stock_limits_and_reverse_in_full(monkeypatch):
    import importlib
    import json
    from decimal import Decimal

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')

        def view():
            response = client.get(ROOT, params={'factory_id': FACTORY})
            assert response.status_code == 200, response.text
            return response.json()

        def save(path, fields, status=200):
            body = dict(factory_id=FACTORY, expected_revision=view()['revision'], request_id=str(uuid4()), **fields)
            response = client.post(ROOT + path, json=body)
            assert response.status_code == status, response.text
            if status == 200:
                retry = client.post(ROOT + path, json=body)
                assert retry.status_code == 200 and retry.json() == response.json()
            return response.json()

        raw = post(client, payload(client, 'RECEIPT', quantity='30'))['id']
        product = client.post('/api/fabric-warehouse/master', json=master(
            code='RW', name='返工卷', data={'category': 'FABRIC', 'unit': '码'})).json()['id']
        processor = save('/processors', dict(code='JG', name='加工厂甲', processes=['贴合']))
        order = save('/orders', dict(process='贴合', processor_id=processor['id'], business_date=DAY, due_date=DAY,
                    inputs=[{'id': raw, 'quantity': '10'}], outputs=[{'id': product, 'quantity': '10'}]))
        path = '/orders/' + order['id'] + '/actions'

        def act(kind, target, qty=None, status=200, date=DAY, **fields):
            body = dict(kind=kind, target_id=target, quantity=qty, business_date=date,
                        voucher='' if kind == 'ADD_INPUT' else uuid4().hex, **fields)
            return save(path, body, status)

        def current():
            return view()['orders'][0]

        def last_id():
            return current()['events'][-1]['id']

        issue = act('SEND', raw, '10')
        sent = last_id()
        act('SIGN', sent, '6')
        act('ADD_INPUT', raw, '2')
        first = last_id()
        act('ADD_INPUT', raw, '3', reason='现场加料')
        extra = last_id()
        act('VOID', first, '1', 422, reason='不能部分撤')
        act('VOID', first, reason='整笔撤销')
        assert current()['inputs'][0]['planned'] == '13'
        act('SEND', raw, '3')
        extra_send = last_id()
        act('VOID', extra, status=409, reason='追加已用')
        post(client, payload(client, 'RETURN', original_id=issue['stock_id'], location_id='fabric-A01', quantity='1'), status=422)
        act('RAW_RETURN', sent, '11', 409, location_id='fabric-A01')
        act('RAW_RETURN', sent, '2', 422, location_id='fabric-辅料位')
        back = act('RAW_RETURN', sent, '2', location_id='fabric-A01')
        returned = last_id()
        state = current()
        line, = state['inputs']
        assert (line['sent'], line['returned'], line['net_sent']) == ('13', '2', '11')
        signed = next(e for e in state['events'] if e['id'] == sent)
        assert (signed['remaining'], signed['returnable']) == ('2', '8')
        assert next(b for b in workspace(client)['stock'] if b['id'] == back['stock_id'])['quantity'] == '2'
        act('SIGN', sent, '3', 409)
        act('SIGN', sent, '2')
        act('VOID', returned, reason='整笔退料录错')
        assert current()['inputs'][0]['net_sent'] == '13'
        act('RAW_RETURN', sent, '2', location_id='fabric-A01')
        returned = last_id()
        act('SEND', raw, '2')
        act('VOID', returned, status=409, reason='额度已再发')

        # A pre-upgrade ordinary RETURN has only the stock voucher and original issue.
        from app.db import SessionLocal
        from app.models.warehouse_operations import WarehouseOperation
        from app.services import warehouse_operations as wh
        schema = importlib.import_module('app.schemas.warehouse_operations')
        old = schema.WarehouseDocumentRequest(**payload(client, 'RETURN', original_id=issue['stock_id'],
            quantity='1', business_date=DAY, location_id='fabric-A01', source_no='旧退料'))
        legacy_body = wh.request_body(old)
        legacy_body.update(location='布料一仓／A01')
        revision = view()['revision']
        with SessionLocal() as db:
            db.add(WarehouseOperation(id='FB-legacy-return', factory_id=FACTORY, warehouse='fabric',
                sequence=revision + 1, request_id=str(old.request_id), request_hash=wh.digest(['fabric','user-admin',legacy_body]),
                kind='RETURN', business_date=DAY, payload_json=json.dumps(legacy_body),
                actor_id='user-admin', actor_name='旧仓管', occurred_at=DAY))
            db.commit()
        legacy = [e for e in current()['events'] if e.get('legacy')]
        assert len(legacy) == 1 and legacy[0]['target_id'] == sent
        assert current()['inputs'][0]['returned'] == '3'
        act('VOID', legacy[0]['id'], reason='历史退料核实')
        assert current()['inputs'][0]['returned'] == '2'

        act('RAW_RETURN', extra_send, '2', date='2026-07-19', location_id='fabric-A01')
        act('VOID', last_id(), date='2026-07-21', reason='核实原料仍在加工厂')
        act('SIGN', extra_send, '3', 409, date='2026-07-20')
        act('SIGN', extra_send, '3', date='2026-07-21')

        received = act('DELIVER_AND_RECEIVE', product, '10', received_quantity='10',
                       location_id='fabric-A01', lot='Q', roll_no='R')
        batch = received['stock_id']
        act('ISSUE', batch, '2', recipient='车间', destination='已用')
        moved = post(client, payload(client, 'TRANSFER', batch_id=batch, quantity='3',
                                     business_date=DAY, location_id='fabric-A02'))['id']
        act('REWORK', moved, '1', 422)
        act('REWORK', moved, '1', reason='退修录错')
        act('VOID', last_id(), reason='整笔退修撤回')
        assert next(b for b in current()['rework_batches'] if b['id'] == moved)['available'] == '3'
        act('REWORK', moved, '3', date='2026-08-01', reason='重做贴合')
        rework = last_id()
        item, = current()['outputs']
        assert [item[k] for k in ('received','delivered','available','reworked','undelivered','uncounted')] == ['7','7','5','3','3','0']
        act('DELIVER', product, '3', 409)  # July could not use the August rework allowance.
        repaired = act('DELIVER_AND_RECEIVE', product, '3', date='2026-08-02', received_quantity='3',
                       location_id='fabric-A01', lot='Q2', roll_no='R2')
        act('VOID', rework, status=409, date='2026-08-02', reason='已重送')
        act('ISSUE', repaired['stock_id'], '1', date='2026-08-02', recipient='车间', destination='返修后再用')
        assert Decimal(current()['outputs'][0]['available']) == 7
        act('CLOSE', order['id'], date='2026-08-02')
        for kind, target in [('ADD_INPUT',raw), ('RAW_RETURN',sent), ('REWORK',batch)]:
            act(kind, target, '1', 409, date='2026-08-02')
        close_id = last_id()
        router = importlib.import_module('app.api.warehouse_operations')
        allowed = {'fabric_operations:read'}
        monkeypatch.setattr(router, 'can', lambda actor, permission, *args: permission in allowed)
        assert not view()['can_operate'] and not view()['can_correct']
        act('VOID', close_id, status=403, date='2026-08-02', reason='只读')
        act('ADD_INPUT', raw, '1', 403)
        allowed.add('fabric_operations:operate')
        assert view()['can_operate'] and not view()['can_correct']
        act('VOID', close_id, status=403, date='2026-08-02', reason='仓管')
