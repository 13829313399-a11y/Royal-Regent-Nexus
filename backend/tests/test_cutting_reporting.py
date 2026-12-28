"""Real API, isolated SQLite, no production data or implicit grants."""
from copy import deepcopy
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
import runpy
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session
from alembic.migration import MigrationContext
from alembic.operations import Operations
from test_cutting_ops import client, user, command, BASE
from test_cutting_orders import flow, amend, receive, read as order_view
from test_cutting_planning import planned, resource, task, save, publish
from app.models.customer_order_ledger import OrderLedgerLine
from app.schemas.customer_order_ledger import AmendIn
from app.services import customer_order_ledger as ledger

URL=BASE+'/orders/line-1/reports'


@pytest.fixture
def production(planned):
    flow,_=planned
    migration=runpy.run_path(str(Path(__file__).parents[1]/'alembic/versions/20261010_0155_cutting_production_events.py'))
    with flow.engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            migration['upgrade']()
    a,b=resource(flow),resource(flow,'R02','outsourced')
    response=save(flow,[task(a,target_sets=25,days=[dict(day='2026-10-15',sets=25)]),task(b,task_id='external',target_sets=25,days=[dict(day='2026-10-15',sets=25)])])
    assert response.status_code==200,response.text
    assert publish(flow).status_code==200
    flow.cutting_auth['user']=user('read','report_write','report_review','handover_write','return_write','acceptance_write','order_receive','plan_write','plan_publish')
    return flow


def read(p, day=None):
    response=p.get(URL,params={'factory_id':'huakang-c',**({'as_of':day} if day else {})})
    assert response.status_code==200,response.text
    return response.json()


def entry(p, **changes):
    t=read(p)['tasks'][0]
    return dict(task_id=t['task_id'],plan_version=t['plan_version'],day='2026-10-15',mode='sets',kind='daily',sets=10,rejected=0,scrap=0,parts=[],evidence='合成现场核套人及凭据',exception_reason='人工核实生产，领料记录待补')|changes


def send(p, action='post', *, document_id=None, payload=None, expected=None, **changes):
    body=command(expected_version=read(p)['version'] if expected is None else expected,document_id=document_id or uuid4().hex,
                 **({'entry':entry(p,**changes) if payload is None else payload} if action in {'save','post'} else {}))
    return p.post(URL+'/'+action,json=body)


def ok(response):
    assert response.status_code==200,response.text
    return response.json()


def doc(response): return response['documents'][-1]['document_id']


@pytest.fixture
def verified_output(production):
    p = production
    original = order_view(p)['current']['data']['planning']['published']['tasks'][0]
    revised = task(original['resource'], target_sets=25, days=[dict(day='2026-10-15', sets=25)],
                   date_basis='actual', actual_issue_date='2026-10-12', actual_issue_reference='现场核对依据')
    ok(save(p, [revised]))
    ok(publish(p))
    current = read(p)['tasks'][0]
    assert not current['actual_review_pending'] and current['actual_supply'] == '2026-10-15'
    return p


def daily_body(p, day, sets, **changes):
    return command(expected_version=read(p)['version'], document_id=uuid4().hex, reason='',
                   entry=entry(p, day=day, sets=sets, evidence='', exception_reason='', **changes))


def test_verified_early_report_records_dates_without_requiring_operator_text(verified_output):
    p = verified_output
    body = daily_body(p, '2026-10-13', 10)
    result = ok(p.post(URL+'/post', json=body))
    assert result['summary']['completed'] == 10
    record = result['documents'][0]['posted']
    assert record['data']['early_supply'] == '2026-10-15'
    assert record['data']['entry']['day'] == '2026-10-13'
    assert record['actor_id'] and record['created_at'] and not record['data']['entry']['exception_reason']
    assert order_view(p)['current']['reason'] == record['reason']
    assert ok(p.post(URL+'/post', json=body)) == result
    assert len(read(p)['documents']) == 1
    assert send(p, day='2026-10-13', kind='handover', sets=3, evidence='').status_code == 200
    assert send(p, day='2026-10-13', kind='handover', sets=3).status_code == 200


