"""Order-only picking retains upstream schedule links on disposable SQLite."""
from uuid import uuid4

import json
import pytest
from test_molding_sample_api import make_client, login_as
from test_carton_asset_quick import BASE, F, enable, ok, schedule, upload
from test_carton_item_schedule import source_row
from test_carton_supplier_portal import setup_portal, supplier_login, grant_supplier_permissions
from test_carton_procurement_api import _order_payload
from test_carton_mark_asset_images import photo_bytes


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, 'TEST_TMP_DIR', tmp_path)
    for name in ('TEMP', 'TMP', 'TMPDIR', 'COLLABORATION_STORAGE_DIR', 'ASSISTANT_STORAGE_DIR', 'DOCUMENT_TOOLS_STORAGE_DIR'):
        path = tmp_path / name
        path.mkdir()
        monkeypatch.setenv(name, str(path))
    monkeypatch.setenv('DATABASE_URL', 'sqlite:///' + (tmp_path / 'bootstrap.db').as_posix())
    monkeypatch.setenv('ONLINE_DOCUMENTS_ENABLED', 'false')
    monkeypatch.setenv('QC_DEPARTMENT_MANAGED', 'false')


def ref(row):
    return {key: row[key] for key in ('kind', 'id', 'sheet', 'row', 'fingerprint')}


def test_order_scope_excludes_schedule_and_preserves_existing_schedule_links(monkeypatch):
    with make_client(monkeypatch) as client:
        order = setup_portal(client)
        login_as(client, 'admin'); enable(monkeypatch)
        schedule(client, [source_row()])
        def choices(scope, department='pmc-warehouse'):
            return ok(client.get(BASE + '/candidates', params={**F, 'owner_department': department,
                'target_scope': scope}))['items']
        business = choices('PENDING_SCHEDULE', 'sales-business')
        schedule_target = next(row for row in business if row['kind'] == 'SCHEDULE')
        asset = ok(upload(client, association='MANUAL', targets=[ref(schedule_target)],
            target_scope='PENDING_SCHEDULE', sharing_mode='INTERNAL'))
        original = client.get(BASE + '/' + asset['id'] + '/document', params=F).content
        all_choices = choices('ALL')
        warehouse = choices('ORDERS')
        assert any(row['kind'] == 'SCHEDULE' for row in all_choices)
        assert all(row['kind'] != 'SCHEDULE' for row in warehouse)
        key = lambda row: (row['kind'], row['id'], row['sheet'], row['row'])
        assert {key(row) for row in warehouse} == {key(row) for row in all_choices if row['kind'] != 'SCHEDULE'}
        regular = next(row for row in warehouse if row['kind'] == 'REGULAR' and row['id'] == order['id'])
        def change(targets):
            return client.post(BASE + '/' + asset['id'] + '/associations', params=F, json=dict(
                revision=asset['revision'], request_id=uuid4().hex, target_scope='ORDERS', targets=targets))
        assert change([ref(schedule_target)]).status_code == 404
        asset = ok(change([ref(regular)]))
        assert {(row['kind'], row['id']) for row in asset['targets']} == {
            ('SCHEDULE', schedule_target['id']), ('REGULAR', order['id'])}
        asset = ok(change([]))
        assert [(row['kind'], row['id'], row['sheet'], row['row']) for row in asset['targets']] == [key(schedule_target)]
        assert client.get(BASE + '/' + asset['id'] + '/document', params=F).content == original
        grant_supplier_permissions(permissions=('carton_asset:read', 'carton_asset:manage'))
        supplier_login(client)
        supplier_all = choices('ALL', 'supplier')
        supplier_orders = choices('ORDERS', 'supplier')
        assert any(row['kind'] == 'REGULAR' and row['id'] == order['id'] for row in supplier_orders)
        assert all(row['kind'] != 'SCHEDULE' for row in supplier_orders)
        assert {key(row) for row in supplier_orders} == {key(row) for row in supplier_all if row['kind'] != 'SCHEDULE'}


