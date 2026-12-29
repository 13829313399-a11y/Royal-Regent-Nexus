"""Local startup must keep platform identity and the existing schedule in separate stores."""

from types import SimpleNamespace

import pytest
from app.api.injection_center import router
from app.core.config import BACKEND_DIR, Settings
from app.db import Base, get_db
from app.models.auth import AuthAuditLog
from app.models.injection_center import Change, Draft
from app.services.auth import AuthGrantContext, get_current_user
from app.services.injection_center.local_store import local_schedule_engine
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

BASE = "/api/injection-center/huaxing"
MAIN = "sqlite:///" + (BACKEND_DIR / "data" / "royal_regent_nexus.db").as_posix()


@pytest.mark.parametrize(
    "env, enabled, trial, url, expected",
    [
        ("development", False, True, MAIN, None),
        ("development", True, True, MAIN, "local_trial"),
        ("local", True, True, MAIN, "local_trial"),
        ("local", True, True, "sqlite:///other.db", None),
        ("development", True, True, "postgresql://localhost/test", None),
        ("test", True, True, MAIN, None),
        ("test", True, False, "sqlite:///:memory:", "primary"),
        ("local", True, False, "sqlite:///isolated.db", "primary"),
        ("production", True, False, MAIN, None),
        ("production", True, False, "postgresql+psycopg://localhost/test", "postgresql"),
        ("prod", True, False, "postgresql://localhost/test", "postgresql"),
        ("development", True, False, "postgresql+psycopg://localhost/test", "postgresql"),
        ("production", True, True, "postgresql+psycopg://localhost/test", None),
        ("production", False, False, "postgresql+psycopg://localhost/test", None),
        ("staging", True, False, "postgresql://localhost/test", None),
        ("prod", True, True, MAIN, None),
    ],
)
def test_route_and_storage_opt_in(env, enabled, trial, url, expected):
    settings = Settings(
        _env_file=None,
        app_env=env,
        injection_center_enabled=enabled and not url.startswith("postgresql"),
        injection_center_postgres_enabled=enabled and url.startswith("postgresql"),
        injection_center_local_trial=trial,
        database_url=url,
    )
    assert settings.injection_center_store == expected


@pytest.mark.parametrize("local, managed, trial, url", [
    (True, False, False, "postgresql://localhost/test"),
    (True, True, False, "postgresql://localhost/test"),
    (False, True, True, "postgresql://localhost/test"),
    (False, True, False, MAIN),
    (True, True, True, MAIN),
])
def test_postgres_and_legacy_opt_ins_are_mutually_exclusive(local, managed, trial, url):
    assert Settings(
        _env_file=None, app_env="development", database_url=url,
        injection_center_enabled=local, injection_center_postgres_enabled=managed,
        injection_center_local_trial=trial,
    ).injection_center_store is None


@pytest.fixture
def local(tmp_path):
    main = create_engine("sqlite:///" + (tmp_path / "main.db").as_posix())
    AuthAuditLog.__table__.create(main)
    path = tmp_path / "trial.db"
    app = FastAPI()
    app.include_router(router)
    app.state.injection_center_engine = local_schedule_engine(path)

    def primary():
        with Session(main) as db:
            yield db

    app.dependency_overrides[get_db] = primary
    with TestClient(app) as client:
        assert client.get(BASE + "/board").status_code == 401
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id="local-user",
            display_name="排期员",
            username="local",
            factory_scopes=("huaxing",),
            grants=(AuthGrantContext("trial", "排期员", "huaxing", "production", frozenset()),),
        )
        yield client, main, path
    main.dispose()


def test_authorize_before_opening_and_never_create_missing_store(local):
    client, main, path = local
    other = "/api/injection-center/huakang-a"
    assert client.get(other + "/board").status_code == 403
    assert client.post(other + "/actions", json={}).status_code == 403
    with Session(main) as db:
        assert len(db.scalars(select(AuthAuditLog)).all()) == 2
    assert client.get(BASE + "/revision").status_code == 503
    assert not path.exists()
    assert inspect(main).get_table_names() == [AuthAuditLog.__tablename__]


def test_existing_schedule_persists_and_retries_and_conflicts_are_isolated(local):
    client, main, path = local
    trial = create_engine("sqlite:///" + path.as_posix())
    Base.metadata.create_all(
        trial,
        tables=[
            t
            for t in Base.metadata.tables.values()
            if t.name.startswith("injection_center_")
        ],
    )
    payload = {
        "key": "local-add-1",
        "kind": "machine",
        "version": 0,
        "values": {
            "id": "1",
            "workshop": "C车间",
            "rating": "14A",
            "allow": "MX",
            "core": True,
        },
    }
    assert client.post(BASE + "/actions", json=payload).status_code == 200
    assert client.post(BASE + "/actions", json=payload).json()["replayed"]
    assert (
        client.post(
            BASE + "/actions", json={**payload, "key": "local-add-2"}
        ).status_code
        == 409
    )
    assert client.get(BASE + "/revision").json()["version"] == 1
    response = client.get(BASE + "/board")
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json()["actor"] == "local-user"
    assert len(response.json()["machines"]) == 1
    with Session(trial) as db:
        assert db.get(Draft, "huaxing").version == 1
        assert db.scalars(select(Change)).one().actor == "排期员"
    assert inspect(main).get_table_names() == [AuthAuditLog.__tablename__]
    # A partial schema must fail even for endpoints that only need the draft.
    Change.__table__.drop(trial)
    assert client.get(BASE + "/revision").status_code == 503
    assert client.post(BASE + "/actions", json=payload).status_code == 503
    assert not inspect(trial).has_table(Change.__tablename__)
    trial.dispose()
