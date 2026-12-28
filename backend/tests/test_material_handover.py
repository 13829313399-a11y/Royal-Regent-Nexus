"""Public document isolation and atomic integration with the existing fabric ledger."""
import copy
import importlib
from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import Workbook
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError
from warehouse_location_fixtures import make_client
from test_molding_sample_api import login_as

BASE = '/api/material-handover'
FACTORY = 'huakang-c'


def workbook(headers=None, rows=None, title='送货单 单号：DOC-001 2026-07-18'):
    book = Workbook(); sheet = book.active
    sheet.append([title])
    sheet.append(headers or ['物料编码', '物料名称', '数量', '单位', '缸号'])
    for row in rows or [['01-01-00001', '测试布料', '40', '码', 'LOT-1']]:
        sheet.append(row)
    out = BytesIO(); book.save(out)
    return out.getvalue()


@pytest.fixture
def client(monkeypatch):
    with make_client(monkeypatch) as instance:
        parser = importlib.import_module('app.services.material_handover_parser')
        files = importlib.import_module('app.services.material_handover_files')
        monkeypatch.setattr(files, 'extract', parser.parse)
        login_as(instance, 'admin')
        yield instance


def issuer(client, name='测试供应商', kind='SUPPLIER'):
    supplier_id=''
    if kind=='SUPPLIER':
        records=client.get('/api/fabric-warehouse/master',params=dict(factory_id=FACTORY,kind='SUPPLIER')).json()['items']
        found=next((row for row in records if row['name']==name),None)
        if not found:
            created=client.post('/api/fabric-warehouse/master',json=dict(factory_id=FACTORY,request_id=str(uuid4()),
                id=None,expected_revision=0,kind='SUPPLIER',code='SUP-'+uuid4().hex,name=name,status='ACTIVE',data={}))
            assert created.status_code==200,created.text
            found=created.json()
        supplier_id=found['id']
    result = client.post(BASE + '/issuers', json=dict(factory_id=FACTORY, name=name, supplier_id=supplier_id,kind=kind, valid_days=30))
    assert result.status_code == 200, result.text
    return result.json(), {'X-Handover-Key': result.json()['token']}


def upload(client, headers, content=None):
    result = client.post(BASE + '/external/documents/upload', headers=headers,
        data={'request_id': str(uuid4())}, files={'file': ('任意送货单.xlsx', content or workbook(), 'application/octet-stream')})
    assert result.status_code == 200, result.text
    return result.json()


def confirmed(client, headers, content=None, source='DOC-001'):
    doc = upload(client, headers, content)
    body = copy.deepcopy(doc['data']); body.update(source_no=source, document_date='2026-07-18')
    result = client.put(BASE + '/external/documents/' + doc['id'], headers=headers,
        json=dict(request_id=str(uuid4()), expected_revision=doc['revision'], data=body))
    assert result.status_code == 200, result.text
    doc = result.json()
    result = client.post(BASE + '/external/documents/' + doc['id'] + '/confirm', headers=headers,
        json=dict(request_id=str(uuid4()), expected_revision=doc['revision'], acknowledge_warnings=True))
    assert result.status_code == 200, result.text
    return result.json()


def workspace(client):
    result = client.get(BASE + '/workspace', params={'factory_id': FACTORY})
    assert result.status_code == 200, result.text
    return result.json()['inventory']


def posting(doc, revision, lines):
    return dict(factory_id=FACTORY, request_id=str(uuid4()), expected_revision=doc['revision'],
        expected_inventory_revision=revision, code_version=doc['code_version'], business_date='2026-07-18', lines=lines)


def receipt(line='L1', amount='15', location='fabric-A01'):
    return dict(line_id=line, quantity=amount, location_id=location, lot='LOT-1')


