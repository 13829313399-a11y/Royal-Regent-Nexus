"""Supplementary proof of exact target authorization and historical lock hint."""

from datetime import datetime
from zoneinfo import ZoneInfo
from uuid import uuid4
import importlib
from semi_test_client import login_as, ROLES
from test_semi_rework_and_closures import submit, snapshot
from test_semi_batch3 import create_count, inventory, lines, URL, FACTORY
from test_semi_count03 import run, targets, seed_legacy_cross_month_save
from test_semi_batch4 import read, URL as CLOSING
from semi_test_client import make_client


def test_assignee_read_is_bounded_and_handover_rechecks_current_permission(monkeypatch):
    from sqlalchemy import select
    from app.models.auth import AuthUserRole, AuthUser
    from app import db

    monkeypatch.setitem(ROLES, 'keeper2', ('huakang-c', ['read', 'operate'], False))
    with make_client(monkeypatch) as c:
        with db.SessionLocal() as session:
            for u in session.scalars(select(AuthUser).where(AuthUser.username.in_(['keeper', 'keeper2']))):
                u.display_name = '虚构同名'
            session.commit()
        login_as(c, 'supervisor')
        a = submit(c, 'RECEIPT', lot='RPR01-AUTH', quantity='10')
        d = create_count(c, a['id'])
        assert inventory(c)['assignees'] == []
        listing = targets(c, '')
        assert len(listing) <= 50 and {'keeper', 'keeper2', 'supervisor'} <= {r['username'] for r in listing}
        assert not {'other', 'readonly'} & {r['username'] for r in listing}
        assert {x['username'] for x in targets(c, '同名')} == {'keeper', 'keeper2'}
        assert targets(c, '%') == [] and targets(c, '_') == []
        candidates = targets(c, '虚构同名')
        assert {x['username'] for x in candidates} == {'keeper', 'keeper2'}
        assert targets(c, 'other') == [] and targets(c, 'readonly') == []
        target = next(x['id'] for x in candidates if x['username'] == 'keeper2')
        with db.SessionLocal() as session:
            binding = session.scalar(select(AuthUserRole).where(AuthUserRole.user_id == target))
            session.delete(binding)
            session.commit()
        run(c, d, 'HANDOVER', 403, target_id=target, reason='虚构撤权负例')
        assert inventory(c)['counts'][0]['owner_id'] == d['owner_id']
        assert targets(c, 'keeper2') == [] and target not in {r['id'] for r in targets(c, '')}
        login_as(c, 'keeper')
        r = c.get(URL + '/assignees', params={**FACTORY, 'q': '虚构同名'})
        assert r.status_code == 403
        print('same-name exact lookup, permission withdrawn before transfer: 403, old owner unchanged')


def test_single_and_multi_historical_mismatch_remain_lock_blocked(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        a = submit(c, 'RECEIPT', lot='RPR01-MONTH-A', quantity='10', business_date='2026-11-10')
        b = submit(c, 'RECEIPT', lot='RPR01-MONTH-B', quantity='10', business_date='2026-11-10')
        service = importlib.import_module('app.services.semi_inventory_setup')

        def nov():
            return datetime(2026, 11, 28, 8, tzinfo=ZoneInfo('Asia/Shanghai'))

        with monkeypatch.context() as mp:
            mp.setattr(service, 'business_now', nov)
            d = create_count(c, a['id'])
        run(c, d, 'SAVE', 409, lines=lines(d, ['10']), business_date='2026-12-02')
        d = seed_legacy_cross_month_save(d, '2026-12-02', '10')
        d, _ = run(c, d, 'POST', lines=lines(d, ['10']))
        old = read(c, 'records', month='2026-11')
        new = read(c, 'records', month='2026-12')
        expect = {
            'count_no': d['count_no'],
            'status': 'DRAFT',
            'blocking_month': '2026-11',
            'latest_date': '2026-12-02',
            'latest_status': 'POSTED',
            'historical_mismatch': True,
        }
        assert old['unfinished_counts'] == [expect] and new['unfinished_counts'] == []
        r = c.post(
            CLOSING + '/lock',
            json={
                **FACTORY,
                'month': '2026-11',
                'request_id': str(uuid4()),
                'expected_version': old['verification_version'],
                'confirmed': True,
                'note': '历史原月核对',
            },
        )
        assert r.status_code == 409
        with monkeypatch.context() as mp:
            mp.setattr(service, 'business_now', nov)
            second = create_count(c, b['id'])
        old2 = read(c, 'records', month='2026-11')
        assert len(old2['unfinished_counts']) == 2 and expect in old2['unfinished_counts']
        assert any(
            x['count_no'] == second['count_no'] and not x['historical_mismatch']
            for x in old2['unfinished_counts']
        )
        assert snapshot(c)[0][a['id']]['quantity'] == '10'
        print('historical single/latest POSTED, then multi; old month lock still 409; no physical change')
