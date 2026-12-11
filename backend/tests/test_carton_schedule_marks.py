from types import SimpleNamespace as NS

import pytest

from app.services.carton_schedule_marks import project


def source(**values):
    return dict(source_sheet='ITEM', source_row=4, schedule_customer_code='A', contract_no='SC-001',
                item_no='ITEM-1', customer_po='0001') | values


def file(**values):
    return NS(**(dict(id='FILE', contract_number='SC-001', recognition_source='filename', bound_order_id=None,
                     orders=[], file_name='唛头.pdf', workflow=NS(status='READY')) | values))


def order(**values):
    return NS(**(dict(id='ORDER', factory_id='huaxing', customer_code='A', contract_no='SC-001', item_no='ITEM-1',
                     customer_po='0001') | values))


def test_files_uploaded_before_orders_match_all_rows_of_one_customer_contract_without_writes():
    rows = [source(), source(source_row=5, item_no='ITEM-2', customer_po='0002')]
    asset = file()
    result, originals = project(rows, rows, [], [asset])
    assert [row['status'] for row in result] == ['UPLOADED', 'UPLOADED']
    assert len(originals) == 1 and originals[0]['usage_status'] == 'READY'
    assert asset.orders == [] and asset.bound_order_id is None


@pytest.mark.parametrize('other', [source(schedule_customer_code='B'), source(schedule_customer_code='')])
def test_contract_collision_with_another_or_unbound_customer_requires_review(other):
    result, originals = project([source()], [source(), other], [], [file()])
    assert result[0]['status'] == 'REVIEW' and not originals


def test_contract_numbers_match_completely_and_ignore_only_case_width_and_spacing():
    result, _ = project([source(contract_no=' ｓｃ－００１ ')], [source()], [], [file()])
    assert result[0]['status'] == 'UPLOADED'
    result, _ = project([source(contract_no='SC-0010')], [source()], [], [file()])
    assert result[0]['status'] == 'MISSING'


def test_explicit_binding_only_covers_its_customer_item_and_effective_po():
    row = source()
    asset = file(recognition_source='manual_orders', contract_number='', orders=[NS(id='ORDER')])
    placed = order()
    result, _ = project([row], [row, source(schedule_customer_code='B')], [placed], [asset])
    assert result[0]['status'] == 'UPLOADED'
    for changed in [source(item_no='OTHER'), source(customer_po='0002'), source(customer_po=''), source(schedule_customer_code='B')]:
        result, _ = project([changed], [changed], [placed], [asset])
        assert result[0]['status'] == 'MISSING'
    result, _ = project([row], [row], [], [asset])
    assert result[0]['status'] == 'MISSING'  # Deleted/manual selection never falls back to the contract.


def test_historical_versions_are_not_counted_and_ambiguous_sources_are_not_guessed():
    result, files = project([source()], [source()], [], [file(workflow=NS(status='HISTORY'))])
    assert result[0]['status'] == 'MISSING' and files == []
    result, _ = project([source(contract_no=''), source(schedule_customer_code='')], [], [], [file()])
    assert [row['status'] for row in result] == ['REVIEW', 'REVIEW']


def test_actual_po_orders_only_inherit_explicitly_linked_schedule_materials():
    rows = [source(source_reference='SO-A', schedule_identity='A'),
            source(source_reference='SO-B', schedule_identity='B', source_row=5)]
    asset = file(recognition_source='manual_orders', contract_number='', orders=[NS(id='ORDER')])
    result, _ = project(rows, rows, [order()], [asset])
    assert [item['status'] for item in result] == ['MISSING', 'MISSING']
    result, _ = project(rows, rows, [order()], [asset], {'A': ['ORDER']})
    assert [item['status'] for item in result] == ['UPLOADED', 'MISSING']


@pytest.mark.parametrize('status', ['UNCLASSIFIED', 'DRAFT', 'PENDING', 'HISTORY'])
@pytest.mark.parametrize('manual', [False, True])
def test_only_ready_classification_is_counted_for_contract_and_explicit_order_links(status, manual):
    asset = file(workflow=NS(status=status), **(dict(recognition_source='manual_orders',
        contract_number='', orders=[NS(id='ORDER')]) if manual else {}))
    result, originals = project([source()], [source()], [order()], [asset])
    assert result[0]['status'] == 'MISSING' and result[0]['asset_ids'] == [] and originals == []