def test_scan_receiving_checks_zone_and_confirmed_material_category(client):
    from test_fabric_location_zones import zone
    fabric = zone(client, '布料1架', 'FABRIC')
    thread = zone(client, '配线1区', 'THREAD')
    _, headers = issuer(client)
    doc = confirmed(client, headers)
    route = BASE + '/documents/' + doc['id'] + '/post'
    failed = client.post(route, json=posting(doc, 0, [receipt(location=thread['id'])]))
    assert failed.status_code == 422, failed.text
    assert workspace(client)['stock'] == []
    created = client.post('/api/fabric-warehouse/master', json=dict(factory_id=FACTORY, request_id=str(uuid4()),
        kind='MATERIAL', code='01-01-00001', name='测试布料', status='ACTIVE', data={'category':'THREAD','unit':'码'}))
    assert created.status_code == 200, created.text
    failed = client.post(route, json=posting(doc, 0, [receipt(location=fabric['id'])]))
    assert failed.status_code == 422 and '分类' in failed.text
    assert workspace(client)['stock'] == []
    master = created.json()
    corrected = client.post('/api/fabric-warehouse/master', json=dict(factory_id=FACTORY, request_id=str(uuid4()),
        id=master['id'], expected_revision=master['revision'], kind='MATERIAL', code=master['code'], name=master['name'],
        status='ACTIVE', data={'category':'FABRIC','unit':'码'}))
    assert corrected.status_code == 200, corrected.text
    body = posting(doc, 0, [receipt(location=fabric['id'])])
    result = client.post(route, json=body)
    assert result.status_code == 200, result.text
    assert client.post(route, json=body).json() == result.json()
    assert workspace(client)['stock'][0]['location_id'] == fabric['id']


def test_partial_receipts_replay_overflow_and_immutable_evidence(client):
    _, headers = issuer(client)
    doc = confirmed(client, headers)
    assert doc['code'].startswith('MH1:')
    assert workspace(client)['stock'] == []  # confirmation alone never moves inventory
    assert client.get(BASE + '/external/documents/' + doc['id'] + '/qr', headers=headers).content.startswith(b'<?xml')
    assert client.post(BASE + '/scan', json={'factory_id': FACTORY, 'code': doc['code']}).status_code == 200
    body = posting(doc, 0, [receipt()])
    result = client.post(BASE + '/documents/' + doc['id'] + '/post', json=body)
    assert result.status_code == 200, result.text
    first = result.json()
    assert first['progress']['L1'] == {'processed': '15', 'remaining': '25'}
    assert first['processing_status'] == 'PARTIAL'
    assert client.post(BASE + '/documents/' + doc['id'] + '/post', json=body).json() == first
    assert workspace(client)['revision'] == 1
    altered = copy.deepcopy(body); altered['lines'][0]['quantity'] = '16'
    assert client.post(BASE + '/documents/' + doc['id'] + '/post', json=altered).status_code == 409
    overflow = posting(first, 1, [receipt(amount='26')])
    assert client.post(BASE + '/documents/' + doc['id'] + '/post', json=overflow).status_code == 409
    second = client.post(BASE + '/documents/' + doc['id'] + '/post', json=posting(first, 1, [receipt(amount='25')]))
    assert second.status_code == 200, second.text
    assert second.json()['processing_status'] == 'COMPLETE'
    assert sum(float(s['quantity']) for s in workspace(client)['stock']) == 40
    public = client.get(BASE + '/external/documents/' + doc['id'], headers=headers).json()
    internal = client.get(BASE + '/documents/' + doc['id'], params={'factory_id': FACTORY}).json()
    assert len(public['movements']) == len(internal['movements']) == 2
    assert all(m['operation_id'].startswith('FB-') for m in internal['movements'])
    for movement in internal['movements']:
        assert movement['receipt_id'] == movement['operation_id']
        assert movement['receipt_actor_name'] == movement['actor_name']
        assert movement['receipt_occurred_at']
    rescanned = client.post(BASE + '/scan', json={'factory_id': FACTORY, 'code': doc['code']}).json()
    assert rescanned['processing_status'] == 'COMPLETE'
    assert rescanned['movements'] == internal['movements']
    assert client.post(BASE + '/documents/' + doc['id'] + '/post', json=posting(first, 1, [receipt(amount='25')])).status_code == 409
    assert workspace(client)['revision'] == 2
    assert public['movements'] == [
        {k: m[k] for k in ('business_date', 'line_id', 'kind', 'quantity', 'reversed')}
        for m in internal['movements']
    ]
    assert client.put(BASE + '/external/documents/' + doc['id'], headers=headers,
        json=dict(request_id=str(uuid4()), expected_revision=public['revision'], data=public['data'])).status_code == 409
    database = importlib.import_module('app.db')
    with database.SessionLocal() as db:
        for statement in ("DELETE FROM material_handover_sources", "UPDATE material_handover_events SET actor_name='x'"):
            with pytest.raises(DatabaseError):
                db.execute(text(statement))
            db.rollback()


