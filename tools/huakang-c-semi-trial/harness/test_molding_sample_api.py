"""R3 only: replacement for omitted *test factory*, not application logic.
Uses the actual routers, models, session cookie hash and permission evaluator.
Uses real login and /me after B0a.
No auth dependency override, no patched responses, no seed_default_accounts.
"""
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime,timedelta
import importlib, os, secrets, tempfile
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select
from app import db as database
from app.core.config import settings
from app.models.auth import AuthUser, AuthRole, AuthPermission, AuthRolePermission, AuthUserRole, AuthIamState
from app.services.auth import make_password_hash
from app.api import warehouse_operations, auth
R3_ROOT=Path(__file__).resolve().parents[1]
TEST_PASSWORD=os.environ.get('R3_TEST_PASSWORD') or secrets.token_urlsafe(24)
ROLES={
 'admin': ('huakang-c', ['read','operate','quality','correct','master'], True),
 'keeper': ('huakang-c', ['read','operate'], False),
 'supervisor': ('huakang-c', ['read','operate','correct','master'], False),
 'readonly': ('huakang-c', ['read'], False),
 'other': ('huakang-a',['read','operate','correct','master'],False)
}
def register_models():
 package=Path(database.__file__).parent/'models'
 for f in sorted(package.glob('*.py')):
  if f.stem!='__init__':importlib.import_module('app.models.'+f.stem)
def initialize_fresh_schema(engine):
 from alembic.migration import MigrationContext
 from alembic.operations import Operations
 import importlib.util
 from sqlalchemy import inspect
 assert not inspect(engine).get_table_names(), 'Only a new empty isolated test database may be initialized'
 tables=[table for table in database.Base.metadata.sorted_tables if table.name!='cutting_ops_material_events']
 database.Base.metadata.create_all(engine,tables=tables)
 migration=Path(database.__file__).resolve().parents[1]/'alembic/versions/20261014_0156_cutting_material_usage.py'
 spec=importlib.util.spec_from_file_location('r3_original_0156',migration);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
 with engine.begin() as conn:
  with Operations.context(MigrationContext.configure(conn)):
   mod.upgrade()
 from app.services.cutting_usage import schema_ready
 assert schema_ready(engine)
def seed_identities(session):
 # Fresh, fictitious scope rows; admin alias used by original tests is NOT global.
 session.add(AuthIamState(key='identity_mutation_lock',value_json='{}',updated_at=''))
 codes={f'{family}_operations:{action}' for family in ['semi','fabric'] for action in ['read','operate','quality','correct','master']}
 for code in sorted(codes):
  session.add(AuthPermission(id='fixture-'+code,code=code,name='模拟 '+code))
 session.flush()
 for name,(factory,actions,include_fabric) in ROLES.items():
  rid='r3-role-'+name; uid='r3-user-'+name
  salt,digest=make_password_hash(TEST_PASSWORD)
  session.add(AuthUser(id=uid,username=name,display_name='隔离模拟 '+name,password_salt=salt,password_hash=digest,status='active',force_password_change=0))
  session.add(AuthRole(id=rid,code='r3-'+name,name='隔离 '+name))
  session.flush()
  for family in ['semi','fabric'] if include_fabric else ['semi']:
   for action in actions:
    code=f'{family}_operations:{action}'; session.add(AuthRolePermission(id=f'{rid}-{family}-{action}',role_id=rid,permission_id='fixture-'+code))
  session.add(AuthUserRole(id=rid+'-binding',user_id=uid,role_id=rid,factory_id=factory,department='pmc-warehouse'))
 session.commit()
def login_as(client,name):
 client.cookies.clear()
 response=client.post('/api/auth/login',json={'username':name,'password':TEST_PASSWORD})
 assert response.status_code==200,(response.status_code,response.json().get('detail'))
 me=client.get('/api/auth/me');assert me.status_code==200 and me.json()['username']==name
 return client
def create_app():
 app=FastAPI(title='R3 isolated B0 original router harness')
 app.include_router(auth.router)
 app.include_router(warehouse_operations.router)
 return app
@contextmanager
def make_client(monkeypatch):
 register_models()
 with tempfile.TemporaryDirectory(prefix='r3-test-',dir=R3_ROOT/'db') as tmp:
  path=Path(tmp)/'isolated.sqlite'
  with monkeypatch.context() as mp:
   mp.setattr(settings,'seed_default_accounts',False)
   mp.setattr(settings,'database_url',f'sqlite:///{path}')
   engine=database._create_engine()
   mp.setattr(database,'engine',engine)
   mp.setattr(database,'SessionLocal',sessionmaker(bind=engine,autoflush=False,autocommit=False,expire_on_commit=False))
   initialize_fresh_schema(engine)
   with database.SessionLocal() as db:seed_identities(db)
   try:
    with TestClient(create_app()) as client:
     yield client
   finally:engine.dispose()
