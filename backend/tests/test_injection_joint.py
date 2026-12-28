"""Joint, factory-local rescue and atomic adoption. Synthetic SQLite only."""

import json
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from test_injection_center import (
    A,
    B,
    T,
    _pace_move_run,
    assign,
    entry,
    order,
    post,
    station,
    u,
)
from test_injection_center import db as trial_database

from app.api.injection_center import router
from app.db import get_db
from app.models.auth import AuthAuditLog
from app.models.injection_center import Draft
from app.services.auth import get_current_user
from app.services.injection_center import catalog, joint
from app.services.injection_center import service as svc

db = trial_database


def _seed(db, monkeypatch, f=A, *, one=False, amount=145, separate=True):
    now = [T]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    # The flexible item and the large mold fit on 新01 separately, not together.
    # Only the former fits the smaller machine.
    for mid in ("旧01", "旧02", "新01"):
        station(db, f, mid, rating="18A")
    if not one:
        station(db, f, "新02", rating="14A")
    late = []
    for n, source in enumerate(("旧01", "旧02")):
        prefix = order(db, n, f, mold=f"H{n}", qty=315, due="2026-01-09", color="灰")
        assign(db, prefix, f, source)
        oid = order(
            db,
            n + 10,
            f,
            bill=f"B{n if separate else 0}",
            mold=f"M{n}",
            color="蓝",
            rating="14A" if not n else "18A",
            qty=amount,
            due="2026-01-04",
        )
        assign(db, oid, f, source)
        late.append(oid)
    return now, *late


def _request(board, **kw):
    return dict(
        version=board["version"],
        catalogVersion=board["catalogVersion"],
        actor=u.id,
        through=board["pace"]["through"],
        **kw,
    )


def _preview(db, b, f=A, **kw):
    return svc.joint_preview(db, f, u.id, _request(b, **kw))


def _adopt(b, trial, **kw):
    return _request(b, kind="joint-adopt", key=uuid4().hex, offer=trial["offer"], **kw)


def _undo(saved):
    return _request(
        saved,
        kind="joint-undo",
        key=uuid4().hex,
        receipt=[x["id"] for x in saved["jointAdopted"]["changes"]],
    )


@pytest.mark.parametrize("f", [A, B, "huakang-b", "huadeng"])
def test_competing_orders_use_different_machines_and_one_version(db, monkeypatch, f):
    _, small, large = _seed(db, monkeypatch, f)
    before = svc.board(db, f)
    original = svc.read(db, f)
    floor = svc.board(db, f, True)
    preview = _preview(db, before, f)
    assert svc.read(db, f) == original
    assert preview == _preview(db, before, f)
    assert {x["id"]: x["machine"] for x in preview["changes"]} == {
        small: "新02",
        large: "新01",
    }
    assert preview["untouched"] == 2
    assert len(preview["tracks"]) == 4
    assert len(preview["bills"]) == 2 and all(b["saved"] for b in preview["bills"])
    assert all(x["stock"][:10] == "2026-01-04" for x in preview["changes"])
    body = _adopt(before, preview)
    reply = svc.execute(db, f, u, body)
    assert not reply["replayed"] and reply["version"] == before["version"] + 1
    assert svc.execute(db, f, u, body)["replayed"]
    after = svc.board(db, f, actor_id=u.id)
    assert after["jointAdopted"]["saved"] == 2 and "adopted" not in after["pace"]
    assert (
        after["shots"] == before["shots"] and after["published"] == before["published"]
    )
    fixed = {
        r["id"]: r["slot"] for r in before["rows"] if r["id"] not in (small, large)
    }
    assert all(r["slot"] == fixed[r["id"]] for r in after["rows"] if r["id"] in fixed)
    assert svc.board(db, f, True) == floor
    assert "jointAdopted" not in svc.board(db, f, actor_id="another")
    undo = _undo(after)
    svc.execute(db, f, u, undo)
    assert svc.execute(db, f, u, undo)["replayed"]
    assert svc.read(db, f)[1] == original[1]
    assert svc.board(db, f, True) == floor


