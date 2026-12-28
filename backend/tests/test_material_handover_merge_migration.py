"""Both published handover parents must reach the current head without losing old records."""
from pathlib import Path
import warnings

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from test_cutting_jp_migration import clone


def migration_config():
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / 'alembic.ini'))
    config.set_main_option('script_location', str(backend / 'alembic'))
    return config


@pytest.fixture(scope='module')
def before_handover(tmp_path_factory):
    from app.core.config import settings

    path = tmp_path_factory.mktemp('handover-base') / 'original.db'
    url = 'sqlite:///' + path.as_posix()
    # Later migrations rely on the whole schema, including carton_order_lines.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, 'database_url', url)
        command.upgrade(migration_config(), '20261010_0154')

    engine = sa.create_engine(url)
    with engine.begin() as connection:
        sql = connection.exec_driver_sql
        sql('PRAGMA foreign_keys=ON')
        sql("""INSERT INTO auth_users
            (id,username,display_name,password_salt,password_hash,status,force_password_change,last_login_at,created_at,updated_at)
            VALUES ('original-user','test-user','测试用户','','','inactive',0,'','2026-10-10','2026-10-10')""")
        sql("""INSERT INTO nexus_assistant_sessions
            (id,owner_user_id,employment_epoch,create_request_id,title,revision,deletion_state,
             created_at,updated_at,budget_tokens,budget_unknown)
            VALUES ('original-session','original-user',1,'create-session','测试',1,'active',1,1,0,0)""")
        sql("""INSERT INTO nexus_assistant_runs
            (id,session_id,client_request_id,request_hash,state,model,lease_owner,lease_expires_at,
             cancel_requested,started_at,request_input,context_window)
            VALUES ('original-run','original-session','request','hash','completed','test','',0,0,1,'{}','{}')""")
        sql("""INSERT INTO order_ledger_lines
            (id,factory_id,customer_code,customer_name,identity_key,reference_no,product_no,
             shipped_quantity,status,version,revision,data,created_at,updated_at)
            VALUES ('original-order','huakang-c','TEST','测试','identity','ref','product',0,'active',1,1,
                    '{}','2026-10-10','2026-10-10')""")
        sql("""INSERT INTO order_ledger_dispatches
            (id,line_id,factory_id,recipient,version,snapshot,actor,created_at,received_at,received_by)
            VALUES ('dispatch','original-order','huakang-c','测试',1,'{}','测试','2026-10-10','','')""")
        sql("""INSERT INTO cutting_ops_orders (line_id,factory_id,dispatch_id,version)
            VALUES ('original-order','huakang-c','dispatch',1)""")
        sql("""INSERT INTO fabric_master_records
            (id,factory_id,kind,code,name,status,revision,data_json,updated_at)
            VALUES ('original-supplier','huakang-c','SUPPLIER','000052','测试供方','ACTIVE',3,'{}','2026-10-10')""")
        sql("""INSERT INTO three_d_printing_sites (id,factory_id,site_code,name)
            VALUES ('site','huakang-a','TEST','测试')""")
        sql("""INSERT INTO three_d_printing_connector_instances (id,factory_id,site_id,connector_key,instance_id)
            VALUES ('connector','huakang-a','site','test','instance')""")
        sql("""INSERT INTO three_d_printing_printers (id,factory_id,machine_no,name,created_at,updated_at)
            VALUES ('printer','huakang-a',901,'测试','2026-10-10','2026-10-10')""")
        sql("""INSERT INTO three_d_printing_printer_state_events
            (id,factory_id,connector_instance_id,printer_id,machine_no,connection_session_id,sequence,
             observed_at,received_at,state)
            VALUES ('original-event','huakang-a','connector','printer',901,'connection',1,
                    '2026-10-10','2026-10-10','idle')""")
        assert sql('PRAGMA foreign_key_check').all() == []
    engine.dispose()
    return path


@pytest.mark.parametrize('parent', ['20261012_0156', '20261012_0157'])
def test_merge_upgrades_either_parent_and_preserves_existing_rows(before_handover, tmp_path, monkeypatch, parent):
    from app.core.config import settings

    url = 'sqlite:///' + clone(before_handover, tmp_path).as_posix()
    monkeypatch.setattr(settings, 'database_url', url)
    config = migration_config()
    with warnings.catch_warnings():
        warnings.simplefilter('error', UserWarning)
        script = ScriptDirectory.from_config(config)
        canonical_head, = script.get_heads()
    assert script.get_revision('20261012_0158').down_revision == ('20261012_0156', '20261012_0157')
    assert script.get_revision('20261012_0159').down_revision == '20261012_0158'

    engine = sa.create_engine(url)
    command.upgrade(config, parent)
    with engine.connect() as connection:
        assert connection.exec_driver_sql('SELECT version_num FROM alembic_version').all() == [(parent,)]
    command.upgrade(config, 'head')
    command.upgrade(config, 'head')

    with engine.connect() as connection:
        sql = connection.exec_driver_sql
        assert sql('SELECT version_num FROM alembic_version').all() == [(canonical_head,)]
        assert sql("SELECT id FROM auth_users WHERE id='original-user'").all() == [('original-user',)]
        assert sql('SELECT id,owner_user_id FROM nexus_assistant_sessions').all() == [('original-session', 'original-user')]
        assert sql('SELECT id,session_id FROM nexus_assistant_runs').all() == [('original-run', 'original-session')]
        assert sql('SELECT line_id,dispatch_id FROM cutting_ops_orders').all() == [('original-order', 'dispatch')]
        assert sql('SELECT id,factory_id,code FROM fabric_master_records').all() == [('original-supplier', 'huakang-c', '000052')]
        assert sql('SELECT id,factory_id,printer_id,received_at FROM three_d_printing_printer_state_events').all() == [
            ('original-event', 'huakang-a', 'printer', '2026-10-10')]
        names = set(sa.inspect(connection).get_table_names())
        assert {'material_handover_documents', 'material_handover_supplier_bindings', 'cutting_ops_production_events', 'collab_messages'} <= names
        assert {'nexus_assistant_files', 'nexus_assistant_artifacts', 'nexus_assistant_artifact_versions', 'nexus_assistant_favorites'} <= names
        assert sql('PRAGMA foreign_key_check').all() == []
        assert sql('PRAGMA integrity_check').all() == [('ok',)]
        assert 'ix_3d_event_printer_received' in {index['name'] for index in sa.inspect(connection).get_indexes('three_d_printing_printer_state_events')}
    engine.dispose()