def test_handover_sender_balance_and_correction_guards(production):
    p = production
    ok(send(p, sets=10))
    body = command(expected_version=read(p)['version'], document_id=uuid4().hex, reason='',
                   entry=entry(p, kind='handover', sets=6, evidence='', exception_reason=''))
    body['entry'].pop('evidence')
    spoof = {**body, 'entry': {**body['entry'], 'sent_by': 'other'}}
    assert p.post(URL+'/post', json=spoof).status_code == 422
    abnormal = {**body, 'entry': {**body['entry'], 'handover_exception': True, 'exception_reason': ' '}}
    assert p.post(URL+'/post', json=abnormal).status_code == 422
    posted = ok(p.post(URL+'/post', json=body))
    assert ok(p.post(URL+'/post', json=body)) == posted
    event = posted['documents'][-1]['posted']
    assert event['actor_id'] == 'test-user' and event['created_at']
    assert event['data']['sent_by']['username'] == 'synthetic'
    assert event['data']['handover_status'] == 'pending_receipt'
    assert posted['summary']['completed_unhanded'] == 4
    assert posted['tasks'][0]['balance']['pending_receipt'] == 6
    body.update(operation_id=uuid4().hex, expected_version=posted['version'])
    body['entry']['sets'] = 4
    assert p.post(URL+'/post', json=body).status_code == 422
    body['reason'] = '核对发出数'
    updated = ok(p.post(URL+'/post', json=body))
    assert updated['tasks'][0]['balance']['pending_receipt'] == 4
    assert updated['summary']['completed_unhanded'] == 6
    voided = ok(send(p, 'void', document_id=body['document_id']))
    assert not voided['tasks'][0]['balance'].get('pending_receipt')
    assert voided['summary']['completed_unhanded'] == 10


def test_verified_draft_note_correction_and_decision_guard(verified_output):
    p = verified_output
    body = daily_body(p, '2026-10-15', 12)
    body['entry']['evidence'] = '一组'
    draft = ok(p.post(URL+'/save', json=body))
    assert draft['summary']['completed'] == 0
    body.update(operation_id=uuid4().hex, expected_version=draft['version'])
    posted = ok(p.post(URL+'/post', json=body))
    record = posted['documents'][0]['posted']
    assert record['data']['entry']['evidence'] == '一组' and record['reason'] == '提交日报'
    body.update(operation_id=uuid4().hex, expected_version=posted['version'])
    body['entry']['sets'] = 25
    assert p.post(URL+'/post', json=body).status_code == 422
    assert p.post(URL+'/void', json={k:v for k,v in body.items() if k!='entry'}).status_code == 422
    body['entry']['day'] = '2026-10-13'
    posted = ok(p.post(URL+'/post', json=dict(body, reason='更正日期和数量')))
    revised = posted['documents'][0]['posted']
    assert revised['reason'] == '更正日期和数量' and revised['data']['early_supply'] == '2026-10-15'
    assert 'early_supply' not in record['data']
    assert posted['summary']['completed'] == 25
    assert posted['documents'][0]['history'][1] == record


def test_backfill_over_target_requires_manual_exception_on_this_entry(verified_output):
    p = verified_output
    later = ok(p.post(URL+'/post', json=daily_body(p, '2026-10-15', 20)))
    earlier = read(p, '2026-10-13')
    assert earlier['summary']['completed'] == 0 and earlier['tasks'][0]['reported_sets'] == 20
    body = daily_body(p, '2026-10-13', 10)
    assert p.post(URL+'/post', json=body).status_code == 422
    assert read(p)['version'] == later['version']
    body['entry']['exception_reason'] = '现场追加裁剪'
    result = ok(p.post(URL+'/post', json=body))
    assert result['summary']['completed'] == 30
    assert result['documents'][0] == later['documents'][0]
    assert result['documents'][1]['posted']['data']['entry']['exception_reason'] == '现场追加裁剪'


def test_unverified_report_still_requires_one_manual_note(production):
    p = production
    body = daily_body(p, '2026-10-13', 10)
    body['entry']['exception_reason'] = '   '
    assert p.post(URL+'/post', json=body).status_code == 422
    body['entry']['exception_reason'] = '实领单据尚待核对'
    assert ok(p.post(URL+'/post', json=body))['summary']['completed'] == 10


