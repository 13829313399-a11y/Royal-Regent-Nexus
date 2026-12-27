from semi_test_client import make_client
from semi_test_client import login_as, ROLES
from test_warehouse_operations import workspace, BASE
from test_semi_rework_and_closures import submit, snapshot
from semi_packaging_fixture import source_command, source_body, source_submit, source_actor
from test_semi_batch4 import read
from test_semi_f3_month import save


def test_packaging_actual_source_split_and_safe_return(monkeypatch):
    monkeypatch.setitem(ROLES, 'keeper2', ('huakang-c', ['read', 'operate'], False))
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        a = submit(c, 'RECEIPT', quantity='25', business_date='2026-11-29', source_no='F3-PACK-R')
        p = submit(
            c,
            'PACK_SEND',
            batch_id=a['id'],
            quantity='25',
            business_date='2026-11-30',
            source_no='F3-PACK-25',
        )
        old = snapshot(c)
        body = source_body(
            c,
            'PACK_RECEIVE',
            original_id=p['id'],
            quantity='18',
            business_date='2026-12-01',
            source_no='PACK-001',
        )
        for role in ('keeper', 'keeper2', 'supervisor', 'admin'):
            login_as(c, role)
            assert c.post(BASE + '/semi/documents', json=body).status_code == 403
        assert snapshot(c) == old
        source_command(body, 403, source_actor('huakang-d'))
        source_command(body, 403, source_actor(permission=False))
        s = source_command(body)
        assert source_command(body) == s
        changed = body | {
            'request_id': str(__import__('uuid').uuid4()),
            'expected_revision': workspace(c, 'semi')['revision'],
        }
        source_command(changed, 409)
        source_submit(c, 'PACK_RECEIVE', 409, original_id=p['id'], quantity='8', business_date='2026-12-01')
        notice = source_submit(
            c,
            'PACK_RETURN_NOTICE',
            original_id=p['id'],
            quantity='4',
            business_date='2026-12-02',
            pack_return_class='UNSIGNED',
        )
        assert snapshot(c)[0][a['id']]['quantity'] == '0'
        login_as(c, 'keeper')
        returned = submit(
            c,
            'RETURN',
            original_id=p['id'],
            quantity='4',
            business_date='2026-12-03',
            pack_return_notice_id=notice['id'],
        )
        submit(
            c,
            'RETURN',
            409,
            original_id=p['id'],
            quantity='1',
            business_date='2026-12-03',
            pack_return_notice_id=notice['id'],
        )
        bad_notice = source_submit(
            c,
            'PACK_RETURN_NOTICE',
            original_id=p['id'],
            quantity='7',
            business_date='2026-12-03',
            pack_return_class='DEFECT',
        )
        bad = submit(
            c,
            'DEFECT_RETURN',
            original_id=p['id'],
            quantity='7',
            business_date='2026-12-03',
            pack_sign_id=s['id'],
            pack_return_notice_id=bad_notice['id'],
        )
        stock, docs, _ = snapshot(c)
        q = docs[p['id']]
        assert [
            q['data']['quantity'],
            q['received_quantity'],
            q['returned_quantity'],
            q['defect_returned_quantity'],
        ] == ['25', '18', '4', '7']
        assert int(q['data']['quantity']) - int(q['received_quantity']) - int(q['returned_quantity']) == 3
        assert int(q['received_quantity']) - int(q['defect_returned_quantity']) == 11
        assert (
            stock[returned['id']]['quantity'] == '4'
            and stock[bad['id']]['quantity'] == '7'
            and stock[bad['id']]['available_quantity'] == '0'
        )
        assert (
            docs[notice['id']]['actual_returned'] == '4' and docs[bad_notice['id']]['actual_returned'] == '7'
        )
        login_as(c, 'supervisor')
        assert submit(c, 'PACK_CLOSE', 403, original_id=p['id'], quantity='')['detail']
        assert submit(c, 'CORRECTION', 403, original_id=s['id'], business_date='2026-12-04')['detail']
        source_submit(c, 'CORRECTION', 409, original_id=s['id'], business_date='2026-12-04')
        save(
            '包装-25-18-4-7.json',
            {'stock': stock, 'docs': docs, 'period': read(c, 'records', month='2026-11')},
        )
