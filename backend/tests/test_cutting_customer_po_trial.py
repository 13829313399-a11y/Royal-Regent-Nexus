"""Huakang C PO to cutting, with the P5b synthetic identities and real auth routes."""
from io import BytesIO

import openpyxl
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import customer_order, customer_order_ledger
from app.models.auth import (AuthPermission, AuthRole, AuthRoleBindingMetadata,
                             AuthRolePermission, AuthUser, AuthUserRole)
from app.models.identity import EmployeeAssignment, IamOrgDepartment
from app.services.customer_order_unified import ITEM_HEADERS, ORDER_HEADERS
from app.services.identity_sources import snapshot_role
from test_cutting_p5b_acceptance import BASE, client, flow, login, ok, role_flow

FACTORY = 'huakang-c'
LEDGER = '/api/customer-order-ledger'
SCOPE = '?factory_id=' + FACTORY


def add_trial_roles(engine):
    """One-time fixture setup. Never used by the application or on startup."""
    if engine.dialect.name != 'sqlite' or not engine.url.database.endswith('cutting.db'):
        raise ValueError('Expected an isolated cutting fixture')
    with Session(engine) as db, db.begin():
        actor = db.get(AuthUser, 'engineering')
        if not actor or actor.username != 'p5b-engineering' or not db.get(AuthUser, 'foreign'):
            raise ValueError('Expected the P5b identities')
        for tag, department, permissions in (
            ('sales', 'sales-business', ['customer_order:read', 'customer_order:write', 'customer_order:dispatch']),
            ('eta', 'pmc-warehouse', ['cutting_ops:eta_write']),
        ):
            key = 'trial-cutting-' + tag
            if not db.get(IamOrgDepartment, (FACTORY, department)):
                db.add(IamOrgDepartment(org_unit_id=FACTORY, department_code=department))
                db.flush()
            assignment = db.scalar(select(EmployeeAssignment).filter_by(
                org_unit_id=FACTORY, department_code=department, user_id=actor.id))
            if not assignment:
                assignment = EmployeeAssignment(id=key, user_id=actor.id, org_unit_id=FACTORY,
                    department_code=department, official_position_title=tag, is_primary=False,
                    valid_from='2020-01-01T00:00:00Z', created_by='fixture', confirmed_by='fixture',
                    created_at='2020-01-01T00:00:00Z', updated_at='2020-01-01T00:00:00Z')
                db.add(assignment)
            db.add(AuthRole(id=key, code=key, name=key))
            for code in permissions:
                if not db.get(AuthPermission, code):
                    db.add(AuthPermission(id=code, code=code, name=code))
            db.flush()
            db.add(AuthUserRole(id=key, user_id=actor.id, role_id=key, factory_id=FACTORY, department=department))
            for code in permissions:
                db.add(AuthRolePermission(id=key + ':' + code, role_id=key, permission_id=code))
            db.flush()
            db.add(AuthRoleBindingMetadata(user_role_id=key, assignment_id=assignment.id,
                role_version_id=snapshot_role(db, key, 'fixture').id, employment_epoch=1,
                source_type='assignment', source_id=assignment.id, reason='隔离环境 PO 联动验收'))


def xlsx(w):
    buf = BytesIO()
    w.save(buf)
    return buf.getvalue()


def test_maxx_trial_to_first_cutting_receipt(role_flow):
    p = role_flow
    p.app.include_router(customer_order.router)
    p.app.include_router(customer_order_ledger.router)
    add_trial_roles(p.engine)
    login(p, 'clerk')
    assert p.get(LEDGER + '/lines' + SCOPE).status_code == 403
    login(p, 'engineering')
    assert p.get(LEDGER + '/lines?factory_id=huakang-d').status_code == 403
    rights = ok(p.get(LEDGER + '/capabilities' + SCOPE))
    assert rights['write'] and rights['read'] and rights['cutting_dispatch_enabled']
    assert not rights['shipment_confirm']
    assert 'eta_write' in ok(p.get(BASE + '/access' + SCOPE))['permissions']
    schedule = openpyxl.Workbook()
    schedule.remove(schedule.active)
    for name in ('ITEM表', '接单表', '正单评审表'):
        sheet = schedule.create_sheet(name)
        for i, label in enumerate(ITEM_HEADERS if name == 'ITEM表' else ORDER_HEADERS, 1):
            sheet.cell(3, i, label)
        sheet['A13'] = '取消单'
        sheet['A15'] = '已走货订单'
    po = openpyxl.Workbook()
    for text in ['MAXX MARKETING', 'P.O. NO. TEST-PO-01', 'S.C. NO. TEST-SC-01',
                 'P.O. DATE 01/12/2026', 'DELIVERY 31/12/2026', 'TEST-001 Sample 100 SET 1.00 100.00']:
        po.active.append([text])
    files = [('po_files', ('test.xlsx', xlsx(po))), ('schedule_file', ('schedule.xlsx', xlsx(schedule)))]
    form = dict(factory_id=FACTORY, received_date='2026-12-01')
    pre = ok(p.post('/api/customer-orders/maxx/preview-batch', data=form, files=files))
    assert pre['summary']['blocked'] == 0
    form.update(confirmed='true', preview_fingerprint=pre['preview_fingerprint'])
    result = ok(p.post(LEDGER + '/imports/maxx', data=form, files=files))
    assert result['created_count'] == 1
    line = result['items'][0]
    url = LEDGER + '/lines/' + line['id'] + '/dispatch' + SCOPE
    other = ok(p.post(url, json={'expected_revision': line['revision'], 'recipients': ['pmc']}))
    assert other['dispatch_status'] == 'sent' and other['cutting_dispatched'] is False
    sent = ok(p.post(url, json={'expected_revision': other['revision'], 'recipients': ['cutting']}))
    assert sent['cutting_dispatched'] is True
    assert p.post(url, json={'expected_revision': other['revision'], 'recipients': ['cutting']}).status_code == 409
    login(p, 'clerk')
    order = ok(p.get(BASE + '/orders/' + line['id'] + SCOPE))
    assert order['current']['data']['order']['product_no'] == 'TEST-001'
    assert 'unit_price_hkd' not in order['current']['data']['order']
