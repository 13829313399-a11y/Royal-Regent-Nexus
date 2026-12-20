from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from test_fabric_master_chase import MASTER, master
from test_fabric_procurement import book, row, stored
from test_fabric_procurement_tracking import save
from test_fabric_receiving import receive, request
from test_molding_sample_api import login_as
from test_warehouse_operations import BASE, payload, post, workspace
from warehouse_location_fixtures import make_client

URL = BASE + '/fabric/spools/flow'
PARAMS = dict(factory_id='huakang-c')
THREAD = dict(item_code='T-100', item_name='测试缝纫线', unit='个', location='线位', material_category='THREAD')


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def view(client):
    return ok(client.get(URL, params=PARAMS))


def configure(client, factor='1', **kw):
    data = dict(category='THREAD', unit='个', spools_per_unit=factor)
    return ok(client.post(MASTER, json=master(code='T-100', name='测试缝纫线', data=data, **kw)))


def order(client, kind, qty, **kw):
    return payload(client, kind, **THREAD, quantity=str(qty), **kw)


def command(report, action, quantity, index=0, date='2026-07-18'):
    account = report['recipients' if action == 'COLLECT' else 'suppliers'][index]
    return dict(**PARAMS, request_id=str(uuid4()), revision=report['revision'], action=action,
                account=account['account'], quantity=quantity, business_date=date)


@pytest.fixture
def client(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, 'TEST_TMP_DIR', tmp_path)
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        yield client


def monthly(client, month, search=''):
    return ok(client.get(URL + '/monthly', params=dict(**PARAMS, month=month, search=search)))


def test_monthly_spools_carry_reversals_and_export(client):
    configure(client)
    root = post(client, order(client, 'RECEIPT', 100, counterparty='甲线厂'))
    issue = post(client, order(client, 'ISSUE', 60, batch_id=root['id'], counterparty='车缝一组'))
    ok(client.post(URL, json=command(view(client), 'COLLECT', 40)))
    sent = ok(client.post(URL, json=command(view(client), 'SEND_BACK', 30)))
    july = monthly(client, '2026-07')
    assert july['suppliers']['totals'] == dict(opening=0, increase=100, decrease=30, closing=70)
    assert july['recipients']['totals'] == dict(opening=0, increase=60, decrease=40, closing=20)
    params = dict(**PARAMS, month='2026-07', revision=july['revision'])
    reverse = command(view(client), 'SEND_BACK', 30, date='2026-08-01')
    ok(client.post(URL, json=dict(reverse, reverse_id=sent['id'], note='退筒误登')))
    post(client, order(client, 'RETURN', 5, original_id=issue['id'], business_date='2026-08-02'))
    assert client.get(URL + '/monthly/export', params=params).status_code == 409
    assert monthly(client, '2026-06')['suppliers']['rows'] == []
    assert monthly(client, '2026-07')['suppliers'] == july['suppliers']
    august = monthly(client, '2026-08')
    assert august['suppliers']['totals'] == dict(opening=70, increase=0, decrease=-30, closing=100)
    assert august['recipients']['totals'] == dict(opening=20, increase=-5, decrease=0, closing=15)
    september = monthly(client, '2026-09')
    assert september['suppliers']['totals'] == dict(opening=100, increase=0, decrease=0, closing=100)
    assert september['recipients']['totals'] == dict(opening=15, increase=0, decrease=0, closing=15)
    export_params = dict(params, month='2026-08', revision=august['revision'])
    file = client.get(URL + '/monthly/export', params=export_params)
    sheets = load_workbook(BytesIO(file.content))
    assert sheets.sheetnames == ['应退供应商', '领用方待交回']
    assert list(sheets.worksheets[0].values)[2][:5] == ('甲线厂', 70, 0, -30, 100)
    assert list(sheets.worksheets[1].values)[3][:6] == ('合计', None, 20, -5, 0, 15)
    filtered = monthly(client, '2026-08', '车缝')
    assert not filtered['suppliers']['rows'] and filtered['recipients'] == august['recipients']
    file = client.get(URL + '/monthly/export', params=dict(export_params, search='车缝'))
    assert load_workbook(BytesIO(file.content)).worksheets[0].max_row == 2
    assert view(client)['revision'] == 6


def test_monthly_spools_same_permissions_and_valid_month(client, monkeypatch):
    import importlib
    api = importlib.import_module('app.api.fabric_spools')
    params = dict(**PARAMS, month='2026-07', revision=0)
    for path in ('/monthly', '/monthly/export'):
        assert client.get(URL + path, params=dict(params, month='2026-13')).status_code == 422
        assert client.get(URL + path, params=dict(params, factory_id='huakang-d')).status_code == 422
        monkeypatch.setattr(api, 'can', lambda actor, code, *args: code == 'fabric_operations:read')
        assert client.get(URL + path, params=params).status_code == 200
        monkeypatch.setattr(api, 'can', lambda *args: False)
        assert client.get(URL + path, params=params).status_code == 403