def test_warehouse_prebinds_once_and_follows_the_exact_schedule_purchase(monkeypatch):
    with make_client(monkeypatch) as client:
        setup_portal(client)
        login_as(client, 'admin')
        enable(monkeypatch)
        batch = schedule(client, [source_row(), source_row(contract='WAREHOUSE-EXTERNAL', item='ITEM-2')])
        external = batch['parse_summary']['rows'][1]
        ok(client.post('/api/carton-procurement/schedule-order-marks', json={
            **F, 'batch_id': batch['id'], 'source_sheet': external['source_sheet'],
            'source_row': external['source_row'], 'marked': True,
        }))

        def choices(asset=None, scope='WAREHOUSE', department='pmc-warehouse'):
            return ok(client.get(BASE + '/candidates', params={
                **F, 'owner_department': department, 'target_scope': scope, 'asset_id': asset['id'] if asset else '',
            }))['items']

        def associate(asset, refs):
            return client.post(BASE + '/' + asset['id'] + '/associations', params=F, json={
                'revision': asset['revision'], 'request_id': uuid4().hex, 'target_scope': 'WAREHOUSE', 'targets': refs,
            })

        before = choices()
        target = next(row for row in before if row['kind'] == 'SCHEDULE' and row['contract_no'] == '53135')
        assert target['schedule_state'] == 'PENDING' and target['schedule_po'] == '0989551378'
        assert any(row['kind'] == 'SCHEDULE' and row['schedule_state'] == 'EXTERNAL' for row in before)
        assert all(row['kind'] != 'SCHEDULE' for row in choices(scope='ORDERS'))
        opt_in = dict(owner_department='pmc-warehouse', target_scope='WAREHOUSE', sharing_mode='INTERNAL')
        original = ok(upload(client, **opt_in, association='MANUAL', targets=[ref(target)]))
        old = ok(upload(client, **opt_in, association='NONE'))
        assert old['targets'] == []
        old = ok(associate(old, [ref(target)]))
        business = ok(upload(client, association='MANUAL', targets=[ref(target)], target_scope='PENDING_SCHEDULE',
                             sharing_mode='INTERNAL'))
        photos = []
        for color in ('red', 'blue'):
            meta = dict(**opt_in, request_id=uuid4().hex, association='MANUAL', targets=[ref(target)])
            photos.append(ok(client.post(BASE, params=F, data={'metadata': json.dumps(meta)},
                files={'file': (color + '.png', photo_bytes(color=color), 'image/png')})))
        group = ok(client.post('/api/carton-mark/assets/photo-groups', params=F, json={
            'assets': [{'id': photo['id'], 'revision': photo['revision']} for photo in photos],
            'contract_number': '',
        }))
        assert len({photo['photo_group_id'] for photo in group}) == 1
        for photo in photos:
            retained = ok(client.get(BASE + '/' + photo['id'], params=F))
            assert [(row['kind'], row['id']) for row in retained['targets']] == [('SCHEDULE', batch['id'])]

        order = ok(client.post('/api/carton-procurement/orders', json={
            **_order_payload(), 'contract_no': '53135', 'item_no': '0040220-1',
            'product_order_quantity': 360, 'customer_po': '0989551378', 'customer_due_date': '2026-09-17',
            'schedule_source': {'batch_id': batch['id'], 'source_sheet': target['sheet'], 'source_row': target['row']},
        }))
        for asset in (original, old, business):
            same_demand = [row for row in choices(asset) if row['contract_no'] == '53135']
            assert [(row['kind'], row['id'], row['order_no']) for row in same_demand] == [
                ('REGULAR', order['id'], order['order_no']),
            ]
            assert same_demand[0]['association_selected']
            assert same_demand[0]['association_locked'] == (asset['id'] == business['id'])

        assert upload(client, **opt_in, association='MANUAL', targets=[ref(target)]).status_code == 404
        built = next(row for row in choices(original) if row['id'] == order['id'])
        original = ok(associate(original, [ref(built)]))
        assert [(row['kind'], row['id']) for row in original['targets']] == [('SCHEDULE', batch['id'])]
        assert ok(associate(business, []))['targets'][0]['kind'] == 'SCHEDULE'
        assert ok(associate(old, []))['targets'] == []
        assert original['sharing_mode'] == 'INTERNAL'
        assert original['workflow']['status'] == 'PENDING'

        schedule(client, [source_row(contract='OTHER-ROW', item='ITEM-3')])
        files = ok(client.get('/api/carton-mark/assets', params={**F, 'order_id': order['id']}))
        assert {original['id'], business['id'], *(photo['id'] for photo in photos)} == {row['id'] for row in files}
        grant_supplier_permissions(permissions=('carton_asset:read', 'carton_asset:manage'))
        supplier_login(client)
        assert client.get(BASE + '/candidates', params={
            **F, 'owner_department': 'supplier', 'target_scope': 'WAREHOUSE',
        }).status_code == 403


