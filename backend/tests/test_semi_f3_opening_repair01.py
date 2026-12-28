"""One cutoff, normalized source and physical identities across both opening entrances."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from types import SimpleNamespace
from test_semi_batch3 import content, opening_row, template, upload, confirm, inventory
from test_semi_f3_opening03 import C, F, call, ROOT
from test_semi_master import save, command
from semi_test_client import login_as
from test_semi_rework_and_closures import snapshot, submit
from test_semi_f3_month import save as evidence, lock, download
from test_semi_batch4 import read
from semi_test_client import make_client

D1 = '2026-11-30'
D2 = '2026-12-01'


def body(no, day, lot, **extra):
    base = command(
        kind='STOCK',
        source_no=no,
        source_line='0001',
        source_date=day,
        cutoff=day,
        item_code='0007',
        item_name='测试车衣',
        process_state='车缝完成',
        unit='件',
        lot=lot,
        location_id='semi-A01',
        quantity='10',
        evidence='虚构原清册',
    )
    base.update(extra)
    return base


def draft(c, no, day, lot, status=200, **extra):
    return call(c, C, body(no, day, lot, **extra), status)


def preview(c, no, day, lot, **kw):
    b = content(template(c), [opening_row(lot=lot, **kw)])
    p = upload(c, 'preview', b, cutoff_date=day, source_no=no)
    return b, p


def post(c, no, day, lot):
    b, p = preview(c, no, day, lot)
    assert p['new_count'] == 1 and not p['error_count']
    return confirm(c, b, p, cutoff_date=day, source_no=no)


def state(c):
    return inventory(c)['cutoff_state']


def carry_state(c):
    return c.get(C, params=F).json()['cutoff_state']


def act(c, d, yes=True, status=200):
    return call(
        c,
        C + '/decision',
        command(id=d['id'], expected_revision=d['revision'], approve=yes, reason='虚构主管核对'),
        status,
    )


def no_write(c, fn):
    old = snapshot(c)
    result = fn()
    assert snapshot(c) == old
    return result


def find_logs(c, source):
    r = c.get(ROOT + '/documents', params={**F, 'view': 'activity', 'search': source, 'page_size': 100})
    assert r.status_code == 200, r.text
    return r.json()['rows']


def test_excel_first_and_cross_entry_source_physical(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        save(c, 'UNIT', 'EA', '件')
        a = post(c, 'EXCEL-FIRST', D1, 'LOT-X')
        assert state(c) == carry_state(c) == {'status': 'FIXED', 'cutoff': D1, 'dates': [D1]}
        wrong = no_write(c, lambda: draft(c, 'MANUAL-WRONG', D2, 'LOT-Y', 409))
        dup = no_write(c, lambda: draft(c, 'excel-first', D1, 'LOT-Y', 409))
        d = draft(c, 'MANUAL-PHYSICAL', D1, 'lot-x')
        physical = no_write(c, lambda: act(c, d, status=409))
        act(c, d, False)
        d = draft(c, 'MANUAL-LEGAL', D1, 'LOT-Z')
        m = act(c, d)
        assert m['status'] == 'POSTED'
        x, p = preview(c, 'MANUAL-LEGAL', D1, 'LOT-NEW')
        assert p['error_count'] == 1
        x, p2 = preview(c, 'NEW-EXCEL', D1, 'lot-z')
        assert p2['error_count'] == 1
        b, p3 = preview(c, 'EXCEL-FIRST', D1, 'LOT-X')
        assert p3['skip_count'] == 1 and p3['error_count'] == 0
        assert confirm(c, b, p3, cutoff_date=D1, source_no='EXCEL-FIRST')['new_count'] == 0
        assert state(c)['cutoff'] == D1 and len(snapshot(c)[0]) == 2
        submit(c, 'RECEIPT', business_date=D2, source_no='NORMAL-NEW', quantity='3')
        logs = find_logs(c, 'MANUAL-LEGAL')
        for event in ('F3_CARRY_DRAFT', 'F3_CARRY_DECISION'):
            row = next(x for x in logs if x['kind'] == event)
            assert row['data']['source_meta']['opening_record_id'] == d['id']
            assert row['data']['source_meta']['opening_source_line'] == '0001'
        excel_log = next(x for x in find_logs(c, a['batch_no']) if x['kind'] == 'OPENING_IMPORT')
        assert excel_log['data']['source_meta']['opening_batch_no'] == a['batch_no']
        login_as(c, 'readonly')
        assert state(c)['cutoff'] == D1
        assert c.post(C, json=body('NO', D1, 'X')).status_code == 403
        assert (
            c.post(
                C + '/decision', json=command(id=d['id'], expected_revision=1, approve=True, reason='无权')
            ).status_code
            == 403
        )
        login_as(c, 'other')
        assert c.get(C, params=F).status_code == 403
        evidence(
            'R01-Excel先入-跨入口防重与日志.json',
            dict(
                state=carry_state_safe(c),
                wrong=wrong,
                dup=dup,
                physical=physical,
                manual=m,
                excel=a,
                logs=logs,
                excel_log=excel_log,
                preview_source=p,
                preview_physical=p2,
            ),
        )


def carry_state_safe(c):
    login_as(c, 'supervisor')
    return carry_state(c)


def test_manual_first_and_stale_preview_wrong_date(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        save(c, 'UNIT', 'EA', '件')
        late = draft(c, 'PREEXIST-DRAFT', D2, 'LOT-D')
        denied = draft(c, 'DENIED-DRAFT', D2, 'LOT-E')
        act(c, denied, False)
        assert state(c)['status'] == 'UNSET'
        raw, old = preview(c, 'STALE-X', D2, 'LOT-STALE')
        assert old['new_count'] == 1
        a = draft(c, 'MANUAL-FIRST', D1, 'LOT-M')
        m = act(c, a)
        assert state(c) == carry_state(c) == {'status': 'FIXED', 'cutoff': D1, 'dates': [D1]}
        no_write(c, lambda: act(c, late, status=409))
        act(c, late, False)
        no_write(c, lambda: confirm(c, raw, old, 409, cutoff_date=D2, source_no='STALE-X'))
        x, p = preview(c, 'WRONG-EXCEL', D2, 'LOT-W')
        assert p['error_count'] == 1 and p['cutoff_state']['cutoff'] == D1
        no_write(c, lambda: confirm(c, x, p, 409, cutoff_date=D2, source_no='WRONG-EXCEL'))
        x, p1 = preview(c, 'manual-first', D1, 'LOT-N')
        assert p1['error_count'] == 1
        x, p2 = preview(c, 'DIFF-SOURCE', D1, 'lot-m')
        assert p2['error_count'] == 1
        e = post(c, 'LEGAL-EXCEL', D1, 'LOT-OK')
        records = read(c, 'records', month='2026-11')
        assert records['ready_to_lock']
        signed = lock(c, '2026-11', records['verification_version'])
        old_sheet = download(c, '2026-11', signed['archive_version'])
        submit(c, 'RECEIPT', business_date='2026-12-02', source_no='DEC-REAL', quantity='5')
        new_sheet = download(c, '2026-11', signed['archive_version'])
        assert old_sheet == new_sheet
        evidence('R01-原月签前.xlsx', old_sheet)
        evidence('R01-原月签重下.xlsx', new_sheet)
        evidence(
            'R01-手工先入-错日预览及合法同日.json',
            dict(manual=m, excel=e, wrong=p, source=p1, physical=p2, stock=snapshot(c)[0], state=state(c)),
        )


def test_concurrent_first_cross_entrances(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        save(c, 'UNIT', 'EA', '件')
        m = draft(c, 'RACE-MANUAL', D1, 'RACE-1')
        b, p = preview(c, 'RACE-EXCEL', D2, 'RACE-2')
        assert state(c)['status'] == 'UNSET'

        def a():
            return c.post(
                C + '/decision',
                json=command(id=m['id'], expected_revision=m['revision'], approve=True, reason='虚构并发'),
            )

        def x():
            return c.post(
                ROOT + '/inventory-setup/import',
                files={'file': ('期初库存.xlsx', b)},
                data={
                    **F,
                    'cutoff_date': D2,
                    'source_no': 'RACE-EXCEL',
                    'token': p['token'],
                    'confirmed': 'true',
                    'request_id': str(uuid4()),
                },
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(a)
            f2 = pool.submit(x)
            answers = [f1.result(), f2.result()]
        assert sorted(r.status_code for r in answers) == [200, 409]
        assert len(snapshot(c)[0]) == 1 and state(c) == carry_state(c) and state(c)['status'] == 'FIXED'
        evidence(
            'R01-首笔并发.json',
            dict(
                results=[{'status': r.status_code, 'body': r.json()} for r in answers],
                state=state(c),
                stock=snapshot(c)[0],
            ),
        )


def test_mixed_legacy_cutoffs_readonly_hold_only_opening(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        save(c, 'UNIT', 'EA', '件')
        post(c, 'OLD-FIRST', D1, 'OLD-A')
        # Test-only synthetic historical pre-correction record, equivalent to the
        # actual 347 mixed-date reproduction. No production method bypass or change.
        from app import db as database
        from app.services import warehouse_operations as ops, semi_inventory_setup as setup

        with database.SessionLocal() as db:
            stock, entries = ops.projection(db, 'semi')
            writer = setup.InventoryWriter(db, SimpleNamespace(id='fixture-old', display_name='虚构旧版来源'))
            row = setup.make_preview(
                db,
                writer.actor,
                '旧原表.xlsx',
                'fixture',
                setup.parse('旧原表.xlsx', content_from_fixture()),
                __import__('datetime').date.fromisoformat(D2),
                'OLD-SECOND',
                stock,
                entries,
            )['rows'][0]['data']
            row.update(allocations=[], source_system='OPENING', roll_no='', material_category='FABRIC')
            writer.append(stock, entries, 'OPENING', row, D2, uuid4(), 'legacy-fixture')
            db.commit()
        before = snapshot(c)[0]
        assert state(c) == carry_state(c) == {'status': 'CONFLICT', 'cutoff': '', 'dates': [D1, D2]}
        no_write(c, lambda: draft(c, 'NEW-MANUAL', D1, 'NEW-LOT', 409))
        b, p = preview(c, 'NEW-EXCEL', D1, 'NEW-LOT')
        assert p['error_count'] == 1
        no_write(c, lambda: confirm(c, b, p, 409, cutoff_date=D1, source_no='NEW-EXCEL'))
        assert snapshot(c)[0] == before
        submit(c, 'RECEIPT', business_date='2026-12-02', source_no='NORMAL-AFTER-CONFLICT', quantity='1')
        evidence(
            'R01-历史混日期待核.json', dict(state=state(c), preview=p, before=before, after=snapshot(c)[0])
        )


def content_from_fixture():
    from openpyxl import Workbook
    from app.services.semi_inventory_setup import HEADERS

    w = Workbook()
    w.active.title = '期初库存'
    w.active.append(list(HEADERS.values()))
    return content(w, [opening_row(lot='OLD-B')])


def test_concurrent_same_physical_and_same_source_on_confirmed_day(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        save(c, 'UNIT', 'EA', '件')
        # Both initial previews are made before the other entry's write; both
        # operations are real API requests under the shared warehouse lock.
        b, p = preview(c, 'SAME-PHYSICAL-EXCEL', D1, 'CONCURRENT-LOT')
        d = draft(c, 'SAME-PHYSICAL-MANUAL', D1, 'concurrent-lot')

        def a():
            return c.post(
                C + '/decision',
                json=command(
                    id=d['id'], expected_revision=d['revision'], approve=True, reason='虚构同实物并发'
                ),
            )

        def x():
            # refresh preview after the draft (draft doesn't itself lock a physical lot)
            b2, p2 = preview(c, 'SAME-PHYSICAL-EXCEL', D1, 'CONCURRENT-LOT')
            if p2['error_count']:
                return c.post(
                    ROOT + '/inventory-setup/import',
                    files={'file': ('期初库存.xlsx', b2)},
                    data={
                        **F,
                        'cutoff_date': D1,
                        'source_no': 'SAME-PHYSICAL-EXCEL',
                        'token': p['token'],
                        'confirmed': 'true',
                        'request_id': str(uuid4()),
                    },
                )
            return c.post(
                ROOT + '/inventory-setup/import',
                files={'file': ('期初库存.xlsx', b2)},
                data={
                    **F,
                    'cutoff_date': D1,
                    'source_no': 'SAME-PHYSICAL-EXCEL',
                    'token': p2['token'],
                    'confirmed': 'true',
                    'request_id': str(uuid4()),
                },
            )

        # a may win before or after x reads; there must be exactly one successful write.
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(a)
            f2 = pool.submit(x)
            answers = [f1.result(), f2.result()]
        assert sorted(r.status_code for r in answers) == [200, 409]
        assert len(snapshot(c)[0]) == 1
        # Same source reserved by a draft must not be replayed through the worksheet.
        b, p = preview(c, 'SAME-SOURCE', D1, 'SOURCE-X')
        d2 = draft(c, 'same-source', D1, 'SOURCE-Y')
        newer = preview(c, 'SAME-SOURCE', D1, 'SOURCE-X')[1]
        assert newer['error_count'] == 1
        no_write(c, lambda: confirm(c, b, p, 409, cutoff_date=D1, source_no='SAME-SOURCE'))
        act(c, d2, False)
        assert post(c, 'SAME-SOURCE', D1, 'SOURCE-X')['new_count'] == 1
        assert len(snapshot(c)[0]) == 2
        evidence(
            'R01-同实物并发及同来源待核反转.json',
            dict(
                concurrent=[{'status': r.status_code, 'body': r.json()} for r in answers],
                same_source_preview=newer,
                stock=snapshot(c)[0],
            ),
        )