def test_chain(client, monkeypatch):
    configure(client)
    receipt = order(client, 'RECEIPT', 100, counterparty='甲线厂')
    inbound = post(client, receipt)
    assert post(client, receipt) == inbound
    issue = order(client, 'ISSUE', 60, batch_id=inbound['id'], counterparty='车缝一组')
    saved = post(client, issue)
    assert post(client, issue) == saved
    report = view(client)
    assert report['revision'] == 2
    assert (report['totals']['full'], report['totals']['outside']) == (40, 60)
    assert client.post(URL, json=command(report,'SEND_BACK',1)).status_code == 409
    assert client.post(URL, json=command(report,'COLLECT',61)).status_code == 409
    assert client.post(URL, json=command(report,'COLLECT',1,date='2026-07-17')).status_code == 409
    collect = command(report,'COLLECT',40)
    event = ok(client.post(URL, json=collect))
    assert ok(client.post(URL, json=collect)) == event
    import importlib
    api = importlib.import_module('app.api.fabric_spools')
    with monkeypatch.context() as scoped:
        scoped.setattr(api.fabric_authorization, 'can_correct', lambda actor: False)
        assert not view(client)['can_correct']
        assert client.post(URL, json=dict(collect, reverse_id=event['id'], note='无权限')).status_code == 403
        scoped.setattr(api, 'can', lambda actor, code, *args: code == 'fabric_operations:read')
        assert not view(client)['can_operate']
        assert client.post(URL, json=collect).status_code == 403
    assert client.post(URL, json=command(report,'COLLECT',1)).status_code == 409
    report = view(client)
    assert client.post(URL, json=command(report,'SEND_BACK',41)).status_code == 409
    ok(client.post(URL, json=command(report,'SEND_BACK',30)))
    report = view(client)
    assert report['totals'] == dict(variance=0, received=100, issued=60, collected=40, sent_back=30,
        full=40, outside=20, empty=10, due=70)
    post(client, payload(client, 'CORRECTION', original_id=saved['id'], confirmed=True), status=409)
    assert view(client) == report
    assert workspace(client)['stock'][0]['quantity'] == '40'
    data = client.get(URL + '/export', params=dict(**PARAMS, revision=4))
    assert load_workbook(BytesIO(data.content))['供应商']['G2'].value == 70
    assert client.get(URL + '/export', params=dict(**PARAMS, revision=2)).status_code == 409
    assert client.get(URL, params=dict(factory_id='huakang-a')).status_code != 200


def test_frozen_factor_undo_and_old_stock(client):
    old = post(client, order(client,'RECEIPT',2))
    record = configure(client, '2')
    mismatch = dict(order(client,'RECEIPT',1),item_name='别名', material_category='ACCESSORY',location='辅料位',location_id='fabric-辅料位')
    post(client, mismatch, status=422)
    assert view(client)['revision'] == 0
    post(client, order(client,'ISSUE',1,batch_id=old['id']))
    assert view(client)['revision'] == 0
    inbound = post(client, order(client,'RECEIPT',10))
    configure(client, '3', id=record['id'], expected_revision=record['revision'])
    post(client, order(client,'ISSUE','1.1',batch_id=inbound['id']), status=422)
    issued = post(client, order(client,'ISSUE',3,batch_id=inbound['id']))
    assert view(client)['totals']['outside'] == 6
    returned = post(client, order(client,'RETURN',1,original_id=issued['id']))
    assert view(client)['totals']['outside'] == 4
    for item in (returned, issued, inbound):
        post(client, payload(client,'CORRECTION',original_id=item['id'],confirmed=True))
    assert not any(view(client)['totals'].values())


def test_purchase_net_receipt(client):
    configure(client)
    save(client, book([row(物料编码='T-100', 物料名称='测试缝纫线', 基本单位='个')]))
    line = stored(client)['items'][0]
    body = request(line, material_category='THREAD',delivery_quantity='10',batches=[{'location':'线位','quantity':'10'}])
    saved = ok(receive(client,line,body))
    assert ok(receive(client,line,body)) == saved
    assert view(client)['totals']['full'] == 10
    batch = workspace(client)['stock'][0]
    post(client, order(client,'ISSUE',3,batch_id=batch['id'],business_date='2026-09-17'))
    assert view(client)['totals']['outside'] == 3



