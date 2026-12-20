"""Dashboard counts use confirmed documents and effective stock, including reversals."""
import importlib
from uuid import uuid4

from test_material_handover import client, issuer, confirmed, upload, workbook, posting, receipt, workspace, BASE, FACTORY


def report(client, **params):
    result = client.get(BASE + '/pending-deliveries', params={'factory_id': FACTORY, **params})
    assert result.status_code == 200, result.text
    assert 'no-store' in result.headers['cache-control']
    return result.json()


def test_pending_counts_documents_excluding_drafts_voids_requests_and_completed(client):
    _, headers = issuer(client)
    upload(client, headers, workbook(title='送货单 单号：DRAFT 2026-07-18'))
    first = confirmed(client, headers, workbook(title='送货单 单号：PENDING 2026-07-18'), source='PENDING')
    second = confirmed(client, headers, workbook(rows=[['A','布A',20,'码','A'], ['B','布B',10,'码','B']]), source='PARTIAL')
    result = client.post(BASE + '/documents/' + second['id'] + '/post', json=posting(second, 0, [receipt(amount='5')]))
    assert result.status_code == 200, result.text
    _, request_headers = issuer(client, '领用车间', 'REQUESTOR')
    confirmed(client, request_headers, source='ISSUE')
    voided = confirmed(client, headers, workbook(title='送货单 单号：VOID 2026-07-18'), source='VOID')
    result = client.post(BASE + '/external/documents/' + voided['id'] + '/void', headers=headers, json={
        'request_id': str(uuid4()), 'expected_revision': voided['revision'], 'reason': '取消未送货单据'})
    assert result.status_code == 200, result.text
    done = confirmed(client, headers, workbook(title='送货单 单号：COMPLETE 2026-07-18'), source='COMPLETE')
    result = client.post(BASE + '/documents/' + done['id'] + '/post', json=posting(done, 1, [receipt(amount='40')]))
    assert result.status_code == 200, result.text
    page = report(client, limit=1)
    assert page['total'] == 2 and len(page['items']) == 1
    next_page = report(client, limit=1, offset=1)
    rows = page['items'] + next_page['items']
    assert {row['id'] for row in rows} == {first['id'], second['id']}
    queue = report(client, limit=1, include_queue=True)
    assert [item['id'] for item in queue['items']] == [item['id'] for item in rows]
    assert {item['processing_status'] for item in queue['items']} == {'PENDING', 'PARTIAL'}
    assert all(set(item['data']) == {'kind', 'counterparty', 'source_no', 'document_date'} for item in queue['items'])
    partial = next(row for row in rows if row['id'] == second['id'])
    assert partial['pending_line_count'] == 2 and partial['processing_status'] == 'PARTIAL'
    assert all('lines' not in row['data'] and 'raw_text' not in row and 'code' not in row for row in rows)


def test_complete_reversal_restores_pending_and_keeps_exact_unit_totals(client):
    _, headers = issuer(client)
    first = confirmed(client, headers, workbook(rows=[['A','布料','0.1','码','A']]), source='FIRST')
    result = client.post(BASE + '/documents/' + first['id'] + '/post', json=posting(first, 0, [receipt(amount='0.1')]))
    assert result.status_code == 200, result.text
    original = workspace(client)['documents'][0]['id']
    for index, (value, unit) in enumerate([('0.2', '码'), ('0.3', '米')], 1):
        doc = confirmed(client, headers, workbook(rows=[['A','布料',value,unit,'A']]), source=f'NEXT-{index}')
        result = client.post(BASE + '/documents/' + doc['id'] + '/post', json=posting(doc, index, [receipt(amount=value)]))
        assert result.status_code == 200, result.text
    result = report(client)
    assert result['total'] == 0
    assert {r['unit']: r['quantity'] for r in result['stock_totals']} == {'码': '0.3', '米': '0.3'}
    reversed_result = client.post('/api/warehouse-operations/fabric/documents', json=dict(
        factory_id=FACTORY, request_id=str(uuid4()), expected_revision=3, kind='CORRECTION',
        business_date='2026-07-18', original_id=original, reason='核实实收后纠正'))
    assert reversed_result.status_code == 200, reversed_result.text
    result = report(client)
    assert result['total'] == 1 and result['items'][0]['id'] == first['id']
    assert result['items'][0]['processing_status'] == 'PENDING'
    assert {r['unit']: r['quantity'] for r in result['stock_totals']} == {'码': '0.2', '米': '0.3'}


def test_pending_dashboard_preserves_staff_and_factory_guards(client, monkeypatch):
    assert client.get(BASE + '/pending-deliveries', params={'factory_id': 'huakang-b'}).status_code == 422
    service = importlib.import_module('app.services.material_handover')
    monkeypatch.setattr(service, 'can', lambda *args: False)
    assert client.get(BASE + '/pending-deliveries', params={'factory_id': FACTORY}).status_code == 403
    client.cookies.clear()
    assert client.get(BASE + '/pending-deliveries', params={'factory_id': FACTORY}).status_code == 401


ISSUES = '/api/warehouse-operations/fabric/pending-requests'


def pending_issues(client, **params):
    result = client.get(ISSUES, params={'factory_id': FACTORY, **params})
    assert result.status_code == 200, result.text
    assert 'no-store' in result.headers['cache-control']
    return result.json()


