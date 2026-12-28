"""Kingdee cutting intake through the public routes, isolated SQLite only."""
from base64 import b64decode
from io import BytesIO
import json

import openpyxl
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cutting_ops import CuttingCommand, CuttingMaster
from app.services import cutting_ops
from test_cutting_ops import BASE, client, command, create, material_body, state, user

URL = BASE + '/kingdee-import'


def workbook(change=None):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = '001-样本'
    sheet.append(['物料编码', '物料名称', '属性', '单位', '用量'])
    for n in range(1, 3):
        sheet.append([f'04-08-00{n}', f'001-样本 第{n}款', '自制', '套', 0])
        sheet.append(['04-10-001', '车缝', '自制', '套', 1])
        sheet.append(['04-01-001', '耳裁片', '自制', 'Pcs', 2])
        sheet.append(['01-001', '白布', '外购', '码', 0.0008])
        sheet.append(['04-01-002', '身裁片', '自制', 'Pcs', 1])
        sheet.append(['01-001', '白布', '外购', '码', 0.0647])
        sheet.append(['04-04-001', '刺绣', '委外', '套', 1])
        sheet.append(['01-002', '绣布', '外购', '码', 0.002])
    other = book.create_sheet('002')
    for d, code, name, attr, unit, n in [
        (0, '04-08-003', '002 试样', '自制', '套', 0),
        (1, '04-10-002', '车缝', '自制', '套', 1),
        (2, '04-01-003', '后身裁片', '自制', 'Pcs', 1),
        (3, '04-06-001', '贴合布', '外购', '码', 0.012),
    ]:
        other.append([None, d, code, name, attr, '', '', unit, n, int(d > 0), n or 1, '', n or 1])
    if change:
        change(book)
    result = BytesIO()
    book.save(result)
    return result.getvalue()


def upload(p, data, path='preview', **fields):
    return p.post(URL + '/' + path, data={'factory_id': 'huakang-c', **fields},
                  files={'bom_file': ('金蝶.xlsx', data)})


def fields(pr):
    return command(fingerprint=pr['fingerprint'], file_sha256=pr['file_sha256'], create_materials=bool(pr['missing']))


def test_group_draft_aggregate_per_set_and_recover(client):
    content = workbook()
    pr = upload(client, content).json()
    assert len(pr['styles']) == 3 and len(pr['missing']) == 2
    first = pr['styles'][0]
    assert first['pieces'] == 3 and first['yards'] == '0.0655' and first['item_no'] == '001-样本'
    assert first['materials'][0]['rows'] == [5, 7] and first['excluded'][-1]['fabric']
    with Session(client.engine) as db:
        assert not db.scalar(select(CuttingMaster))
    cmd = fields(pr)
    assert upload(client, content, 'confirm', **(cmd | {'create_materials': False})).status_code == 409
    result = upload(client, content, 'confirm', **cmd)
    assert result.status_code == 200, result.text
    assert 'original_base64' not in result.json()
    assert upload(client, content, 'confirm', **cmd).json() == result.json()
    assert not upload(client, content).json()['fingerprint']
    restored = client.post(URL + '/recover', json={'command': cmd | {'file_name': '金蝶.xlsx'}})
    assert restored.json() == dict(state='committed', result=result.json())
    with Session(client.engine) as db:
        assert b64decode(db.get(CuttingCommand, cmd['operation_id']).result['original_base64']) == content
        items = list(db.scalars(select(CuttingMaster)))
        assert len(items) == 5
        draft = cutting_ops.view(db, next(m for m in items if m.code == 'KD-04-08-001'))
        assert draft['status'] == 'draft' and draft['data']['requirements'][0]['quantity_per_set'] == '0.0655'
    assert state(client, draft, 'published').status_code == 200


@pytest.mark.parametrize('change', [
    lambda b: setattr(b.active['E5'], 'value', '=1+1'),
    lambda b: setattr(b.active['E5'], 'value', 0),
    lambda b: setattr(b.active['D5'], 'value', '米'),
    lambda b: setattr(b.active['A10'], 'value', '04-08-001'),
    lambda b: setattr(b.active['B7'], 'value', '同码异名'),
    lambda b: setattr(b['002']['B4'], 'value', 2),
    lambda b: setattr(b['002']['J4'], 'value', 0),
    lambda b: setattr(b['002']['K4'], 'value', 2),
    lambda b: [setattr(b['002'][col+'3'], 'value', 2) for col in 'IKM'],
    lambda b: setattr(b['002'], 'sheet_state', 'hidden'),
    lambda b: b.create_sheet('遗漏').append(['请勿漏掉']),
])
def test_malformed_batch_is_blocked(client, change):
    assert upload(client, workbook(change)).status_code == 422


