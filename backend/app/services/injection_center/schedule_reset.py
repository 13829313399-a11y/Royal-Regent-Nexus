"""Reversible, plant-scoped schedule reset with a separate local trial boundary."""

from copy import deepcopy
from uuid import uuid4

from sqlalchemy import select

from app.models.injection_center import Change, Draft

from . import catalog, handover
from .engine import PLANTS, blank, require
from .local_store import is_local_trial
from .schedule_history import CLEAR

RESTORE = "schedule-restore"


def ledger(shots):
    return [
        {
            "id": x.id,
            "line": x.line,
            "qty": x.qty,
            "shift": x.shift,
            "day": x.day,
            "note": x.note,
            "actor": x.actor,
            "stamp": x.stamp,
            "factory": x.factory,
        }
        for x in shots
    ]


def compatible(orders, base):
    return all(
        (not row.get("machine") or row["machine"] in base["machines"])
        and base["tools"].get(row.get("tool"), {}).get("mold") == row["mold"]
        for row in orders.values()
    )


def _blocked(factory, data, pub, shipments, shots, *, trial, installation):
    if pub and not trial:
        return "本厂已有现场发布记录，不能整批清空或恢复排期。"
    # A cancelled inbound shipment never accepted by this plant owns no local lines.
    if any(
        s["target"] != factory or s["state"] != "已撤回" or s.get("loanIds")
        for s in shipments
    ) or any(t.get("loan") or t.get("away") for t in data["tools"].values()):
        return "本厂有关联的外发或承接记录，不能整批处理。"
    if any(s.factory != factory for s in shots):
        return "存在跨厂班产，不能整批处理。"
    if trial and data.get("floorIssues"):
        return "有未处理的现场反馈，请先处理后再清空。"
    if data.get("floorIssues") or (installation and not trial):
        return "存在在机模具、交接或现场反馈，请先核对现场。"
    for row in data["orders"].values():
        if (
            row.get("owner", factory) != factory
            or row["status"] in {"外发", "等模"}
            or row.get("loan")
            or row.get("linked")
            or row.get("shipment")
            or row.get("shipments")
            or row.get("opening")
        ):
            return "有跨厂明细，不能整批处理。"
        if trial and row.get("locked"):
            return "存在锁定明细，请先核对并解锁。"
        if row.get("locked") or (row["status"] == "生产中" and not trial):
            return "存在锁定或生产中的明细，不能整批清空。"
    if not compatible(data["orders"], data):
        return "有明细缺少对应机台或实物模具，无法保证恢复，请先核对基础资料。"
    # A pre-index draft can already have overlapping reservations. Releasing
    # such a reservation would leave the backup impossible to restore.
    if any(t.get("inUseElsewhere") for t in data["tools"].values()):
        reserved = set(
            catalog.reserved(data, pub.rows if pub else [], pub.version if pub else 0)
        )
        if any(
            t.get("inUseElsewhere") and catalog.serial(key) in reserved
            for key, t in data["tools"].items()
        ):
            return "本厂排期占用的实物模具存在跨厂冲突，请先核对，暂不能清空。"
    return ""


def preview(db, factory, data, pub, shipments, shots):
    orders = data["orders"]
    installation = bool(data.get("mounted")) or any(
        m.get("tool") for m in data["machines"].values()
    )
    # Only clear can retire a test floor. A restore still needs an empty,
    # unpublished draft without new installations or unresolved work.
    trial = bool(orders and (pub or installation)) and is_local_trial(db)
    reason = _blocked(
        factory, data, pub, shipments, shots, trial=trial, installation=installation
    )
    result = {
        "bills": len({row["bill"] for row in orders.values()}),
        "lines": len(orders),
        "shots": len(shots),
        "blocked": reason,
    }
    if trial and not reason:
        result["trial"] = {
            "release": pub.version if pub else 0,
            "mounted": sum(
                bool(handover.installed(data, mid).get("tool"))
                for mid in data["machines"]
            ),
            "running": sum(r["status"] == "生产中" for r in orders.values()),
        }
    return result


def _restore_cutoffs(db, factory, version, restored, current):
    # Physical changes after the backup must survive restoring an older queue.
    for tool, end in current.get("toolRunAfter", {}).items():
        handover.end_tool_run(restored, tool, end)
    # A different batch's output interrupts only these restored lines. It is
    # not an unload, and must not invalidate that batch's own runs if restored.
    stations, tools = {}, {}
    for stamp, details in db.execute(
        select(Change.stamp, Change.details).where(
            Change.factory == factory,
            Change.version > version,
            Change.kind == "progress",
        )
    ):
        for machine, tool in details.get("production", []):
            tools[tool.upper()] = max(stamp, tools.get(tool.upper(), ""))
            stations[machine] = max(stamp, stations.get(machine, ""))
    for oid, row in restored["orders"].items():
        end = max(
            stations.get(row.get("machine"), ""), tools.get(row["tool"].upper(), "")
        )
        if end:
            cutoffs = restored.setdefault("runAfter", {})
            cutoffs[oid] = max(cutoffs.get(oid, ""), end)