def test_multi_line_rollback_and_issue_matches_real_batch(client):
    _, headers = issuer(client)
    doc = confirmed(client, headers, workbook(rows=[['01-01-00001','测试布料',40,'码','LOT-1'], ['01-01-00002','第二种布',10,'码','LOT-1']]))
    before = workspace(client)
    result = client.post(BASE + '/documents/' + doc['id'] + '/post', json=posting(doc, 0, [receipt(), receipt('L2','5','unknown')]))
    assert result.status_code == 422, result.text
    assert workspace(client)['revision'] == before['revision']
    assert workspace(client)['stock'] == before['stock']
    assert client.get(BASE + '/external/documents/' + doc['id'], headers=headers).json()['revision'] == doc['revision']
    result = client.post(BASE + '/documents/' + doc['id'] + '/post', json=posting(doc, 0, [receipt(amount='40')]))
    assert result.status_code == 200, result.text
    batch = workspace(client)['stock'][0]
    _, request_headers = issuer(client, '测试车间', 'REQUESTOR')
    request = confirmed(client, request_headers, source='ISSUE-001')
    body = posting(request, 1, [dict(line_id='L1', quantity='12', batch_id=batch['id'])])
    result = client.post(BASE + '/documents/' + request['id'] + '/post', json=body)
    assert result.status_code == 200, result.text
    assert result.json()['progress']['L1']['processed'] == '12'
    assert workspace(client)['stock'][0]['quantity'] == '28'
    assert client.post(BASE + '/documents/' + request['id'] + '/post', json=body).json() == result.json()
    request = result.json()
    assert client.post(BASE + '/documents/' + request['id'] + '/post', json=posting(request, 2,
        [dict(line_id='L1', quantity='28.1', batch_id=batch['id'])])).status_code in (409,422)


def test_scan_outbound_uses_the_exact_roll_and_leaves_the_measured_cut_remainder(client):
    _, supplier = issuer(client)
    delivery = confirmed(client, supplier)
    received = client.post(BASE + '/documents/' + delivery['id'] + '/post', json=posting(
        delivery, 0, [{**receipt(amount='40'), 'roll_no': 'R-SCAN-40'}]))
    assert received.status_code == 200, received.text
    batch, = workspace(client)['stock']

    _, requestor = issuer(client, '测试车间', 'REQUESTOR')
    request = confirmed(client, requestor, source='ISSUE-ROLL-SCAN')
    endpoint = BASE + '/documents/' + request['id'] + '/post'
    line = dict(line_id='L1', quantity='12', batch_id=batch['id'], issue_roll_mode='WHOLE')
    rejected = client.post(endpoint, json=posting(request, 1, [line]))
    assert rejected.status_code == 409 and '所选卷结余有变' in rejected.text
    assert workspace(client)['stock'][0]['quantity'] == '40'

    cut = posting(request, 1, [{**line, 'issue_roll_mode': 'CUT'}])
    issued = client.post(endpoint, json=cut)
    assert issued.status_code == 200, issued.text
    assert client.post(endpoint, json=cut).json() == issued.json()
    assert workspace(client)['stock'][0]['quantity'] == '28'
    remainder = posting(issued.json(), 2, [{**line, 'quantity': '28'}]) | {'issue_destination': 'INDONESIA'}
    finished = client.post(endpoint, json=remainder)
    assert finished.status_code == 200, finished.text
    projection = workspace(client)
    issue = next(row for row in projection['documents'] if row['data'].get('issue_destination') == 'INDONESIA')
    assert issue['data']['roll_flow']['original_roll_id'] == batch['id']
    assert issue['data']['roll_flow']['remaining_quantity'] == '0'
    assert projection['stock'][0]['quantity'] == '0'


