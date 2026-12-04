"""Round-four contracts using temporary SQLite stores, never the daily DB."""
from copy import deepcopy
import json
from uuid import uuid4
import pytest
from fastapi import HTTPException
from test_qc_inspection_sheet import isolated, seed, save, photo, ACTOR
from app.services import qc_inspection_sheet as sheet
from app.services import qc_workflow as workflow
from app.services.qc_inspection_results import workbench_result


def test_workbench_is_unsubmitted_not_workbook_pending():
    rows=[{'id':'draft'}, {'id':'legacy-draft','flowVersion':0},
          {'id':'legacy-done','legacyCompleted':True},
          {'id':'sent','submittedAt':'2026-11-02T00:00:00Z'},
          {'id':'old-pending','reviewState':'pending'}, {'id':'approved','reviewState':'approved'}]
    before=deepcopy(rows)
    assert [r['id'] for r in sheet.workbench_items(rows)]==['draft','legacy-draft']
    assert rows==before


def test_submit_failure_keeps_row_success_and_retry_preserve_photos():
    a,b,c=seed()
    with pytest.raises(HTTPException):sheet.submit('huaxing',a['id'],{'revision':a['revision']},ACTOR)
    with sheet.store() as conn:assert sheet.workbench_items([sheet.unpack(conn,sheet.get(conn,'huaxing',a['id']))])
    a=save(a,'PASS');a,_=photo(a);submitted=sheet.submit('huaxing',a['id'],{'revision':a['revision']},ACTOR)
    assert submitted['reviewState']=='pending' and not sheet.workbench_items([submitted])
    assert sheet.submit('huaxing',a['id'],{'revision':a['revision']},ACTOR)==submitted
    with sheet.store() as conn:
        assert conn.execute("SELECT count(*) FROM changes WHERE entry_id=? AND action='submit'",(a['id'],)).fetchone()[0]==1
        assert sheet.unpack(conn,sheet.get(conn,'huaxing',a['id']))['photos']==a['photos']


@pytest.mark.parametrize('result',['PASS','FAIL','PENDING','LG'])
def test_four_results_save_submit_and_confirm(result):
    a,*_=seed();a=save(a,result)
    a=sheet.submit('huaxing',a['id'],{'revision':a['revision']},ACTOR)
    out=sheet.review_batch('huaxing','confirm',{'requestKey':uuid4().hex,'entries':[{'id':a['id'],'revision':a['revision']}]},ACTOR)
    assert out['succeeded']==1 and out['results'][0]['item']['result']==result


@pytest.mark.parametrize(('raw', 'expected'), [('REJ','FAIL'), ('rEj','FAIL'), ('rej','FAIL'), ('reject','reject'),
                                              ('cond','cond'), ('hold','hold'), ('pass','pass'), ('',''), (None,None)])
def test_only_rej_has_a_workbench_alias(raw, expected):
    assert workbench_result(raw) == expected


@pytest.mark.parametrize('result',['REJ','COND','HOLD','UNKNOWN'])
def test_new_values_rejected_historical_values_not_rewritten(result):
    a,*_=seed()
    with pytest.raises(HTTPException):save(a,result)
    if result=='UNKNOWN':return
    with sheet.store(True) as conn:
        conn.execute('UPDATE entries SET result=? WHERE id=?',(result,a['id']))
    with sheet.store() as conn:
        stored = sheet.get(conn, 'huaxing', a['id'])
        assert sheet.unpack(conn, stored)['result'] == ('FAIL' if result == 'REJ' else result)
        assert stored['result'] == result
    if result != 'REJ':
        with pytest.raises(HTTPException):sheet.submit('huaxing',a['id'],{'revision':a['revision']},ACTOR)
    with sheet.store(True) as conn:
        conn.execute("INSERT INTO entry_details(entry_id,flow_version,review_state) VALUES(?,2,'pending') ON CONFLICT(entry_id) DO UPDATE SET flow_version=2,review_state='pending'",(a['id'],))
    out=sheet.review_batch('huaxing','confirm',{'requestKey':uuid4().hex,'entries':[{'id':a['id'],'revision':a['revision']}]},ACTOR)
    if result == 'REJ':
        assert out['succeeded'] == 1 and out['results'][0]['item']['result'] == 'FAIL'
    else:
        assert out['failed']==1
        with sheet.store() as conn:assert sheet.unpack(conn,sheet.get(conn,'huaxing',a['id']))['result']==result