def test_eight_competing_bills_one_pin_auto_rebalances_the_rest(db, monkeypatch):
    at = T.replace(hour=20, minute=15)
    monkeypatch.setattr(svc, "current", lambda: at)
    monkeypatch.setattr(svc, "business_now", lambda: at)
    for n in range(8):
        origin = f"旧{n + 1:02}"
        dest = f"快{n + 1:02}"
        station(db, mid=origin)
        station(db, mid=dest, available="2026-01-05T06:15")
        for label, quantity in [("基座", 16800), ("盖板", 2100)]:
            item = order(
                db,
                n + (8 if label == "盖板" else 0),
                bill=f"E{n}",
                mold=f"X{label}{n}",
                name=label,
                target=4200,
                qty=quantity,
                due="2026-01-08",
            )
            assign(db, item, mid=origin)
    b = svc.board(db, A)
    initial = _preview(db, b)
    assert len(initial["changes"]) == 8
    ids = [x["id"] for x in initial["changes"]]
    chosen = initial["changes"][-1]["machine"]
    picks = [{"id": i, "machine": chosen if i == ids[0] else ""} for i in ids]
    manual = _preview(db, b, selection=picks)
    places = {x["id"]: x["machine"] for x in manual["changes"]}
    assert places[ids[0]] == chosen
    assert len(set(places.values())) == 8
    assert all(
        bill["saved"] and bill["after"]["last"] not in ids for bill in manual["bills"]
    )
    assert manual["untouched"] == 8
    svc.execute(db, A, u, _adopt(b, manual, selection=picks))
    saved = svc.board(db, A, actor_id=u.id)
    assert saved["version"] == b["version"] + 1
    assert saved["jointAdopted"]["saved"] == 8
    assert not saved["releases"]
    svc.execute(db, A, u, _undo(saved))
    assert svc.board(db, A)["rows"] == b["rows"]


def test_full_bill_beats_an_unresolved_bill_and_includes_all_mates(db, monkeypatch):
    _, small, big = _seed(db, monkeypatch, one=True)
    # A missing, unscheduled mate means moving B0 would not secure its delivery.
    missing = order(db, 30, bill="B0", mold="OTHER")
    trial = _preview(db, svc.board(db, A))
    assert [x["id"] for x in trial["changes"]] == [big]
    saved, partial = trial["bills"]
    assert saved["bill"] == "B1" and saved["saved"]
    assert partial["unknown"] == 1 and partial["count"] == 2
    assert not partial["saved"] and partial["after"]["stock"] is None
    only = _preview(db, svc.board(db, A), selection=[{"id": small, "machine": ""}])
    item = next(x for x in only["bills"] if x["bill"] == "B0")
    assert not item["saved"] and item["after"]["late"] is None
    assert item["after"]["limiting"] == missing
    assert item["others"] == [{"id": missing, "stock": None, "late": None}]


def test_two_parts_share_one_free_tail_without_overbooking(db, monkeypatch):
    _, small, big = _seed(db, monkeypatch, one=True, amount=55, separate=False)
    b = svc.board(db, A)
    trial = _preview(db, b)
    assert len(trial["bills"]) == 1 and trial["bills"][0]["saved"]
    assert trial["bills"][0]["count"] == 2
    seq = next(t for t in trial["tracks"] if t["machine"] == "新01")
    assert not seq["before"] and len(seq["after"]) == 2
    first, second = seq["after"]
    assert first["end"] <= second["prepare"]
    assert {first["id"], second["id"]} == {small, big}
    assert trial["bills"][0]["after"]["last"] == second["id"]
    assert sorted(m["rank"] for m in trial["changes"]) == [1, 2]
    svc.execute(db, A, u, _adopt(b, trial))
    saved = svc.board(db, A, actor_id=u.id)
    svc.execute(db, A, u, _undo(saved))
    assert svc.board(db, A)["rows"] == b["rows"]


