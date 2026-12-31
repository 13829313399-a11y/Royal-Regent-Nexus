"""Workspace projections on isolated synthetic SQLite; never original stores."""
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from test_cutting_ops import client, BASE, user, create, command
from test_cutting_orders import amend, batch, flow, post, submitted
from test_cutting_planning import planned, resource, task, save, publish
from test_cutting_materials import bridge
from test_cutting_usage import custody, consume, write
from test_cutting_reporting import production, send, ok
from test_cutting_settlement import fees, price as fee_price, save as fee_save, decision, accountant
from test_cutting_payments import paid_setup, save as payment_save, decision as payment_decision, reviewer
from app.models.cutting_material_usage import CuttingMaterialEvent
from app.models.warehouse_operations import WarehouseOperation
from app.services.cutting_workspace import material_order_requests, order_balances, stock_inventory


def get(p, path, **params):
    response = p.get(BASE+'/workspace/'+path, params={'factory_id':'huakang-c', **params})
    assert response.status_code == 200, response.text
    return response.json()


def test_ledger_status_progress_and_corrections(production):
    p = production
    params = dict(factory_id='huakang-c')
    def ledger(status='all', **kwargs):
        return ok(p.get(BASE+'/orders', params=dict(params, report_status=status, **kwargs)))
    def changes(**kwargs):
        return p.get(BASE+'/orders/line-1/reports', params=dict(params, corrections_only=True, **kwargs))
    assert ledger()['report_counts'] == dict(all=1, reported=0, unreported=1)
    assert ledger('reported')['total'] == 0
    doc = 'ledger-report-01'
    ok(send(p, 'save', document_id=doc, sets=7))
    assert ledger('unreported')['total'] == 1
    ok(send(p, document_id=doc, sets=0))
    assert ledger('reported')['data'][0]['production'] == dict(reported=True, completed=0, handed=0)
    assert ledger('unreported')['total'] == 0
    assert ledger(q='nothing')['report_counts'] == dict(all=0, reported=0, unreported=0)
    assert ledger(page=2)['data'] == []
    assert ok(changes())['total'] == 0
    ok(send(p, 'save', document_id=doc, sets=5))
    ok(send(p, document_id=doc, sets=8))
    assert ledger('reported')['data'][0]['production']['completed'] == 8
    history = ok(changes())
    assert history['total'] == 1
    change = history['data'][0]
    assert change['original']['sets'] == 0 and change['event']['data']['entry']['sets'] == 8
    assert changes(expected_version=1).status_code == 409
    ok(send(p, 'void', document_id=doc))
    assert ledger()['report_counts'] == dict(all=1, reported=0, unreported=1)
    assert ok(changes())['data'][0]['voided']
    ok(send(p, sets=10))
    ok(send(p, kind='handover', sets=4))
    assert ledger()['data'][0]['production'] == dict(reported=True, completed=10, handed=4)


def test_ledger_moves_orders_only_after_full_production_and_handover(production):
    p = production

    def ledger(status, **params):
        return ok(p.get(BASE+'/orders', params=dict(factory_id='huakang-c', report_status=status, **params)))

    assert ledger('unfinished')['ledger_counts'] == dict(
        unfinished=1, unreported=1, in_progress=0, awaiting_handover=0, completed=0)
    daily, handover = 'ledger-daily-123', 'ledger-handover-123'
    ok(send(p, document_id=daily, sets=20))
    ok(send(p, document_id=handover, kind='handover', sets=20))
    assert ledger('in_progress')['total'] == 1
    assert ledger('completed')['total'] == 0
    ok(send(p, document_id=daily, sets=50))
    assert ledger('awaiting_handover')['total'] == 1
    ok(send(p, 'save', document_id=handover, kind='handover', sets=50))
    assert ledger('completed')['total'] == 0
    ok(send(p, document_id=handover, kind='handover', sets=50))
    assert ledger('unfinished')['total'] == 0
    assert ledger('completed', q='00012')['data'][0]['production'] == dict(reported=True, completed=50, handed=50)
    assert ledger('completed', q='unmatched')['ledger_counts']['completed'] == 0
    assert ledger('reported')['total'] == 1
    assert ledger('completed', page=2)['data'] == []
    ok(send(p, document_id=daily, sets=55))
    assert ledger('completed')['total'] == 0
    assert ledger('unfinished')['ledger_counts']['awaiting_handover'] == 1
    ok(send(p, document_id=handover, kind='handover', sets=55))
    assert ledger('completed')['total'] == 1
    ok(send(p, document_id=handover, kind='handover', sets=10))
    assert ledger('awaiting_handover')['total'] == 1
    ok(send(p, document_id=daily, sets=15))
    assert ledger('in_progress')['total'] == 1
    ok(send(p, 'void', document_id=handover))
    ok(send(p, 'void', document_id=daily))
    assert ledger('unreported')['total'] == 1


