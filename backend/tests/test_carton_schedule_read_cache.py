"""The shared projected batch and the original audit evidence remain independent."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, update
from sqlalchemy.orm import Session

from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
from app.services.carton_schedule_read import _Evidence, schedule_read


def batch_values():
    return dict(id="batch", factory_id="huaxing", import_type="WEEKLY_SCHEDULE",
                original_filename="fixture.xlsx", source_sha256="fixture", imported_by="keeper",
                created_at="2026-12-06", status="CONFIRMED", parse_summary_json='{"marker":"first","rows":[]}')


def test_original_and_projection_keep_audit_fields_isolated_and_immutable():
    import json

    batch = SimpleNamespace(id="batch", import_type="WEEKLY_SCHEDULE")
    row = dict(template="unified-item", contract_no="contract", item_no="item", order_type="正单",
               source_reference="SO", order_id="placed", order_no="P1", order_status="PENDING_SUPPLIER",
               match_basis="CONTRACT_ITEM_QUANTITY_PACKING", extra={"samples": ["a"]})
    data = {"parser_version": "schedule-item-source-customer-po-v8", "rows": [row]}
    evidence = _Evidence(batch, json.dumps(data))
    assert evidence.original() == data
    projected = evidence.projected["rows"][0]
    assert projected["schedule_batch_id"] == "batch"
    assert "order_id" not in projected
    with pytest.raises(TypeError):
        projected["order_id"] = "wrong"
    with pytest.raises(TypeError):
        projected["extra"]["samples"].append("wrong")
    mutable = deepcopy(evidence.projected)
    mutable["rows"][0]["extra"]["samples"].append("local")
    assert evidence.original() == data


def test_legacy_numeric_flag_keeps_its_json_type_in_audit_evidence():
    import json

    batch = SimpleNamespace(id="batch", import_type="WEEKLY_SCHEDULE")
    data = {"rows": [{"template": "unified-item", "manual_ordered": 0}]}
    evidence = _Evidence(batch, json.dumps(data))
    assert evidence.projected["rows"][0]["manual_ordered"] is False
    assert json.dumps(evidence.original(), sort_keys=True) == json.dumps(data, sort_keys=True)


def test_two_sqlite_updates_and_withdrawal_invalidate_existing_read_scope():
    engine = create_engine("sqlite://")
    CartonImportBatch.metadata.create_all(engine, tables=[CartonImportBatch.__table__, CartonAuditEvent.__table__])
    with Session(engine) as db:
        db.add(CartonImportBatch(**batch_values()))
        db.flush()
        with schedule_read(db, "huaxing") as read:
            assert read.projection(read.batch("batch"))["marker"] == "first"
            for marker in ("second", "third"):
                db.execute(update(CartonImportBatch).where(CartonImportBatch.id == "batch")
                           .values(parse_summary_json='{"marker":"%s","rows":[]}' % marker))
                assert read.projection(read.batch("batch"))["marker"] == marker
            db.execute(update(CartonImportBatch).where(CartonImportBatch.id == "batch").values(status="REJECTED"))
            assert not read.matching_rows
            assert read.summary(read.batch("batch"))["marker"] == "third"
        with schedule_read(db, "huakang-a") as other:
            assert other.batch("batch") is None
    engine.dispose()
