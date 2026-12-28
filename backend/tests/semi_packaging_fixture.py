"""Fictional packaging source test; not a runtime connector or credential."""

from app.services.auth import AuthContext, AuthGrantContext
from app.services.semi_packaging_boundary import PERMISSION, SOURCE
from fastapi import HTTPException
from test_warehouse_operations import payload
from uuid import uuid4


def source_actor(factory='huakang-c', permission=True):
    p = frozenset({PERMISSION}) if permission else frozenset()
    grant = AuthGrantContext(
        'fictional-pkg', '虚构包装岗位', factory, 'packaging', p, binding_id='fictional-pkg-binding'
    )
    return AuthContext(
        'fictional-pkg-actor',
        'fixture-pkg',
        '虚构包装接收人',
        ('虚构包装岗位',),
        ('fixture-pkg',),
        p,
        (factory,),
        ('packaging',),
        (grant,),
        active_permission_codes=p,
        permission_catalog_loaded=True,
    )


def source_body(c, kind, **values):
    return payload(
        c,
        kind,
        'semi',
        source_system=SOURCE,
        source_no='包装虚构回执-' + uuid4().hex,
        source_line='001',
        responsible_person=source_actor().display_name,
        **{k: v for k, v in values.items() if k not in ['responsible_person', 'source_no', 'source_line']},
    ) | {k: v for k, v in values.items() if k in ['source_no', 'source_line']}


def source_submit(c, kind, status=200, **values):
    return source_command(source_body(c, kind, **values), status)


def source_command(body, status=200, actor=None):
    # Other application fixtures recreate the app package for each database.
    # Use the exact same module and session as the currently mounted router.
    from app import db
    from app.services.semi_packaging_boundary import receive
    from app.schemas.warehouse_operations import WarehouseDocumentRequest

    with db.SessionLocal() as s:
        try:
            out = receive(s, actor or source_actor(), WarehouseDocumentRequest(**body))
            assert status == 200, out
            return out
        except HTTPException as e:
            assert status == e.status_code, e.detail
            return {'detail': e.detail}


def legacy_pack_event(c, kind, **values):
    """Seed already-accepted old data only in isolated test fixture; not available on any runtime path."""
    from app import db
    from app.schemas.warehouse_operations import WarehouseDocumentRequest
    from app.services import warehouse_operations as wh
    from app.models.warehouse_operations import WarehouseOperation
    from copy import deepcopy

    with db.SessionLocal() as sess:
        wh.lock_warehouse(sess, 'semi')
        stock, entries = wh.projection(sess, 'semi')
        b = WarehouseDocumentRequest(**payload(c, kind, 'semi', **values))
        data = wh.request_body(b)
        row = {
            'id': 'SF-' + uuid4().hex[:20],
            'kind': kind,
            'sequence': wh.ledger_sequence(sess, 'semi') + 1,
            'business_date': data['business_date'],
            'data': deepcopy(data),
            'actor_name': '虚构历史记录',
            'occurred_at': data['business_date'] + 'T09:00:00',
        }
        wh.apply_entry(stock, entries, row, 'semi')
        record = WarehouseOperation(
            id=row['id'],
            factory_id='huakang-c',
            warehouse='semi',
            sequence=row['sequence'],
            request_id=str(b.request_id),
            request_hash='historical-fixture',
            kind=kind,
            business_date=row['business_date'],
            payload_json=wh.dump(row['data']),
            actor_id='legacy-fixture',
            actor_name=row['actor_name'],
            occurred_at=row['occurred_at'],
        )
        sess.add(record)
        sess.commit()
        return row
