"""Direct stock issues must be reviewed before writing either source's progress."""
from uuid import uuid4

from test_material_handover import BASE, FACTORY, client, confirmed, issuer, posting, receipt, workbook
from test_material_handover_dashboard import pending_issues
from test_warehouse_operations import payload, post, workspace


def seed(client):
    _, supplier = issuer(client)
    delivery = confirmed(client, supplier, workbook(rows=[['A', '布料', '60', '码', 'LOT-1']]))
    response = client.post(BASE + '/documents/' + delivery['id'] + '/post',
                           json=posting(delivery, 0, [receipt(amount='60')]))
    assert response.status_code == 200, response.text
    batch, = workspace(client)['stock']
    return batch['id']


def system(client):
    return post(client, payload(client, 'REQUEST', source_no='A45', counterparty='领用车间',
                                item_code='A', item_name='布料', quantity='45'))


def paper(client):
    _, employee = issuer(client, '领用车间', 'REQUESTOR')
    return confirmed(client, employee, workbook(title='领料单 A45 2026-07-18', rows=[
        ['A', '布料', '45', '码', 'LOT-1'], ['A', '布料', '2', '码', 'OTHER']]), source='A45')


def issue(client, batch):
    return payload(client, 'ISSUE', counterparty='领用车间', batch_id=batch, quantity='15')


def review(prompt, source, document_id='', line_id=''):
    return dict(token=prompt['token'], choices=[dict(index=0, source=source, document_id=document_id, line_id=line_id)])


def test_same_number_distinct_sources_one_post_replay_and_correction(client):
    batch = seed(client)
    ordinary, doc = system(client), paper(client)
    body = issue(client, batch)
    prompt = post(client, body, status=409)['detail']
    assert prompt['code'] == 'ISSUE_MATCH_REQUIRED'
    row, = prompt['rows']
    assert {(o['source'], o['document_id'], o['line_id'], o['remaining']) for o in row['options']} == {
        ('REQUEST', ordinary['id'], '', '45'), ('HANDOVER', doc['id'], 'L1', '45')}
    assert workspace(client)['stock'][0]['quantity'] == '60'
    assert workspace(client)['revision'] == body['expected_revision']
    forged = review(prompt, 'HANDOVER', doc['id'], 'L2')
    post(client, dict(body, issue_review=forged), status=409)
    empty = dict(token=prompt['token'], choices=[])
    post(client, dict(body, issue_review=empty), status=422)
    command = dict(body, issue_review=review(prompt, 'HANDOVER', doc['id'], 'L1'))
    saved = post(client, command)
    assert post(client, command) == saved
    post(client, dict(body, issue_review=review(prompt, 'DIRECT')), status=409)
    assert saved['data']['handover_document_id'] == doc['id'] and not saved['data']['original_id']
    assert workspace(client)['stock'][0]['quantity'] == '45'
    url = BASE + '/documents/' + doc['id']
    current = client.get(url, params={'factory_id': FACTORY}).json()
    assert current['revision'] == doc['revision'] + 1 and current['progress']['L1']['remaining'] == '30'
    assert current['movements'][0]['operation_id'] == saved['id'] and len(current['movements']) == 1
    assert pending_issues(client, source='REQUEST')['items'][0]['remaining'] == '45'
    post(client, payload(client, 'CORRECTION', original_id=saved['id'], reason='核对领料单后整笔冲销'))
    assert workspace(client)['stock'][0]['quantity'] == '60'
    assert client.get(url, params={'factory_id': FACTORY}).json()['progress']['L1']['remaining'] == '45'


def test_single_match_requires_choice_and_rechecks_new_paper_without_inventory_change(client):
    batch = seed(client)
    request = system(client)
    body = issue(client, batch)
    prompt = post(client, body, status=409)['detail']
    assert len(prompt['rows'][0]['options']) == 1
    paper(client)
    command = dict(body, issue_review=review(prompt, 'REQUEST', request['id']))
    fresh = post(client, command, status=409)['detail']
    assert fresh['token'] != prompt['token'] and len(fresh['rows'][0]['options']) == 2
    assert workspace(client)['stock'][0]['quantity'] == '60'
    saved = post(client, dict(body, issue_review=review(fresh, 'REQUEST', request['id'])))
    assert saved['data']['original_id'] == request['id']
    assert pending_issues(client, source='REQUEST')['items'][0]['remaining'] == '30'
    separate = issue(client, batch)
    prompt = post(client, separate, status=409)['detail']
    posted = post(client, dict(separate, issue_review=review(prompt, 'DIRECT')))
    assert not posted['data']['original_id'] and not posted['data'].get('handover_document_id')
    assert workspace(client)['stock'][0]['quantity'] == '30'
    assert pending_issues(client, source='REQUEST')['items'][0]['remaining'] == '30'
    post(client, dict(issue(client, batch), counterparty='另一车间'))
    assert workspace(client)['stock'][0]['quantity'] == '15'


def test_sum_all_batches_per_source_before_posting_and_keep_unrelated_quantities_separate(client):
    from test_fabric_stock_issue import BASE as MULTI, balances, command, receipt as lot, request

    a, b = lot(client, '001', '12'), lot(client, '002', '8')
    original = request(client, '7')
    attempt = command(client, a, b)
    first = client.post(MULTI, json=attempt)
    assert first.status_code == 409, first.text
    prompt = first.json()['detail']
    assert [row['index'] for row in prompt['rows']] == [0, 1]
    choices = [dict(index=i, source='REQUEST', document_id=original['id']) for i in (0, 1)]
    attempt.update(issue_review=dict(token=prompt['token'], choices=choices))
    assert client.post(MULTI, json=attempt).status_code == 409
    assert balances(client, a, b) == ['12', '8']
    choices[1] = dict(index=1, source='DIRECT')
    response = client.post(MULTI, json=attempt)
    assert response.status_code == 200, response.text
    assert client.post(MULTI, json=attempt).json() == response.json()
    assert balances(client, a, b) == ['7', '5']
    assert pending_issues(client)['items'][0]['remaining'] == '2'


def test_bulk_respects_per_row_recipient_and_direct_roll_uses_same_source(client):
    from test_fabric_stock_issue import DAY, balances, receipt as lot, request

    a, b = lot(client, '001', '12', roll='R1'), lot(client, '002', '8')
    original = request(client, '10')
    root = '/api/warehouse-operations/fabric/'
    for path, items, party, linked_index, left in [
        ('issues/bulk', [dict(batch_id=a['id'], quantity='1'),
                         dict(batch_id=b['id'], quantity='4', counterparty='QA department')], '其他', 1, '6'),
        ('roll-issues', [dict(batch_id=a['id'], mode='CUT', quantity='6')], 'QA department', 0, '0'),
    ]:
        body = dict(factory_id=FACTORY, request_id=str(uuid4()), expected_revision=workspace(client)['revision'],
                    business_date=DAY, counterparty=party, items=items)
        first = client.post(root + path, json=body)
        assert first.status_code == 409, first.text
        prompt = first.json()['detail']
        assert [row['index'] for row in prompt['rows']] == [linked_index]
        body.update(issue_review=dict(token=prompt['token'], choices=[
            dict(index=linked_index, source='REQUEST', document_id=original['id'])]))
        response = client.post(root + path, json=body)
        assert response.status_code == 200, response.text
        assert client.post(root + path, json=body).json() == response.json()
        pending = pending_issues(client)
        if left == '0':
            assert pending['total'] == 0
        else:
            assert pending['items'][0]['remaining'] == left
    assert balances(client, a, b) == ['5', '4']