def review(row,action,reason='',key=None):
    return sheet.review_batch('huaxing',action,{'requestKey':key or uuid4().hex,'entries':[{'id':row['id'],'revision':row['revision']}],'reason':reason},ACTOR)


@pytest.mark.parametrize('save_first', [True, False])
def test_existing_excel_rej_can_save_or_submit_fail_without_reselecting(save_first):
    # Reproduce a pre-change imported row and a second, untouched row from the same file.
    source = {'result': 'REJ', 'customer': '客户', 'productNo': '001'}
    rows = [('desk:excel:old:' + line, sheet.base_fields(source), 'REJ', '', []) for line in ('7', '8')]
    sheet.sync('huaxing', rows)
    with sheet.store(True) as conn:
        for key, *_ in rows:
            conn.execute("UPDATE entries SET result='REJ' WHERE factory='huaxing' AND source_key=?", (key,))
    row, untouched = sheet.workbench_items(sheet.sync('huaxing', [])['items'])
    assert row['result'] == untouched['result'] == 'FAIL'
    with sheet.store() as conn:
        assert sheet.get(conn, 'huaxing', row['id'])['result'] == 'REJ'
    if save_first:
        row = save(row, 'FAIL')
        assert save(row, 'FAIL') == row  # a repeated save of the canonical value is a no-op
        assert row['result'] == 'FAIL' and not row['resultOverride']
        assert sheet.audit('huaxing', row['id'])['items'][0]['changes']['result'] == {'before': 'REJ', 'after': 'FAIL'}
    submission = {'revision': row['revision']}
    row = sheet.submit('huaxing', row['id'], submission, ACTOR)
    assert row == sheet.submit('huaxing', row['id'], submission, ACTOR)
    assert row['reviewState'] == 'pending' and row['result'] == 'FAIL'
    assert row['sourceResult'] == row['cumulativeResult'] == row['sourceRecord']['result'] == 'REJ'
    with sheet.store() as conn:
        raw = conn.execute('SELECT submitted_snapshot FROM entry_details WHERE entry_id=?', (row['id'],)).fetchone()[0]
        assert json.loads(raw)['result'] == sheet.get(conn, 'huaxing', row['id'])['result'] == 'FAIL'
        other = sheet.get(conn, 'huaxing', untouched['id'])
        assert (other['result'], other['revision']) == ('REJ', untouched['revision'])
    assert review(row, 'confirm')['results'][0]['item']['result'] == 'FAIL'


def test_returned_rej_uses_fail_without_rewriting_previous_submission():
    row, *_ = seed()
    snapshot = json.dumps({'id': row['id'], 'result': 'REJ', 'remark': '原始提交'})
    with sheet.store(True) as conn:
        conn.execute("UPDATE entries SET result='REJ' WHERE id=?", (row['id'],))
        conn.execute("UPDATE entry_details SET review_state='pending', submitted_at='2026-10-30', submitted_snapshot=? WHERE entry_id=?",
                     (snapshot, row['id']))
    row = sheet.submit('huaxing', row['id'], {'revision': row['revision']}, ACTOR)
    assert row['result'] == 'FAIL'  # the pending editor uses FAIL; its submission receipt stays frozen
    with sheet.store() as conn:
        assert sheet.get(conn, 'huaxing', row['id'])['result'] == 'REJ'
    returned = sheet.return_to_inspection('huaxing', row['id'], {'revision': row['revision'], 'requestKey': uuid4().hex}, ACTOR)['item']
    assert returned['result'] == 'FAIL'
    saved = save(returned, 'PASS', '重新验货')
    assert saved['result'] == 'PASS' and saved['resultOverride']
    with sheet.store() as conn:
        assert conn.execute('SELECT submitted_snapshot FROM entry_details WHERE entry_id=?', (row['id'],)).fetchone()[0] == snapshot
    submitted = sheet.submit('huaxing', row['id'], {'revision': saved['revision']}, ACTOR)
    assert submitted['result'] == 'PASS'
    event = sheet.audit('huaxing', row['id'])['items'][0]
    assert event['changes']['previousSubmissionSnapshot'] == json.loads(snapshot)


