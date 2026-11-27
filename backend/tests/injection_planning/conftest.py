import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session
from app.core.config import settings
from app.models.injection_planning_schema_0205 import define_tables
from app.models.injection_planning_schema_0206 import add_allocations
from app.models.injection_planning_schema_0207 import add_schedule
from app.models.injection_planning_schema_0208 import add_optimizer
from app.models.injection_planning_schema_0209 import add_solver_images
from app.models.injection_planning_schema_0210 import add_dispatch
from app.services.auth import AuthContext, AuthGrantContext
from app.services.injection_planning.authz import Scope
from app.services.injection_planning.catalog import CODES, FACTORIES


@pytest.fixture
def engine(tmp_path):
    engine = sa.create_engine("sqlite:///" + (tmp_path / "pilot.db").as_posix())

    @sa.event.listens_for(engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    metadata = sa.MetaData()
    tables = define_tables(metadata)
    add_allocations(metadata)
    add_schedule(metadata)
    add_optimizer(metadata)
    add_solver_images(metadata)
    add_dispatch(metadata)
    with engine.begin() as conn:
        metadata.create_all(conn)
        conn.execute(
            tables["factories"].insert(), [{"id": f, "revision": 0} for f in FACTORIES]
        )
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine):
    with Session(engine) as db:
        yield db


@pytest.fixture
def scope(monkeypatch):
    monkeypatch.setattr(settings, "injection_planning_huaxing_enabled", True)
    grants = tuple(
        AuthGrantContext(dep, dep, "huaxing", dep, frozenset(CODES))
        for dep in ("engineering", "production")
    )
    return Scope(
        "huaxing",
        AuthContext(
            "operator",
            "operator",
            "测试员",
            (),
            (),
            frozenset(CODES),
            ("huaxing",),
            (),
            grants,
            identity={"employment_epoch": 1},
        ),
    )