def test_public_link_isolation_revocation_duplicate_and_void(client):
    person, headers = issuer(client)
    _, other = issuer(client, '其他供应商')
    content = workbook()
    doc = upload(client, headers, content)
    assert upload(client, headers, content)['id'] == doc['id']
    assert client.get(BASE + '/external/documents/' + doc['id'], headers=other).status_code == 404
    assert client.get(BASE + '/external/documents/' + doc['id'] + '/source', headers=other).status_code == 404
    assert client.get(BASE + '/external/documents', headers=other).json()['items'] == []
    assert client.get(BASE + '/workspace', params={'factory_id': 'huakang-d'}).status_code == 422
    response = client.get(BASE + '/external/context', headers=headers)
    assert response.headers['cache-control'] == 'private, no-store'
    assert 'token' not in response.json()
    request = dict(request_id=str(uuid4()), expected_revision=doc['revision'], reason='重复原件')
    assert client.post(BASE + '/external/documents/' + doc['id'] + '/void', headers=headers, json=request).status_code == 200
    assert client.get(BASE + '/external/documents/' + doc['id'] + '/qr', headers=headers).status_code == 409
    assert client.post(BASE + '/issuers/' + person['id'] + '/revoke', json={'factory_id': FACTORY, 'expected_revision': 1}).status_code == 200
    assert client.get(BASE + '/external/documents/' + doc['id'], headers=headers).status_code == 401


def test_supplier_must_complete_and_confirm_its_private_draft_before_warehouse_receiving(client):
    _, headers = issuer(client)
    doc = upload(client, headers)
    body = copy.deepcopy(doc['data'])
    body.update(source_no='', document_date=None)
    body['lines'][0].update(item_code='', quantity='', unit='', material_category='')
    saved = client.put(BASE + '/external/documents/' + doc['id'], headers=headers,
        json=dict(request_id=str(uuid4()), expected_revision=doc['revision'], data=body))
    assert saved.status_code == 200, saved.text
    draft = saved.json()
    assert draft['status'] == 'DRAFT' and not draft['code']
    denied = client.post(BASE + '/external/documents/' + doc['id'] + '/confirm', headers=headers,
        json=dict(request_id=str(uuid4()), expected_revision=draft['revision'], acknowledge_warnings=True))
    assert denied.status_code == 422, denied.text
    for message in ('缺少原单号', '缺少单据日期', '第 1 行', '缺少物料编码', '缺少数量', '缺少单位', '缺少物料分类'):
        assert message in denied.json()['detail']
    assert client.get(BASE + '/external/documents/' + doc['id'] + '/qr', headers=headers).status_code == 409
    params = {'factory_id': FACTORY, 'expected_revision': draft['revision']}
    staff_url = BASE + '/documents/' + doc['id']
    supplier_url = BASE + '/external/documents/' + doc['id']
    assert client.get(supplier_url, headers=headers).json()['data'] == body
    assert client.get(BASE + '/documents', params=params).json()['items'] == []
    for suffix in ('', '/source', '/purchase-sources', '/qr', '/print'):
        assert client.get(staff_url + suffix, params=params).status_code == 404
    complete = copy.deepcopy(body)
    complete.update(source_no='SUPPLIER-COMPLETED', document_date='2026-07-18')
    complete['lines'][0].update(item_code='01-01-00001', quantity='40', unit='码', material_category='FABRIC')
    save_body = dict(request_id=str(uuid4()), expected_revision=draft['revision'], data=complete)
    confirm_body = {**save_body, 'request_id': str(uuid4()), 'acknowledge_warnings': True}
    void_body = dict(request_id=str(uuid4()), expected_revision=draft['revision'], reason='原单填错')
    assert client.put(staff_url, params=params, json=save_body).status_code == 404
    assert client.post(staff_url + '/actions/confirm', params=params, json=confirm_body).status_code == 404
    assert client.post(staff_url + '/actions/void', params=params, json=void_body).status_code == 404
    result = client.post(supplier_url + '/confirm', headers=headers, json=confirm_body)
    assert result.status_code == 200, result.text
    final = result.json()
    assert final['status'] == 'CONFIRMED' and final['code']
    assert final['data'] == complete and final['source_sha256'] == doc['source_sha256']
    assert workspace(client)['stock'] == []
    params['expected_revision'] = final['revision']
    assert client.get(staff_url, params=params).json()['data'] == complete
    assert client.get(staff_url + '/source', params=params).status_code == 200
    assert client.get(staff_url + '/qr', params=params).status_code == 403
    assert client.get(staff_url + '/print', params=params).status_code == 403
    assert client.get(supplier_url + '/qr', headers=headers).status_code == 200
    assert client.put(staff_url, params=params, json={**save_body, 'expected_revision': final['revision']}).status_code == 403
    assert client.post(staff_url + '/actions/confirm', params=params, json=confirm_body).status_code == 403
    assert client.post(staff_url + '/actions/void', params=params,
        json={**void_body, 'expected_revision': final['revision']}).status_code == 403
    scanned = client.post(BASE + '/scan', json={'factory_id': FACTORY, 'code': final['code']})
    assert scanned.status_code == 200 and scanned.json()['id'] == final['id']
    received = client.post(staff_url + '/post', json=posting(final, 0, [receipt(amount='15')]))
    assert received.status_code == 200, received.text
    assert received.json()['data'] == final['data']
    assert received.json()['progress']['L1'] == {'processed': '15', 'remaining': '25'}
    void_body['expected_revision'] = received.json()['revision']
    assert client.post(supplier_url + '/void', headers=headers, json=void_body).status_code == 409


