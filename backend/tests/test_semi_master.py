from concurrent.futures import ThreadPoolExecutor
import importlib
from uuid import uuid4

from semi_test_client import login_as
from test_warehouse_operations import BASE, payload, post, workspace
from semi_test_client import make_client


ROOT = BASE + '/semi'


def command(**fields):
    return dict(factory_id='huakang-c', request_id=str(uuid4()), **fields)


def save(client, kind, code, name, status=200, **data):
    response = client.post(
        ROOT + '/master', json=command(kind=kind, code=code, name=name, **{'expected_revision': 0, **data})
    )
    assert response.status_code == status, response.text
    return response.json()


def test_master_snapshots_and_idempotency_leave_business_revision_unchanged(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        draft = payload(
            client,
            'SEMI_RELEASE',
            'semi',
            production_no='PROD-01',
            part='头',
            unit='对',
            process_state='冲棉完成',
            source_department='华康 D',
            contract_no='00067',
            style_no='00012',
            processor_name='东源缝制组',
        )
        unit = save(client, 'UNIT', 'PAIR', '对')
        presets = command()
        seeded = client.post(ROOT + '/master/process-states/presets', json=presets)
        assert seeded.status_code == 200
        assert [(item['code'], item['name'], item['position']) for item in seeded.json()['records']] == [
            ('GX-01', '裁片回仓', 10),
            ('GX-02', '车缝完成', 20),
            ('GX-03', '充棉完成', 30),
            ('GX-04', '手工完成', 40),
            ('GX-05', '待包装', 50),
            ('GX-06', '返修件', 60),
        ]
        assert client.post(ROOT + '/master/process-states/presets', json=presets).json() == seeded.json()
        product = save(client, 'PRODUCT', '00012', '样件', unit_code='PAIR', part='头', style_no='00008')
        assert product['unit_code'] == unit['code']
        partner = save(
            client, 'PARTNER', 'PK001', '包装一组', partner_type='PACKAGING', contact='经办人', phone='001'
        )
        assert partner['partner_type_label'] == '包装部门'
        before = workspace(client, 'semi')
        assert before['revision'] == draft['expected_revision'] == 0
        assert not before['documents']
        release = post(client, draft, 'semi')
        assert release['sequence'] > len(before['locations'])
        assert {
            k: release['data'][k] for k in ('source_department', 'contract_no', 'style_no', 'processor_name')
        } == {k: draft[k] for k in ('source_department', 'contract_no', 'style_no', 'processor_name')}
        update = command(
            kind='UNIT', id=unit['id'], code='PAIR', name='对', status='INACTIVE', expected_revision=1
        )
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
        post(
            client,
            payload(client, 'RECEIPT', 'semi', process_state='车缝完成', contract_no='OTHER'),
            'semi',
            422,
        )
        post(client, payload(client, 'RECEIPT', style_no='OTHER'), status=422)


def test_location_range_keeps_existing_status_and_allows_other_warehouse_codes(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        prefix = ROOT + '/locations'
        location = client.post(
            prefix, json=command(warehouse='一仓', code='a01', status='INACTIVE', expected_revision=0)
        )
        assert location.status_code == 200, location.text
        body = command(warehouse='一仓', bins='A01-A03')
        first = client.post(prefix + '/bulk', json=body)
        assert first.status_code == 200, first.text
        assert first.json() == {'created': 2, 'skipped': 1}
        assert client.post(prefix + '/bulk', json=body).json() == first.json()
        assert client.post(prefix + '/bulk', json={**body, 'bins': 'A01-A04'}).status_code == 409
        assert (
            client.post(prefix + '/bulk', json=command(warehouse='另一仓', bins='A01-A03')).json()['created']
            == 3
        )
        before = workspace(client, 'semi')
        for invalid in ('B02-B01', 'B001-C002', 'A0001-A0501', 'D01,D01'):
            assert (
                client.post(prefix + '/bulk', json=command(warehouse='一仓', bins=invalid)).status_code == 422
            )
        assert workspace(client, 'semi') == before
        data = client.get(ROOT + '/master', params={'factory_id': 'huakang-c'}).json()
        assert (
            next(item for item in data['locations'] if item['id'] == location.json()['id'])['status']
            == 'INACTIVE'
        )
        assert before['revision'] == 0


def test_master_permissions_match_warehouse_and_concurrent_updates_are_serialized(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        loc = save(client, 'PROCESS_STATE', 'SEW', '车缝完成')
        url = ROOT + '/master'
        commands = [
            command(
                kind='PROCESS_STATE',
                id=loc['id'],
                code=loc['code'],
                name=loc['name'],
                expected_revision=1,
                position=position,
            )
            for position in (1, 2)
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lambda body: client.post(url, json=body).status_code, commands)) == [
                200,
                409,
            ]
        assert client.get(url, params={'factory_id': 'huakang-d'}).status_code == 422
        assert client.post(url, json={**commands[0], 'factory_id': 'huakang-d'}).status_code == 422
        api = importlib.import_module('app.api.warehouse_operations')
        with monkeypatch.context() as role:
            role.setattr(
                api, 'can', lambda actor, capability, factory, department: capability.endswith(':read')
            )
            assert client.get(url, params={'factory_id': 'huakang-c'}).json()['can_manage'] is False
            assert client.post(url, json=commands[0]).status_code == 403
            assert (
                client.post(ROOT + '/locations/bulk', json=command(warehouse='一仓', bins='A01')).status_code
                == 403
            )
        monkeypatch.setattr(api, 'can', lambda *args: False)
        assert client.get(url, params={'factory_id': 'huakang-c'}).status_code == 403


def test_semi_master_override_controls_catalog_without_revoking_operations(monkeypatch):
    from dataclasses import replace

    from app import db
    from app.models.auth import AuthUser
    from app.services import auth
    from app.services.warehouse_operations import ledger_sequence

    factory = {'factory_id': 'huakang-c'}
    with make_client(monkeypatch) as client:
        login_as(client, 'keeper')
        with db.SessionLocal() as session:
            keeper = auth.build_auth_context(session, session.get(AuthUser, 'r3-user-keeper'))
        deny = auth.AuthOverrideContext(
            'catalog-deny', 'semi_operations:master', 'deny', 'huakang-c', 'pmc-warehouse'
        )
        catalog = ROOT + '/master'
        locations = ROOT + '/locations'

        def use_override(rule):
            actor = replace(keeper, overrides=(rule,))
            monkeypatch.setitem(client.app.dependency_overrides, auth.get_current_user, lambda: actor)

        use_override(deny)
        before = client.get(catalog, params=factory).json()
        assert before['can_manage'] is False
        permissions = workspace(client, 'semi')['permissions']
        assert permissions['operate'] and not permissions['master'] and not permissions['manage_master']
        with db.SessionLocal() as session:
            sequence = ledger_sequence(session, 'semi')
        save(client, 'UNIT', 'PAIR', '对', 403)
        assert client.post(catalog + '/process-states/presets', json=command()).status_code == 403
        assert client.get(catalog + '/unit-name', params={**factory, 'name': '对', 'unit_id': 'u'}).status_code == 403
        location = command(warehouse='一仓', code='B01', expected_revision=0)
        assert client.post(locations, json=location).status_code == 403
        for suffix in ('/bulk/preview', '/bulk'):
            assert client.post(locations + suffix, json=command(warehouse='一仓', bins='B01-B03')).status_code == 403
        assert client.get(catalog, params=factory).json() == before
        with db.SessionLocal() as session:
            assert ledger_sequence(session, 'semi') == sequence
        post(client, payload(client, 'RECEIPT', 'semi', process_state='车缝完成'), 'semi')
        assert workspace(client, 'semi')['stock'][0]['quantity'] == '10'

        # An unrelated or expired override must not remove the keeper's normal catalog duties.
        for rule in (
            replace(deny, factory_id='huakang-b'),
            replace(deny, department='cutting'),
            replace(deny, valid_until='2020-01-01T00:00:00Z'),
            replace(deny, valid_from='2099-01-01T00:00:00Z'),
        ):
            use_override(rule)
            assert client.get(catalog, params=factory).json()['can_manage'] is True
            assert workspace(client, 'semi')['permissions']['manage_master'] is True
        assert client.post(locations, json=location).status_code == 200
        assert client.get(ROOT + '/fees', params=factory).status_code == 403

        # A retry of a formerly authorized write must re-check access before returning a prior result.
        use_override(replace(deny, factory_id='*', department='*'))
        assert client.post(locations, json=location).status_code == 403
        assert not workspace(client, 'semi')['permissions']['manage_master']
        assert not client.get(catalog, params=factory).json()['can_manage']

        # Master-only users can maintain records but cannot post inventory.
        with db.SessionLocal() as session:
            reader = auth.build_auth_context(session, session.get(AuthUser, 'r3-user-readonly'))
        master = replace(reader, overrides=(replace(deny, effect='allow'),))
        monkeypatch.setitem(client.app.dependency_overrides, auth.get_current_user, lambda: master)
        rights = workspace(client, 'semi')['permissions']
        assert rights['manage_master'] and rights['master'] and not rights['operate']
        save(client, 'UNIT', 'PAIR', '对')
        post(client, payload(client, 'RECEIPT', 'semi', process_state='车缝完成', source_no='R-2'), 'semi', 403)


def test_legacy_same_name_partner_contact_only_keeps_existing_identity(monkeypatch):
    from app import db
    from app.models.warehouse_operations import WarehouseOperation
    from app.services.warehouse_operations import ledger_sequence
    import json

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        original = save(c, 'PARTNER', 'F-021', '同名加工厂', partner_type='EXTERNAL_PROCESSOR', contact='甲')
        # Given pre-existing synthetic contact book, not an API bypass for new creation.
        legacy = {**original, 'id': 'OLD-F022', 'code': 'F-022', 'contact': '乙旧'}
        with db.SessionLocal() as s:
            s.add(
                WarehouseOperation(
                    id='OLD-F022-EVENT',
                    factory_id='huakang-c',
                    warehouse='semi',
                    sequence=ledger_sequence(s, 'semi') + 1,
                    request_id=str(uuid4()),
                    request_hash='legacy-fixture',
                    kind='MASTER_PARTNER',
                    business_date='2026-11-01',
                    payload_json=json.dumps({'records': [legacy], 'result': legacy}),
                    actor_id='fixture',
                    actor_name='虚构旧联系簿',
                    occurred_at='2026-11-01',
                )
            )
            s.commit()
        before = workspace(c, 'semi')['stock']
        changed = save(
            c,
            'PARTNER',
            'F-022',
            '同名加工厂',
            id=legacy['id'],
            expected_revision=1,
            partner_type='EXTERNAL_PROCESSOR',
            contact='乙新',
        )
        assert changed['id'] == legacy['id'] and changed['contact'] == '乙新' and changed['revision'] == 2
        records = c.get(ROOT + '/master', params={'factory_id': 'huakang-c'}).json()['records']
        assert next(r for r in records if r['id'] == original['id'])['contact'] == '甲'
        save(c, 'PARTNER', 'F-023', '同名加工厂', 409, partner_type='EXTERNAL_PROCESSOR')
        other = save(c, 'PARTNER', 'F-024', '另名加工厂', partner_type='EXTERNAL_PROCESSOR')
        save(
            c,
            'PARTNER',
            'F-024',
            '同名加工厂',
            409,
            id=other['id'],
            expected_revision=1,
            partner_type='EXTERNAL_PROCESSOR',
        )
        assert workspace(c, 'semi')['stock'] == before