def test_selection_is_exact_no_replacement_or_unapproved_partial_move(db, monkeypatch):
    _, small, big = _seed(db, monkeypatch)
    b = svc.board(db, A)
    bad = [{"id": small, "machine": "新01"}, {"id": big, "machine": "新01"}]
    incompatible = [{"id": big, "machine": "新02"}]
    for selected in (bad, incompatible):
        empty = _preview(db, b, selection=selected)
        assert empty["changes"] == empty["tracks"] == empty["offer"] == []
        with pytest.raises(HTTPException):
            svc.execute(db, A, u, _adopt(b, empty, selection=selected))
    for selected in (
        [],
        bad * 2,
        "all",
        [bad[0] | {"before": big}],
        [{"id": "absent", "machine": ""}],
    ):
        with pytest.raises(HTTPException):
            _preview(db, b, selection=selected)
    only = bad[:1]
    manual = _preview(db, b, selection=only)
    assert [(x["id"], x["machine"]) for x in manual["changes"]] == [(small, "新01")]
    with pytest.raises(HTTPException):
        svc.execute(db, A, u, _adopt(b, manual))
    svc.execute(db, A, u, _adopt(b, manual, selection=only))
    saved = svc.board(db, A, actor_id=u.id)
    assert next(r["machine"] for r in saved["rows"] if r["id"] == big) == "旧02"
    assert len(saved["jointAdopted"]["changes"]) == 1
    with pytest.raises(HTTPException):
        svc.execute(
            db, A, u, _request(saved, kind="pace-undo", key=uuid4().hex, id=small)
        )
    svc.execute(db, A, u, _undo(saved))


def test_handoff_forecast_and_current_late_bills_one_proof_and_no_floor_change(
    db, monkeypatch
):
    _, shell, cover, _, _ = _pace_move_run(db, monkeypatch)
    prev = svc.board(db, A)
    official = next(r for r in prev["rows"] if r["id"] == cover)
    assert not official["slot"]["late"]
    forecast = _preview(db, prev)
    item = forecast["changes"][0]
    assert item["id"] == cover and item["machine"] == "新34"
    assert item["previous"][:10] == "2026-01-13" and item["stock"][:10] == "2026-01-12"
    assert forecast["reasons"][shell].startswith("生产中")
    assert forecast["saved"] == 36
    floor = svc.board(db, A, True)
    svc.execute(db, A, u, _adopt(prev, forecast))
    assert svc.board(db, A, True) == floor
    saved = svc.board(db, A, actor_id=u.id)
    svc.execute(db, A, u, _undo(saved))
    assert svc.board(db, A)["pace"] == prev["pace"]
    assert svc.board(db, A, True) == floor


def test_other_line_can_never_be_pulled_forward_to_fill_an_opening(db, monkeypatch):
    _, small, big = _seed(db, monkeypatch)
    follower = order(db, 50, mold="NEXT", due="2026-02-10", qty=30)
    assign(db, follower, mid="旧01")
    b = svc.board(db, A)
    preview = _preview(db, b)
    assert [c["id"] for c in preview["changes"]] == [big]
    assert small in next(k["remaining"] for k in preview["bills"] if k["bill"] == "B0")
    assert not _preview(db, b, selection=[{"id": small, "machine": ""}])["offer"]


@pytest.mark.parametrize(
    "reason", ["locked", "zero", "mount", "held", "badFit", "away", "stopped"]
)
def test_protected_lines_and_unsafe_destinations_excluded(db, monkeypatch, reason):
    _, small, big = _seed(db, monkeypatch)
    data = svc.read(db, A)[1]
    if reason == "locked":
        data["orders"][big]["locked"] = True
    elif reason == "zero":
        post(db, "progress", entries=[entry(big, 0)])
        data = svc.read(db, A)[1]
    elif reason == "mount":
        data.setdefault("mounted", {})["旧02"] = {
            "tool": data["orders"][big]["tool"],
            "line": big,
        }
    elif reason == "held":
        data.setdefault("floorIssues", {})["issue"] = {"machine": "新01"}
    elif reason == "badFit":
        data["machines"]["新01"]["rating"] = "14A"
    elif reason == "away":
        data["orders"][big]["shipment"] = "away"
    elif reason == "stopped":
        data["machines"]["新01"]["stopped"] = True
    db.get(Draft, A).data = data
    db.commit()
    b = svc.board(db, A)
    result = _preview(db, b)
    assert all(x["id"] != big for x in result["changes"])
    assert not result["changes"] or result["changes"][0]["id"] == small