def test_mixed_classifications_count_only_confirmed_files():
    result, originals = project([source()], [source()], [], [file(), file(id='DRAFT', workflow=NS(status='DRAFT'))])
    assert result[0]['asset_ids'] == ['FILE'] and [item['id'] for item in originals] == ['FILE']


def test_uploaded_file_cannot_choose_between_customer_codes_on_existing_orders():
    result, files = project([source()], [source()], [order(), order(id='OTHER', customer_code='B')], [file()])
    assert result[0]['status'] == 'REVIEW' and files == []


def test_schedule_api_recognizes_preorder_files_and_rechecks_archive_factory_and_permissions(monkeypatch):
    import importlib
    import json
    from test_molding_sample_api import make_client, login_as
    from test_carton_mark_api import _workbook_bytes
    # This regression exercises legacy contract hints, independently of local rollout flags.
    monkeypatch.setenv('CARTON_ASSET_V1_ENABLED', 'false')
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        db_module = importlib.import_module('app.db')
        model = importlib.import_module('app.models.carton_procurement')
        with db_module.SessionLocal() as db:
            db.add(model.CartonImportBatch(id='PREORDER', factory_id='huaxing', import_type='WEEKLY_SCHEDULE',
                original_filename='schedule.xlsx', source_sha256='s' * 64, status='REQUIRES_REVIEW',
                parse_summary_json=json.dumps({'schedule_customer': {'customer_code': 'A'}, 'rows': [source()]}),
                imported_by='admin', created_at='2026-10-27'))
            db.commit()
        url = '/api/carton-mark/assets/schedule'
        params = dict(factory_id='huaxing', batch_id='PREORDER')
        assert client.get(url, params=params).json()['rows'][0]['status'] == 'MISSING'
        # Contract text in a generically named file is recognized before any purchase exists.
        response = client.post('/api/carton-mark/assets/batch', data={'factory_id': 'huaxing'},
            files=[('files', ('资料.xlsx', _workbook_bytes('SC-001')))])
        assert response.status_code == 200, response.text
        asset = response.json()[0]['asset']
        assert asset and asset['contract_number'] == 'SC-001', response.text
        assert client.get(url, params=params).json()['rows'][0]['status'] == 'MISSING'
        classification_url = f"/api/carton-mark/assets/{asset['id']}/classification"
        for classification, expected in [('READY', 'UPLOADED'), ('PENDING', 'MISSING'), ('READY', 'UPLOADED')]:
            saved = client.put(classification_url, params={'factory_id': 'huaxing'},
                json={'revision': asset['revision'], 'status': classification, 'note': '分类核对'})
            assert saved.status_code == 200, saved.text
            asset = saved.json()
            assert client.get(url, params=params).json()['rows'][0]['status'] == expected
        result = client.get(url, params=params)
        assert result.status_code == 200, result.text
        assert result.json()['rows'][0]['asset_ids'] == [asset['id']]
        assert client.get('/api/carton-procurement/orders', params={'factory_id': 'huaxing'}).json()['total'] == 0
        assert client.get(url, params={**params, 'factory_id': 'huakang-a'}).status_code == 404
        assert client.delete(f"/api/carton-mark/assets/{asset['id']}", params={'factory_id': 'huaxing', 'revision': asset['revision']}).status_code == 204
        assert client.get(url, params=params).json()['rows'][0]['status'] == 'MISSING'
        with db_module.SessionLocal() as db:
            db.get(model.CartonImportBatch, 'PREORDER').status = 'REJECTED'; db.commit()
        assert client.get(url, params=params).status_code == 404
        auth = importlib.import_module('app.services.auth')
        for permission in ('carton_mark:read', 'carton_procurement:read'):
            user = auth.AuthContext(id='mark-reader', username='mark-reader', display_name='资料读取',
                roles=('仓管',), role_codes=('carton_warehouse_keeper',), permissions=frozenset({permission}),
                factory_scopes=('huaxing',), department_scopes=('pmc-warehouse',))
            client.app.dependency_overrides[auth.get_current_user] = lambda: user
            assert client.get(url, params=params).status_code == 403
        client.app.dependency_overrides.clear()


