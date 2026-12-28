import base64
from datetime import timedelta
import gzip
import importlib
import json
from uuid import uuid4

import pytest
from sqlalchemy import select

from test_three_d_connector import environment, event, post, session


def batch(ref, frames):
    items = [{k: v for k, v in item.items() if k not in ref} for item in frames]
    return {**ref, "gzip_frames": base64.b64encode(gzip.compress(json.dumps(items).encode())).decode()}


def observe(env):
    with env[1].SessionLocal.begin() as db:
        row = db.get(env[2].ThreeDPrintingPrinterConnection, env[5][0])
        row.connection_owner = env[3].OBSERVER
        row.record_reconcile_enabled = True
    return session(env)


def test_batch_atomic_retry_business_and_boundaries(environment):
    env = environment
    ref = observe(env)
    frames = [event(env, ref, i, state) for i, state in enumerate(
        ["RUNNING", "RUNNING", "PAUSE", "RUNNING", "FINISH"], 1)]
    request = batch(ref, frames)
    assert not post(env, "/events/batch", request)["duplicate"]
    assert post(env, "/events/batch", request)["duplicate"]
    post(env, "/events/batch", batch(ref, [frames[0], {**frames[1], "progress_percent": 90}]), 409)
    with env[1].SessionLocal() as db:
        assert db.get(env[2].ThreeDPrintingPrinter, ref["printer_id"]).state == "FINISH"
        assert all(db.get(env[2].ThreeDPrintingPrinterStateEvent, f["event_id"]) for f in frames)
        model = env[2].ThreeDPrintingProductionRecord
        rows = list(db.scalars(select(model).where(model.auto_record.is_(True), model.machine_no == 1)))
        assert len(rows) == 1 and rows[0].print_end_at


def test_batch_rejects_expired_late_frame_and_rolls_back_first(environment):
    env = environment
    ref = observe(env)
    first = event(env, ref)
    expired = event(env, ref, 2, observed_at=(env[4][0] - timedelta(seconds=31)).isoformat())
    post(env, "/events/batch", batch(ref, [first, expired]), 409)
    with env[1].SessionLocal() as db:
        assert not db.get(env[2].ThreeDPrintingPrinterStateEvent, first["event_id"])
    post(env, "/events/batch", batch(ref, [first, event(env, ref, 3)]), 422)
    post(env, "/events/batch", batch(ref, [first, event(env, ref, 2, factory_id="huakang-b")]), 422)
    post(env, "/events/batch", {**ref, "gzip_frames": "not-gzip"}, 422)
    bomb = base64.b64encode(gzip.compress(b" " * 131073)).decode()
    post(env, "/events/batch", {**ref, "gzip_frames": bomb}, 422)
    assert post(env, "/events", first)["accepted"]


def test_batch_requires_observer(environment):
    env = environment
    ref = session(env)
    post(env, "/events/batch", batch(ref, [event(env, ref), event(env, ref, 2)]), 409)


def test_clock_roundtrip_and_corruption(environment):
    packs = importlib.import_module("app.services.three_d_telemetry_packs")
    records = [(1, "IDLE", str(uuid4()), "2026-12-12T11:00:00.000+00:00",
                "2026-12-12T11:00:03.001+00:00", bytes([i]) * 32) for i in range(10)]
    row, = packs.clocks(records)
    assert packs.unpack(row) == [r[-1] for r in records]
    row.received[0] = row.received[0].replace("03.", "02.")
    with pytest.raises(ValueError, match="checksum"):
        packs.unpack(row)