def test_note_receipt_keeps_production_evidence_but_quantity_still_requires_confirmation(production):
    p = production
    first = order_view(p)
    initial = first['current']['data']
    with Session(p.engine) as db:
        line = db.get(OrderLedgerLine, 'line-1')
        ledger.amend(db, line, AmendIn(expected_revision=line.revision, quantity=str(line.quantity),
                     requested_ship_date=line.data['requested_ship_date'], note='备注补充', reason='仅补充订单备注'), 'sales')
        db.commit()

    synced = order_view(p)
    data = synced['current']['data']
    assert not synced['needs_receipt'] and not synced['planning_summary']['published_stale']
    assert synced['source_version'] == first['source_version'] + 1
    comparison = dict(before_version=first['source_version'], before=first['snapshot'].get('note') or '', after='备注补充')
    assert data['receipt'] == dict(mode='note_only', source_version=synced['source_version'],
                                   received_at=synced['received_at'], source_dispatch_id=synced['dispatch_id'],
                                   note_comparison=comparison)
    with Session(p.engine) as db:
        from app.models.cutting_ops import CuttingOrderRevision
        stored = db.get(CuttingOrderRevision, ('line-1', synced['current']['version']))
        assert 'note_comparison' not in stored.data['receipt']
    assert synced['snapshot']['note'] == '备注补充' and synced['dispatch_id'] != first['dispatch_id']
    for key in ('order', 'dispatch_id', 'bom', 'requisition', 'batches', 'planning', 'purchase_reconciliation_required'):
        assert data[key] == initial[key]
    posted = ok(send(p))
    assert posted['documents'][0]['posted']['data']['context']['dispatch_id'] == initial['dispatch_id']

    amend(p)
    pending = order_view(p)
    assert pending['needs_receipt'] and pending['planning_summary']['published_stale']
    assert pending['snapshot']['quantity'] == '120' and pending['current']['data']['order']['quantity'] == '100'
    assert send(p, task_id='external').status_code == 409
    with Session(p.engine) as db:
        line = db.get(OrderLedgerLine, 'line-1')
        ledger.amend(db, line, AmendIn(expected_revision=line.revision, quantity=str(line.quantity),
                     requested_ship_date=line.data['requested_ship_date'], note='数量变更后的补充备注', reason='补充待确认订单备注'), 'sales')
        db.commit()
    assert order_view(p)['needs_receipt']
    pending_rows = ok(p.get(BASE+'/orders',params={'factory_id':'huakang-c','changes_only':True}))['data']
    assert pending_rows[0]['current']['data']['receipt']['note_comparison'] == comparison
    history = ok(p.get(BASE+'/orders/line-1/versions',params={'factory_id':'huakang-c'}))['data']
    assert history[0]['data']['receipt']['note_comparison'] == comparison
    confirmed = receive(p)
    assert confirmed['current']['data']['receipt']['mode'] == 'manual'
    assert confirmed['current']['data']['bom'] is None
    assert confirmed['current']['data']['purchase_reconciliation_required']
    assert confirmed['pending_purchase']['requisition'] == initial['requisition']


def test_draft_post_zero_correction_review_and_months(production):
    p=production
    draft=ok(send(p,'save'));did=doc(draft)
    assert draft['summary']['completed']==0
    posted=ok(send(p,document_id=did))
    assert posted['summary']['completed']==10 and posted['summary']['remaining']==40
    corrected=ok(send(p,'save',document_id=did,sets=12))
    assert corrected['summary']['completed']==10
    posted=ok(send(p,document_id=did,sets=12))
    assert posted['summary']['completed']==12
    reviewed=ok(send(p,'review',document_id=did))
    assert reviewed['documents'][0]['review']['actor_id']=='test-user'
    assert read(p,'2026-10-14')['summary']['completed']==0
    hand=ok(send(p,kind='handover',sets=8))
    assert hand['summary']['actual_delivery']==8 and hand['summary']['plan_difference']==8-50
    assert hand['summary']['months']['2026-10']==dict(planned=50,completed=12,handed=8)
    zero=ok(send(p,day='2026-10-16',sets=0))
    assert zero['documents'][-1]['posted']['data']['entry']['sets']==0
    assert len(zero['documents'][0]['history'])==5