def test_chain_of_three_moves_in_the_same_opening_is_complete(db, monkeypatch):
    monkeypatch.setattr(svc, "current", lambda: T)
    monkeypatch.setattr(svc, "business_now", lambda: T)
    for mid in ("A", "B"):
        station(db, mid=mid)
    first = order(db, 10, mold="P", qty=1100, due="2026-01-11")
    assign(db, first, mid="A")
    parts = []
    for n in range(3):
        part = order(
            db, n, bill="B0", mold=f"M{n}", qty=150, color="蓝", due=f"2026-01-0{4 + n}"
        )
        assign(db, part, mid="A")
        parts.append(part)
    b = svc.board(db, A)
    selected = [{"id": i, "machine": "B"} for i in parts]
    auto = _preview(db, b)
    manual = _preview(db, b, selection=selected)
    for offer in (auto, manual):
        assert len(offer["changes"]) == 3
        assert offer["bills"][0]["saved"]
        dest = next(v for v in offer["tracks"] if v["machine"] == "B")
        assert [x["id"] for x in dest["after"]] == parts
    svc.execute(db, A, u, _adopt(b, manual, selection=selected))
    saved = svc.board(db, A, actor_id=u.id)
    assert saved["jointAdopted"]["saved"] == 1
    assert (
        next(x for x in saved["rows"] if x["id"] == first)["slot"]
        == next(x for x in b["rows"] if x["id"] == first)["slot"]
    )
    svc.execute(db, A, u, _undo(saved))
    assert svc.board(db, A)["rows"] == b["rows"]


def test_remaining_uses_same_conservative_day_as_kit_after_clock_advances(
    db, monkeypatch
):
    now, small, big = _seed(db, monkeypatch, amount=110, separate=False)
    post(db, "calendar", anchor=T.isoformat(), daysOff=[])
    now[0] += timedelta(hours=3)
    b = svc.board(db, A)
    r = _preview(db, b, selection=[{"id": small, "machine": ""}])
    assert next(x["slot"]["late"] for x in b["rows"] if x["id"] == big) == 1
    assert r["remainingDays"] == {big: 2}
    assert r["bills"][0]["after"]["late"] == r["bills"][0]["others"][0]["late"] == 2


def test_two_way_swap_and_an_independent_transfer_are_one_atomic_choice(
    db, monkeypatch
):
    monkeypatch.setattr(svc, "current", lambda: T)
    monkeypatch.setattr(svc, "business_now", lambda: T)
    for mid in ("A", "B", "C", "D"):
        if mid in ("C", "D"):
            station(db, mid=mid, rating="18A", forbid="X,Y", reason="夹具不适用")
        else:
            station(db, mid=mid)
    requested = []
    for n, (mid, color, tool, shade, dest) in enumerate(
        [
            ("A", "红", "X", "蓝", "B"),
            ("B", "蓝", "Y", "红", "A"),
            ("C", "黑", "Z", "绿", "D"),
        ]
    ):
        head = order(
            db,
            n,
            mold="P" + mid,
            color=color,
            qty=400 if n == 2 else 100,
            due="2026-01-12",
        )
        assign(db, head, mid=mid)
        tail = order(
            db,
            n + 10,
            mold=tool,
            rating="18A" if n == 2 else "14A",
            color=shade,
            qty=55,
            due="2026-01-04",
        )
        assign(db, tail, mid=mid)
        requested.append({"id": tail, "machine": dest})
    b = svc.board(db, A)
    auto = _preview(db, b)
    manual = _preview(db, b, selection=requested)
    for choice in (manual, auto):
        assert {x["id"]: x["machine"] for x in choice["changes"]} == {
            r["id"]: r["machine"] for r in requested
        }
        assert all(x["saved"] for x in choice["bills"])
    svc.execute(db, A, u, _adopt(b, manual, selection=requested))
    saved = svc.board(db, A, actor_id=u.id)
    assert saved["jointAdopted"]["saved"] == 3
    svc.execute(db, A, u, _undo(saved))
    assert svc.board(db, A)["rows"] == b["rows"]