def test_same_batch_current_manual_decisions_are_atomic_and_refresh_the_source_basis(monkeypatch, tmp_path):
    from fastapi import HTTPException
    import json
    from sqlalchemy import select
    from test_carton_inspection_review import ok
    from test_carton_item_schedule import source_row, workbook
    from test_carton_schedule_quantity_matching_acceptance import isolated_client

    factory = {'factory_id': 'huaxing'}
    root = '/api/carton-procurement'
    with isolated_client(monkeypatch, tmp_path) as client:
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonAuditEvent
        from app.services import carton_procurement as core

        rows = [source_row(contract=f'QA-MARK-{i}', item=f'QA-ITEM-{i}', qty=100 + i) for i in range(3)]
        points = [{'source_sheet': '子弹枪ITEM表', 'source_row': number} for number in (4, 5, 6)]

        def upload(filename):
            return ok(client.post(root + '/weekly-imports', params=factory, data={'customer_code': 'DICKIE'},
                                  files={'file': (filename, workbook(rows))}))['id']

        def submit(batch, selected, marked, **options):
            return client.post(root + '/schedule-order-marks/bulk', json={
                **factory, 'batch_id': batch, 'rows': selected, 'marked': marked, **options,
            })

        def events():
            with SessionLocal() as db:
                return [json.loads(event.detail_json) for event in db.scalars(select(CartonAuditEvent)
                        .where(CartonAuditEvent.event_type == 'SCHEDULE_ORDER_MARK_CHANGED')
                        .order_by(CartonAuditEvent.sequence))]

        old_batch = upload('initial.xlsx')
        # Legacy callers omit current_only. The middle line has never been marked.
        assert ok(submit(old_batch, [points[0], points[2]], True))['changed_count'] == 2
        rows[0][7] = 150
        current_batch = upload('changed.xlsx')
        initial_events = events()

        # A later version invalidates the whole selection, including a request to revoke.
        assert submit(old_batch, points, False, current_only=True).status_code == 409
        assert events() == initial_events

        # Even a row already in the target state must undergo the live responsibility check.
        check = core.ensure_customer_operation
        calls = []

        def deny_last(db, user, factory_id, customer):
            check(db, user, factory_id, customer)
            calls.append((factory_id, customer))
            if len(calls) == len(points):
                raise HTTPException(403, '责任范围已变化')

        with monkeypatch.context() as patch:
            patch.setattr(core, 'ensure_customer_operation', deny_last)
            assert submit(current_batch, points, True, current_only=True).status_code == 403
        assert calls == [('huaxing', 'DICKIE')] * len(points)
        assert events() == initial_events

        # Update the changed mark basis and register the new line in one operation.
        # The unchanged third mark keeps its existing audit and is excluded from changed_count.
        response = ok(submit(current_batch, points, True, current_only=True, reason='已核对测试采购凭证'))
        assert response['changed_count'] == 2
        updated = events()[len(initial_events):]
        assert [(event['source_row'], int(event['demand_snapshot']['quantity'])) for event in updated] == [(4, 150), (5, 101)]
        assert len({event['operation_id'] for event in updated}) == 1
        assert all(event['batch_id'] == current_batch and event['reason'] == '已核对测试采购凭证' for event in updated)
        assert ok(submit(current_batch, points, True, current_only=True))['changed_count'] == 0
        assert events() == [*initial_events, *updated]

        # A mixed revoke keeps an already-cleared row as a no-op and clears only selected live marks.
        assert ok(submit(current_batch, [points[1]], False, current_only=True))['changed_count'] == 1
        before_revoke = events()
        assert ok(submit(current_batch, points, False, current_only=True))['changed_count'] == 2
        cleared = events()[len(before_revoke):]
        assert [event['source_row'] for event in cleared] == [4, 6]
        assert len({event['operation_id'] for event in cleared}) == 1
        assert all(event['batch_id'] == current_batch and not event['marked'] for event in cleared)
