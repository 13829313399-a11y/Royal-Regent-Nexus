from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4
import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from app.schemas.injection_planning import MasterCommand
from app.services.injection_planning.master_data import save, list_masters, history
from app.services.injection_planning.ledger import revision, find
from app.models.injection_planning import tables as T


def make(db, scope, kind, code, fields, **kwargs):
    values = dict(
        operation_id=uuid4().hex,
        expected_revision=revision(db, scope.factory),
        reason="合成校验",
        expected_version=0,
        code=code,
        status="confirmed",
        effective_from=datetime.now(timezone.utc),
        fields={"name": code, "identity_evidence": "合成核对", **fields},
    )
    return save(db, scope, kind, MasterCommand(**(values | kwargs)))


def test_snapshots_pending_and_global_physical_identity(db, scope):
    mold = make(db, scope, "mold_definition", "复模", {})
    assert make(db, scope, "mold_definition", "复模", {})["id"] != mold["id"]
    fields = {"asset_id": "SYN-001", "references": {"definition": mold["version_id"]}}
    physical = make(db, scope, "mold_instance", "模具", fields)
    with pytest.raises(HTTPException) as conflict:
        make(db, scope, "mold_instance", "另一条", fields)
    assert conflict.value.status_code == 409
    old = find(db, "versions", scope.factory, physical["version_id"])
    make(
        db,
        scope,
        "mold_instance",
        "模具",
        fields | {"notes": "复核"},
        id=physical["id"],
        expected_version=1,
    )
    assert find(db, "versions", scope.factory, physical["version_id"]) == old
    versions = history(db, scope, "mold_instance", physical["id"], 0, 10)
    assert versions[1]["effective_until"] == versions[0]["effective_from"]
    pending = make(db, scope, "machine", "试验机", {}, status="review_required")
    assert (
        find(db, "versions", scope.factory, pending["version_id"])["fields"][
            "quantities"
        ]
        == {}
    )
    assert not list_masters(db, scope, "machine", 0, 10)[0]["fields"]["quantities"]


def test_price_projection_and_conflict_retries(db, scope):
    command = MasterCommand(
        operation_id="same",
        expected_revision=0,
        reason="合成",
        expected_version=0,
        code="试验",
        effective_from=datetime.now(timezone.utc),
        fields={"name": "测试工艺"},
        price={"amount": "1.23", "currency": "CNY", "evidence": "测试"},
    )
    first = save(db, scope, "process", command)
    assert save(db, scope, "process", command) == first
    with pytest.raises(HTTPException) as stale:
        save(db, scope, "process", command.model_copy(update={"reason": "已改"}))
    assert stale.value.status_code == 409
    production = replace(
        scope, user=replace(scope.user, grants=(scope.user.grants[1],))
    )
    assert "prices" not in list_masters(db, production, "process", 0, 10)[0]
    assert list_masters(db, scope, "process", 0, 10)[0]["prices"]["amount"] == "1.23"
    with pytest.raises(HTTPException) as denied:
        save(db, production, "process", command)
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as wrong:
        find(db, "masters", "huakang-a", first["id"])
    assert wrong.value.status_code == 404
    assert revision(db, scope.factory) == 1


def test_typed_fields_and_unverified_reference(db, scope):
    with pytest.raises(ValueError):
        make(
            db,
            scope,
            "machine",
            "机",
            {"quantities": {"target": {"state": "confirmed", "unit": "啤/24h"}}},
        )
    pending = make(db, scope, "workshop", "车间", {}, status="review_required")
    with pytest.raises(HTTPException):
        make(
            db,
            scope,
            "machine",
            "机",
            {"references": {"workshop": pending["version_id"]}},
        )
    assert db.scalar(sa.select(sa.func.count()).select_from(T["masters"])) == 1
