"""Isolated role fixtures using the real warehouse router and authentication."""

from uuid import uuid4
import json
from warehouse_location_fixtures import CODES, seed_fabric_locations
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
import importlib, secrets, tempfile
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

TEST_PASSWORD = secrets.token_urlsafe(24)
ROLES = {
    'admin': ('huakang-c', ['read', 'operate', 'quality', 'correct', 'master'], True),
    'keeper': ('huakang-c', ['read', 'operate'], False),
    'supervisor': ('huakang-c', ['read', 'operate', 'correct', 'master'], False),
    'readonly': ('huakang-c', ['read'], False),
    'other': ('huakang-a', ['read', 'operate', 'correct', 'master'], False),
}


def register_models():
    from app import db as database

    package = Path(database.__file__).parent / 'models'
    for f in sorted(package.glob('*.py')):
        if f.stem != '__init__':
            importlib.import_module('app.models.' + f.stem)


def initialize_fresh_schema(engine):
    from app import db as database
    from sqlalchemy import inspect

    assert engine.dialect.name == 'sqlite' and not inspect(engine).get_table_names()
    database.Base.metadata.create_all(engine)
    # create_all does not include the append-only SQLite triggers installed
    # by 20261014_0156. The adjacent fabric posting checks both before writing.
    with engine.begin() as connection:
        for action in ('update', 'delete'):
            connection.exec_driver_sql(
                f'CREATE TRIGGER cutting_material_no_{action} BEFORE {action.upper()} '
                "ON cutting_ops_material_events BEGIN SELECT RAISE(ABORT, 'cutting material evidence is append-only'); END"
            )


@lru_cache(maxsize=16)
def _test_login_hash(name):
    from app.services.auth import make_password_hash

    # Reuse only each fictional account's salted test hash across fresh databases.
    return make_password_hash(TEST_PASSWORD)


def seed_identities(session):
    from app.models.auth import (
        AuthUser,
        AuthRole,
        AuthPermission,
        AuthRolePermission,
        AuthUserRole,
        AuthIamState,
    )

    # Fresh, fictitious scope rows; admin alias used by original tests is NOT global.
    session.add(AuthIamState(key='identity_mutation_lock', value_json='{}', updated_at=''))
    codes = {
        f'{family}_operations:{action}'
        for family in ['semi', 'fabric']
        for action in ['read', 'operate', 'quality', 'correct', 'master']
    }
    for code in sorted(codes):
        session.add(AuthPermission(id='fixture-' + code, code=code, name='模拟 ' + code))
    session.flush()
    for name, (factory, actions, include_fabric) in ROLES.items():
        rid = 'r3-role-' + name
        uid = 'r3-user-' + name
        salt, digest = _test_login_hash(name)
        session.add(
            AuthUser(
                id=uid,
                username=name,
                display_name='隔离模拟 ' + name,
                password_salt=salt,
                password_hash=digest,
                status='active',
                force_password_change=0,
            )
        )
        session.add(AuthRole(id=rid, code='r3-' + name, name='隔离 ' + name))
        session.flush()
        for family in ['semi', 'fabric'] if include_fabric else ['semi']:
            for action in actions:
                code = f'{family}_operations:{action}'
                session.add(
                    AuthRolePermission(
                        id=f'{rid}-{family}-{action}', role_id=rid, permission_id='fixture-' + code
                    )
                )
        session.add(
            AuthUserRole(
                id=rid + '-binding', user_id=uid, role_id=rid, factory_id=factory, department='pmc-warehouse'
            )
        )
    session.commit()


def login_as(client, name):
    client.cookies.clear()
    response = client.post('/api/auth/login', json={'username': name, 'password': TEST_PASSWORD})
    assert response.status_code == 200, (response.status_code, response.json().get('detail'))
    me = client.get('/api/auth/me')
    assert me.status_code == 200 and me.json()['username'] == name
    return client


def create_app():
    from app.api import warehouse_operations, auth

    app = FastAPI(title='Warehouse role tests')
    app.include_router(auth.router)
    app.include_router(warehouse_operations.router)
    return app


@contextmanager
def make_client(monkeypatch):
    from app.core.config import settings
    from app import db as database

    register_models()
    with tempfile.TemporaryDirectory(prefix='semi-test-') as tmp:
        path = Path(tmp) / 'isolated.sqlite'
        with monkeypatch.context() as mp:
            mp.setattr(settings, 'seed_default_accounts', False)
            mp.setattr(settings, 'database_url', f'sqlite:///{path}')
            engine = database._create_engine()
            mp.setattr(database, 'engine', engine)
            mp.setattr(
                database,
                'SessionLocal',
                sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False),
            )
            initialize_fresh_schema(engine)
            from app.models.warehouse_operations import WarehouseOperation

            with database.SessionLocal() as db:
                seed_identities(db)
                seed_fabric_locations(db)
                for i, code in enumerate(CODES, 1):
                    record = dict(
                        id=f'semi-{code}',
                        warehouse='半成品一仓',
                        code=code,
                        label=f'半成品一仓／{code}',
                        status='ACTIVE',
                        revision=1,
                    )
                    db.add(
                        WarehouseOperation(
                            id=f'semi-{code}',
                            factory_id='huakang-c',
                            warehouse='semi',
                            sequence=i,
                            request_id=str(uuid4()),
                            request_hash='fixture',
                            kind='MASTER_LOCATION',
                            business_date='2026-07-01',
                            payload_json=json.dumps({'location_record': record}),
                            actor_id='fixture',
                            actor_name='fixture',
                            occurred_at='2026-07-01',
                        )
                    )
                db.commit()
            try:
                with TestClient(create_app()) as client:
                    yield client
            finally:
                engine.dispose()