def test_archived_specials_are_readable_by_original_id_but_cannot_be_selected(monkeypatch):
    import hashlib
    from sqlalchemy import event
    from test_carton_order_kind import draft
    client = make_client(monkeypatch)
    from app.db import Base
    from app.models.carton_procurement import CartonSupplier
    from app.models.carton_special_requests import SpecialRequest, SpecialAttachment

    def historical_snapshot(metadata, connection, **kwargs):
        connection.execute(CartonSupplier.__table__.insert().values(id='archived-vendor', factory_id='huaxing',
            supplier_code='OLD', supplier_name='历史东康', status='INACTIVE', created_at='2026-10-01', updated_at='2026-10-01'))
        for identifier, kind in [('synthetic-sample', 'SAMPLE'), ('synthetic-misc', 'WORKSHOP_MISC')]:
            connection.execute(SpecialRequest.__table__.insert().values(id=identifier, factory_id='huaxing',
                supplier_id='archived-vendor', request_no='SP-' + identifier, kind=kind, title='synthetic',
                requester_name='synthetic', workshop_id='', customer_code='DICKIE', customer_name='Dickie',
                purpose='isolated regression', required_date='2026-10-20', status='SENT', revision=2,
                current_version_id='version-' + identifier, created_by='user-admin',
                created_at='2026-10-01T09:12:13', updated_at='2026-10-21T18:45:00'))

            connection.execute(SpecialAttachment.__table__.insert().values(id='file-'+identifier,
                factory_id='huaxing', request_id=identifier, role='REFERENCE', filename='drawing.pdf',
                media_type='application/pdf', content=b'old', sha256=hashlib.sha256(b'old').hexdigest(),
                size=3, version=1, created_by='user-admin', created_at='2026-10-01'))

    event.listen(Base.metadata, 'after_create', historical_snapshot, once=True)
    with client:
        setup_portal(client)
        login_as(client, 'admin'); enable(monkeypatch)
        rows = ok(client.get(BASE + '/candidates', params={**F, 'owner_department': 'pmc-warehouse', 'target_scope': 'ORDERS'}))['items']
        assert not {row['id'] for row in rows} & {'synthetic-sample', 'synthetic-misc'}
        for kind, identifier in [('SAMPLE', 'synthetic-sample'), ('MISC', 'synthetic-misc')]:
            ctx = dict(source='ARCHIVE', kind=kind, id=identifier, issue_id='version-' + identifier)
            result = ok(client.get(BASE, params={**F, 'context': json.dumps(ctx)}))
            assert result['document_label'] == 'SP-' + identifier
            assert [a['id'] for a in result['attachments']] == ['file-'+identifier]
            assert result['anchor'] is None
            assert client.get(BASE, params={**F, 'context': json.dumps(dict(ctx, source='MAIN'))}).status_code == 404
            assert upload(client, association='MANUAL', targets=[dict(kind=kind, id=identifier, fingerprint='0'*64)]).status_code == 404

        # Imported paper numbers can collide across generations. Only the typed ID selects evidence.
        native = ok(client.post('/api/carton-procurement/orders', json=draft()))
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonOrder
        with SessionLocal() as db:
            db.get(CartonOrder, native['id']).order_no = 'SP-synthetic-sample'
            db.commit()
        main = dict(source='MAIN', kind='SAMPLE', id=native['id'])
        args = dict(**F, context=json.dumps(main))
        result = ok(client.get(BASE, params=args))
        assert result['document_label'] == 'SP-synthetic-sample' and not result['attachments']
        assert result['anchor']['id'] == native['id']
        assert client.get(BASE+'/file-synthetic-sample/attachment', params=args).status_code == 404


def test_main_sample_and_misc_mark_targets_keep_kind_factory_and_supplier_issue(monkeypatch):
    from test_carton_order_kind import draft
    with make_client(monkeypatch) as client:
        setup_portal(client)
        login_as(client, 'admin')
        enable(monkeypatch)
        rows = [ok(client.post('/api/carton-procurement/orders', json=dict(draft(kind), customer_code='DICKIE')))
                for kind in ('SAMPLE', 'WORKSHOP_MISC')]
        args = dict(**F, owner_department='pmc-warehouse', target_scope='ORDERS')
        choices = ok(client.get(BASE + '/candidates', params=args))['items']
        picked = [next(value for value in choices if value['id'] == row['id']) for row in rows]
        assert [value['kind'] for value in picked] == ['SAMPLE', 'MISC']
        assert [value['order_no'] for value in picked] == [row['order_no'] for row in rows]
        assert all(value['ordered_at'] for value in picked)
        saved = ok(upload(client, owner_department='pmc-warehouse', target_scope='ORDERS', association='MANUAL',
                          sharing_mode='SUPPLIER', targets=[ref(value) for value in picked]))
        assert {(row['kind'], row['id']) for row in saved['targets']} == {(value['kind'], value['id']) for value in picked}
        grant_supplier_permissions(permissions=('carton_asset:read', 'carton_asset:manage'))
        supplier_login(client)
        external = {**args, 'owner_department': 'supplier'}
        before = ok(client.get(BASE + '/candidates', params=external))['items']
        assert not {value['id'] for value in before} & {row['id'] for row in rows}
        login_as(client, 'admin')
        row = rows[0]
        ok(client.post('/api/carton-procurement/orders/' + row['order_no'] + '/submit-supplier',
                       json=dict(**F, expected_revision=row['revision'])))
        supplier_login(client)
        after = ok(client.get(BASE + '/candidates', params=external))['items']
        assert {(value['kind'], value['id']) for value in after if value['id'] in {r['id'] for r in rows}} == {('SAMPLE', row['id'])}
        foreign = client.get(BASE + '/candidates', params={**external, 'factory_id': 'huakang-b'})
        assert foreign.status_code == 403 or (foreign.status_code == 200 and all(
            value['id'] != row['id'] for value in foreign.json()['items']))

