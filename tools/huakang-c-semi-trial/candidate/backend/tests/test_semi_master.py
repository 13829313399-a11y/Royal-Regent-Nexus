from concurrent.futures import ThreadPoolExecutor
import importlib
from uuid import uuid4

from test_molding_sample_api import login_as
from test_warehouse_operations import BASE, payload, post, workspace
from warehouse_location_fixtures import make_client


ROOT = BASE + '/semi'


def command(**fields):
    return dict(factory_id='huakang-c', request_id=str(uuid4()), **fields)


def save(client, kind, code, name, status=200, **data):
    response = client.post(ROOT + '/master', json=command(
        kind=kind, code=code, name=name, **{'expected_revision': 0, **data}))
    assert response.status_code == status, response.text
    return response.json()


def test_master_snapshots_and_idempotency_leave_business_revision_unchanged(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        draft = payload(client, 'SEMI_RELEASE', 'semi', production_no='PROD-01', part='头',
                        unit='对', process_state='冲棉完成', source_department='华康 D',
                        contract_no='00067', style_no='00012', processor_name='东源缝制组')
        unit = save(client, 'UNIT', 'PAIR', '对')
        presets = command()
        seeded = client.post(ROOT + '/master/process-states/presets', json=presets)
        assert seeded.status_code == 200
        assert [(item['code'], item['name'], item['position']) for item in seeded.json()['records']] == [
            ('GX-01', '裁片回仓', 10), ('GX-02', '车缝完成', 20), ('GX-03', '充棉完成', 30),
            ('GX-04', '手工完成', 40), ('GX-05', '待包装', 50), ('GX-06', '返修件', 60),
        ]
        assert client.post(ROOT + '/master/process-states/presets', json=presets).json() == seeded.json()
        product = save(client, 'PRODUCT', '00012', '样件', unit_code='PAIR', part='头', style_no='00008')
        assert product['unit_code'] == unit['code']
        partner = save(client, 'PARTNER', 'PK001', '包装一组', partner_type='PACKAGING', contact='经办人', phone='001')
        assert partner['partner_type_label'] == '包装部门'
        before = workspace(client, 'semi')
        assert before['revision'] == draft['expected_revision'] == 0
        assert not before['documents']
        release = post(client, draft, 'semi')
        assert release['sequence'] > len(before['locations'])
        assert {k: release['data'][k] for k in ('source_department', 'contract_no', 'style_no', 'processor_name')} == {
            k: draft[k] for k in ('source_department', 'contract_no', 'style_no', 'processor_name')}
        update = command(kind='UNIT', id=unit['id'], code='PAIR', name='对', status='INACTIVE', expected_revision=1)
        first = client.post(ROOT + '/master', json=update)
        assert first.status_code == 200
        assert client.post(ROOT + '/master', json=update).json() == first.json()
        assert client.post(ROOT + '/master', json={**update, 'status': 'ACTIVE'}).status_code == 409
        save(client, 'UNIT', 'PAIR', '双', 422, id=unit['id'], expected_revision=2)
        save(client, 'UNIT', 'PAIR', '对', 409, id=unit['id'], expected_revision=1)
        assert post(client, draft, 'semi') == release
        active = workspace(client, 'semi')
        assert active['revision'] == release['sequence']
        assert active['documents'][0]['data']['process_state'] == '冲棉完成'
        assert active['documents'][0]['data']['unit'] == '对'
        post(client, payload(client, 'RECEIPT', 'semi', process_state='车缝完成', contract_no='OTHER'), 'semi', 422)
        post(client, payload(client, 'RECEIPT', style_no='OTHER'), status=422)


def test_location_range_keeps_existing_status_and_allows_other_warehouse_codes(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        prefix = ROOT + '/locations'
        location = client.post(prefix, json=command(warehouse='一仓', code='a01', status='INACTIVE', expected_revision=0))
        assert location.status_code == 200, location.text
        body = command(warehouse='一仓', bins='A01-A03')
        first = client.post(prefix + '/bulk', json=body)
        assert first.status_code == 200, first.text
        assert first.json() == {'created': 2, 'skipped': 1}
        assert client.post(prefix + '/bulk', json=body).json() == first.json()
        assert client.post(prefix + '/bulk', json={**body, 'bins': 'A01-A04'}).status_code == 409
        assert client.post(prefix + '/bulk', json=command(warehouse='另一仓', bins='A01-A03')).json()['created'] == 3
        before = workspace(client, 'semi')
        for invalid in ('B02-B01', 'B001-C002', 'A0001-A0501', 'D01,D01'):
            assert client.post(prefix + '/bulk', json=command(warehouse='一仓', bins=invalid)).status_code == 422
        assert workspace(client, 'semi') == before
        data = client.get(ROOT + '/master', params={'factory_id': 'huakang-c'}).json()
        assert next(item for item in data['locations'] if item['id'] == location.json()['id'])['status'] == 'INACTIVE'
        assert before['revision'] == 0


def test_master_permissions_match_warehouse_and_concurrent_updates_are_serialized(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        loc = save(client, 'PROCESS_STATE', 'SEW', '车缝完成')
        url = ROOT + '/master'
        commands = [command(kind='PROCESS_STATE', id=loc['id'], code=loc['code'], name=loc['name'],
                            expected_revision=1, position=position) for position in (1, 2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lambda body: client.post(url, json=body).status_code, commands)) == [200, 409]
        assert client.get(url, params={'factory_id': 'huakang-d'}).status_code == 422
        assert client.post(url, json={**commands[0], 'factory_id': 'huakang-d'}).status_code == 422
        api = importlib.import_module('app.api.warehouse_operations')
        with monkeypatch.context() as role:
            role.setattr(api, 'can', lambda actor, capability, factory, department: capability.endswith(':read'))
            assert client.get(url, params={'factory_id': 'huakang-c'}).json()['can_manage'] is False
            assert client.post(url, json=commands[0]).status_code == 403
            assert client.post(ROOT + '/locations/bulk', json=command(warehouse='一仓', bins='A01')).status_code == 403
        monkeypatch.setattr(api, 'can', lambda *args: False)
        assert client.get(url, params={'factory_id': 'huakang-c'}).status_code == 403