def test_issue_dashboard_keeps_system_requests_and_paper_documents_separate(client, monkeypatch):
    from test_warehouse_operations import payload, post

    ordinary = post(client, payload(client, 'REQUEST', quantity='45', source_no='A45'))
    _, supplier = issuer(client)
    confirmed(client, supplier, source='DELIVERY')
    _, employee = issuer(client, '领用车间', 'REQUESTOR')
    upload(client, employee, workbook(title='领料单 单号：草稿'))
    voided = confirmed(client, employee, source='VOID')
    result = client.post(BASE + '/external/documents/' + voided['id'] + '/void', headers=employee, json={
        'request_id': str(uuid4()), 'expected_revision': voided['revision'], 'reason': '取消领料'})
    assert result.status_code == 200, result.text
    paper = confirmed(client, employee, workbook(rows=[
        ['A', '布A', '45', '码', 'A'], ['B', '布B', '0.25', '米', 'B']]), source='A45')
    more = []
    for source in ('NEXT-0', 'NEXT-1'):
        content = workbook(title=f'领料单 单号：{source} 2026-07-18')
        document = confirmed(client, employee, content, source=source)
        assert upload(client, employee, content)['id'] == document['id']
        more.append(document)
    assert more[0]['id'] != more[1]['id']
    inventory = importlib.import_module('app.services.warehouse_operations')

    def no_stock(*args, **kwargs):
        raise AssertionError('the issue panel must not replay inventory')

    monkeypatch.setattr(inventory, 'projection', no_stock)
    first = pending_issues(client)
    assert (first['total'], first['request_total'], first['handover_total'], first['pages']) == (4, 1, 3, 2)
    last = pending_issues(client, page=99)
    assert last['page'] == 2 and len(last['items']) == 1
    assert {r['id'] for r in first['items'] + last['items']} == {ordinary['id'], paper['id'], *(r['id'] for r in more)}
    queue = pending_issues(client, include_queue=True)
    assert [row['id'] for row in queue['items']] == [row['id'] for row in first['items'] + last['items']]
    assert all(row['processing_status'] == 'PENDING' for row in queue['items'])
    system, = pending_issues(client, source='REQUEST')['items']
    assert system['source'] == 'REQUEST' and system['id'] == ordinary['id']
    documents = pending_issues(client, source='HANDOVER')
    assert documents['total'] == 4 and documents['pages'] == 1
    row = next(r for r in documents['items'] if r['id'] == paper['id'])
    assert (row['source'], row['source_no'], row['pending_line_count']) == ('HANDOVER', 'A45', 2)
    assert row['remaining'] is None and row['unit'] == ''
    assert not {'raw_text', 'code', 'data', 'issuer_id', 'owner_key'} & row.keys()
    assert client.get(ISSUES, params={'factory_id': FACTORY, 'source': 'DELIVERY'}).status_code == 422
    assert client.get(ISSUES, params={'factory_id': 'huakang-b', 'include_queue': True}).status_code == 422
    client.cookies.clear()
    assert client.get(ISSUES, params={'factory_id': FACTORY}).status_code == 401


def test_issue_dashboard_tracks_partial_posting_completion_and_correction_by_original_line(client):
    _, supplier = issuer(client)
    received = confirmed(client, supplier, workbook(rows=[['A', '布料', '60', '码', 'LOT-1']]))
    result = client.post(BASE + '/documents/' + received['id'] + '/post',
                         json=posting(received, 0, [receipt(amount='60')]))
    assert result.status_code == 200, result.text
    batch, = workspace(client)['stock']
    _, employee = issuer(client, '领用车间', 'REQUESTOR')
    doc = confirmed(client, employee, workbook(rows=[['A', '布料', '45', '码', 'LOT-1']]), source='A45')
    url = BASE + '/documents/' + doc['id']
    assert pending_issues(client)['items'][0]['remaining'] == '45'
    for revision, qty, due in [(1, '15', '30'), (2, '30', '0')]:
        command = posting(doc, revision, [dict(line_id='L1', quantity=qty, batch_id=batch['id'])])
        result = client.post(url + '/post', json=command)
        assert result.status_code == 200, result.text
        doc = result.json()
        assert client.post(url + '/post', json=command).json() == doc
        assert doc['progress']['L1']['remaining'] == due
        summary = pending_issues(client)
        if due == '0':
            assert summary['total'] == 0 and not summary['items']
        else:
            row, = summary['items']
            assert (row['id'], row['remaining'], row['unit']) == (doc['id'], due, '码')
    assert workspace(client)['stock'][0]['quantity'] == '15'
    last = next(m for m in doc['movements'] if m['quantity'] == '30')
    corrected = client.post('/api/warehouse-operations/fabric/documents', json=dict(
        factory_id=FACTORY, request_id=str(uuid4()), expected_revision=3, kind='CORRECTION',
        business_date='2026-07-18', original_id=last['operation_id'], reason='核对原领料单后撤销第二笔'))
    assert corrected.status_code == 200, corrected.text
    restored, = pending_issues(client, include_queue=True)['items']
    assert restored['processing_status'] == 'PARTIAL'
    actual = client.get(url, params={'factory_id': FACTORY}).json()['progress']['L1']['remaining']
    assert restored['id'] == doc['id'] and restored['remaining'] == actual == '30'
    assert workspace(client)['stock'][0]['quantity'] == '45'
