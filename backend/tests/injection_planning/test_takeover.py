from datetime import datetime, timezone
from uuid import uuid4
from dataclasses import replace
import shutil
import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from app.core.config import settings
from app.models.injection_planning import tables as T
from app.schemas.injection_planning import (
    ProfileCommand,
    Decisions,
    Freeze,
    Confirm,
    Correction,
)
from app.services.injection_planning import review, preview, takeover
from app.api import injection_planning as planning_api
from app.services.injection_planning.importing import batch_info, original, rows_page
from app.services.injection_planning.ledger import (
    insert,
    revision,
    find,
    now,
    receipt,
    receipt_result,
)
from app.services.injection_planning.workbook import read_workbook, file_digest
from test_master_data import make
from test_workbook import sample


def build(db, scope, tmp_path, *, two_allocations=False):
    src = sample(tmp_path / (uuid4().hex + ".xlsx"))
    sha = file_digest(src)
    shutil.copyfile(src, original(scope.factory, sha))
    prefix = uuid4().hex[:10]
    date = datetime(2020, 1, 1, tzinfo=timezone.utc)

    def master(kind, fields):
        return make(db, scope, kind, prefix + kind, fields, effective_from=date)

    shop = master("workshop", {})
    machine = master("machine", {"references": {"workshop": shop["version_id"]}})
    definition = master("mold_definition", {})
    mold = master(
        "mold_instance",
        {
            "asset_id": prefix + "asset",
            "references": {"definition": definition["version_id"]},
        },
    )
    process = master(
        "process",
        {
            "references": {"definition": definition["version_id"]},
            "process_mode": "standard",
            "outputs": [{"code": "SYN", "per_shot": 1, "per_set": 1}],
        },
    )
    demand = master(
        "demand",
        {
            "source_identity": prefix + "line",
            "references": {"process": process["version_id"]},
        },
    )
    shift = master(
        "shift",
        {
            "shift_windows": [
                {"label": "白班", "start": "08:00", "end": "20:00"},
                {"label": "夜班", "start": "20:00", "end": "08:00"},
            ]
        },
    )
    f = scope.factory
    src_id = db.scalar(
        sa.select(T["sources"].c.id).where(
            T["sources"].c.factory_id == f, T["sources"].c.digest == sha
        )
    )
    if not src_id:
        src_id = insert(db, "sources", f, digest=sha, size=src.stat().st_size)
    captured = []
    coverage = read_workbook(src, captured.append)
    batch_id = insert(
        db,
        "batches",
        f,
        source_id=src_id,
        owner=scope.user.id,
        epoch=1,
        mode="initial",
        state="ready",
        version=2,
        lease="",
        updated_at=now(),
        coverage=coverage,
        failure="",
    )
    target = None
    for row in captured:
        ident = insert(db, "rows", f, batch_id=batch_id, decision={}, version=1, **row)
        if row["category"] == "detail":
            target = ident
    db.commit()

    def envelope():
        return {
            "expected_revision": revision(db, f),
            "operation_id": uuid4().hex,
            "reason": "合成隔离验收",
        }

    confirmed_mapping = {"G": "mold", "I": "order", "M": "cumulative"}
    approved = review.approve(
        db,
        scope,
        ProfileCommand(
            **envelope(), batch_id=batch_id, region_end=5, mapping=confirmed_mapping
        ),
        None,
    )
    assert approved["version"] >= 1
    description = batch_info(db, scope, batch_id)
    assert description["approved_mapping"] == confirmed_mapping
    assert description["profile_version"] == approved["version"]
    assert description["coverage"]["mapping"] == coverage["mapping"]
    pending = rows_page(db, scope, batch_id, "detail", "", 0, 10, resolution="blocking")
    assert [row["id"] for row in pending] == [target]
    assert pending[0]["issue_details"][0]["source_id"] == src_id
    assert all(
        item["cell"] in (None, "I5", "M5", "K5") for item in pending[0]["issue_details"]
    )
    alloc = [{"demand_id": demand["id"], "measure": "shots", "shots": 2}]
    if two_allocations:
        other = make(
            db,
            scope,
            "demand",
            prefix + "second",
            {
                "source_identity": prefix + "second",
                "references": {"process": process["version_id"]},
            },
            effective_from=date,
        )
        alloc = [
            dict(alloc[0], shots=1),
            {"demand_id": other["id"], "measure": "shots", "shots": 1},
        ]
    decision = {
        "row_id": target,
        "expected_version": 1,
        "resolution": "verified",
        "reason": "合成现场核对",
        "machine_id": machine["id"],
        "mold_id": mold["id"],
        "process_version": process["version_id"],
        "coverage_evidence": "合成交班",
        "observed_state": "waiting",
        "basis": "shifts",
        "allocations": alloc,
    }
    review.decide(
        db,
        scope,
        batch_id,
        Decisions(**envelope(), batch_version=3, decisions=[decision]),
        None,
    )
    verified = rows_page(
        db, scope, batch_id, "detail", "", 0, 10, resolution="verified"
    )
    assert [row["id"] for row in verified] == [target]
    assert verified[0]["issue_details"][0]["reviewer"] == scope.user.id
    params = Freeze(
        batch_version=4,
        expected_revision=revision(db, f),
        row_id=target,
        cutoff="2024-01-01T20:00:00+08:00",
        shift_version=shift["version_id"],
    )
    frozen = preview.freeze(db, scope, batch_id, params)
    cmd = Confirm(
        **envelope(), preview_id=frozen["id"], fingerprint=frozen["fingerprint"]
    )
    return batch_id, cmd, params


