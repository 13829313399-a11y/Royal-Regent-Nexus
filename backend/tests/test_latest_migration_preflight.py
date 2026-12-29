"""New canonical heads retain historical preflight guards and repeat safely."""
import sqlite3
import pytest
from test_cutting_jp_migration import BACKEND, base_database, clone, migrate, run_ddl, snapshot, version_snapshot

MERGED_HEAD = '20261202_planning_merge'
SHIPPING_FABRIC_HEAD = '20261224_shipping_fabric_merge'
CURRENT_HEAD = '20261229_injection_center'
CENTER_TABLES = {
    'injection_center_drafts', 'injection_center_masters', 'injection_center_shots',
    'injection_center_changes', 'injection_center_releases', 'injection_center_shipments',
}
MAIN_BRANCH = ('20261129_0204', '20261130_0205', '20261130_0206')
PLANNING_BRANCH = ('20261125_0204', '20261125_0205', '20261125_0206', '20261125_0207',
                   '20261125_0208', '20261125_0209', '20261125_0210')


def upgrade_and_repeat(path, revision):
    migrate(path, revision)
    before = snapshot(path)
    migrate(path, revision)
    assert snapshot(path) == before
    assert version_snapshot(path) == [(revision,)]


@pytest.fixture(scope='module')
def fork_database(base_database, tmp_path_factory):
    path = clone(base_database, tmp_path_factory.mktemp('main-planning-fork'))
    migrate(path, '20261102_0189')
    for revision in ('20261104_0190', '20261104_0191', '20261104_0192', '20261107_0193', '20261110_0194',
                     '20261116_0195', '20261119_0197', '20261121_inj_merge', '20261123_shipping_merge',
                     '20261124_0202', '20261124_0203'):
        upgrade_and_repeat(path, revision)
    return path


@pytest.fixture(scope='module')
def schedule_merge_database(fork_database, tmp_path_factory):
    path = clone(fork_database, tmp_path_factory.mktemp('latest-head-preflight'))
    for revision in (*MAIN_BRANCH, MERGED_HEAD):
        upgrade_and_repeat(path, revision)
    migrate(path, '20261206_0204')
    assert version_snapshot(path) == sorted([(MERGED_HEAD,), ('20261206_0204',)])
    upgrade_and_repeat(path, '20261207_schedule_merge')
    return path


@pytest.fixture(scope='module')
def latest_database(schedule_merge_database, tmp_path_factory):
    path = clone(schedule_merge_database, tmp_path_factory.mktemp('shipment-confirm-preflight'))
    upgrade_and_repeat(path, '20261208_po_prices')
    upgrade_and_repeat(path, '20261215_shipment_confirm')
    upgrade_and_repeat(path, '20261216_shipping_factories')
    upgrade_and_repeat(path, '20261224_shipment_exclusions')
    upgrade_and_repeat(path, CURRENT_HEAD)
    return path


def test_planning_history_upgrades_to_merged_head(fork_database, tmp_path):
    path = clone(fork_database, tmp_path)
    for revision in (*PLANNING_BRANCH, MERGED_HEAD):
        upgrade_and_repeat(path, revision)


def test_split_histories_can_resume_from_both_tips(fork_database, tmp_path):
    path = clone(fork_database, tmp_path)
    migrate(path, MAIN_BRANCH[-1])
    migrate(path, PLANNING_BRANCH[-1])
    assert version_snapshot(path) == sorted([(MAIN_BRANCH[-1],), (PLANNING_BRANCH[-1],)])
    upgrade_and_repeat(path, MERGED_HEAD)


def test_latest_heads_repeat_without_rewriting_existing_rows(schedule_merge_database, latest_database):
    before = snapshot(schedule_merge_database)
    after = snapshot(latest_database)
    new_tables = {'fabric_reason_versions', 'fabric_reason_uses', 'fabric_month_archives', 'customer_po_price_references', 'fabric_receipt_budgets', 'fabric_period_events',
                  'fabric_spool_ledger_state', 'fabric_spool_entries', 'fabric_spool_flows'}
    new_tables.update({'shipping_shipment_confirmations', 'shipping_factory_mappings', 'shipping_shipment_exclusions'})
    new_tables.update(CENTER_TABLES)
    assert set(after) - set(before) == new_tables
    for table in new_tables:
        assert after[table][1] == [], table
    assert {name: after[name] for name in before} == before
    with sqlite3.connect(latest_database) as db:
        assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []


def test_fabric_head_and_shipment_head_can_join_without_replaying_tables(schedule_merge_database, tmp_path):
    path = clone(schedule_merge_database, tmp_path)
    upgrade_and_repeat(path, '20261217_fabric_reasons')
    fabric = snapshot(path)
    migrate(path, '20261224_shipment_exclusions')
    assert version_snapshot(path) == [('20261217_fabric_reasons',), ('20261224_shipment_exclusions',)]
    both = snapshot(path)
    assert {name: both[name] for name in fabric} == fabric
    assert set(both) - set(fabric) == {
        'shipping_shipment_confirmations', 'shipping_factory_mappings', 'shipping_shipment_exclusions',
    }
    upgrade_and_repeat(path, SHIPPING_FABRIC_HEAD)
    assert snapshot(path) == both
    upgrade_and_repeat(path, CURRENT_HEAD)
    after = snapshot(path)
    assert set(after) - set(both) == CENTER_TABLES
    assert {name: after[name] for name in both} == both
    assert all(after[name][1] == [] for name in CENTER_TABLES)


def test_carton_process_history_upgrades_with_its_original_note(base_database, tmp_path):
    from sqlalchemy import create_engine
    from app.models.carton_procurement import CartonOrder, CartonOrderLine, CartonSupplier
    from app.models.carton_special_requests import SpecialRequest

    path = clone(base_database, tmp_path)
    migrate(path, '20261110_0194')
    order = dict(factory_id='huaxing', customer_code='TEST', contract_no='TEST', item_no='PAPER')
    engine = create_engine('sqlite:///' + path.as_posix())
    with engine.begin() as conn:
        run_ddl(conn, BACKEND / 'alembic/legacy/20261119_0195_carton_paper_process_notes.py')
        conn.exec_driver_sql("UPDATE alembic_version SET version_num='20261119_0195'")
        conn.execute(CartonOrder.__table__.insert().values(
            **order, id='order', order_no='CT-TEST', customer_name='Test', supplier_id='supplier',
            supplier_name_snapshot='Test supplier', product_order_quantity=100,
            order_date='2026-11-19', due_date='2026-11-26', created_by='test', created_by_name='Test',
            updated_by='test', updated_by_name='Test', created_at='2026-11-19', updated_at='2026-11-19'))
        conn.execute(CartonOrderLine.__table__.insert().values(
            **order, id='line', order_id='order', line_no=1, packaging_type='压线卡',
            paper_quality='A33', specification='30*20', required_quantity=10, unit='张',
            usage_quantity=10, process_note='按样分段压线'))
        conn.execute(CartonSupplier.__table__.insert().values(id="old-vendor", factory_id="huaxing",
            supplier_code="ARCHIVE", supplier_name="历史送货方", created_at="2026-11-19", updated_at="2026-11-19"))
        conn.execute(SpecialRequest.__table__.insert().values(
            id="archive-gift", factory_id="huaxing", request_no="SP-OLD", supplier_id="old-vendor",
            kind="SUPPLIER_GIFT", origin="SUPPLIER_EXTRA", title="赠送纸品", requester_name="供应商", purpose="历史赠送",
            required_date="2026-11-19", status="COMPLETED", revision=1, created_by="supplier",
            created_at="2026-11-19", updated_at="2026-11-19"))
        for identifier, status, kind in (("old-open", "PARTIALLY_RECEIVED", "SAMPLE"), ("old-done", "COMPLETED", "WORKSHOP_MISC"), ("old-cancel", "CANCELLED", "SAMPLE")):
            conn.execute(SpecialRequest.__table__.insert().values(
                id=identifier, factory_id="huaxing", request_no=identifier, supplier_id="old-vendor",
                kind=kind, title="历史纸品", requester_name="仓管", purpose="历史原单", required_date="2026-11-20",
                status=status, revision=1, created_by="operator", created_at="2026-11-19", updated_at="2026-11-19"))
    engine.dispose()

    current = snapshot(path)
    reconcile = ('-x', 'reconcile_carton_process=1')
    assert 'explicit upgrade' in migrate(path, 'head', success=False).stderr
    assert snapshot(path) == current and version_snapshot(path) == [('20261119_0195',)]
    damaged_dir = tmp_path / 'damaged'
    damaged_dir.mkdir()
    damaged = clone(path, damaged_dir)
    with sqlite3.connect(damaged) as db:
        db.execute('ALTER TABLE carton_order_lines RENAME COLUMN process_note TO unknown_note')
    before = snapshot(damaged)
    assert 'schema differs' in migrate(damaged, 'head', success=False, extra_args=reconcile).stderr
    assert snapshot(damaged) == before and version_snapshot(damaged) == [('20261119_0195',)]

    migrate(path, 'head', extra_args=reconcile)
    assert version_snapshot(path) == [(CURRENT_HEAD,)]
    after = snapshot(path)
    retired_prefixes = ('injection_v3_', 'injection_schedule_', 'injection_scheduling_', 'injection_ops_')
    assert not any(name.startswith(retired_prefixes) for name in after)
    retired_permissions = {
        row[0] for row in current['auth_permissions'][1] if row[1].startswith(
            ('injection_schedule_center:', 'injection_scheduling:', 'production:injection_scheduling:', 'injection_ops:')
        )
    }
    assert len(retired_permissions) == 4
    pilot_ids = {'perm-injection_planning-' + action for action in (
        'read','master_write','settings_write','import_preview','import_confirm','template_approve','source_download',
        'opening_correct','cost_read','cost_write', 'plan_read','plan_write','plan_publish','material_ready',
        'execution_write','quality_confirm','report_write','report_correct','board_read','history_read','export')}
    for name, (schema, rows) in current.items():
        if name.startswith(retired_prefixes):
            continue
        if name in {'auth_permissions', 'auth_permission_metadata'}:
            rows = [row for row in rows if row[0] not in retired_permissions]
            new_schema, after_rows = after[name]
            assert {row[0] for row in after_rows if row[0] in pilot_ids} == pilot_ids
            assert (new_schema, [row for row in after_rows if row[0] not in pilot_ids]) == (schema, rows), name
            continue
        if name == "carton_orders":
            assert after[name][1] == [(*row, "REGULAR", "", "") for row in rows]
            continue
        assert after[name] == (schema, rows), name
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT request_no FROM carton_special_requests WHERE id='archive-gift'").fetchone() == ("SP-OLD",)
        for mutation in ["UPDATE carton_special_requests SET status='READY' WHERE id='archive-gift'",
                         "DELETE FROM carton_special_requests WHERE id='archive-gift'",
                         "INSERT INTO carton_special_requests SELECT * FROM carton_special_requests WHERE id='archive-gift'"]:
            with pytest.raises(sqlite3.IntegrityError, match="read only"):
                db.execute(mutation)
        assert db.execute("SELECT request_id FROM carton_special_continuations").fetchall() == [("old-open",)]
        for identifier in ("old-open", "old-done", "old-cancel"):
            with pytest.raises(sqlite3.IntegrityError, match="read only"):
                db.execute("UPDATE carton_special_requests SET title='changed' WHERE id=?", (identifier,))
        db.execute("UPDATE carton_special_requests SET status='COMPLETED', revision=2 WHERE id='old-open'")
        with pytest.raises(sqlite3.IntegrityError, match="read only"):
            db.execute("UPDATE carton_special_requests SET status='READY' WHERE id='old-open'")
        with pytest.raises(sqlite3.IntegrityError, match="read only"):
            db.execute("INSERT INTO carton_special_continuations VALUES ('old-done','huaxing')")
        assert db.execute('SELECT process_note FROM carton_order_lines WHERE id=?', ('line',)).fetchone() == ('按样分段压线',)
        assert db.execute('SELECT count(*) FROM three_d_printing_telemetry_ticks').fetchone() == (0,)
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []


def test_published_retirement_upgrades_with_carton_and_3d_intact(base_database, tmp_path):
    path = clone(base_database, tmp_path)
    migrate(path, '20261116_inj_retire')
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO three_d_printing_retention_cursors VALUES ('huakang-a','test-printer','now','keep')")
    migrate(path, 'head')
    assert version_snapshot(path) == [(CURRENT_HEAD,)]
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT event_id FROM three_d_printing_retention_cursors").fetchall() == [('keep',)]
        assert 'process_note' in {row[1] for row in db.execute("PRAGMA table_info(carton_order_lines)")}
        assert not db.execute("SELECT name FROM sqlite_master WHERE name='injection_v3_demand'").fetchone()
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_inconsistent_retirement_label_is_rejected_before_writes(latest_database, tmp_path):
    path = clone(latest_database, tmp_path)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE alembic_version SET version_num='20261116_inj_retire'")
    before, versions = snapshot(path), version_snapshot(path)
    assert 'Unrecognized injection retirement history' in migrate(path, 'head', success=False).stderr
    assert (snapshot(path), version_snapshot(path)) == (before, versions)

@pytest.mark.parametrize('damage, message', [
    ('header_index', 'cutting header index is missing'),
    ('history_trigger', '0163 schema drift'),
    ('unknown_revision', 'Unknown 0163 collision history'),
])
def test_latest_head_still_rejects_damage_before_writes(latest_database, tmp_path, damage, message):
    path = clone(latest_database, tmp_path)
    with sqlite3.connect(path) as db:
        if damage == 'header_index':
            db.execute('DROP INDEX ix_cutting_period_headers')
        elif damage == 'history_trigger':
            db.execute('DROP TRIGGER cutting_period_no_update')
        else:
            db.execute("UPDATE alembic_version SET version_num='unknown-history'")
    before, versions = snapshot(path), version_snapshot(path)
    assert message in migrate(path, 'head', success=False).stderr
    assert snapshot(path) == before
    assert version_snapshot(path) == versions