def test_scoped_library_revalidates_real_order_factory_customer_issue_and_empty_schedules(monkeypatch):
    from test_carton_order_kind import draft
    with make_client(monkeypatch) as client:
        issued = setup_portal(client)
        login_as(client, 'admin')
        enable(monkeypatch)
        native = ok(client.post('/api/carton-procurement/orders', json=draft()))
        ctx = dict(source='MAIN', kind='SAMPLE', id=native['id'])
        def read(context, factory='huaxing', department='pmc-warehouse'):
            return client.get(BASE, params=dict(factory_id=factory, owner_department=department, context=json.dumps(context)))
        start = ok(read(ctx))
        assert not start['items'] and start['anchor']['id'] == native['id']
        command = dict(owner_department='pmc-warehouse', target_scope='ORDERS', association='MANUAL',
                       targets=[start['anchor']], order_context=dict(ctx, fingerprint=start['anchor']['fingerprint']))
        asset = ok(upload(client, **command))
        same_name = ok(upload(client, association='NONE'))
        assert [r['id'] for r in ok(read(ctx))['items']] == [asset['id']]
        doc = BASE + '/' + asset['id'] + '/document'
        assert client.get(doc, params=dict(**F, context=json.dumps(ctx))).content == b'synthetic text'
        assert client.get(BASE + '/' + same_name['id'] + '/document', params=dict(**F, context=json.dumps(ctx))).status_code == 404
        other = dict(source='MAIN', kind='REGULAR', id=issued['id'])
        assert client.get(doc, params=dict(**F, context=json.dumps(other))).status_code == 404
        assert read(ctx, factory='huakang-b').status_code in (403, 404)
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonOrder
        from test_carton_mark_assets import seed_order
        from app.models import carton_procurement as models
        with SessionLocal() as db:
            twin = seed_order(db, models, 'foreign-contract-twin', contract=issued['contract_no'],
                              item=issued['item_no'], factory='huakang-a')
            twin_ctx = dict(source='MAIN', kind='REGULAR', id=twin.id)
        purchase_asset = ok(upload(client, association='MANUAL', targets=[ok(read(other))['anchor']], target_scope='ORDERS'))
        assert purchase_asset['id'] in {r['id'] for r in ok(read(other))['items']}
        assert ok(read(twin_ctx, factory='huakang-a'))['items'] == []
        purchase_document = BASE + '/' + purchase_asset['id'] + '/document'
        assert client.get(purchase_document, params=dict(factory_id='huakang-a', context=json.dumps(twin_ctx))).status_code == 404
        with SessionLocal() as db:
            row = db.get(CartonOrder, native['id'])
            row.customer_code = 'DICKIE'; row.customer_name = 'Dickie'
            row.contract_no = 'supplemented'; row.revision += 1
            db.commit()
        assert upload(client, **command).status_code == 409
        changed = ok(read(ctx))
        assert changed['anchor']['fingerprint'] != start['anchor']['fingerprint']
        assert [r['id'] for r in changed['items']] == [asset['id']]
        batch = schedule(client, [source_row()])
        hint = ok(client.get('/api/carton-mark/assets/schedule', params=dict(**F, batch_id=batch['id'])))['rows'][0]
        schedule_ctx = dict(source='SCHEDULE', kind='SCHEDULE', id=batch['id'], sheet=hint['source_sheet'],
                            row=hint['source_row'], fingerprint=hint['source_fingerprint'])
        assert ok(read(schedule_ctx))['items'] == []
        assert read(dict(schedule_ctx, fingerprint='0'*64)).status_code == 409
        supplier_login(client)
        assert read(ctx, department='supplier').status_code in (403, 404)
        assert read(dict(other, issue_id='stale'), department='supplier').status_code == 409


