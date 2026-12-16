"""Stocktake authorization, delegated drafts, variance routing and intervening operations."""
from uuid import uuid4

import pytest

from test_fabric_approvals import role, login, success, decide, board
from test_fabric_inventory_setup import BASE, count, act
from test_molding_sample_api import login_as
from test_warehouse_operations import post, payload, workspace
from warehouse_location_fixtures import make_client


def submit(client, doc, actual, reason='现场核对'):
    body = dict(factory_id='huakang-c', request_id=str(uuid4()), expected_revision=doc['revision'],
                action='POST', confirmed=True, business_date=doc['business_date'],
                lines=[dict(batch_id=line['batch_id'], actual=actual, reason=reason) for line in doc['lines']])
    url = BASE + '/counts/' + doc['id'] + '/submit'
    answer = success(client.post(url, json=body))
    assert success(client.post(url, json=body)) == answer
    return answer


def current(client, doc):
    docs = success(client.get(BASE, params=dict(factory_id='huakang-c')))['counts']
    return next(d for d in docs if d['id'] == doc['id'])


def test_submit_preserves_issues_and_review_never_reposts(monkeypatch):
    with make_client(monkeypatch) as client:
        role('count-a', 'keeper')
        role('count-lead', 'supervisor')
        login_as(client, 'admin')
        key = post(client, payload(client, 'RECEIPT', quantity='100'))['id']
        login(client, 'count-a')
        doc = count(client, [key])
        assert submit(client, doc, '100', '')['status'] == 'APPROVED'
        assert not current(client, doc)['assessment']['has_difference']
        doc = count(client, [key])
        sent = submit(client, doc, '98')
        assert sent['status'] == 'PENDING'  # unpriced
        assert current(client, doc)['status'] == 'PENDING'
        assert act(client, doc, 'SAVE')[0].status_code == 409
        post(client, payload(client, 'ISSUE', batch_id=key, quantity='10', business_date=doc['business_date']))
        login(client, 'count-lead')
        assert board(client, mode='review')['pending'] == 1
        pending = current(client, doc)
        assert pending['lines'][0]['posted_quantity'] == '88'
        assert not pending['stale']
        result = success(decide(client, sent['approval_id']))
        assert result['status'] == 'APPROVED', result
        assert workspace(client)['stock'][0]['quantity'] == '88'
        assert board(client, mode='review')['pending'] == 0
        posted = current(client, doc)
        assert posted['lines'][0]['difference'] == '-2'
        login(client, 'count-a')
        assert act(client, posted, 'REVIEW')[0].status_code == 403
        login(client, 'count-lead')
        assert act(client, posted, 'REVIEW', reason='')[0].status_code == 422
        success(act(client, posted, 'REVIEW', reason='复核实物无误')[0])
        assert current(client, doc)['review']['reason'] == '复核实物无误'
        assert act(client, posted, 'REVIEW')[0].status_code == 409
        assert workspace(client)['stock'][0]['quantity'] == '88'


def test_handover_and_partial_recount(monkeypatch):
    with make_client(monkeypatch) as client:
        role('count-a', 'keeper')
        role('count-b', 'keeper')
        role('other-c', 'keeper', 'huakang-b')
        login_as(client, 'admin')
        keys = [post(client, payload(client, 'RECEIPT', lot=str(x)))['id'] for x in range(2)]
        login(client, 'count-a')
        doc = count(client, keys)
        saved = success(act(client, doc, 'SAVE', actual='8')[0])
        login(client, 'count-b')
        assert act(client, saved, 'SAVE')[0].status_code == 403
        assert act(client, saved, 'HANDOVER', reason='count-b')[0].status_code == 403
        login_as(client, 'admin')
        assert act(client, saved, 'HANDOVER', reason='other-c')[0].status_code == 422
        delegated = success(act(client, saved, 'HANDOVER', reason='count-b')[0])
        login(client, 'count-a')
        assert act(client, delegated, 'SAVE')[0].status_code == 403
        login(client, 'count-b')
        post(client, payload(client, 'ISSUE', batch_id=keys[0], quantity='1'))
        latest = success(act(client, delegated, 'REFRESH', lines=[])[0])
        assert [row['actual'] for row in latest['lines']] == ['', '8']
        assert latest['lines'][1]['reason'] == '核实差异'
        sent = submit(client, latest, '8')
        post(client, payload(client, 'TRANSFER', batch_id=keys[0], quantity='1', location='A02'))
        login_as(client, 'admin')
        assert current(client, doc)['stale']
        assert success(decide(client, sent['approval_id']))['status'] == 'INVALIDATED'
        assert current(client, doc)['status'] == 'DRAFT'


@pytest.mark.parametrize('price,actual,currency,large', [
    ('249.99', '99', 'CNY', False), ('250', '99', 'CNY', True),
    ('1', '95', 'CNY', True), ('1', '95.000001', 'CNY', False), ('1', '99', 'USD', True)])