def test_rights_factory_and_material_drift(client):
    content = workbook()
    assert upload(client, content, factory_id='huakang-d').status_code == 422
    client.cutting_auth['user'] = user('read', 'master_write')
    assert upload(client, content).status_code == 403
    client.cutting_auth['user'] = user('read', 'bom_write', department='engineering')
    assert not upload(client, content).json()['fingerprint']
    client.cutting_auth['user'] = user('read', 'master_write', 'bom_write')
    cmd = fields(upload(client, content).json())
    create(client, material_body('01-001'))
    assert upload(client, content, 'confirm', **cmd).status_code == 409
    assert not upload(client, content).json()['fingerprint']


def select_style(*edits, code='KD-04-08-001'):
    return json.dumps([dict(code=code, edits=list(edits))], ensure_ascii=False)


def test_edit_selection_pins_units_and_keeps_noncutting_audit(client):
    material = create(client)
    content = workbook()
    selection = select_style(
        dict(row=5, deleted=True),
        dict(row=0, material_id=material['id'], material_version=1, part='04-01-001',
             unit='米', quantity='0.123456', department='裁床'),
        dict(row=7, part='04-01-002', unit='码', quantity='0.1', department='裁床'),
        dict(row=9, department='手工', quantity='1.25', unit='码'))
    preview = upload(client, content, selection=selection).json()
    assert len(preview['styles']) == 1 and preview['styles'][0]['yards'] == '0.1'
    assert [m['code'] for m in preview['missing']] == ['01-001']
    cmd = fields(preview) | dict(selection=selection)
    tampered = cmd | dict(selection=selection.replace('1.25', '2.25'))
    assert upload(client, content, 'confirm', **tampered).status_code == 409
    result = upload(client, content, 'confirm', **cmd)
    assert result.status_code == 200, result.text
    assert result.json()['codes'] == ['KD-04-08-001'] and 'import_audit' not in result.json()
    assert upload(client, content, 'confirm', **tampered).status_code == 409
    assert upload(client, content, 'confirm', **cmd).json() == result.json()
    recovered = client.post(URL + '/recover', json={'command': cmd | {'file_name': '金蝶.xlsx'}})
    assert recovered.json()['result'] == result.json()
    with Session(client.engine) as db:
        receipt = db.get(CuttingCommand, cmd['operation_id'])
        changes = receipt.result['import_audit']['changes']['KD-04-08-001']
        assert receipt.actor_id and receipt.created_at and receipt.result['import_audit']['reason'] == cmd['reason']
        assert changes[0]['before']['row'] == 5 and changes[0]['after'] is None
        assert changes[2]['after']['department'] == '手工' and changes[3]['before'] is None
        draft = cutting_ops.view(db, db.scalar(select(CuttingMaster).where(CuttingMaster.kind == 'bom')))
        assert [(r['quantity_per_set'], r['unit']) for r in draft['data']['requirements']] == [
            ('0.1', '码'), ('0.123456', '米')]
    assert state(client, draft, 'published').status_code == 200
    batch = upload(client, content).json()
    assert batch['styles'][0]['exists'] and not batch['fingerprint']
    remaining = select_style(code='KD-04-08-002')
    client.cutting_auth['user'] = user('read', 'bom_write', department='engineering')
    pr = upload(client, content, selection=remaining).json()
    assert pr['fingerprint'] and not pr['missing']
    assert upload(client, content, 'confirm', selection=remaining, **fields(pr)).json()['codes'] == ['KD-04-08-002']


