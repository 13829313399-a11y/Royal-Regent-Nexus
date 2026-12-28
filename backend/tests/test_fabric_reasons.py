"""Business evidence for fabric reasons, through the real master and receiving endpoints."""
from uuid import uuid4

from test_fabric_receiving import book, login_as, make_client, receive, request, row, save, stored

BASE = '/api/fabric-warehouse/master/reasons'
FACTORY = {'factory_id': 'huakang-c'}


def command(rev, name, **kw):
    return dict(**FACTORY, request_id=str(uuid4()), revision=rev, name=name, on=True, **kw)


def test_catalog_immutable_source_link_and_replay(monkeypatch):
    with make_client(monkeypatch) as client:
        assert client.get(BASE, params=FACTORY).status_code in (401, 403)
        login_as(client, 'admin')
        assert client.get(BASE, params={'factory_id': 'huakang-a'}).status_code in (403, 422)
        before = client.get(BASE, params=FACTORY).json()
        assert before['revision'] == 0 and before['can_manage'] and before['can_track']
        category = command(0, '来料检验')
        added = client.post(BASE+'/categories', json=category).json()
        assert client.post(BASE+'/categories', json=category).json() == added
        assert client.post(BASE+'/categories', json={**category, 'name': '改写'}).status_code == 409
        cid = added['saved_id']
        data = command(1, '实测超长', category_id=cid, pages=['single', 'count'], sort=1)
        for fields in ({'pages': []}, {'pages': ['invalid']}, {'category_id': 10000}, {'name': '整卷送货'}):
            assert client.post(BASE, json={**data, **fields}).status_code == 422
        result = client.post(BASE, json=data).json()
        rid = result['saved_id']
        assert client.post(BASE, json=command(1, '过时修改', category_id=cid, pages=['single'], sort=1)).status_code == 409
        choices = client.get(BASE+'/choices', params=FACTORY).json()
        assert choices['single'][0] == choices['count'][0] == '实测超长'
        assert '实测超长' not in choices['batch']
        assert client.post(BASE+'/categories', json={**command(2, '来料检验', id=cid), 'on': False}).status_code == 409
        save(client, book([row()]))
        line = stored(client)['items'][0]
        payload = request(line, difference_reason='实测超长，原卷多一码',
                          batches=[{'quantity': '51', 'location': 'A', 'dye_lot': '001'}])
        first = receive(client, line, payload)
        assert first.status_code == 200, first.text
        assert receive(client, line, payload).status_code == 200
        assert client.post(BASE, json={**data, 'id': rid, 'name': '已改名', 'revision': 2,
                                       'request_id': str(uuid4()), 'on': False}).status_code == 200
        assert client.post(BASE+'/categories', json=command(3, '已变更分类', id=cid)).status_code == 200
        assert '实测超长' not in client.get(BASE+'/choices', params=FACTORY).json()['single']
        usage = client.get(BASE, params={**FACTORY, 'month':'2026-09'}).json()['usage']
        assert len(usage) == 1
        item = usage[0]
        assert item['id'] == rid and item['category'] == '来料检验' and item['name'] == '实测超长'
        assert item['amount'] == '51' and item['unit'] == '码' and item['reason'] == payload['difference_reason']
        assert item['doc'].startswith('FR-') and item['page'] == '单笔入库'
        assert not client.get(BASE, params={**FACTORY, 'month':'2026-10'}).json()['usage']
        assert client.get(BASE, params={**FACTORY, 'month':'2026-13'}).status_code == 422
        assert client.post(BASE+'/categories', json={**command(4,'越界'),'factory_id':'huakang-b'}).status_code in (403,422)


def test_permissions_and_incomplete_upgrade(monkeypatch):
    from dataclasses import replace
    import pytest
    from fastapi import HTTPException
    from test_raw_material_api import create_fixed_position_user, login_fixed_position_user

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        create_fixed_position_user('reason_c', 'position_warehouse_keeper', 'pmc-warehouse', factory_id='huakang-c')
        create_fixed_position_user('reason_d', 'position_warehouse_keeper', 'pmc-warehouse', factory_id='huakang-d')
        login_fixed_position_user(client, 'reason_d')
        assert client.get(BASE, params=FACTORY).status_code == 403
        assert client.get(BASE+'/choices', params=FACTORY).status_code == 403
        assert client.post(BASE+'/categories', json=command(0, '越权')).status_code == 403
        login_fixed_position_user(client, 'reason_c')
        from app import db as dbm
        from app.api import fabric_master as api
        from app.services import auth, fabric_reasons
        from app.models.auth import AuthUser
        from app.models.fabric_master import FabricReasonUse
        with dbm.SessionLocal() as db:
            actor = auth.build_auth_context(db, db.get(AuthUser, 'user-reason_c'))
            deny = tuple(auth.AuthOverrideContext(id='deny-'+key, permission_code='fabric_operations:'+key,
                         effect='deny', factory_id='huakang-c', department='pmc-warehouse') for key in ('master', 'read'))
            restricted = replace(actor, overrides=deny)
            result = api.reason_list('huakang-c', '2026-12', db, restricted)
            assert not result['can_manage'] and not result['can_track'] and not result['usage']
            with pytest.raises(HTTPException) as refused:
                api.save_reason_config(db, restricted, fabric_reasons.Command(**command(0, '越权')))
            assert refused.value.status_code == 403
            db.rollback()
            FabricReasonUse.__table__.drop(dbm.engine)
            with pytest.raises(HTTPException) as missing:
                fabric_reasons.catalog(db)
            assert missing.value.status_code == 503


