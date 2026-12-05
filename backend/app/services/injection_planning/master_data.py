from datetime import timezone
from fastapi import HTTPException
import sqlalchemy as sa
from app.models.injection_planning import tables as T
from .ledger import eq, find, insert, now, command, uid

REFS = {
    "workshop": "workshop",
    "installed_instance": "mold_instance",
    "installed_process": "process",
    "definition": "mold_definition",
    "instance": "mold_instance",
    "process": "process",
    "calendar": "calendar",
    "shift": "shift",
    "warehouse": "customer_warehouse",
}
ALLOWED_REFS = {
    "machine": {"workshop", "installed_instance", "installed_process"},
    "mold_instance": {"definition"},
    "process": {"definition", "instance"},
    "demand": {"process", "warehouse"},
    "settings": {"calendar", "shift"},
}


def effective(db, factory, master_id, at):
    t = T["versions"]
    row = (
        db.execute(
            sa.select(t)
            .where(
                t.c.factory_id == factory,
                t.c.master_id == master_id,
                t.c.status.in_(("confirmed", "inactive")),
                t.c.effective_from <= at,
            )
            .order_by(t.c.version.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    if (
        not row
        or row["status"] != "confirmed"
        or (row["effective_until"] and row["effective_until"] <= at)
    ):
        return None
    return row


def validate(kind, body):
    f = body.fields
    if set(f.references) - ALLOWED_REFS.get(kind, set()):
        raise HTTPException(422, "引用类型不适用于此主档")
    if body.status != "confirmed":
        return
    if not f.identity_evidence:
        raise HTTPException(422, "确认主档必须填写现场或工程依据")
    required = {
        "machine": ["workshop"],
        "mold_instance": ["definition"],
        "process": ["definition"],
    }
    if any(key not in f.references for key in required.get(kind, [])):
        raise HTTPException(422, "缺少已核实的关联档案")
    if kind == "mold_instance" and not f.asset_id:
        raise HTTPException(422, "实体模需要唯一实物凭据")
    if kind == "machine" and f.setup_origin == "installed" and not all(
        key in f.references for key in ("installed_instance", "installed_process")
    ):
        raise HTTPException(422, "已装模状态须提供实体模、工艺及现场依据")
    if kind == "process" and (not f.process_mode or not f.outputs):
        raise HTTPException(422, "需核定工艺模式和逐件出模口径")
    if kind == "demand" and not f.source_identity:
        raise HTTPException(422, "需核定稳定业务身份")
    if kind == "shift":
        if {w.label for w in f.shift_windows} != {"白班", "夜班"}:
            raise HTTPException(422, "请核定完整白夜班时段")
        spans = []
        for w in f.shift_windows:
            minutes = lambda v: v.hour * 60 + v.minute
            a, b = minutes(w.start), minutes(w.end)
            if a == b or w.start.second or w.end.second:
                raise HTTPException(422, "班次界限须精确到分钟且时长有效")
            spans += [(a, b)] if a < b else [(a, 1440), (0, b)]
        spans = sorted((a, b) for a, b in spans if a < b)
        if any(b > c for (_, b), (c, _) in zip(spans, spans[1:])):
            raise HTTPException(422, "班次时段重叠")


def save(db, scope, kind, body, verify=None):
    action = (
        "settings_write"
        if kind in ("settings", "calendar", "shift")
        else "master_write"
    )
    extras = (
        ("cost_write",)
        if kind == "price_rule" or "price" in body.model_fields_set
        else ()
    )
    scope.require(action, *extras)
    validate(kind, body)
    f = scope.factory

    def apply(_):
        t = T["masters"]
        old = find(db, "masters", f, body.id, lock=True) if body.id else None
        if old and old["kind"] != kind:
            raise HTTPException(404, "本厂记录不存在")
        if (old["version"] if old else 0) != body.expected_version:
            raise HTTPException(409, "档案版本已更新")
        ident = body.id or uid()
        stable = (
            body.fields.asset_id
            if kind == "mold_instance"
            else body.fields.source_identity
            if kind == "demand"
            else ident
            if kind == "mold_definition"
            else kind
            if kind == "settings"
            else body.code
        )
        stable = stable or ident
        if old and stable != old["identity_key"]:
            v = T["versions"]
            ever_confirmed = db.scalar(
                sa.select(v.c.id)
                .where(
                    v.c.factory_id == f,
                    v.c.master_id == ident,
                    v.c.status == "confirmed",
                )
                .limit(1)
            )
            if ever_confirmed:
                raise HTTPException(409, "曾经确认的档案不能改换身份")
        start = body.effective_from.astimezone(timezone.utc).isoformat()
        refs = {}
        for key, vid in body.fields.references.items():
            ver = find(db, "versions", f, vid)
            parent = find(db, "masters", f, ver["master_id"])
            active = effective(db, f, parent["id"], start)
            if parent["kind"] != REFS[key] or (
                body.status == "confirmed" and (not active or active["id"] != vid)
            ):
                raise HTTPException(422, "主档引用须对应本厂适用的有效版本")
            refs[key] = vid
        if kind == "process" and "instance" in refs and "definition" in refs:
            instance = find(db, "versions", f, refs["instance"])
            linked = instance["fields"].get("references", {}).get("definition")
            if (
                not linked
                or find(db, "versions", f, linked)["master_id"]
                != find(db, "versions", f, refs["definition"])["master_id"]
            ):
                raise HTTPException(422, "实体模不属于所选工模定义")
        values = dict(
            kind=kind,
            code=body.code,
            identity_key=stable,
            version=body.expected_version + 1,
            status=body.status,
        )
        previous = None
        if old:
            v = T["versions"]
            previous = (
                db.execute(
                    sa.select(v).where(
                        v.c.factory_id == f,
                        v.c.master_id == ident,
                        v.c.version == old["version"],
                    )
                )
                .mappings()
                .one()
            )
            if start <= previous["effective_from"]:
                raise HTTPException(409, "新版本生效时间须晚于前版")
            if previous["effective_until"] and start < previous["effective_until"]:
                raise HTTPException(409, "版本生效区间与前版重叠")
            db.execute(t.update().where(eq(t, f, ident)).values(**values))
        else:
            insert(db, "masters", f, id=ident, **values)
        if kind == "mold_instance" and body.status == "confirmed":
            physical = (
                db.execute(
                    sa.select(T["physical_molds"]).where(
                        eq(T["physical_molds"], f, ident)
                    )
                )
                .mappings()
                .first()
            )
            if not physical:
                insert(db, "physical_molds", f, id=ident, asset_id=body.fields.asset_id)
            elif physical["asset_id"] != body.fields.asset_id:
                raise HTTPException(409, "实物归属已登记")
        price = body.price.model_dump(mode="json") if body.price else None
        if "price" not in body.model_fields_set and previous:
            price = previous["prices"]
        vid = insert(
            db,
            "versions",
            f,
            master_id=ident,
            version=values["version"],
            status=body.status,
            fields=body.fields.model_dump(mode="json", exclude_none=True)
            | {"archive_code": body.code},
            prices=price,
            actor=scope.user.id,
            recorded_at=now(),
            effective_from=body.effective_from.astimezone(timezone.utc).isoformat(),
            effective_until=body.effective_until.astimezone(timezone.utc).isoformat()
            if body.effective_until
            else None,
            reason=body.reason,
        )
        for key, target in refs.items():
            insert(
                db,
                "version_links",
                f,
                version_id=vid,
                target_version_id=target,
                role=key,
            )
        return {"id": ident, "version": values["version"], "version_id": vid}

    return command(db, scope, action, body, kind, apply, verify, extras)


def list_masters(db, scope, kind, offset, limit, query="", as_of=None, *, ident=""):
    scope.require("read")
    if kind == "price_rule":
        scope.require("cost_read")
    m, v = T["masters"], T["versions"]
    code = v.c.fields["archive_code"].as_string()
    cols = [
        m.c.id,
        code.label("code"),
        m.c.kind,
        m.c.version,
        m.c.status,
        v.c.id.label("version_id"),
        v.c.fields,
        v.c.effective_from,
        v.c.effective_until,
    ]
    if scope.allows("cost_read"):
        cols.append(v.c.prices)
    current = m.c.version
    if as_of:
        other = v.alias()
        current = (
            sa.select(sa.func.max(other.c.version))
            .where(
                other.c.factory_id == m.c.factory_id,
                other.c.master_id == m.c.id,
                other.c.status.in_(("confirmed", "inactive")),
                other.c.effective_from <= as_of,
            )
            .correlate(m)
            .scalar_subquery()
        )
        cols[3:5] = [v.c.version, v.c.status]
    q = (
        sa.select(*cols)
        .join_from(
            m,
            v,
            (m.c.factory_id == v.c.factory_id)
            & (m.c.id == v.c.master_id)
            & (current == v.c.version),
        )
        .where(m.c.factory_id == scope.factory, m.c.kind == kind)
    )
    if as_of:
        q = q.where(
            v.c.status == "confirmed",
            (v.c.effective_until.is_(None)) | (v.c.effective_until > as_of),
        )
    if ident:
        q = q.where(m.c.id == ident)
    if query:
        q = q.where(code.contains(query, autoescape=True))
    items = [
        dict(row)
        for row in db.execute(
            q.order_by(code, m.c.id).offset(offset).limit(limit)
        ).mappings()
    ]
    for item in items:
        item["fields"] = {
            k: v for k, v in item["fields"].items() if k != "archive_code"
        }
    return items


def history(db, scope, kind, ident, offset, limit):
    scope.require("read")
    if kind == "price_rule":
        scope.require("cost_read")
    if find(db, "masters", scope.factory, ident)["kind"] != kind:
        raise HTTPException(404, "本厂记录不存在")
    t = T["versions"]
    columns = [
        t.c.id,
        t.c.version,
        t.c.status,
        t.c.fields,
        t.c.effective_from,
        t.c.effective_until,
        t.c.recorded_at,
        t.c.actor,
        t.c.reason,
    ]
    if scope.allows("cost_read"):
        columns.append(t.c.prices)
    nxt = t.alias()
    next_start = (
        sa.select(sa.func.min(nxt.c.effective_from))
        .where(
            nxt.c.master_id == t.c.master_id,
            nxt.c.factory_id == t.c.factory_id,
            nxt.c.version > t.c.version,
            nxt.c.status.in_(("confirmed", "inactive")),
        )
        .correlate(t)
        .scalar_subquery()
    )
    query = (
        sa.select(*columns, next_start.label("next_start"))
        .where(t.c.factory_id == scope.factory, t.c.master_id == ident)
        .order_by(t.c.version.desc())
    )
    items = []
    for row in db.execute(query.offset(offset).limit(limit)).mappings():
        item = dict(row)
        bounds = list(filter(None, [item.pop("next_start"), item["effective_until"]]))
        item["effective_until"] = min(bounds) if bounds else None
        items.append(item)
    return items


def append_import_version(db, scope, version, *, fields=None, price=None, reason):
    f = scope.factory
    ident = version["master_id"]
    parent = find(db, "masters", f, ident, lock=True)
    start = now()
    if (
        parent["version"] != version["version"]
        or version["effective_from"] >= start
        or (version["effective_until"] and version["effective_until"] <= start)
    ):
        raise HTTPException(409, "正式主档已有后续版本或已失效")
    number = parent["version"] + 1
    db.execute(
        T["masters"].update().where(eq(T["masters"], f, ident)).values(version=number)
    )
    vid = insert(
        db,
        "versions",
        f,
        master_id=ident,
        version=number,
        status="confirmed",
        fields=fields or version["fields"],
        prices=price if price is not None else version["prices"],
        actor=scope.user.id,
        recorded_at=start,
        effective_from=start,
        effective_until=version["effective_until"],
        reason=reason,
    )
    for role, target in (fields or version["fields"]).get("references", {}).items():
        insert(
            db, "version_links", f, version_id=vid, target_version_id=target, role=role
        )
    return vid
