"""The two pre-launch imports are evidence, never live missing-order reminders."""

from hashlib import sha256
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from test_carton_schedule_final_closure import persist
from test_molding_sample_api import make_client


def test_trial_sources_leave_live_work_but_preserve_history(monkeypatch):
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from app.models.carton_procurement import CartonException, CartonImportBatch
        from app.services import carton_dashboard as dashboard, carton_import_batches as imports
        from app.services import carton_warehouse_audit as audit, carton_warehouse_overview as overview
        from app.services.auth import build_auth_context

        factory = "huakang-b"
        cases = {}
        for key in ("old-open", "old-resolved", "new", "other"):
            row = dict(reference=key, item_no="BOX", quantity=10, source_sheet="Sheet1",
                       source_row=2, match_status="MISSING_ORDER", schedule_customer_code="C1")
            cases[key] = persist(client, [row], factory="huaxing" if key == "other" else factory, kind=None)["id"]

        with SessionLocal() as db:
            actor = build_auth_context(db, db.get(AuthUser, "user-admin"))
            batches = {name: db.get(CartonImportBatch, bid) for name, bid in cases.items()}
            for name, batch in batches.items():
                batch.original_filename = "same.xlsx"
                row = dict(reference=name, item_no="BOX", quantity=10, match_status="MISSING_ORDER")
                imports._create_import_exceptions(db, batch, {"rows": [row]}, actor)
            db.flush()
            events = {e.source_id: e for e in db.scalars(select(CartonException).where(
                CartonException.source_id.in_(cases.values())))}
            events[cases["old-resolved"]].status = "RESOLVED"
            db.commit()
            original = {b.id: (b.status, b.parse_summary_json) for b in batches.values()}

            def live(site):
                _, _, _, alerts = dashboard.read_alerts(db, site, include_weekly=True)
                return {a["batchId"] for a in alerts if dashboard.alert_kind_matches(a, "ACTIONABLE")}

            assert live(factory) == {cases["old-open"], cases["old-resolved"], cases["new"]}
            approved = {}
            for name in ("old-open", "old-resolved", "other"):
                batch = batches[name]
                signature = sha256(f"{batch.id}:{batch.source_sha256}:{batch.created_at}".encode()).hexdigest()
                approved.setdefault(batch.created_at, set()).add(signature)
            monkeypatch.setattr(imports, "_HKB_TRIAL_IMPORTS", approved, raising=False)

            assert live(factory) == {cases["new"]}
            assert live("huaxing") == {cases["other"]}
            assert overview.dashboard(db, factory).open_exception_count == 1
            count, pending = audit.list_exceptions(db, factory, status_filter="OPEN", limit=1)
            assert count == 1 and pending[0].source_id == cases["new"]
            assert audit.list_exceptions(db, factory, status_filter="RESOLVED")[0] == 1
            assert audit.list_exceptions(db, "huaxing", status_filter="OPEN")[0] == 1
            for key in ("old-open", "old-resolved"):
                entry = events[cases[key]]
                with pytest.raises(HTTPException) as blocked:
                    audit.update_exception(db, entry.id, SimpleNamespace(factory_id=factory,
                                           expected_revision=1, status="OPEN"), actor)
                assert blocked.value.status_code == 409
                assert entry.revision == 1
            assert events[cases["old-open"]].status == "OPEN"
            assert events[cases["old-resolved"]].status == "RESOLVED"
            assert original == {b.id: (b.status, b.parse_summary_json) for b in batches.values()}
            trial = batches["old-open"]
            trial.source_sha256 = "0" * 64
            db.flush()
            assert cases["old-open"] in live(factory)
            db.rollback()