def test_other_part_late_only_in_current_clock_stays_in_follow_up(db, monkeypatch):
    now, small, big = _seed(db, monkeypatch, amount=110, separate=False)
    draft = db.get(Draft, A)
    data = deepcopy(draft.data)
    data["orders"][big]["due"] = "2026-01-05"
    draft.data = data
    db.commit()
    post(db, "calendar", anchor=T.isoformat(), daysOff=[])
    now[0] += timedelta(hours=3)
    b = svc.board(db, A)
    r = _preview(db, b, selection=[{"id": small, "machine": ""}])
    assert next(x["slot"]["late"] for x in b["rows"] if x["id"] == big) == 0
    assert r["remainingDays"] == {big: 1}
    assert r["bills"][0]["remaining"] == [big]
    assert not r["bills"][0]["saved"]
    assert "当前时点" in r["reasons"][big]


def test_three_tail_rotation_is_safe_only_as_a_complete_cycle(db, monkeypatch):
    monkeypatch.setattr(svc, "current", lambda: T)
    monkeypatch.setattr(svc, "business_now", lambda: T)
    picks = []
    for n, (mid, color, shade, destination) in enumerate(
        zip("ABC", "红蓝黑", "蓝黑红", "BCA", strict=True)
    ):
        station(db, mid=mid)
        head = order(db, n, mold="P" + mid, color=color, qty=100, due="2026-01-12")
        tail = order(db, n + 10, mold="M" + mid, color=shade, qty=55, due="2026-01-04")
        assign(db, head, mid=mid)
        assign(db, tail, mid=mid)
        picks.append({"id": tail, "machine": destination})
    b = svc.board(db, A)
    assert not _preview(db, b, selection=picks[:2])["changes"]
    for offer in (_preview(db, b), _preview(db, b, selection=picks)):
        assert len(offer["changes"]) == 3
        assert {c["id"]: c["machine"] for c in offer["changes"]} == {
            p["id"]: p["machine"] for p in picks
        }
        assert all(c["stock"][:16] == "2026-01-04T23:52" for c in offer["changes"])
    svc.execute(db, A, u, _adopt(b, offer, selection=picks))
    saved = svc.board(db, A, actor_id=u.id)
    assert saved["jointAdopted"]["saved"] == 3
    svc.execute(db, A, u, _undo(saved))
    assert svc.board(db, A)["rows"] == b["rows"]


def test_only_the_last_risky_part_makes_a_bill_complete(db, monkeypatch):
    _, small, big = _seed(db, monkeypatch, one=True, separate=False)
    b = svc.board(db, A)
    r = _preview(db, b)
    assert len(r["changes"]) == 1 and r["bills"][0]["count"] == 2
    kit = r["bills"][0]
    assert not kit["saved"] and kit["after"]["late"] > 0
    assert {kit["after"]["last"], r["changes"][0]["id"]} == {small, big}
    assert kit["after"]["limiting"] == kit["remaining"][0]
    assert kit["others"] == [
        {
            "id": kit["after"]["last"],
            "stock": kit["after"]["stock"],
            "late": kit["after"]["late"],
        }
    ]