def test_planning_counts_current_publication_not_new_draft(planned):
    p, _ = planned
    ref = resource(p)
    assert save(p, [task(ref)]).status_code == 200
    assert get(p, 'planning')['stats'] == dict(total=1, scheduled=0, unscheduled=1, partial=0, review=0)
    assert publish(p).status_code == 200
    current = get(p, 'planning')
    assert current['stats']['scheduled'] == 1
    assert save(p, [task(ref, days=[])], reason='调整已发布排期').status_code == 200
    assert get(p, 'planning')['stats']['scheduled'] == 1
    assert get(p, 'planning', bucket='unscheduled')['total'] == 0
    assert get(p, 'planning', page=2)['stats'] == current['stats']
    assert get(p, 'planning', page=2)['data'] == []
    for state in ('unplanned', 'partial', 'published', 'pending_actual', 'review'):
        summary = get(p, 'planning', plan_status=state)
        ledger = p.get(BASE+'/orders', params={'factory_id':'huakang-c','plan_status':state}).json()
        assert summary['stats']['total'] == ledger['total']
        assert summary['stats']['total'] == summary['stats']['scheduled']+summary['stats']['unscheduled']


def test_order_ledger_drills_into_the_same_effective_plan_totals(planned):
    p, _ = planned
    ref = resource(p)

    def ledger(bucket, **filters):
        response = p.get(BASE+'/orders', params={'factory_id':'huakang-c', 'schedule_bucket':bucket, **filters})
        assert response.status_code == 200, response.text
        return response.json()

    def assert_buckets():
        stats = get(p, 'planning')['stats']
        for bucket, metric in (('all', 'total'), ('scheduled', 'scheduled'), ('unscheduled', 'unscheduled'), ('partial', 'partial')):
            result = ledger(bucket)
            assert result['total'] == len(result['data']) == stats[metric]
        return stats

    assert save(p, [task(ref, days=[dict(day='2026-10-15', sets=30)])]).status_code == 200
    assert assert_buckets()['unscheduled'] == 1
    assert publish(p).status_code == 200
    assert assert_buckets()['partial'] == 1
    assert save(p, [task(ref, days=[])], reason='调整已发布排期').status_code == 200
    assert assert_buckets()['partial'] == 1
    assert ledger('partial', page=2)['data'] == []
    assert ledger('partial', q='no-such-order')['total'] == 0


def test_grouped_status_filters_match_ledger_and_metrics(flow):
    def check(group, state):
        for status in (group, state):
            for plan_filter in ({}, {'plan_status': 'unplanned'}):
                params = dict(status=status, **plan_filter)
                summary = get(flow, 'planning', **params)
                response = flow.get(BASE+'/orders', params=dict(factory_id='huakang-c', **params))
                assert response.status_code == 200
                ledger = response.json()
                assert ledger['total'] == summary['stats']['total'] == 1
                assert [row['workflow_status'] for row in ledger['data']] == [state]
        assert get(flow, 'planning', status=group, page=2)['stats']['total'] == 1
        assert get(flow, 'planning', status=group, page=2)['data'] == []

    check('pending_engineering', 'awaiting_bom')
    submitted(flow)
    check('pending_procurement', 'awaiting_reply')
    assert post(flow, 'eta', expected_version=3, requisition_version=3, batches=[batch()]).status_code == 200
    check('pending_procurement', 'partial_reply')
    assert post(flow, 'eta', expected_version=4, requisition_version=3,
                batches=[batch(quantity='7'), batch(row=1, quantity='8')]).status_code == 200
    check('procurement_ready', 'complete_reply')
    assert get(flow, 'planning', status='pending_procurement')['stats']['total'] == 0
    amend(flow)
    check('pending_confirmation', 'awaiting_receipt')