def test_same_day_duplicate_and_dependent_correction_void(production):
    p=production;posted=ok(send(p));did=doc(posted)
    assert send(p).status_code==422
    hand=ok(send(p,kind='handover',sets=9));hid=doc(hand)
    assert send(p,document_id=did,sets=8).status_code==422
    assert send(p,'void',document_id=did).status_code==422
    ok(send(p,'void',document_id=hid))
    result=ok(send(p,'void',document_id=did))
    assert result['summary']['completed']==0
    assert send(p,document_id=did).status_code==409
    ok(send(p))


def test_report_command_keeps_requested_cutoff_and_retries_without_reposting(production):
    p = production
    payload = command(expected_version=read(p)['version'], document_id=uuid4().hex, entry=entry(p))
    params = {'as_of': '2026-10-14', 'paged_history': True}
    saved = ok(p.post(URL + '/post', params=params, json=payload))
    assert saved['as_of'] == '2026-10-14'
    assert saved['summary']['completed'] == 0
    assert saved['summary'] == read(p, '2026-10-14')['summary']
    assert saved['documents'][0]['posted']['data']['entry']['day'] == '2026-10-15'
    retried = ok(p.post(URL + '/post', params=params, json=payload))
    assert retried == saved
    assert read(p, '2026-10-15')['summary']['completed'] == 10


def test_parts_matching_carries_loose_and_never_counts_twice(production):
    p=production
    pieces=[dict(code='P01',good=19,rejected=2,scrap=1),dict(code='P02',good=12)]
    daily=ok(send(p,mode='parts',sets=0,parts=pieces));did=doc(daily)
    assert daily['summary']['completed']==0 and daily['tasks'][0]['balance']['matchable']==9
    match=ok(send(p,mode='parts',kind='match',sets=9));mid=doc(match)
    assert match['summary']['completed']==9
    assert match['tasks'][0]['balance']['loose']=={'P01':1,'P02':3}
    assert send(p,mode='parts',kind='match',sets=1).status_code==422
    assert send(p,day='2026-10-16',sets=5).status_code==422
    assert send(p,document_id=did,mode='parts',sets=0,parts=[dict(code='P01',good=10),dict(code='P02',good=12)]).status_code==422
    ok(send(p,'void',document_id=mid))
    assert read(p)['tasks'][0]['balance']['matchable']==9
    ok(send(p,mode='parts',kind='match',sets=9))


def test_outsourced_claim_return_accept_handover_separate(production):
    p=production
    claim=ok(send(p,task_id='external',sets=20))
    assert claim['summary']['completed']==0
    assert send(p,task_id='external',kind='handover',sets=1).status_code==422
    assert send(p,task_id='external',kind='return',sets=21).status_code==422
    received=ok(send(p,task_id='external',kind='return',sets=18));rid=doc(received)
    accepted=ok(send(p,task_id='external',kind='accept',sets=15,rejected=2));aid=doc(accepted)
    assert accepted['summary']['completed']==15 and accepted['summary']['actual_delivery']==0
    assert send(p,task_id='external',kind='accept',sets=2).status_code==422
    hand=ok(send(p,task_id='external',kind='handover',sets=14))
    assert hand['summary']['actual_delivery']==14
    assert send(p,document_id=aid,task_id='external',kind='accept',sets=13,rejected=2).status_code==422
    assert send(p,'void',document_id=rid).status_code==422


@pytest.mark.parametrize('kind,permission,other', [('return','return_write','acceptance_write'),('accept','acceptance_write','return_write')])
@pytest.mark.parametrize('action', ['save','post','void','discard'])
def test_return_and_accept_permissions_cover_drafts_corrections_and_decisions(production,kind,permission,other,action):
    p=production
    ok(send(p,task_id='external',sets=20))
    if kind=='accept':
        ok(send(p,task_id='external',kind='return',sets=20))
    initial=ok(send(p,'save' if action=='discard' else 'post',task_id='external',kind=kind,sets=15))
    did=doc(initial)
    p.cutting_auth['user']=user('read',other,department='production')
    before=read(p)
    assert send(p,action,document_id=did,task_id='external',kind=kind,sets=15).status_code==403
    assert read(p)==before
    p.cutting_auth['user']=user('read',permission,department='production')
    ok(send(p,action,document_id=did,task_id='external',kind=kind,sets=15))