def test_split_receipt_reversal_counts_one_header_reason(monkeypatch):
    from test_fabric_manual_receipts import manual_body, registered, supplier_record, reverse, PURCHASE, issuer
    from test_material_handover_procurement import source_book
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        save(client, source_book())
        issuer(client)
        body = manual_body(client, supplier_record(client), procurement_pending_reason='采购单尚未导入')
        receipt = registered(client, body)
        assert registered(client, body)['id'] == receipt['id']
        response, retry = reverse(client, receipt, reason='重复登记')
        assert response.status_code == 200, response.text
        assert client.post(f"{PURCHASE}/receipts/{receipt['id']}/reverse", json=retry).status_code == 200
        intake, = client.get(BASE, params={**FACTORY, 'month':'2026-07'}).json()['usage']
        reversal, = client.get(BASE, params={**FACTORY, 'month':'2026-10'}).json()['usage']
        assert intake['doc'] == reversal['reference'] == receipt['id']
        assert reversal['amount'] == '10' and reversal['page'] == '入库冲销'


def test_posted_count_discrepancy_only_and_rollback(monkeypatch):
    from test_fabric_inventory_setup import payload, post, count, act, business_today
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        receipt = post(client, payload(client, 'RECEIPT'))
        doc = count(client, [receipt['id']])
        params = {**FACTORY, 'month':str(business_today())[:7]}
        lines = [dict(batch_id=receipt['id'], actual='9', reason='实物短少，车间复查')]
        draft, _ = act(client, doc, 'SAVE', lines=lines)
        assert draft.status_code == 200
        assert not client.get(BASE, params=params).json()['usage']
        posted, _ = act(client, draft.json(), lines=lines)
        assert posted.status_code == 200
        use, = client.get(BASE, params=params).json()['usage']
        assert use['page'] == '库存盘点 · 实盘差异' and use['reference'] == doc['id'] and use['amount'] == '-1'
        from app import db as dbm
        from app.services import fabric_reasons
        from types import SimpleNamespace
        with dbm.SessionLocal() as db:
            for name in ('实物短少说明', '现场补充，实物短少'):
                fabric_reasons.record(db, 'count', name, business_today(), SimpleNamespace(display_name='test'), name)
            assert not db.new
            fabric_reasons.record(db, 'count', 'rollback', business_today(), SimpleNamespace(display_name='test'), '实物短少')
            db.flush()
            db.rollback()
            assert fabric_reasons.usage(db, params['month']) == [use]


def test_count_keeps_original_reason_while_waiting_for_review(monkeypatch):
    from test_fabric_count_workflow import count, submit, decide, post, payload, success
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        receipt = post(client, payload(client, 'RECEIPT', quantity='100'))
        doc = count(client, [receipt['id']])
        params = {**FACTORY, 'month':doc['business_date'][:7]}
        data = command(0, '复尺差异', category_id=1, pages=['count'], sort=1)
        rid = success(client.post(BASE, json=data))['saved_id']
        sent = submit(client, doc, '98', '复尺差异')
        assert sent['status'] == 'PENDING'
        assert not client.get(BASE, params=params).json()['usage']
        success(client.post(BASE, json=command(1, '更名后', id=rid, category_id=0, pages=['count'], sort=2)))
        success(client.post(BASE, json=command(2, '复尺差异', category_id=3, pages=['count'], sort=3)))
        assert success(decide(client, sent['approval_id']))['status'] == 'APPROVED'
        item, = client.get(BASE, params=params).json()['usage']
        assert item['id'] == rid and item['category'] == '数量差异' and item['name'] == '复尺差异'


def test_cutover_raw_material_return_keeps_one_reason_on_retry(monkeypatch):
    from test_fabric_cutover import CUTOVER, workbook, sample, context, success, upload, model
    from test_fabric_subcontract import ROOT
    from warehouse_location_fixtures import make_client as cutover_client
    with cutover_client(monkeypatch) as client:
        login_as(client, 'admin')
        rows = sample()
        next(data for _, key, data in rows if key == 'sub-001')['raw_outside'] = '1'
        sheet = workbook(client.get(CUTOVER + '/template', params=FACTORY).content, rows)
        fields = context()
        preview = success(upload(client, 'preview', sheet, fields))
        result = success(upload(client, 'apply', sheet, fields, token=preview['token'],
                                confirmations=list(model.CHECK_KINDS)))
        persisted = success(client.get(CUTOVER + '/batches/' + result['id'], params=FACTORY))
        place = next(row['target'] for row in persisted['rows'] if row['source_id'] == 'place-001')
        current = success(client.get(ROOT, params=FACTORY))
        order, = current['orders']
        sent = next(row for row in order['events'] if row['kind'] == 'SEND')
        body = dict(**FACTORY, request_id=str(uuid4()), expected_revision=current['revision'],
                    kind='RAW_RETURN', target_id=sent['id'], business_date='2026-11-04', quantity='1',
                    voucher='切账后收回余料', location_id=place, lot='CUT-RAW', reason='加工余料退回')
        url = ROOT + '/orders/' + order['id'] + '/actions'
        saved = success(client.post(url, json=body))
        assert success(client.post(url, json=body)) == saved
        use, = success(client.get(BASE, params={**FACTORY, 'month': '2026-11'}))['usage']
        assert use['reference'] == order['id'] and use['page'] == '委外 · 原料退回'
        assert use['amount'] == '1' and use['name'] == '加工余料退回'