def test_absolute_amount_and_single_batch_boundary(price, actual, currency, large):
    from app.services.fabric_count_rules import assess
    from decimal import Decimal
    stock = {key: dict(id=key, original_batch_id=key, unit='码', quantity='100',
                       pricing=dict(unit_price=price, price_unit='码', currency=currency)) for key in ('A','B')}
    lines = [dict(batch_id=key, actual=value, reason='已核实', snapshot=stock[key])
             for key, value in [('A', actual), ('B', str(200 - Decimal(actual)))]]
    assert bool(assess(stock, lines)['triggers']) == large

def test_priced_small_variance_posts_without_approval_and_amount_threshold_includes_equality(monkeypatch):
    from test_fabric_customer_inventory import customer_book
    from test_fabric_procurement import book, row, stored
    from test_fabric_procurement_tracking import save
    from test_fabric_receiving import receive, request
    with make_client(monkeypatch) as client:
        role('count-a', 'keeper')
        login_as(client, 'admin')
        save(client, customer_book('甲客户', source_bytes=book([row(采购明细ID='COUNT100', 订单数量=100, 入库数量=0, 交货明细='')])))
        source = stored(client)['items'][0]
        accepted = success(receive(client, source, request(source, delivery_reference='COUNT100',
            receipt_date='2026-07-18', delivery_quantity='100', unit_price='250', price_unit='码', currency='CNY',
            batches=[dict(quantity='100', location='A01', dye_lot='COUNT100', roll_no='01')])))
        key = accepted['batches'][0]['id']
        login(client, 'count-a')
        first = count(client, [key])
        assert submit(client, first, '99')['status'] == 'APPROVED'
        assert current(client, first)['assessment']['amount_cny'] == '250'
        second = count(client, [key])
        result = submit(client, second, '97')
        assert result['status'] == 'PENDING'
        assert current(client, second)['assessment']['amount_cny'] == '500'
        assert workspace(client)['stock'][0]['quantity'] == '99'

def test_return_handover_stale_revision_and_supervisor_threshold(monkeypatch):
    with make_client(monkeypatch) as client:
        role('count-a', 'keeper')
        login_as(client, 'admin')
        key = post(client, payload(client, 'RECEIPT', quantity='100'))['id']
        doc = count(client, [key])
        sent = submit(client, doc, '95')
        assert sent['status'] == 'PENDING'
        assert success(decide(client, sent['approval_id'], 'RETURN', '请复盘'))['status'] == 'RETURNED'
        assert act(client, doc, 'SAVE')[0].status_code == 409
        latest = current(client,doc)
        handed = success(act(client, latest, 'HANDOVER', reason='count-a')[0])
        assert handed['lines'][0]['actual'] == '95'
        assert handed['lines'][0]['reason'] == '现场核对'
        assert handed['return_note'] == '请复盘'
        assert workspace(client)['stock'][0]['quantity'] == '100'

def test_recount_after_return_does_not_apply_an_issue_twice(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        keys = [post(client, payload(client, 'RECEIPT', lot=str(i), quantity='100'))['id'] for i in range(3)]
        doc = count(client, keys)
        sent = submit(client, doc, '95')
        for key in keys[:2]:
            post(client, payload(client, 'ISSUE', batch_id=key, quantity='10', business_date=doc['business_date']))
        assert success(decide(client, sent['approval_id'], 'RETURN', '请复盘'))['status'] == 'RETURNED'
        post(client, payload(client, 'ISSUE', batch_id=keys[2], quantity='10', business_date=doc['business_date']))
        draft = current(client, doc)
        rows = [dict(batch_id=k, actual=a, reason='现场核对') for k, a in zip(keys, ['95', '90', '95'])]
        saved = success(act(client, draft, 'SAVE', lines=rows)[0])
        updated = success(act(client, saved, 'REFRESH', lines=[])[0])
        actuals = {r['batch_id']: r['actual'] for r in updated['lines']}
        assert [actuals[k] for k in keys] == ['85', '', '']
        assert {b['quantity'] for b in workspace(client)['stock']} == {'90'}


def test_two_different_changes(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        ids = [post(client, payload(client,'RECEIPT',lot=str(i),quantity='100'))['id'] for i in range(3)]
        doc = count(client, ids)
        sent = submit(client,doc,'98')
        assert sent['status'] == 'PENDING'
        post(client,payload(client,'ISSUE',batch_id=ids[0],quantity='10',business_date=doc['business_date']))
        post(client,payload(client,'TRANSFER',batch_id=ids[1],quantity='1',location='A02',business_date=doc['business_date']))
        assert success(decide(client,sent['approval_id']))['status']=='INVALIDATED'
        draft=current(client,doc)
        updated=success(act(client,draft,'REFRESH',lines=[])[0])
        rows = {line['batch_id']:line for line in updated['lines']}
        assert [rows[k]['actual'] for k in ids]==['88','','98']
        assert [rows[k]['reason'] for k in ids]==['现场核对','','现场核对']
        assert {row['id']:row['quantity'] for row in workspace(client)['stock']}[ids[0]]=='90'