def test_inventory_preserves_signed_balance_and_has_no_costs(custody):
    p=custody
    consume(p)
    with Session(p.engine) as db:
        before=(db.scalar(select(func.count()).select_from(WarehouseOperation)),
                db.scalar(select(func.count()).select_from(CuttingMaterialEvent)))
    value=get(p,'inventory')
    assert value['total']==1
    row=value['data'][0]
    assert row['received_quantity']=='4' and row['remaining_quantity']=='1.5'
    assert row['consumed_quantity']=='2' and row['loss_quantity']=='0.5'
    assert 'price' not in row and 'normal_cost' not in row
    assert value['units']['米']['remaining_quantity']=='1.5'
    assert get(p,'inventory',execution='outsourced')['total']==0
    grouped=get(p,'inventory',view='orders')
    assert grouped['total']==1 and grouped['data'][0]['issue_count']==1
    assert grouped['units']==value['units']
    stock=get(p,'inventory',view='stock',q='fab-01',day='2026-10-10')
    assert stock['total']==1
    material=stock['data'][0]
    assert (material['code'],material['unit'],material['internal_quantity'],material['outsourced_quantity'],material['total_quantity'])==('FAB-01','米','1.5','0','1.5')
    detail=get(p,'inventory',view='orders',day=stock['day'],material=material['key'])
    assert detail['material']['code']=='FAB-01' and detail['total']==1
    assert detail['data'][0]['remaining_quantity']==material['total_quantity']
    assert detail['data'][0]['requests'][0]['issues'][0]['id']==p.issue_id
    orders=get(p,'inventory',view='order-balances',day=stock['day'],material=material['key'])
    assert (orders['total'],orders['page_size'],orders['total_quantity'])==(1,20,'1.5')
    order=orders['data'][0]
    assert (order['line_id'],order['received_quantity'],order['remaining_quantity'],order['remaining_percent'])==('line-1','4','1.5','37.5')
    params=dict(view='orders',day=stock['day'],material=material['key'])
    assert get(p,'inventory',**params,line_id=order['line_id'])==detail
    assert get(p,'inventory',**params,line_id='missing-order')['total']==0
    assert get(p,'inventory',view='orders',day=stock['day'],material='0'*64)['total']==0
    assert get(p,'inventory',view='stock',q='missing-material')['total']==0
    with Session(p.engine) as db:
        assert before==(db.scalar(select(func.count()).select_from(WarehouseOperation)),
                        db.scalar(select(func.count()).select_from(CuttingMaterialEvent)))