@pytest.mark.parametrize('kind,permission,other_kind', [('return','acceptance_write','accept'),('accept','return_write','return')])
def test_report_kind_cannot_be_changed_to_bypass_original_permission(production,kind,permission,other_kind):
    p=production
    ok(send(p,task_id='external',sets=20))
    returned=ok(send(p,task_id='external',kind='return',sets=20))
    original=returned if kind=='return' else ok(send(p,task_id='external',kind='accept',sets=15))
    did=doc(original)
    p.cutting_auth['user']=user('read',permission,department='production')
    before=read(p)
    assert send(p,document_id=did,task_id='external',kind=other_kind,sets=15).status_code==422
    assert read(p)==before


def test_concurrent_same_operation_and_recovery_fence(production):
    p=production
    body=command(expected_version=read(p)['version'],document_id=uuid4().hex,entry=entry(p))
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda _:p.post(URL+'/post',json=body),range(2)))
    assert [r.status_code for r in responses]==[200,200]
    assert len(read(p)['documents'])==1
    p.cutting_auth['user']=user('read')
    recovery=p.post(BASE+'/orders/line-1/report-operations/recover',json=dict(action='post',command=body))
    assert recovery.status_code==200 and recovery.json()['state']=='committed'
    pending=dict(body,operation_id=uuid4().hex,document_id=uuid4().hex)
    assert p.post(BASE+'/orders/line-1/report-operations/recover',json=dict(action='post',command=pending)).json()['state']=='abandoned'
    p.cutting_auth['user']=user('read','report_write')
    assert p.post(URL+'/post',json=pending).status_code==409
    assert p.post(URL+'/post',json=dict(body,reason='变更原操作内容')).status_code==409


def test_return_recovery_after_revocation_preserves_owner_and_original_command(production):
    p=production
    ok(send(p,task_id='external',sets=20))
    body=command(expected_version=read(p)['version'],document_id=uuid4().hex,entry=entry(p,task_id='external',kind='return',sets=18))
    p.cutting_auth['user']=user('read','return_write',department='production')
    ok(p.post(URL+'/post',json=body))
    p.cutting_auth['user']=user('read',department='production')
    url=BASE+'/orders/line-1/report-operations/recover'
    recovery=ok(p.post(url,json=dict(action='post',command=body)))
    assert recovery['state']=='committed'
    changed=deepcopy(body);changed['entry']['kind']='accept'
    assert p.post(url,json=dict(action='post',command=changed)).status_code==409
    p.cutting_auth['user']=replace(user('read','acceptance_write',department='production'),id='another-user')
    assert p.post(url,json=dict(action='post',command=body)).status_code==409
    p.cutting_auth['user']=user('read',department='production')
    pending=dict(body,operation_id=uuid4().hex,document_id=uuid4().hex,expected_version=read(p)['version'])
    assert ok(p.post(url,json=dict(action='post',command=pending)))['state']=='abandoned'
    p.cutting_auth['user']=user('read','return_write',department='production')
    assert p.post(URL+'/post',json=pending).status_code==409
    assert next(t for t in read(p)['tasks'] if t['task_id']=='external')['balance']['returned']==18


def test_source_change_preserves_facts_and_allows_corrections(production):
    p=production;posted=ok(send(p));did=doc(posted)
    amend(p,True)
    assert send(p,day='2026-10-16').status_code==409
    ok(send(p,document_id=did,sets=8))
    receive(p)
    assert read(p)['summary']['completed']==8
    assert read(p)['summary']['remaining'] is None
    ok(send(p,'void',document_id=did))


@pytest.mark.parametrize('changes',[
    {'sets':-1},{'sets':1.5},{'sets':True},{'day':'2099-01-01'},
    {'kind':'match'},{'kind':'return'},{'mode':'parts','sets':0,'parts':[{'code':'fake','good':1}]},
    {'exception_reason':''},
])
def test_invalid_input_never_writes(production,changes):
    before=read(production)['version']
    assert send(production,**changes).status_code==422
    assert read(production)['version']==before