@pytest.mark.parametrize('edit_review', [True, False])
def test_legacy_rej_stays_frozen_until_revoked_and_reconfirmed(edit_review):
    legacy = {'id': 7, 'status': 'approved', 'result': 'REJ', 'client': '客户', 'productNo': '001'}
    row, = sheet.sync('huaxing', sheet.candidates('huaxing', [legacy], [], []))['items']
    assert row['legacyCompleted'] and row['result'] == 'REJ'
    pending = review(row, 'revoke')['results'][0]['item']
    assert pending['reviewState'] == 'pending' and pending['result'] == 'FAIL'
    if edit_review:
        pending = sheet.save('huaxing', row['id'], {'revision': pending['revision'], 'result': 'FAIL',
                                                   'remark': '已核实'}, ACTOR, review=True)
        assert pending['result'] == 'FAIL' and not pending['resultOverride']
    with sheet.store() as conn:
        previous = conn.execute('SELECT approved_snapshot FROM entry_details WHERE entry_id=?', (row['id'],)).fetchone()[0]
        assert json.loads(previous)['result'] == 'REJ'
    confirmed = review(pending, 'confirm')['results'][0]['item']
    assert confirmed['reviewState'] == 'approved' and confirmed['result'] == 'FAIL'
    assert legacy['result'] == confirmed['sourceResult'] == 'REJ'
    event = sheet.audit('huaxing', row['id'])['items'][0]
    assert event['changes']['previousApprovalSnapshot'] == json.loads(previous)


@pytest.mark.parametrize('action', ['first-sync', 'confirm-old-blank', 'clear-old-blank', 'override-old-blank'])
def test_pending_legacy_source_mixed_case_rejection(action):
    record = {'id': 71, 'status': 'pending', 'result': 'rEj', 'client': '客户', 'productNo': '007'}
    inputs = sheet.candidates('huaxing', [record], [], [])
    row, = sheet.sync('huaxing', inputs)['items']
    assert row['reviewState'] == 'pending' and row['result'] == 'FAIL' and row['sourceResult'] == 'rEj'
    with sheet.store(True) as conn:
        assert sheet.get(conn, 'huaxing', row['id'])['result'] == 'FAIL'
        if action != 'first-sync':
            conn.execute("UPDATE entries SET result='' WHERE id=?", (row['id'],))

    current, = sheet.sync('huaxing', inputs)['items']
    assert current['result'] == 'FAIL' and current['revision'] == row['revision']
    if action != 'first-sync':
        with sheet.store() as conn:
            assert sheet.get(conn, 'huaxing', row['id'])['result'] == ''  # refresh did not backfill
    if action in ('clear-old-blank', 'override-old-blank'):
        value = '' if action == 'clear-old-blank' else 'LG'
        current = sheet.save('huaxing', row['id'], {'result': value, 'remark': row['remark'],
                                                    'revision': current['revision']}, ACTOR, review=True)
        assert current['resultOverride'] and current['result'] == value
        assert current['revision'] == row['revision'] + 1
        event = sheet.audit('huaxing', row['id'])['items'][0]
        assert event['changes']['result'] == {'before': 'FAIL', 'after': value}
        current, = sheet.sync('huaxing', inputs)['items']
        assert current['result'] == value and current['sourceResult'] == 'rEj'
        if not value:
            assert review(current, 'confirm')['failed'] == 1
            return
    confirmed = review(current, 'confirm')['results'][0]['item']
    assert confirmed['result'] == current['result'] and confirmed['sourceResult'] == 'rEj'