def test_stock_projects_both_locations_separately_before_pagination():
    from decimal import Decimal

    identities = []
    entries, issue_index, docs = {}, {}, {}
    for line, execution, unit, spec, signed, issued in [
            ('one', 'internal', '米', 'A', '6', '9'), ('two', 'outsourced', '米', 'A', '8', '9'),
            ('three', 'internal', '公斤', 'A', '2', '2'), ('four', 'outsourced', '米', 'B', '4', '4')]:
        order = 'one' if line == 'two' else line
        if line != 'two':
            identities.append(dict(line_id=order, order_no='PO-'+order, item_no='PRODUCT', customer='客户'))
        request_id, issue_id = 'request-'+line, 'issue-'+line
        frozen = dict(line_id=order, execution=execution, resource_name='合成外发' if execution == 'outsourced' else '裁床',
                      warehouse_material=dict(id='same-material', revision=1, spec=spec, color='蓝'))
        entries[request_id] = dict(kind='REQUEST', id=request_id, business_date='2026-10-10',
                                   data=dict(cutting_request=frozen, item_code='FAB-01', item_name='蓝布', unit=unit))
        issue = dict(kind='ISSUE', id=issue_id, business_date='2026-10-10', data=dict(original_id=request_id, quantity=issued))
        entries[issue_id] = issue
        issue_index.setdefault(order, []).append(issue)
        entries['sign-'+line] = dict(kind='CUTTING_RECEIPT', id='sign-'+line, business_date='2026-10-10', sequence=1,
                                    data=dict(original_id=issue_id, quantity=signed))
    entries['return-one'] = dict(kind='RETURN', id='return-one', business_date='2026-10-10', sequence=2,
                                 data=dict(original_id='issue-one', quantity='0.6'))
    docs['used-two'] = dict(posted=dict(data=dict(entry=dict(issue_id='issue-two', day='2026-10-10',
                                                            consumed_quantity='1.25', loss_quantity='0.25'))))
    snapshot = dict(projection=(entries, [], docs, {}, {}), issues=issue_index)
    result = stock_inventory(identities, snapshot, '2026-10-10', '蓝布', 1)
    assert result['total'] == 3
    rows = {(row['unit'], row['spec']): row for row in result['data']}
    meter = rows['米', 'A']
    assert [Decimal(meter[key]) for key in ('internal_quantity', 'outsourced_quantity', 'total_quantity')] == [Decimal('5.4'), Decimal('6.5'), Decimal('11.9')]
    assert rows['公斤', 'A']['total_quantity'] == '2'
    assert rows['米', 'B']['outsourced_quantity'] == '4'
    assert len({row['key'] for row in result['data']}) == 3
    assert stock_inventory(identities, snapshot, '2026-10-10', 'fab-01', 2)['data'] == []
    assert stock_inventory(identities, snapshot, '2026-10-09', '', 1)['total'] == 0
    entries['return-four'] = dict(kind='RETURN', id='return-four', business_date='2026-10-10', sequence=3,
                                  data=dict(original_id='issue-four', quantity='4'))
    positive = stock_inventory(identities, snapshot, '2026-10-10', 'fab-01', 1, positive_only=True)
    assert positive['total'] == 2
    assert {(row['unit'], row['spec']) for row in positive['data']} == {('米', 'A'), ('公斤', 'A')}
    del entries['return-four']

    for index in range(21):
        line = f'pending-{index:02}'
        identities.append(dict(line_id=line, order_no='PO-'+line, item_no='PRODUCT', customer='客户'))
        identifier = 'request-'+line
        data = entries['request-one']['data']
        entries[identifier] = dict(entries['request-one'], id=identifier,
                                   data=dict(data, cutting_request=dict(data['cutting_request'], line_id=line)))
    day = '2026-10-10'
    requests, material = material_order_requests(identities, snapshot, day, meter['key'], '', '', None)
    first = order_balances(identities, snapshot, requests, material, day, 1)
    after = order_balances(identities, snapshot, requests, material, day, 2)
    assert first['total'] == after['total'] == 22
    assert len(first['data']) == 20 and len(after['data']) == 2
    assert first['total_quantity'] == after['total_quantity'] == meter['total_quantity']
    order = first['data'][0]
    assert order['line_id'] == 'one' and len(order['locations']) == 2
    assert tuple(Decimal(order[key]) for key in ('remaining_quantity', 'received_quantity', 'remaining_percent')) == (
        Decimal('11.9'), Decimal('14'), Decimal('85'))
    assert after['data'][0]['remaining_percent'] is None
    filtered, material = material_order_requests(identities, snapshot, day, meter['key'], '合成外发', 'outsourced', None)
    external = order_balances(identities, snapshot, filtered, material, day, 1)
    assert external['total'] == 1 and Decimal(external['total_quantity']) == Decimal('6.5')