def test_actual_time_beats_stale_anchor_and_a_day_off_cannot_be_useful_time(
    db, monkeypatch
):
    now, *_ = _seed(db, monkeypatch)
    post(db, "calendar", anchor=T.isoformat(), daysOff=[])
    assert len(_preview(db, svc.board(db, A))["changes"]) == 2
    now[0] += timedelta(hours=6)
    assert not _preview(db, svc.board(db, A))["changes"]
    now[0] = T
    post(db, "calendar", anchor=T.isoformat(), daysOff=[T.date().isoformat()])
    assert not _preview(db, svc.board(db, A))["changes"]


def test_bounded_search_must_still_prove_every_proposed_change(db, monkeypatch):
    _seed(db, monkeypatch)
    b = svc.board(db, A)
    monkeypatch.setattr(joint, "MAX_PROBES", 1)
    result = _preview(db, b)
    assert result["partial"] and result["checked"] == 1
    assert len(result["changes"]) == 1
    verify = joint._projection

    def reject_full(cases, totals, steps, scope=None):
        if scope is None:
            return None
        return verify(cases, totals, steps, scope)

    monkeypatch.setattr(joint, "_projection", reject_full)
    assert not _preview(db, b)["changes"]
    with pytest.raises(HTTPException):
        svc.execute(db, A, u, _adopt(b, result))
    assert svc.board(db, A) == b


def test_one_mold_cannot_run_on_two_free_machines_at_once(db, monkeypatch):
    _, small, big = _seed(db, monkeypatch)
    d = db.get(Draft, A)
    data = deepcopy(d.data)
    first, second = data["orders"][small], data["orders"][big]
    second.update(mold=first["mold"], tool=first["tool"])
    d.data = data
    db.commit()
    b = svc.board(db, A)
    trial = _preview(db, b)
    assert len(trial["changes"]) <= 1
    pinned = [{"id": small, "machine": "新02"}, {"id": big, "machine": "新01"}]
    assert _preview(db, b, selection=pinned)["offer"] == []


def test_draft_commit_rejects_tampering_and_stale_versions(db, monkeypatch):
    now, *_ = _seed(db, monkeypatch)
    b = svc.board(db, A)
    req = _adopt(b, _preview(db, b))
    for fake in (
        {"actor": "x"},
        {"through": ""},
        {"catalogVersion": -1},
        {"version": -1},
        {"moves": []},
        {"offer": req["offer"][:1]},
        {"offer": list(reversed(req["offer"]))},
    ):
        with pytest.raises(HTTPException):
            svc.execute(db, A, u, req | fake)
    for name, value in (
        ("machine", "other"),
        ("before", "fake"),
        ("stock", "2026-01-05"),
        ("kit", []),
        ("rank", 2),
        ("setup", 0),
    ):
        fake = deepcopy(req)
        fake["offer"][0][name] = value
        with pytest.raises(HTTPException) as e:
            svc.execute(db, A, u, fake)
        assert e.value.status_code == 409
    assert svc.board(db, A) == b
    now[0] += timedelta(hours=12)
    with pytest.raises(HTTPException) as e:
        svc.execute(db, A, u, req)
    assert e.value.status_code == 409 and svc.read(db, A)[0] == b["version"]


def test_atomic_proof_rechecks_the_stored_plan_and_rolls_back_every_move(
    db, monkeypatch
):
    _seed(db, monkeypatch)
    b = svc.board(db, A)
    q = _adopt(b, _preview(db, b))
    original = svc.move
    count = []

    def damage(data, *args, **kw):
        original(data, *args, **kw)
        count.append(1)
        if len(count) == 2:
            fixed = next(r for r in data["orders"].values() if r["mold"] == "H0")
            fixed["qty"] += 70

    monkeypatch.setattr(svc, "move", damage)
    with pytest.raises(HTTPException) as e:
        svc.execute(db, A, u, q)
    assert e.value.status_code == 409 and len(count) == 2
    assert svc.board(db, A) == b