def test_transfer_return_replacement_and_accounts(client):
    configure(client)
    import importlib, json
    with importlib.import_module('app.db').SessionLocal() as db:
        row = db.get(importlib.import_module('app.models.fabric_master').FabricMasterRecord, 'fabric-A02')
        row.data_json = json.dumps(dict(warehouse='布料一仓',category='THREAD'))
        db.commit()
    record = ok(client.post(MASTER, json=master('SUPPLIER', 'S-A', 'A厂')))
    root = post(client, order(client, 'RECEIPT', 20, counterparty='A厂'))
    moved = post(client, payload(client, 'TRANSFER', batch_id=root['id'], quantity='10', location='A02'))
    returned = post(client, payload(client, 'SUPPLIER_RETURN', original_id=root['id'], batch_id=moved['id'], quantity='5'))
    assert view(client)['totals']['due'] == 15
    fresh = post(client, payload(client, 'SUPPLIER_REPLACEMENT', original_id=returned['id'], quantity='4', location='A02'))
    post(client, order(client, 'ISSUE', 2, batch_id=fresh['id'], counterparty='一组'))
    second = post(client, order(client, 'RECEIPT', 9, counterparty='Ａ厂'))
    post(client, order(client, 'ISSUE', 5, batch_id=second['id'], counterparty='一组'))
    ok(client.post(MASTER, json=master('SUPPLIER', 'S-A', '甲厂', id=record['id'], expected_revision=record['revision'])))
    post(client, order(client, 'RECEIPT', 1, counterparty='甲厂'))
    report = view(client)
    assert [(r['supplier'],r['due']) for r in report['suppliers']] == [('甲厂',20), ('Ａ厂（未关联档案）',9)]
    assert report['suppliers'][0]['supplier_id'] == record['id']
    assert not report['suppliers'][1]['supplier_id']
    assert [r['outside'] for r in report['recipients']] == [5,2]
    july = monthly(client, '2026-07')
    assert [r['increase'] for r in july['suppliers']['rows']] == [20, 9]
    assert [r['closing'] for r in july['recipients']['rows']] == [5, 2]
    original = ok(client.post(URL, json=command(report,'COLLECT',2,1)))
    undo = dict(command(view(client),'COLLECT',2,1), reverse_id=original['id'], note='误录')
    ok(client.post(URL, json=undo))
    assert view(client)['totals']['empty'] == 0
    assert client.post(URL,json=dict(undo, request_id=str(uuid4()),revision=view(client)['revision'])).status_code == 409


def test_count_keeps_supplier_due(client):
    from test_fabric_inventory_setup import count, act, business_today
    configure(client)
    root = post(client, order(client,'RECEIPT',10))
    doc = count(client,[root['id']])
    ok(act(client,doc,actual='11')[0])
    post(client,order(client,'ISSUE',11,batch_id=root['id'],business_date=business_today()))
    totals = view(client)['totals']
    assert (totals['full'],totals['outside'],totals['variance'],totals['due']) == (0,11,1,10)
    current = monthly(client, business_today()[:7])
    assert current['suppliers']['totals']['closing'] == 10
    assert current['recipients']['totals']['closing'] == 11
    ok(client.post(URL, json=command(view(client),'COLLECT',11,date=business_today())))
    assert client.post(URL, json=command(view(client),'SEND_BACK',11,date=business_today())).status_code == 409
    ok(client.post(URL, json=command(view(client),'SEND_BACK',10,date=business_today())))
    assert view(client)['totals']['empty'] == 1
    assert view(client)['totals']['due'] == 0