def test_activity_factory_cost_permissions_and_linked_warehouse(custody):
    p=custody
    consume(p)
    write(p,'price',issue_id=p.issue_id,unit_cost='3',currency='CNY',price_reference='合成成本凭据不可泄漏')
    value=get(p,'activity',source='material')
    assert any(row['action']=='price' for row in value['data'])
    warehouse=get(p,'activity',source='warehouse')
    assert {'REQUEST','ISSUE','CUTTING_RECEIPT'} <= {r['action'] for r in warehouse['data']}
    assert all(row['line_id']=='line-1' for row in warehouse['data'])
    order_no=warehouse['data'][0]['order_no']
    assert order_no
    assert get(p,'activity',source='warehouse',order_q=order_no)['total']==warehouse['total']
    assert get(p,'activity',source='warehouse',order_q='does-not-exist')['total']==0
    business_month=warehouse['data'][0]['business_day'][:7]
    assert get(p,'activity',source='warehouse',month=business_month)['total']>0
    assert get(p,'activity',source='warehouse',month='2000-01')['total']==0
    assert p.get(BASE+'/workspace/activity',params={'factory_id':'huakang-c','month':'2026-99'}).status_code==422
    p.cutting_auth['user']=user('read')
    assert not any(row['action']=='price' for row in get(p,'activity',source='material')['data'])
    assert get(p,'activity',q='合成成本凭据不可泄漏')['total']==0
    assert get(p,'activity',order_q=order_no,q='合成成本凭据不可泄漏')['total']==0
    assert p.get(BASE+'/workspace/costs',params={'factory_id':'huakang-c'}).status_code==403
    assert p.get(BASE+'/workspace/activity',params={'factory_id':'huaxing'}).status_code==422
    assert p.get(BASE+'/workspace/activity?factory_id=huakang-c&factory_id=huakang-c').status_code==422
    p.cutting_auth['user']=user('read',factory='huaxing')
    assert p.get(BASE+'/workspace/activity',params={'factory_id':'huakang-c'}).status_code==403


def test_cost_summary_keeps_missing_price_and_currency(custody):
    p=custody;consume(p)
    assert get(p,'costs')['pending_pricing']==1
    assert get(p,'costs')['currencies']=={}
    write(p,'price',issue_id=p.issue_id,unit_cost='3.125',currency='HKD',price_reference='合成原批次成本凭据')
    result=get(p,'costs')
    assert result['currencies']=={'HKD':{'normal':'6.25','loss':'1.56','completed':None,'wip':None}}
    assert result['pending_pricing']==0


def test_master_summary_counts_entities_not_revisions(client):
    create(client)
    assert get(client,'masters')==dict(bom=0,draft=0,material=1,resource=0)
    assert get(client,'activity',source='master')['total']==1
    assert get(client,'activity',source='master',order_q='no-order-schema')['total']==0


def test_payment_log_follows_original_settlement_order_and_permissions(paid_setup):
    p=paid_setup
    document=payment_save(p)
    ok(payment_decision(p,document,'submit'));reviewer(p);ok(payment_decision(p,document,'confirm'))
    from app.models.customer_order_ledger import OrderLedgerLine
    with Session(p.engine) as db:
        order_no=db.get(OrderLedgerLine,'line-1').reference_no
    result=get(p,'activity',source='payment',order_q=order_no,month='2026-10')
    assert any(row['document_id']==document and row['action']=='confirm' for row in result['data'])
    assert get(p,'activity',source='payment',order_q=order_no,month='2026-09')['total']==0
    assert get(p,'activity',source='payment',order_q='missing-order')['total']==0
    p.cutting_auth['user']=user('read','settlement_read')
    assert get(p,'activity',source='payment',order_q=order_no)['total']==0


def test_activity_fence_rejects_append_between_pages(client):
    first=get(client,'activity')
    create(client)
    response=client.get(BASE+'/workspace/activity',params={
        'factory_id':'huakang-c','page':2,'expected_token':first.get('token','missing')})
    assert response.status_code==409