def apply(db, factory, user, request, state, shipments, stamp, journal):
    data, shots, _, pub = state
    clearing = request["kind"] == CLEAR
    verb = "清空" if clearing else "恢复"
    require(request.get("actor") == user.id, "当前账号已变化，请刷新核对。", 409)
    require(
        request.get("confirm") == verb + PLANTS[factory] + "排期",
        "确认信息与当前厂区或操作不符，请刷新后重新核对。",
    )
    summary = preview(db, factory, data, pub, shipments, shots)
    reason = summary.pop("blocked")
    require(not reason, reason, 409)
    require(
        bool(data["orders"]) == clearing, "排期已空，或有新订单尚未备份并清空。", 409
    )

    # Use the stored draft, never the projected board (which contains computed fields).
    draft = db.get(Draft, factory)
    require(
        draft and draft.version == request["version"], "排期已变化，请刷新核对。", 409
    )
    current = deepcopy(draft.data)
    backups = current.pop("scheduleBackups", [])
    if clearing:
        if trial := summary.get("trial"):
            require(
                type(request.get("withdrawRelease")) is int
                and request["withdrawRelease"] == trial["release"],
                "请刷新后核对将撤下的测试发布版本和上模状态。",
                409,
            )
        summary = {
            "id": uuid4().hex,
            "version": request["version"],
            "stamp": stamp,
            "actor": user.display_name or user.username,
            "source": current["source"],
            **summary,
        }
        fresh = blank()
        for field in ("tools", "rates", "daysOff"):
            fresh[field] = current[field]
        # The legacy offline sheet defaulted unknown core capability to True.
        # Removing its source label must not turn this into a confirmed capability.
        fresh["machines"] = data["machines"]
        fresh["toolRunAfter"] = data["toolRunAfter"].copy()
        if trial:
            # Removing mounted alone would expose the machine's initial mold.
            # Preserve capabilities and restrictions, retire only test installations.
            for mid, machine in fresh["machines"].items():
                handover.end_tool_run(
                    fresh, handover.installed(data, mid).get("tool"), stamp
                )
                if machine.get("tool"):
                    machine.update(tool="", color="", powder="", initialToolAt="")
        # Include reconstructed interruptions for drafts that predate those fields.
        current.setdefault("toolRunAfter", data["toolRunAfter"])
        current.setdefault("runAfter", data.get("runAfter", {}))
        fresh["scheduleBackups"] = [summary, *backups]
        return fresh, {"summary": summary, "snapshot": current, "ledger": ledger(shots)}

    chosen = next((b for b in backups if b["id"] == request.get("backupId")), None)
    require(chosen, "请选择本厂尚未恢复的备份。", 409)
    require(
        not chosen.get("trial") or is_local_trial(db),
        "现场测试备份仅可在本地试跑库恢复。",
        409,
    )
    saved = db.scalar(
        select(Change.details).where(
            Change.factory == factory,
            Change.version == chosen["version"] + 1,
            Change.kind == CLEAR,
        )
    )
    require(
        saved and saved.get("summary") == chosen,
        "找不到对应备份，请核对排期历史。",
        409,
    )
    restored = deepcopy(saved["snapshot"])
    # Shots are append-only and belong to immutable line IDs. A restore reuses
    # the original rows once, never posts quantities a second time.
    original, _ = journal(db, restored)
    require(
        ledger(original) == saved["ledger"], "原班产与备份不一致，已停止恢复。", 409
    )
    require(
        compatible(restored["orders"], current),
        "原机台或实物模具与当前资料不一致，已停止恢复。",
        409,
    )
    for field in ("machines", "tools", "rates", "daysOff"):
        restored[field] = current[field]
    if chosen.get("trial"):
        # Restore the queue and ledger only. Old output still counts towards
        # completion, but cannot prove a machine has restarted after the reset.
        for field in (
            "mounted",
            "floorIssues",
            "unloaded",
            "advancedAt",
            "runStations",
        ):
            restored.pop(field, None)
        cutoffs = restored.setdefault("runAfter", {})
        for oid, row in restored["orders"].items():
            cutoffs[oid] = max(cutoffs.get(oid, ""), chosen["stamp"])
            if row["status"] == "生产中":
                row["status"] = "已排" if row.get("machine") else "待排"
    _restore_cutoffs(db, factory, chosen["version"], restored, data)
    if current.get("anchor"):
        restored["anchor"] = current["anchor"]
    restored["scheduleBackups"] = [b for b in backups if b != chosen]
    return restored, {"restored": chosen}