@pytest.mark.parametrize('selection', [
    '[]', 'null', 'invalid', select_style(code='unknown'),
    '[{"code":"KD-04-08-001","edits":[]},{"code":"KD-04-08-001","edits":[]}]',
    select_style(dict(row=5, deleted=True)),
    select_style(dict(row=9, deleted=True), dict(row=9, deleted=True)),
    select_style(dict(row=13, deleted=True)),
    select_style(dict(row=4, deleted=True)),
    select_style(dict(row=0, quantity='1', unit='码', department='裁床', part='04-01-001')),
    select_style(dict(row=5, quantity='0', unit='码', department='裁床', part='04-01-001')),
    select_style(dict(row=5, quantity='0.0000001', unit='码', department='裁床', part='04-01-001')),
    select_style(dict(row=5, quantity='1', unit='米', department='裁床', part='04-01-001')),
    select_style(dict(row=5, quantity='1', unit='码', department='裁床', part='other')),
    select_style(dict(row=5, quantity='1', unit='码', department='车缝')),
])
def test_invalid_edits_cannot_drop_coverage_or_cross_styles(client, selection):
    assert upload(client, workbook(), selection=selection).status_code == 422
    with Session(client.engine) as db:
        assert not db.scalar(select(CuttingMaster))


def test_reuse_upload_without_a_catalog_and_reassign_auxiliary(client):
    content = workbook(lambda b: b.active.append(['02-001', '白色强力线', '外购', '码', 2]))
    selection = select_style(
        dict(row=0, source_row=13, part='04-01-001', quantity='0.005', department='裁床', unit='码'),
        dict(row=18, department='车缝', unit='码', quantity='1.5'), code='KD-04-08-002')
    pr = upload(client, content, selection=selection).json()
    assert pr['fingerprint'] and pr['styles'][0]['yards'] == '0.0705'
    assert pr['styles'][0]['materials'][0]['parts'] == ['04-01-001', '04-01-002']
    assert pr['styles'][0]['lines'][-2]['department'] == '车缝'
    assert list(pr['materials']) == ['01-001']
    assert upload(client, content, selection=selection.replace('13', '5')).status_code == 422
    assert upload(client, content, selection=selection.replace('13', '18')).status_code == 422
    assert upload(client, content, 'confirm', selection=selection, **fields(pr)).status_code == 200


def test_catalog_row_cannot_mask_conflicting_supply_attributes(client):
    def change(book):
        sheet = book.active
        sheet['A9'], sheet['B9'], sheet['C9'] = '01-001', '白布', '委外'
    content = workbook(change)
    body = material_body('01-001')
    body['data'].update(name='白布', unit='码')
    m = create(client, body)
    common = dict(row=0, part='04-01-001', quantity='0.1', department='裁床', unit='码')
    catalog = dict(**common, material_id=m['id'], material_version=m['version'])
    outsourced = dict(**common, source_row=9)
    for selection in [select_style(catalog, outsourced), select_style(outsourced, catalog)]:
        response = upload(client, content, selection=selection)
        assert response.status_code == 422 and '供料属性冲突' in response.json()['detail']
    assert upload(client, content, selection=select_style(catalog)).json()['styles'][0]['materials'][0]['attribute'] == '外购'


def test_selection_rejects_stale_or_inactive_material(client):
    m = create(client)
    content = workbook()
    selection = select_style(dict(row=5, material_id=m['id'], material_version=1, part='04-01-001',
                                  unit='米', quantity='0.1', department='裁床'))
    pr = upload(client, content, selection=selection).json()
    assert pr['fingerprint']
    assert state(client, m, 'inactive').status_code == 200
    assert upload(client, content, 'confirm', selection=selection, **fields(pr)).status_code == 409


def test_rollback_and_fence(client, monkeypatch):
    content = workbook()
    cmd = fields(upload(client, content).json())
    save = cutting_ops.save

    def fail_later(db, actor, body):
        if body.code == 'KD-04-08-002':
            raise RuntimeError('simulated failure')
        return save(db, actor, body)

    monkeypatch.setattr(cutting_ops, 'save', fail_later)
    with pytest.raises(RuntimeError, match='simulated'):
        upload(client, content, 'confirm', **cmd)
    with Session(client.engine) as db:
        assert not db.scalar(select(CuttingMaster))
    assert client.post(URL + '/recover', json={'command': cmd | {'file_name': '金蝶.xlsx'}}).json()['state'] == 'abandoned'
    assert upload(client, content, 'confirm', **cmd).status_code == 409