def test_settlement_price_trace_and_historical_freeze(fees):
    p=fees
    original=fee_price(p, '2.50')
    prices=get(p,'activity',source='settlement')
    row=next(row for row in prices['data'] if row['id']==original['id'])
    assert row['month'] is None
    assert row['price_evidence']==dict(line_id='line-1',task_id='external',unit_price='2.50',
        currency='CNY',evidence='外厂盖章含税报价单')
    doc=fee_save(p)
    ok(decision(p,doc,'submit'));accountant(p);ok(decision(p,doc,'confirm'))
    from app.models.customer_order_ledger import OrderLedgerLine
    with Session(p.engine) as db:
        order_no=db.get(OrderLedgerLine,'line-1').reference_no
    filtered=get(p,'activity',source='settlement',order_q=order_no,month='2026-10')
    assert any(r['action']=='confirm' for r in filtered['data'])
    assert not any(r['action']=='price' for r in filtered['data'])  # no invented business date
    assert get(p,'activity',source='settlement',order_q='missing-order')['total']==0
    frozen=get(p,'months/2026-10')['frozen']
    assert len(frozen)==1 and frozen[0]['valid'] is True
    ok(decision(p,doc,'reopen'))
    assert get(p,'months/2026-10')['frozen'][0]['valid'] is False
    p.cutting_auth['user']=user('read')
    assert get(p,'activity',source='settlement')['data']==[]
    assert get(p,'months/2026-10')['frozen']==[]


def test_task_board_uses_published_day_and_explicit_readiness(planned):
    p,_=planned
    # The planning fixture deliberately has no reporting schema.
    response=p.get(BASE+'/workspace/tasks',params={'factory_id':'huakang-c','day':'2026-10-15'})
    assert response.status_code==503


def test_advance_work_uses_actual_day_and_leaves_plan_intact(production):
    p = production
    early, planned = '2026-10-13', '2026-10-15'
    def advance(day=early):
        return get(p, 'tasks', day=day, execution='internal', scope='advance')['data']

    assert not advance(planned)
    assert advance()[0]['next_plan_day'] == planned
    assert not get(p, 'tasks', day=early)['data']
    assert send(p, day='2099-01-01').status_code == 422
    assert send(p, day=early, exception_reason='').status_code == 422
    ok(send(p, day=early, sets=10))
    assert advance()[0]['reported'] and advance()[0]['day_completed'] == 10
    unplanned = get(p, 'tasks', day=early, scope='reported')
    report, = unplanned['data']
    assert report['planned'] == 0 and report['daily_document_id'] == advance()[0]['daily_document_id']
    assert report['day_completed'] == 10 and unplanned['total'] == 1
    assert unplanned['stats']['tasks'] == unplanned['stats']['reported'] == 0
    assert get(p, 'tasks', day=early, scope='reported', execution='outsourced')['total'] == 0
    assert get(p, 'tasks', day=planned, scope='reported')['total'] == 0
    assert send(p, day=early, sets=10).status_code == 422
    assert get(p, 'tasks', day=planned, scope='unreported')['total'] == 2
    second = '2026-10-14'
    ok(send(p, day=second, sets=15))
    assert advance(second)[0]['completed'] == 25
    assert send(p, day=early, kind='handover', sets=25).status_code == 422
    ok(send(p, day=second, kind='handover', sets=25))
    assert advance(second)[0]['handed'] == 25
    result = get(p, 'tasks', day=planned)
    row = next(r for r in result['data'] if r['task_id'] == 'task-1')
    assert row['finished_early'] and not row['reported'] and '已结束业务日未填报' not in row['reasons']
    assert row['planned'] == 25 and row['day_completed'] == 0
    assert result['stats']['planned'] == 50 and result['stats']['tasks'] == 1
    assert get(p, 'tasks', day=planned, scope='unreported')['total'] == 1
    assert get(p, 'tasks', day=second, scope='history')['stats']['completed'] == 15
    focused = ok(p.get(BASE+'/orders/line-1/reports', params={
        'factory_id':'huakang-c', 'as_of':early, 'history_task_id':'task-1', 'history_page':1}))
    assert focused['daily_document_id'] == advance()[0]['daily_document_id']
    assert any(d['document_id'] == focused['daily_document_id'] for d in focused['documents'])