def test_supplier_can_void_unreceived_document_and_reissue_same_number(client):
    _, headers = issuer(client)
    original = confirmed(client, headers)
    url = BASE + '/external/documents/' + original['id']
    variant = workbook(rows=[['01-01-00001', '测试布料', 42, '码', 'LOT-1']], title='送货单 单号：ｄｏｃ－００１ 2026-07-18')
    draft = upload(client, headers, variant)
    draft_url = BASE + '/external/documents/' + draft['id'] + '/confirm'
    draft_data = {**draft['data'], 'source_no': 'ｄｏｃ－００１'}
    confirmation = dict(request_id=str(uuid4()), expected_revision=draft['revision'], acknowledge_warnings=True, data=draft_data)
    blocked = client.post(draft_url, headers=headers, json=confirmation)
    assert blocked.status_code == 409 and '原单号已确认' in blocked.json()['detail']
    assert workspace(client)['stock'] == []
    void_body = dict(request_id=str(uuid4()), expected_revision=original['revision'], reason='数量写错')
    result = client.post(url + '/void', headers=headers, json=void_body)
    assert result.status_code == 200, result.text
    assert result.json()['status'] == 'VOID'
    assert client.get(url + '/qr', headers=headers).status_code == 409
    scanned = client.post(BASE + '/scan', json={'factory_id': FACTORY, 'code': original['code']})
    assert scanned.status_code == 409
    detail = scanned.json()['detail']
    assert detail['code'] == 'DELIVERY_VOID' and detail['document_id'] == original['id']
    assert '数量写错' in detail['message']
    voided = client.get(BASE + '/documents/' + original['id'], params={'factory_id': FACTORY}).json()
    assert voided['status'] == 'VOID' and voided['void_reason'] == '数量写错'
    assert 'void_reason' not in client.get(url, headers=headers).json()
    assert workspace(client)['stock'] == []
    confirmed_replacement = client.post(draft_url, headers=headers, json=confirmation)
    assert confirmed_replacement.status_code == 200, confirmed_replacement.text
    replacement = confirmed_replacement.json()
    assert replacement['code'] != original['code'] and replacement['data']['source_no'] == 'ｄｏｃ－００１'
    assert replacement['data']['lines'][0]['quantity'] == '42'
    warehouse = client.get(BASE + '/documents', params={'factory_id': FACTORY}).json()['items']
    assert {item['id']: item['status'] for item in warehouse} == {original['id']: 'VOID', replacement['id']: 'CONFIRMED'}