def test_flow_migration():
    import importlib.util
    from pathlib import Path
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    path = Path(__file__).resolve().parents[1] / 'alembic/versions/20261213_fabric_spool_flow.py'
    spec = importlib.util.spec_from_file_location('flow_upgrade', path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with sa.create_engine('sqlite://').begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()
        assert sa.inspect(conn).has_table('fabric_spool_flows')
        migration.downgrade()
        assert not sa.inspect(conn).has_table('fabric_spool_flows')


def test_cutover_and_same_name_before_registration(client):
    from test_fabric_spools import body
    legacy_url = URL.removesuffix('/flow')
    legacy = body()
    original = ok(client.post(legacy_url, json=legacy))
    configure(client)
    for registered in (False, True):
        if registered:
            ok(client.post(MASTER, json=master('SUPPLIER','S2','同名线厂')))
        receipt = post(client, order(client,'RECEIPT',5,counterparty='同名线厂'))
        post(client, order(client,'ISSUE',5,batch_id=receipt['id'],counterparty='同组'))
    assert ok(client.post(legacy_url,json=legacy)) == original
    assert client.post(legacy_url,json=body()).status_code == 409
    report = view(client)
    assert report['totals']['due'] == 10
    july = monthly(client, '2026-07')
    assert len(july['suppliers']['rows']) == len(july['recipients']['rows']) == 2
    assert july['suppliers']['totals']['closing'] == 10
    assert monthly(client, '2026-07', '未关联档案')['recipients']['totals']['closing'] == 5
    assert len({r['supplier'] for r in report['recipients']}) == 2
    assert report['recipients'][0]['supplier'] == '同名线厂（未关联档案）'
    assert report['recipients'][1]['supplier_id'] in report['recipients'][1]['supplier']
    ok(client.post(URL, json=command(report,'COLLECT',3)))
    report = view(client)
    assert report['suppliers'][0]['empty'] == 3
    assert report['suppliers'][1]['empty'] == 0
    assert report['entries'][0]['supplier'] == '同名线厂（未关联档案）'


def test_batch_handoff_atomic_retry_and_reversal(client, monkeypatch):
    configure(client)
    for vendor, recipient, received, issued in [('甲厂', '一组', 120, 110), ('乙厂', '样板房', 50, 40)]:
        receipt = post(client, order(client, 'RECEIPT', received, counterparty=vendor))
        post(client, order(client, 'ISSUE', issued, batch_id=receipt['id'], counterparty=recipient))
    initial = view(client)
    assert initial['totals']['outside'] == 150

    def batch(snapshot, action, amounts):
        parties = snapshot['recipients' if action == 'COLLECT' else 'suppliers']
        return dict(**PARAMS, request_id=str(uuid4()), revision=snapshot['revision'], action=action,
                    business_date='2026-07-18', note='模拟交接',
                    lines=[dict(account=r['account'], quantity=n) for r, n in zip(parties, amounts, strict=True)])

    url = URL + '/batch'
    collect = batch(initial, 'COLLECT', [80, 30])
    assert client.post(url, json=batch(initial, 'COLLECT', [80, 41])).status_code == 409
    assert client.post(url, json=dict(collect, business_date='2026-07-17')).status_code == 409
    assert client.post(url, json=dict(collect, lines=collect['lines'][:1] * 2)).status_code == 422
    assert client.post(url, json=dict(collect, factory_id='huakang-a')).status_code == 422
    assert client.post(url, json=dict(collect, reverse_id='')).status_code == 422
    assert client.post(url, json=batch(initial, 'COLLECT', [0, 30])).status_code == 422
    import importlib
    api = importlib.import_module('app.api.fabric_spools')
    with monkeypatch.context() as scoped:
        scoped.setattr(api, 'can', lambda actor, code, *args: code == 'fabric_operations:read')
        assert client.post(url, json=collect).status_code == 403
    assert view(client) == initial
    saved = ok(client.post(url, json=collect))
    assert ok(client.post(url, json=collect)) == saved
    assert client.post(url, json=dict(collect, note='改写')).status_code == 409
    assert client.post(url, json=dict(collect, request_id=str(uuid4()))).status_code == 409
    current = view(client)
    assert current['revision'] == initial['revision'] + 2
    assert [r['outside'] for r in current['recipients']] == [30, 10]
    assert [r['empty'] for r in current['suppliers']] == [80, 30]
    assert [r['source_no'] for r in current['entries'][:2]] == [collect['request_id']] * 2
    assert client.post(url, json=batch(current, 'SEND_BACK', [60, 31])).status_code == 409
    assert view(client) == current
    sending = batch(current, 'SEND_BACK', [60, 25])
    ok(client.post(url, json=sending))
    final = view(client)
    assert [(r['due'], r['empty']) for r in final['suppliers']] == [(60, 20), (25, 5)]
    assert final['totals'] == dict(variance=0, received=170, issued=150, collected=110, sent_back=85,
                                   full=20, outside=40, empty=25, due=85)
    assert sum(int(r['quantity']) for r in workspace(client)['stock']) == 20
    sheet = load_workbook(BytesIO(client.get(URL + '/export', params=dict(**PARAMS, revision=final['revision'])).content))
    assert [sheet['供应商'][f'G{i}'].value for i in (2, 3)] == [60, 25]
    assert [sheet['收发流水'][f'G{i}'].value for i in (2, 3)] == [sending['request_id']] * 2
    undo = dict(command(final, 'SEND_BACK', 25, 1), reverse_id=final['entries'][0]['id'], note='更正乙厂')
    ok(client.post(URL, json=undo))
    corrected = view(client)
    assert [(r['due'], r['empty']) for r in corrected['suppliers']] == [(60, 20), (50, 30)]
    assert sum(e['quantity'] for e in corrected['entries'] if e['source_no'] == sending['request_id']) == 60
    assert corrected['entries'][0]['original_id'] == undo['reverse_id']
    export = client.get(URL + '/export', params=dict(**PARAMS, revision=corrected['revision']))
    rows = load_workbook(BytesIO(export.content))['收发流水'].values
    assert sum(row[5] for row in rows if row[6] == sending['request_id']) == 60
