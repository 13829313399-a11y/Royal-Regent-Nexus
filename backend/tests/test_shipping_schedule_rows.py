import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.shipping_mail import ShippingTask
from app.services.auth import AuthContext, AuthGrantContext
from app.services.shipping_mail_service import expand_schedule_rows, schedule_rows


def task(items: list[dict] | None, **overrides):
    base = dict(
        id='task-1', so_number='SHZ8265013', customer='ZURU', container_type='1*40HQ',
        port='盐田', destination_country='美国', planned_ship_date='2026-11-20',
        si_deadline='2026-11-18T17:00', cutoff_date='2026-11-19T12:00', status='review',
        items_json=json.dumps(items or [], ensure_ascii=False),
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_same_code_with_two_contracts_expands_to_two_rows():
    rows = expand_schedule_rows([task([
        {'product_code': '77903TQ1', 'contract_no': 'CT-2026-001', 'quantity': 600},
        {'product_code': '77903TQ1', 'contract_no': 'CT-2026-002', 'quantity': 400},
    ])])

    assert [row['contract_no'] for row in rows] == ['CT-2026-001', 'CT-2026-002']
    assert [row['product_code'] for row in rows] == ['77903TQ1', '77903TQ1']
    assert [row['quantity'] for row in rows] == [600, 400]
    assert {row['task_id'] for row in rows} == {'task-1'}
    assert {row['so_number'] for row in rows} == {'SHZ8265013'}


def test_item_without_contract_keeps_the_row_with_an_empty_contract():
    rows = expand_schedule_rows([task([{'product_code': '40624', 'quantity': 5280}])])
    assert len(rows) == 1
    assert rows[0]['contract_no'] == ''
    assert rows[0]['product_code'] == '40624'


def test_task_without_items_still_renders_one_row():
    rows = expand_schedule_rows([task([])])
    assert len(rows) == 1
    assert rows[0]['product_code'] == '' and rows[0]['contract_no'] == ''
    assert rows[0]['so_number'] == 'SHZ8265013'


def test_non_dict_items_are_ignored():
    rows = expand_schedule_rows([task(['坏数据', {'product_code': 'A-1', 'contract_no': 'CT-1'}])])  # type: ignore[list-item]
    assert [row['product_code'] for row in rows] == ['A-1']


def test_rows_preserve_task_fields_for_the_table():
    rows = expand_schedule_rows([task([{'product_code': 'A-1', 'contract_no': 'CT-1', 'cbm': 1.5}])])
    row = rows[0]
    assert row['port'] == '盐田'
    assert row['destination_country'] == '美国'
    assert row['planned_ship_date'] == '2026-11-20'
    assert row['container_type'] == '1*40HQ'
    assert row['status'] == 'review'
    assert row['cbm'] == 1.5


def test_exact_pair_only_reads_matching_factory_schedule_rows():
    engine = create_engine('sqlite://')
    ShippingTask.__table__.create(engine)
    permissions = frozenset({'shipping:read'})
    user = AuthContext(
        id='tester', username='test', display_name='测试员', roles=('船务',), role_codes=('shipping',),
        permissions=permissions, factory_scopes=('huaxing',), department_scopes=('*',),
        grants=(AuthGrantContext('shipping', '船务', 'huaxing', '*', permissions),),
    )
    cargo = {
        'contract_no': '00012', 'product_code': 'A 001', 'declare_code': 'DECL-001', 'customer_po': '0007',
        'gross_weight': 120, 'net_weight': 98, 'coefficient': 16, 'country': '德国', 'brand': '排期品牌',
        'quantity': 192, 'cartons': 12, 'cbm': 1.2,
    }

    def schedule_task(task_id, items, factory_id='huaxing', source='schedule', created_at='2026-11-01', **fields):
        return ShippingTask(
            **vars(task(items, id=task_id, **fields)), factory_id=factory_id, source=source,
            source_group_key=task_id, shipment_mode='container', warnings_json='[]',
            created_at=created_at, updated_at=created_at,
        )

    with Session(engine) as db:
        db.add_all([
            schedule_task('schedule-first', [cargo, {**cargo, 'product_code': 'A 0010'}, {**cargo, 'contract_no': '00013'}]),
            schedule_task('schedule-second', [{**cargo, 'quantity': 384}], planned_ship_date='2026-11-21'),
            schedule_task('schedule-newer', [{**cargo, 'quantity': 576}], created_at='2026-11-02'),
            schedule_task('schedule-undated', [cargo], planned_ship_date='', created_at='2026-12-01'),
            schedule_task('manual', [cargo], source='manual'),
            schedule_task('other-factory', [cargo], factory_id='huadeng'),
        ])
        db.commit()

        result = schedule_rows(db, user, 'huaxing', contract_no=' 00012 ', product_code=' a 001 ')
        assert result['tasks'] == 4
        assert [(row['task_id'], row['quantity']) for row in result['rows']] == [
            ('schedule-second', 384), ('schedule-newer', 576), ('schedule-first', 192), ('schedule-undated', 192),
        ]
        expected_fields = ('contract_no', 'product_code', 'declare_code', 'customer_po', 'country', 'brand', 'gross_weight', 'net_weight')
        assert {field: result['rows'][1][field] for field in expected_fields} == {field: cargo[field] for field in expected_fields}
        assert len(schedule_rows(db, user, 'huaxing')['rows']) == 6
        assert schedule_rows(db, user, 'huaxing', contract_no='12', product_code='A 001')['rows'] == []
        with pytest.raises(HTTPException) as missing_code:
            schedule_rows(db, user, 'huaxing', contract_no='00012')
        assert missing_code.value.status_code == 422
        with pytest.raises(HTTPException) as other_factory:
            schedule_rows(db, user, 'huadeng', contract_no='00012', product_code='A 001')
        assert other_factory.value.status_code == 403