def test_confirmation_requires_review_and_fresh_revision(client):
    _, headers = issuer(client)
    doc = upload(client, headers, workbook(headers=['物料编码','物料名称','计划用量','单位'], rows=[['01-01-00001','预算布',40,'码']], title='制单预算用料 单号：PLAN-001 2026-07-18'))
    assert doc['warnings'] and doc['data']['lines'][0]['quantity'] == '40'
    body = copy.deepcopy(doc['data']); body.update(source_no='PLAN-001',document_date='2026-07-18')
    result = client.put(BASE + '/external/documents/' + doc['id'], headers=headers,
        json=dict(request_id=str(uuid4()),expected_revision=doc['revision'],data=body)); assert result.status_code == 200
    updated = result.json()
    invalid=copy.deepcopy(updated['data']);invalid['lines'][0]['quantity']='NaN'
    assert client.put(BASE+'/external/documents/'+doc['id'],headers=headers,
        json=dict(request_id=str(uuid4()),expected_revision=updated['revision'],data=invalid)).status_code == 422
    assert client.post(BASE + '/external/documents/' + doc['id'] + '/confirm', headers=headers,
        json=dict(request_id=str(uuid4()),expected_revision=doc['revision'],acknowledge_warnings=True)).status_code == 409
    assert client.post(BASE + '/external/documents/' + doc['id'] + '/confirm', headers=headers,
        json=dict(request_id=str(uuid4()),expected_revision=updated['revision'])).status_code == 422
    assert workspace(client)['stock'] == []


def test_layout_mapping_retains_repeated_rows_and_leading_zeroes():
    parser = importlib.import_module('app.services.material_handover_parser')
    data = parser.parse('不同布局.xlsx', workbook(headers=['备注','合计数量','布料名称-色号','额外信息','单位'],
        rows=[['缸1', '2000Y','01-01-10-00002 58寸黑布','unused',''], ['缸2','152Y','01-01-10-00002 58寸黑布','unused','']]))
    lines = data['data']['lines']
    assert len(lines) == 2
    assert [line['quantity'] for line in lines] == ['2000','152']
    assert all(line['unit'] == '码' and line['item_code'] == '01-01-10-00002' for line in lines)
    assert data['evidence']['L1']['quantity']['source']['cell']


def test_access_revalidated_after_recognition_and_public_cannot_post(client, monkeypatch):
    person, headers = issuer(client)
    parser = importlib.import_module('app.services.material_handover_parser')
    files = importlib.import_module('app.services.material_handover_files')
    database = importlib.import_module('app.db')
    def revoke_during_extract(name, content):
        value = parser.parse(name,content)
        with database.SessionLocal() as db:
            db.execute(text('UPDATE material_handover_issuers SET active=0 WHERE id=:id'),{'id':person['id']}); db.commit()
        return value
    monkeypatch.setattr(files,'extract',revoke_during_extract)
    result = client.post(BASE + '/external/documents/upload', headers=headers,
        data={'request_id':str(uuid4())}, files={'file':('单据.xlsx',workbook())})
    assert result.status_code == 401
    with database.SessionLocal() as db:
        assert db.scalar(text('SELECT count(*) FROM material_handover_documents')) == 0
    client.cookies.clear()
    assert client.get(BASE + '/workspace',params={'factory_id':FACTORY},headers=headers).status_code == 401
    assert client.post(BASE + '/scan',json={'factory_id':FACTORY,'code':'MH1:any:1'},headers=headers).status_code == 401


def test_concurrent_scans_can_only_post_once_and_reversal_restores_progress(client):
    from concurrent.futures import ThreadPoolExecutor
    _,headers=issuer(client); doc=confirmed(client,headers)
    body1=posting(doc,0,[receipt(amount='30')]);body2=copy.deepcopy(body1);body2['request_id']=str(uuid4())
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda body:client.post(BASE+'/documents/'+doc['id']+'/post',json=body),[body1,body2]))
    assert sorted(r.status_code for r in results)==[200,409]
    view=workspace(client)
    assert view['revision']==1 and view['stock'][0]['quantity']=='30'
    original=view['documents'][0]['id']
    result=client.post('/api/warehouse-operations/fabric/documents',json=dict(factory_id=FACTORY,request_id=str(uuid4()),
        expected_revision=1,kind='CORRECTION',business_date='2026-07-18',original_id=original,reason='实收数量录错，核对原件后全额冲回'))
    assert result.status_code==200,result.text
    updated=client.get(BASE+'/external/documents/'+doc['id'],headers=headers).json()
    assert updated['progress']['L1']=={'processed':'0','remaining':'40'}
    assert updated['movements'][0]['reversed'] is True