def test_board_zero_report_draft_external_claim_and_outstanding(production):
    p=production
    day='2026-10-15'
    initial=get(p,'tasks',day=day)
    assert initial['stats']['tasks']==2 and initial['stats']['planned']==50
    assert initial['stats']['reported']==0
    ok(send(p,'save',sets=0))
    assert get(p,'tasks',day=day)['stats']['reported']==0
    assert get(p,'tasks',day=day,scope='reported')['total']==0
    draft_row=next(r for r in get(p,'tasks',day=day)['data'] if r['task_id']=='task-1')
    assert draft_row['daily_document_id']
    # A separate effective zero is still a report, and an external claim is not completion.
    ok(send(p,sets=0))
    ok(send(p,task_id='external',sets=10))
    result=get(p,'tasks',day=day)
    assert result['stats']['reported']==2 and result['stats']['unreported']==0
    assert get(p,'tasks',day=day,scope='reported')['total']==2
    focus = ok(p.get(BASE+'/orders/line-1/reports', params={
        'factory_id':'huakang-c', 'as_of':day, 'history_task_id':'task-1', 'history_page':1}))
    assert focus['daily_document_id'] != draft_row['daily_document_id']
    assert focus['daily_document_id'] == next(r['daily_document_id'] for r in result['data'] if r['task_id']=='task-1')
    for row in result['data']:
        assert row['daily_document_id']
        focused=p.get(BASE+'/orders/line-1/reports',params={'factory_id':'huakang-c','as_of':day,'history_page':1,'history_document_id':row['daily_document_id']})
        assert focused.status_code==200
        assert any(d['document_id']==row['daily_document_id'] for d in focused.json()['documents'])
        assert next(d for d in focused.json()['documents'] if d['document_id']==row['daily_document_id'])['posted'] is not None
    assert result['stats']['completed']==0
    ok(send(p,task_id='external',kind='return',sets=8))
    abnormal=get(p,'tasks',day=day,scope='abnormal')
    external=next(r for r in abnormal['data'] if r['task_id']=='external')
    assert '外发收回待验收' in external['reasons']
    acceptance = get(p, 'tasks', day=day, scope='acceptance')
    assert acceptance['stats']['waiting_acceptance'] == acceptance['total'] == 1
    assert acceptance['data'][0]['task_id'] == external['task_id']
    assert len({(r['line_id'],r['task_id']) for r in abnormal['data']})==abnormal['total']
    assert get(p,'tasks',day=day,page=2)['stats']==get(p,'tasks',day=day)['stats']


def test_task_card_focuses_original_daily_after_first_history_page(production):
    p=production
    ok(send(p,document_id='internal-long-history',sets=0))
    for _ in range(21):
        ok(send(p,document_id='internal-long-history',sets=0))
    ok(send(p,document_id='external-daily-after-history',task_id='external',sets=1))
    external=next(row for row in get(p,'tasks',day='2026-10-15')['data'] if row['task_id']=='external')
    assert external['daily_document_id']=='external-daily-after-history'
    focused=p.get(BASE+'/orders/line-1/reports',params={'factory_id':'huakang-c','as_of':'2026-10-15','history_page':1,'history_document_id':external['daily_document_id']})
    assert focused.status_code==200,focused.text
    value=focused.json()
    assert value['history_pagination']['page']>1
    assert any(row['document_id']==external['daily_document_id'] and row['posted'] for row in value['documents'])


def test_activity_sorts_real_instants_across_timezones(client):
    from app.models.cutting_ops import CuttingMaster, CuttingRevision
    with Session(client.engine) as db:
        for identifier, time in [('later','2026-10-20T02:00:00+00:00'),('earlier','2026-10-20T09:00:00+08:00')]:
            db.add(CuttingMaster(id=identifier,factory_id='huakang-c',kind='material',code=identifier,version=1))
            db.flush()
            db.add(CuttingRevision(master_id=identifier,version=1,status='active',data={},actor_id='test',
                created_at=time,reason='timezone test'))
        db.commit()
    assert [r['id'] for r in get(client,'activity')['data']]==['later','earlier']