def test_atomic_confirm_disconnected_replay_and_reversal(
    db, scope, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        settings, "injection_planning_private_dir", tmp_path / "private"
    )
    batch, cmd, _ = build(db, scope, tmp_path, two_allocations=True)
    result = takeover.confirm(db, scope, batch, cmd)
    assert len(result["opening_ids"]) == 2 and len(result["candidate_ids"]) == 2
    openings = planning_api.openings(offset=0, scope=scope, db=db)["data"]
    queue = planning_api.candidates(offset=0, scope=scope, db=db)["data"]
    assert {o["demand_code"] for o in openings} == {c["demand_code"] for c in queue}
    assert all(
        c["factory_id"] == scope.factory and c["sheet"] == "计划表" and c["row_no"] == 5
        for c in queue
    )
    assert all(
        c["machine_code"] == find(db, "masters", scope.factory, c["machine_id"])["code"]
        for c in queue
    )
    assert takeover.confirm(db, scope, batch, cmd) == result
    assert receipt_result(scope, receipt(db, scope, cmd.operation_id)) == result
    assert (
        sum(
            find(db, "openings", scope.factory, i)["net"] for i in result["opening_ids"]
        )
        == 2
    )
    assert not receipt(
        db, replace(scope, user=replace(scope.user, id="different")), cmd.operation_id
    )
    with pytest.raises(HTTPException) as changed:
        takeover.confirm(db, scope, batch, cmd.model_copy(update={"reason": "其他"}))
    assert changed.value.status_code == 409
    opening = result["opening_ids"][0]
    correction = Correction(
        operation_id="reverse",
        expected_revision=result["revision"],
        reason="合成修订",
        expected_version=1,
        delta=-1,
    )
    after = takeover.correct(db, scope, opening, correction)
    assert after["net"] == 0
    assert takeover.correct(db, scope, opening, correction) == after
    with pytest.raises(HTTPException) as over:
        takeover.correct(
            db,
            scope,
            opening,
            correction.model_copy(
                update={
                    "operation_id": "again",
                    "expected_revision": after["revision"],
                    "expected_version": 2,
                }
            ),
        )
    assert over.value.status_code == 422


def test_stale_preview_and_partial_transaction_rollback(
    db, scope, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        settings, "injection_planning_private_dir", tmp_path / "private"
    )
    batch, cmd, _ = build(db, scope, tmp_path, two_allocations=True)
    actual = takeover.insert

    def fail(db, name, f, **kw):
        if name == "openings":
            raise RuntimeError("模拟提交前中断")
        return actual(db, name, f, **kw)

    monkeypatch.setattr(takeover, "insert", fail)
    with pytest.raises(RuntimeError):
        takeover.confirm(db, scope, batch, cmd)
    for name in ("openings", "candidates"):
        assert db.scalar(sa.select(sa.func.count()).select_from(T[name])) == 0
    assert not receipt(db, scope, cmd.operation_id)
    make(db, scope, "workshop", "另一修订", {})
    with pytest.raises(HTTPException) as stale:
        takeover.confirm(db, scope, batch, cmd)
    assert stale.value.status_code == 409