def test_existing_approved_blank_with_mixed_case_source_keeps_frozen_snapshot():
    record = {'id': 72, 'status': 'approved', 'result': 'rEj', 'client': '客户', 'productNo': '008'}
    inputs = sheet.candidates('huaxing', [record], [], [])
    row, = sheet.sync('huaxing', inputs)['items']
    previous = json.dumps({**row, 'result': '', 'remark': '原审核资料'})
    with sheet.store(True) as conn:
        conn.execute("UPDATE entries SET result='' WHERE id=?", (row['id'],))
        conn.execute("UPDATE entry_details SET flow_version=2, review_state='approved', approved_snapshot=? WHERE entry_id=?",
                     (previous, row['id']))
    current, = sheet.sync('huaxing', inputs)['items']
    assert current['result'] == '' and current['sourceResult'] == 'rEj' and current['revision'] == row['revision']
    with sheet.store() as conn:
        frozen, = conn.execute('SELECT approved_snapshot FROM entry_details WHERE entry_id=?', (row['id'],)).fetchone()
        assert frozen == previous
    pending = review(current, 'revoke')['results'][0]['item']
    assert pending['result'] == 'FAIL'
    confirmed = review(pending, 'confirm')['results'][0]['item']
    assert confirmed['result'] == 'FAIL'
    event = sheet.audit('huaxing', row['id'])['items'][0]
    assert event['changes']['previousApprovalSnapshot'] == json.loads(previous)


def test_reversal_receipt_persists_and_retry_keeps_original_event():
    a,*_=seed();a=save(a,'PASS');a=sheet.submit('huaxing',a['id'],{'revision':a['revision']},ACTOR)
    a=review(a,'confirm')['results'][0]['item'];original=a;key=uuid4().hex
    out=review(a,'revoke',key=key);first=out['results'][0]['reversal'];a=out['results'][0]['item']
    assert first==a['lastReversal'] and first['reason']=='' and first['actor']==ACTOR
    assert first['customer']==a['customer'] and first['poNo']==a['poNo'] and first['location']=='审核中心 · 已审核'
    assert first['at']==sheet.audit('huaxing',a['id'])['items'][0]['at']
    with sheet.store() as conn:assert sheet.unpack(conn,sheet.get(conn,'huaxing',a['id']))['lastReversal']==first
    a=review(a,'confirm')['results'][0]['item'];assert a['lastReversal']==first
    a=review(a,'revoke','检查标签\n再次核对')['results'][0]['item'];assert a['lastReversal']['reason']=='检查标签\n再次核对'
    retry=review(original,'revoke',key=key)['results'][0]
    assert retry['reversal']==first and retry['item']['lastReversal']==a['lastReversal']
    assert len([e for e in sheet.audit('huaxing',a['id'])['items'] if e['action']=='revoke'])==2


def test_partial_reversal_never_invents_receipt_for_failure():
    a,b,*_=seed();rows=[]
    for row in (a,b):
        row=save(row,'LG');row=sheet.submit('huaxing',row['id'],{'revision':row['revision']},ACTOR)
        rows.append(review(row,'confirm')['results'][0]['item'])
    out=sheet.review_batch('huaxing','revoke',{'requestKey':uuid4().hex,'reason':'检查照片','entries':[{'id':r['id'],'revision':r['revision']-i} for i,r in enumerate(rows)]},ACTOR)
    assert (out['succeeded'],out['failed'])==(1,1)
    assert out['results'][0]['reversal']['reason']=='检查照片' and 'reversal' not in out['results'][1]
    with sheet.store() as conn:assert sheet.unpack(conn,sheet.get(conn,'huaxing',b['id']))['reviewState']=='approved'


def test_legacy_result_cannot_bypass_workflow_submit_or_approval():
    record={'id':901,'status':'rejected','result':'REJ','client':'ZURU','productNo':'x','qty':10,'sampleQty':1,'inspDate':'2026-11-02','qc':'QC'}
    task=workflow.create_entry('huaxing',{'recordId':901},ACTOR,record,True)
    assert task['execution']['result']=='REJ' and task['legacyOriginal']['result']=='REJ'
    with workflow.store(True) as conn:
        import json
        payload=json.loads(conn.execute('SELECT payload FROM tasks WHERE id=?',(task['id'],)).fetchone()[0]);payload['methodConfirmed']=True
        conn.execute("UPDATE tasks SET state='draft',payload=? WHERE id=?",(workflow.dump(payload),task['id']))
    with pytest.raises(HTTPException):workflow.act(None,'huaxing',task['id'],'submit',{'revision':task['revision']},ACTOR)
    with workflow.store(True) as conn:conn.execute("UPDATE tasks SET state='pending' WHERE id=?",(task['id'],))
    with pytest.raises(HTTPException):workflow.act(None,'huaxing',task['id'],'approve',{'revision':task['revision'],'reason':''},ACTOR)
