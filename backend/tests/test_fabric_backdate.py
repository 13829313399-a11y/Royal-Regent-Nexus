from datetime import timedelta
from decimal import Decimal
from importlib import import_module

from test_fabric_inventory_setup import act, count
from test_fabric_issue_matching import review
from test_fabric_issue_groups import URL, create_request, issue_body, preview, save_group, stock
from test_molding_sample_api import login_as
from test_warehouse_operations import payload, post, quality, workspace
from warehouse_location_fixtures import make_client


def test_historical_batch_and_request_minima_transfer_birth_and_retry(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        def record(kind, day, status=200, **fields):
            return post(client, payload(client, kind, business_date=day, **fields), status=status)

        def direct_issue_error(day, batch_id, amount):
            body = payload(client, 'ISSUE', business_date=day, batch_id=batch_id, quantity=amount)
            prompt = post(client, body, status=409)['detail']
            assert prompt['code'] == 'ISSUE_MATCH_REQUIRED'
            return post(client, dict(body, issue_review=review(prompt, 'DIRECT')), status=409)['detail']

        early, middle, late = '2026-07-18', '2026-07-19', '2026-07-20'
        batch = record('RECEIPT', early)['id']
        request = record('REQUEST', early)['id']
        used = record('ISSUE', middle, batch_id=batch, original_id=request, quantity='8')
        record('CORRECTION', late, original_id=used['id'])
        assert '结余不足' in direct_issue_error(early, batch, '3')
        other = record('RECEIPT', early)['id']
        assert '领料申请剩余额度不足' in record('ISSUE', early, 409, batch_id=other, original_id=request, quantity='3')['detail']
        body = payload(client, 'ISSUE', business_date=early, batch_id=batch, original_id=request, quantity='2')
        saved = post(client, body)
        assert post(client, body) == saved
        moved = record('TRANSFER', late, batch_id=batch, quantity='1', location='A02')
        assert '调入日' in direct_issue_error(early, moved['id'], '1')
        state = next(b for b in workspace(client)['stock'] if b['id'] == batch)
        assert state['last_business_date'] == late and Decimal(state['quantity']) == 7


def test_today_after_zero_count_becomes_closed_tomorrow_but_still_replays(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        service = import_module('app.services.warehouse_operations')
        today = service.business_now()
        day = today.date().isoformat()
        yesterday = (today.date() - timedelta(days=1)).isoformat()
        batch = post(client, payload(client, 'RECEIPT', business_date=yesterday))['id']
        issued = post(client, payload(client, 'ISSUE', batch_id=batch, quantity='1', business_date=yesterday))
        pending = count(client, [batch])
        response, _ = act(client, pending, actual='9', business_date=day)
        assert response.status_code == 200, response.text
        post(client, payload(client, 'CORRECTION', original_id=issued['id'], business_date=day), status=409)
        def issue(business_date):
            return payload(client, 'ISSUE', batch_id=batch, quantity='1', business_date=business_date)
        post(client, issue(yesterday), status=409)
        saved = issue(day)
        accepted = post(client, saved)
        before = workspace(client)
        monkeypatch.setattr(service, 'business_now', lambda: today + timedelta(days=1))
        assert workspace(client) == before and post(client, saved) == accepted
        assert '盘点日' in post(client, issue(day), status=409)['detail']


def test_kit_preview_posts_only_daily_minimum_and_keeps_quality_fence(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        batch = stock(client, 'A', '10')
        used = post(client, payload(client, 'ISSUE', batch_id=batch['id'], quantity='8', business_date='2026-07-19'))
        post(client, payload(client, 'CORRECTION', original_id=used['id'], business_date='2026-07-20'))
        held = stock(client, 'H', '10')
        quality(client, held['id'], state='REJECTED')
        post(client, payload(client, 'ISSUE', batch_id=held['id'], business_date='2026-07-17'), status=409)
        before_transfer = stock(client, 'T', '3')
        post(client, payload(client, 'TRANSFER', batch_id=before_transfer['id'], quantity='3',
                             location='A02', business_date='2026-07-19'))
        counted = stock(client, 'P', '6')
        service = import_module('app.services.fabric_inventory_setup')
        clock = service.business_now().replace(year=2026, month=7, day=18)
        with monkeypatch.context() as day:
            day.setattr(service, 'business_now', lambda: clock)
            draft = count(client, [counted['id']])
            assert act(client, draft, actual='6', business_date='2026-07-18')[0].status_code == 200
        group, _ = save_group(client, [create_request(client, '4'), create_request(client, '4')])
        plan = preview(client, group)
        assert [(b['id'], b['available_quantity']) for b in plan['candidates']] == [(batch['id'], '2')]
        assert [r['quantity'] for r in plan['items']] == ['1', '1']
        too_much = issue_body(plan, items=[{**plan['items'][0], 'quantity': '3'}])
        assert client.post(URL+'/issue', json=too_much).status_code == 409
        body = issue_body(plan)
        posted = client.post(URL+'/issue', json=body)
        assert posted.status_code == 200 and client.post(URL+'/issue', json=body).json() == posted.json()


def test_supplier_quota_across_bins_cannot_spend_a_later_reversal(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        def record(kind, date, status=200, **fields):
            return post(client, payload(client, kind, business_date=date, **fields), status=status)
        root = record('RECEIPT', '2026-07-01')['id']
        child = record('TRANSFER', '2026-07-02', batch_id=root, location='A02', quantity='5')['id']
        service = import_module('app.services.fabric_inventory_setup')
        clock = service.business_now().replace(year=2026, month=7, day=3)
        with monkeypatch.context() as day:
            day.setattr(service, 'business_now', lambda: clock)
            draft = count(client, [child])
            response, _ = act(client, draft, actual='10', business_date='2026-07-03')
            assert response.status_code == 200, response.text
        first = record('SUPPLIER_RETURN', '2026-07-07', batch_id=root, original_id=root, quantity='5')
        record('SUPPLIER_RETURN', '2026-07-07', batch_id=child, original_id=root, quantity='4')
        record('CORRECTION', '2026-07-10', original_id=first['id'])
        rejected = record('SUPPLIER_RETURN', '2026-07-05', 409, batch_id=child, original_id=root, quantity='2')
        assert '原入库行可退量不足' in rejected['detail']
        record('SUPPLIER_RETURN', '2026-07-05', batch_id=child, original_id=root, quantity='1')