@pytest.mark.parametrize("crossing", ["minute", "shift", "twice"])
def test_multiple_moves_share_retry_and_shift_boundary(db, monkeypatch, crossing):
    now, *_ = _seed(db, monkeypatch)
    now[0] = T + timedelta(seconds=59)
    if crossing == "shift":
        # Use the final minute of the same shift while keeping both moves on time.
        now[0] = T + timedelta(hours=11, minutes=59, seconds=59)
        d = db.get(Draft, A)
        data = deepcopy(d.data)
        for r in data["orders"].values():
            if r["bill"].startswith("B"):
                r["due"] = "2026-01-05"
        d.data = data
        db.commit()
    b = svc.board(db, A)
    req = _adopt(b, _preview(db, b))
    assert len(req["offer"]) == 2
    coordinate = catalog.coordinate
    calls = []

    def tick(*args):
        coordinate(*args)
        calls.append(1)
        if len(calls) == 1 or crossing == "twice":
            now[0] += timedelta(seconds=2 if len(calls) == 1 else 60)

    monkeypatch.setattr(catalog, "coordinate", tick)
    if crossing == "minute":
        reply = svc.execute(db, A, u, req)
        assert reply["version"] == b["version"] + 1 and len(calls) == 2
        assert svc.execute(db, A, u, req)["replayed"]
    else:
        with pytest.raises(HTTPException) as exc:
            svc.execute(db, A, u, req)
        assert exc.value.status_code == 409
        assert svc.read(db, A)[0] == b["version"]
        assert len(calls) == (1 if crossing == "shift" else 2)


@pytest.mark.parametrize("event", ["publication", "actor", "output", "master", "shift"])
def test_joint_undo_requires_latest_own_change(db, monkeypatch, event):
    now, small, _ = _seed(db, monkeypatch)
    b = svc.board(db, A)
    body = _adopt(b, _preview(db, b))
    svc.execute(db, A, u, body)
    saved = svc.board(db, A, actor_id=u.id)
    undo = _undo(saved)
    person = u
    if event == "publication":
        post(db, "publish", ids=[])
    elif event == "actor":
        person = SimpleNamespace(id="peer", display_name="同组", username="peer")
        undo["actor"] = person.id
    elif event == "output":
        post(db, "progress", entries=[entry(small, 1)])
    elif event == "master":
        post(db, "master", mold="M0", values={"target": 301})
    else:
        now[0] += timedelta(hours=12)
    current = svc.board(db, A, actor_id=person.id)
    assert not current.get("jointAdopted")
    with pytest.raises(HTTPException):
        svc.execute(db, A, person, undo)
    assert svc.board(db, A, actor_id=person.id) == current


def test_joint_scope_and_history_omit_private_rollback_data(db, monkeypatch):
    _, small, big = _seed(db, monkeypatch)
    AuthAuditLog.__table__.create(db.get_bind())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: u
    client = TestClient(app)
    url = "/api/injection-center/" + A
    other = "/api/injection-center/" + B
    b = client.get(url + "/board").json()
    assert client.post(other + "/joint-preview", json=_request(b)).status_code == 403
    for bad in (
        {"actor": "peer"},
        {"version": -1},
        {"catalogVersion": -1},
        {"through": ""},
    ):
        assert (
            client.post(url + "/joint-preview", json=_request(b) | bad).status_code
            == 409
        )
    trial = client.post(url + "/joint-preview", json=_request(b))
    assert trial.status_code == 200
    q = _adopt(b, trial.json())
    assert client.post(other + "/actions", json=q).status_code == 403
    assert client.post(url + "/actions", json=q).status_code == 200
    saved = client.get(url + "/board").json()
    assert "jointRestore" not in json.dumps(saved)
    for i in (small, big):
        history = client.get(url + "/history/" + i)
        assert history.status_code == 200 and "jointRestore" not in history.text
        assert history.json()["logs"][0]["details"]["joint"] == "adopt"
    assert not client.get(url + "/floor").json().get("jointAdopted")
    assert client.post(url + "/actions", json=_undo(saved)).status_code == 200
    assert client.get(url + "/board").json()["rows"] == b["rows"]