def test_super_target_negative_remaining_and_separate_permission(production):
    p=production
    result=ok(send(p,sets=60))
    assert result['summary']['remaining']==-10
    p.cutting_auth['user']=user('read','report_write')
    assert send(p,kind='handover',sets=1).status_code==403
    assert send(p,'review',document_id=doc(result)).status_code==403
    p.cutting_auth['user']=user('read','report_write',department='engineering')
    assert send(p,day='2026-10-16').status_code==403


def test_immutable_migration_and_missing_schema_guard(production):
    p=production;ok(send(p))
    with p.engine.begin() as conn:
        for sql in ('UPDATE cutting_ops_production_events SET reason=\'changed\'','DELETE FROM cutting_ops_production_events'):
            with pytest.raises(Exception,match='append-only'):conn.execute(text(sql))
    with p.engine.begin() as conn:conn.execute(text('DROP TABLE cutting_ops_production_events'))
    assert p.get(URL,params={'factory_id':'huakang-c'}).status_code==503


def test_missing_immutable_trigger_refuses_writes(production):
    with production.engine.begin() as conn:conn.execute(text('DROP TRIGGER cutting_production_no_delete'))
    assert production.get(URL,params={'factory_id':'huakang-c'}).status_code==503
    assert send_without_read(production).status_code==503


def send_without_read(p):
    return p.post(URL+'/post',json=command(document_id=uuid4().hex,entry=dict(task_id='task-1',plan_version=1,day='2026-10-10',mode='sets',kind='daily',sets=1,evidence='test')))


def test_no_authorization_via_scope_or_extra_fields(production):
    p=production
    assert p.get(URL,params={'factory_id':'huakang-d'}).status_code==422
    assert p.get(URL+'?factory_id=huakang-c&factory_id=huakang-d').status_code==422
    body=command(expected_version=read(p)['version'],document_id=uuid4().hex,entry=entry(p),completed=999)
    assert p.post(URL+'/post',json=body).status_code==422


def test_discard_correction_keeps_effective_production(production):
    p=production;posted=ok(send(p));did=doc(posted)
    ok(send(p,'save',document_id=did,sets=15))
    result=ok(send(p,'discard',document_id=did))
    assert result['summary']['completed']==10 and result['documents'][0]['draft'] is None
    assert result['documents'][0]['posted']['data']['entry']['sets']==10


def test_saved_handover_can_post_after_same_day_production(production):
    p=production
    draft=ok(send(p,'save',kind='handover',sets=10));did=doc(draft)
    ok(send(p))
    result=ok(send(p,document_id=did,kind='handover',sets=10))
    assert result['summary']['handed']==10


@pytest.mark.parametrize('discarded',[False,True])
def test_unposted_draft_cannot_bypass_cancelled_source(production,discarded):
    p=production;draft=ok(send(p,'save'));did=doc(draft)
    if discarded:ok(send(p,'discard',document_id=did))
    amend(p,True)
    assert send(p,document_id=did).status_code==409
    assert read(p)['summary']['completed']==0


def test_historical_balances_can_flow_after_cancellation(production):
    p=production
    ok(send(p,task_id='external',sets=20))
    ok(send(p,mode='parts',sets=0,parts=[dict(code='P01',good=20),dict(code='P02',good=10)]))
    amend(p,True);receive(p)
    p.cutting_auth['user']=user('read','return_write',department='production')
    ok(send(p,task_id='external',kind='return',sets=18))
    assert send(p,task_id='external',kind='accept',sets=15).status_code==403
    p.cutting_auth['user']=user('read','acceptance_write',department='production')
    assert send(p,task_id='external',kind='return',sets=1).status_code==403
    ok(send(p,task_id='external',kind='accept',sets=15))
    p.cutting_auth['user']=user('read','handover_write','report_write',department='production')
    ok(send(p,task_id='external',kind='handover',sets=12))
    ok(send(p,mode='parts',kind='match',sets=10))
    final=ok(send(p,mode='parts',kind='handover',sets=10))
    assert final['summary']['completed']==25 and final['summary']['handed']==22
    assert send(p,day='2026-10-16',mode='parts',sets=0,parts=[dict(code='P01',good=20),dict(code='P02',good=10)]).status_code==409