def test_supplement_revokes_submitters_scoped_reads_and_raw_historical_downloads(monkeypatch):
    from test_carton_order_kind import draft
    from test_molding_sample_api import ensure_test_user, grant_permission_override
    from sqlalchemy import select
    with make_client(monkeypatch) as client:
        setup_portal(client)
        login_as(client, 'admin')
        enable(monkeypatch)
        ensure_test_user('engineer')
        ensure_test_user('warehouse_keeper')
        grant_supplier_permissions('user-engineer', permissions=('carton_procurement:special_request_submit',))
        grant_permission_override('engineer', 'carton_asset:read', factory_id='huaxing', department='carton')
        login_as(client, 'engineer')
        payload = draft()
        row = ok(client.post('/api/carton-procurement/orders', json=payload))
        ctx = dict(source='MAIN', kind='SAMPLE', id=row['id'])
        scoped = dict(**F, context=json.dumps(ctx), owner_department='carton')
        assert ok(client.get(BASE, params=scoped))['anchor']['id'] == row['id']
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from app.models.carton_procurement import CartonCustomer
        from app.models.carton_customer_assignment import CartonCustomerAssignment
        from app.models.carton_supplier_portal import SupplierAttachment
        import hashlib
        with SessionLocal() as db:
            cid = db.scalar(select(CartonCustomer.id).where(CartonCustomer.factory_id=='huaxing', CartonCustomer.customer_code=='DICKIE'))
            owner = db.scalar(select(AuthUser.id).where(AuthUser.username=='warehouse_keeper'))
            db.merge(CartonCustomerAssignment(customer_id=cid, user_id=owner, factory_id='huaxing'))
            db.add(SupplierAttachment(id='original', factory_id='huaxing', order_id=row['id'], filename='test.pdf',
                media_type='application/pdf', content=b'original', size=8, version=1, sha256=hashlib.sha256(b'original').hexdigest(),
                created_by=owner, created_at='2026-10-10'))
            db.commit()
        original = '/api/carton-supplier/internal/attachments/original'
        assert client.get(original, params=F).content == b'original'
        login_as(client, 'warehouse_keeper')
        ok(client.patch('/api/carton-procurement/orders/' + row['order_no'],
                        json=dict(payload, customer_code='DICKIE', customer_name='Dickie', expected_revision=row['revision'], reason='补录客户')))
        login_as(client, 'engineer')
        assert client.get(BASE, params=scoped).status_code == 403
        assert client.get(original, params=F).status_code == 403
        assert client.get(BASE+'/original/attachment', params=scoped).status_code == 403

def test_old_purchase_version_reads_only_pinned_sources_and_rejects_new_upload(monkeypatch):
    with make_client(monkeypatch) as client:
        order = setup_portal(client)
        login_as(client, 'admin')
        enable(monkeypatch)
        ctx = dict(source='MAIN', kind='REGULAR', id=order['id'])
        def read(context):
            return ok(client.get(BASE, params=dict(**F, owner_department='pmc-warehouse', context=json.dumps(context))))
        original = read(ctx)
        pinned = dict(ctx, issue_id=original['issue_id'], fingerprint=original['anchor']['fingerprint'])
        command = dict(owner_department='pmc-warehouse', target_scope='ORDERS', association='MANUAL',
                       targets=[original['anchor']], order_context=pinned)
        asset = ok(upload(client, **command))
        route = '/api/carton-procurement/orders/' + order['order_no']
        updated = ok(client.post(route + '/append', json=dict(**F, expected_revision=order['revision'],
                     additional_quantity=120, reason='追加纸箱数量')))
        issued = client.post(route + '/purchase-order-issues.xlsx', json=dict(**F, expected_revision=updated['revision']))
        assert issued.status_code == 200, issued.text
        current = read(ctx)
        assert current['issue_id'] != pinned['issue_id']
        assert not current['items']
        later = ok(upload(client, owner_department='pmc-warehouse', target_scope='ORDERS', association='MANUAL',
                          targets=[current['anchor']]))
        history = read(pinned)
        assert history['anchor'] is None and [r['id'] for r in history['items']] == [asset['id']]
        assert history['items'][0]['linked_document_no'] == original['document_no']
        assert client.get(BASE + '/' + later['id'] + '/document', params=dict(**F, context=json.dumps(pinned))).status_code == 404
        assert upload(client, **command).status_code == 409
