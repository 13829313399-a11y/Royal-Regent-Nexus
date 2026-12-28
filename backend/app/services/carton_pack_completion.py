"""Packaging completion across the four carton sites. No schema or stock changes.

Draft intent is immutable audit evidence. Only first formal supplier confirmation
may apply it, in the existing factory transaction. History scanning is read-back,
not permission to enroll a second variant for an explicit one-time order.
"""
from app.services.carton_sites import CARTON_SITES
import json
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from fastapi import HTTPException
from sqlalchemy import select
from app.models.carton_master import CartonMasterRecord
from app.models.carton_procurement import CartonAuditEvent
from app.services import carton_master as master

FACTORIES = CARTON_SITES
OUTER = {"外箱", "普通箱", "半翼箱"}
FIELDS = ("packaging_type", "paper_quality", "specification", "dimension_unit", "unit", "usage_quantity",
          "quantity_rule", "net_weight_kg", "gross_weight_kg")

def enabled(factory):
    return factory in FACTORIES

def number(value):
    try:
        d = Decimal(str(value))
        return d if d.is_finite() and d > 0 else None
    except (InvalidOperation, TypeError, ValueError):
        return None

def reusable_lines(lines, *, with_process_notes=False):
    from app.services.carton_master_import import configuration_lines
    return configuration_lines(lines, with_process_notes=with_process_notes)

def pack_key(lines):
    return master.digest(reusable_lines(lines))

def outer_count(lines):
    getter = lambda row, field: row.get(field) if isinstance(row, dict) else getattr(row, field, None)
    boxes = [row for row in lines if getter(row, "packaging_type") in OUTER]
    if len(boxes) != 1:
        return None
    from app.services.carton_quantity import rule as paper_rule
    rule = paper_rule(boxes[0])
    return number(getter(boxes[0], "usage_quantity")) if not rule or rule.mode == "PACKING" else None

def candidates(db, factory, item, count):
    if count is None:
        return []
    return [row for row in db.scalars(select(CartonMasterRecord).where(
        CartonMasterRecord.factory_id == factory, CartonMasterRecord.kind == "CONFIG",
        CartonMasterRecord.code == item, CartonMasterRecord.status == "ACTIVE"))
        if outer_count(json.loads(row.data_json).get("lines", [])) == count]

def _rows(db, factory, item):
    return list(db.scalars(select(CartonMasterRecord).where(CartonMasterRecord.factory_id == factory,
                CartonMasterRecord.kind == "CONFIG", CartonMasterRecord.code == item)))

def needs_completion(row):
    data = json.loads(row.data_json)
    if not data.get("product_name", "").strip():
        return True
    return any(not l.get("paper_quality") or not l.get("specification") or not l.get("dimension_unit")
               for l in data.get("lines", []))

def _reusable_data(product, lines):
    # Canonical quantity rules strip per-order manual overrides; no price, note, PO or contract.
    return {"product_name": product or "", "lines": reusable_lines(lines)}

def _raw_line_signature(line):
    normalized = {k: line.get(k) for k in FIELDS}
    # Missing numeric settings and explicit zero weight remain different.
    return normalized

def _order_box_specification(paper):
    # Mirror only the system's existing conversion on new orders. Never
    # flatten scored cards, change units or infer that a box is an outer.
    from app.services.carton_material_identity import is_carton_parent, normalize_order_specification
    spec, kind = paper.get("specification") or "", paper.get("packaging_type") or ""
    if not is_carton_parent(kind, spec):
        return spec
    return normalize_order_specification(spec, kind, require_box_height=False)


def _matches_selected_papers(old, submitted):
    if _same_paper(old, submitted):
        return True
    source = [{**line, "specification": _order_box_specification(line)} for line in old.get("lines", [])]
    return _same_paper({"lines": source}, submitted)


def merge_completion(old, submitted):
    """Only add missing data or new paper slots, never overwrite a nonempty value.
    Match old positions uniquely to new positions; linked child references must retain the same parent.
    """
    # Normalize paper and its saved note together. Removing redundant PACKING
    # markers can change the sort order relative to the raw master.
    previous = reusable_lines(old.get("lines", []), with_process_notes=True)
    current = deepcopy(submitted["lines"])
    def compatible(a, b):
        for field in FIELDS:
            x, y = a.get(field), b.get(field)
            if field == "quantity_rule":
                ax, bx = x or {}, y or {}
                if ax.get("mode", "PACKING") != bx.get("mode", "PACKING"):
                    return False
                if ax.get("mode") == "PER_CARTON" and ax.get("per_carton_quantity") != bx.get("per_carton_quantity"):
                    return False
            elif x not in (None, "") and x != y:
                if field == "specification" and _order_box_specification(a) == y:
                    continue
                return False
        return True
    used, mapping = set(), {}
    for i, line in enumerate(previous):
        matches = [j for j, new in enumerate(current) if j not in used and compatible(line, new)]
        if len(matches) != 1:
            raise HTTPException(409, "原包装纸品存在非空资料冲突或对应不唯一；不能补全覆盖，请另存或仅本次使用")
        j = matches[0]; used.add(j); mapping[i+1] = j+1
    for i, line in enumerate(previous, 1):
        rule = line.get("quantity_rule") or {}
        if rule.get("mode") == "PER_CARTON":
            target = current[mapping[i]-1].get("quantity_rule") or {}
            if mapping.get(rule["carton_line_no"]) != target.get("carton_line_no"):
                raise HTTPException(409, "原包装配卡所对应的纸箱已变化，不能补全覆盖")
    result = deepcopy(old)
    old_name = old.get("product_name") or ""
    new_name = submitted.get("product_name") or ""
    if old_name and new_name and old_name != new_name:
        raise HTTPException(409, "原包装已有不同品名；请核对后另存或仅本次使用，不能覆盖原品名")
    result["product_name"] = old_name or new_name
    # Preserve original reusable process notes through the identified paper slots.
    for i, j in mapping.items():
        source = previous[i - 1]
        if source.get("specification"):
            current[j - 1]["specification"] = source["specification"]
        if "process_note" in source:
            current[j - 1]["process_note"] = source["process_note"]
    result["lines"] = current
    return result

def _same_paper(a,b):
    return pack_key(a.get("lines", [])) == pack_key(b.get("lines", []))

def _pack_description(item, submitted):
    lines = submitted["lines"]
    outer = next((line for line in lines if line.get("packaging_type") in OUTER), None)
    parts = [f"货号 {item}"]
    if outer:
        parts.append(" ".join(filter(None, [outer["packaging_type"], outer.get("paper_quality"),
                                            outer.get("specification"), outer.get("dimension_unit")])))
        if outer.get("usage_quantity"):
            parts.append(f"装数 {outer['usage_quantity']}")
    parts.append(f"共 {len(lines)} 项纸品")
    return "，".join(parts)


class DuplicatePackaging(HTTPException):
    """Keep the matching record ID private. Only the current bulk request can name a peer."""

    def __init__(self, record, item, submitted, action):
        self.record_id = record.id
        self.action = "另存新包装" if action == "NEW" else "补全原包装"
        self.description = _pack_description(item, submitted)
        suggestion = ("请核对并选用已有包装" if record.status == "ACTIVE"
                      else "相同档案已停用，请先联系基础资料维护人员核对")
        super().__init__(409, f"「{self.action}」失败。本厂相同纸品包装已存在，不能重复建立。"
                         f"{self.description}。{suggestion}。无需建档时可选「仅本次使用」。")

    def batch_detail(self, order_no, saved):
        peer = saved.get(self.record_id)
        if not peer:
            return f"本批未确认。订单 {order_no} {self.detail}"
        peer_no, peer_action = peer
        if peer_action == self.action == "另存新包装":
            return (f"本批未确认。订单 {peer_no} 与 {order_no} 均选了「另存新包装」。"
                    f"{self.description}。纸品相同，但包装资料不一致，请核对两单品名。"
                    "无需建档的订单可选「仅本次使用」。")
        return (f"本批未确认。订单 {peer_no}（{peer_action}）与 {order_no}（{self.action}）"
                f"要保存相同包装。{self.description}。请核对两单，只保留一单保存包装，"
                "其余单无需建档时可选「仅本次使用」，或分开确认后复用已存包装。")


def _required_packing(schedule, lines, *, selected=False, config_id=None, saved=False):
    from app.services.carton_schedule_quantity_matching import packing, order_packing
    from app.services.carton_quantity import field
    if not schedule:
        return
    expected = packing(schedule.get("carton_rule"))
    if expected is None:
        if config_id:
            raise HTTPException(422, "排期缺有效装箱数，不能选择包装资料")
        return
    # An explicit inner/outer rule is binding even if the client omitted the
    # packaging action. Preserve unconfigured, outer-only legacy purchases.
    if not selected and not expected[0]:
        return
    if order_packing({"lines": reusable_lines(lines)}) != expected:
        raise HTTPException(422, "订单必需内外箱及装数与排期不一致，请核对原行")
    if saved and any(field(line, "packaging_type") in OUTER | {"内箱"}
                     and not number(field(line, "required_quantity")) for line in lines):
        raise HTTPException(422, "排期要求的内外箱需求数量必须大于零，请修改后再确认")


def linked_schedule(read, order_id):
    """Only an explicit purchase link can impose the schedule's mandatory boxes."""
    from app.services.carton_schedule_order_actions import _schedule_event_source
    from app.services.carton_schedule_summary import for_read
    from app.services.carton_schedule_quantity_matching import packing

    links = read.decisions.purchase_sources.get(order_id, ())
    if not links:
        return None
    if len(links) != 1:
        raise HTTPException(409, "订单对应多条排期来源，请先核对原单")
    entity, detail = links[0]
    key, original, operation = _schedule_event_source(read.db, read.factory, entity, detail, read.source_indexes)
    if not original or key != operation:
        raise HTTPException(409, "原排期来源不明确，请先核对原单")
    current = for_read(read).good.get(key)
    row = current.row if current and current.row.get("schedule_section") == "PENDING" else original
    # Never silently discard a proven requirement when a later row is incomplete.
    if packing(row.get("carton_rule")) is None:
        row = original
    return row


def check_before_issue(read, order_ids):
    if not enabled(read.factory):
        return
    from collections import defaultdict
    from app.models.carton_procurement import CartonOrderLine

    linked = order_ids.intersection(read.decisions.purchase_sources)
    if not linked:
        return
    by_order = defaultdict(list)
    for line in read.db.scalars(select(CartonOrderLine).where(
            CartonOrderLine.factory_id == read.factory, CartonOrderLine.order_id.in_(linked)).order_by(CartonOrderLine.order_id, CartonOrderLine.line_no)):
        by_order[line.order_id].append(line)
    for identifier in linked:
        _required_packing(linked_schedule(read, identifier), by_order[identifier], saved=True)


def intent(db, user, factory, item, product, lines, config_id, revision, requested, schedule=None, *, batch_new=None):
    if not enabled(factory):
        if requested: raise HTTPException(422, "当前厂区尚未启用包装资料补全")
        return None
    submitted = _reusable_data(product, lines)
    count = outer_count(submitted["lines"])
    _required_packing(schedule, lines, selected=bool(config_id or requested), config_id=config_id)
    row = db.get(CartonMasterRecord, config_id) if config_id else None
    if config_id and (not row or row.factory_id != factory or row.kind != "CONFIG" or row.code != item):
        raise HTTPException(422, "包装资料与本厂完整货号不一致")
    if row:
        if row.status != "ACTIVE" or row.revision != revision:
            raise HTTPException(409, "原包装已变化或停用，请刷新后核对")
        old = json.loads(row.data_json)
        if count is None or outer_count(old.get("lines", [])) != count:
            raise HTTPException(422, "原包装装数与本次外箱装数不一致，请重新选择")
        same_papers = _matches_selected_papers(old, submitted)
        same = same_papers and (bool(old.get("product_name")) or not product)
        if not requested and not same:
            raise HTTPException(422, "本次有包装资料变化，请选择补全原包装、另存新包装或仅本次使用")
        action = requested or "REUSE"
        if action == "REUSE" and not same:
            raise HTTPException(422, "本次包装资料已变化，请明确处理方式")
        if action == "COMPLETE":
            if same: action="REUSE"
            else: merge_completion(old, submitted)
        if action == "NEW" and same_papers:
            raise HTTPException(409, "纸品配置没有实质不同，不重复另存")
    else:
        action = requested or "ONCE"
        if action in {"REUSE","COMPLETE"}:
            raise HTTPException(422, "补全或复用须明确选择原包装及版本")
    decision = {"action": action, "config_id": config_id, "revision": revision, "item_no": item,
                "configuration": submitted}
    if action in {"NEW", "COMPLETE"}:
        master.require_manage(db, user, factory)
        for other in _rows(db, factory, item):
            if other.id == config_id or not _same_paper(json.loads(other.data_json), submitted):
                continue
            # Only records created by NEW during this locked bulk submission qualify.
            # Compare the complete reusable data, including the product name.
            peer = batch_new.get(other.id) if batch_new is not None else None
            if (action == "NEW" and peer and other.status == "ACTIVE"
                    and peer["submitted"] == submitted and peer["revision"] == other.revision
                    and peer["data_json"] == other.data_json and "shared_new_id" not in decision):
                decision["shared_new_id"] = other.id
                continue
            raise DuplicatePackaging(other, item, submitted, action)
        if action == "NEW" and count is None:
            raise HTTPException(422, "新包装须有唯一有效外箱装数")
    return decision

def record_intent(db, user, order, decision):
    if decision is None:return
    from app.services.carton_procurement import _audit
    _audit(db,user,order.factory_id,"PACKAGING_INTENT","carton_order",order.id,decision)

def latest_intent(db, order):
    row=db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id==order.factory_id,
       CartonAuditEvent.entity_id==order.id,CartonAuditEvent.entity_type=="carton_order",
       CartonAuditEvent.event_type=="PACKAGING_INTENT").order_by(CartonAuditEvent.sequence.desc()).limit(1))
    return json.loads(row.detail_json) if row else None

def confirm(db,user,order,lines,*,batch_completions=None,batch_new=None):
    if not enabled(order.factory_id) or order.order_kind!="REGULAR":return
    decision=latest_intent(db,order)
    if not decision:return # pre-upgrade orders retain their existing history path
    from app.services.carton_procurement import _audit, now_text
    from app.schemas.carton_master import MasterSave
    factory=order.factory_id
    submitted=_reusable_data(order.product_name,lines)
    if submitted != decision["configuration"] or order.item_no != decision["item_no"]:
        raise HTTPException(409,"订单包装与原核对内容不同，请修改订单并重新选择处理方式")
    action=decision["action"]
    # Only the caller's current bulk transaction can carry an already-applied
    # completion. No database audit or prior request can authorize a stale draft.
    row=db.get(CartonMasterRecord,decision["config_id"]) if decision["config_id"] else None
    key=(factory,decision["config_id"],decision["revision"])
    shared=False
    shared_new_id = None
    saved = None
    if row and row.revision != decision["revision"]:
        entry=batch_completions.get(key) if batch_completions is not None else None
        if (action!="COMPLETE" or entry is None or row.factory_id!=factory
                or row.kind!="CONFIG" or row.code!=order.item_no or row.status!="ACTIVE"
                or entry["submitted"]!=submitted or entry["revision"]!=row.revision
                or entry["data_json"]!=row.data_json):
            if entry and action == "COMPLETE" and row.factory_id == factory and row.code == order.item_no:
                raise HTTPException(409, f"本批未确认。订单 {entry['order_no']} 与 {order.order_no} "
                                    f"补全同一原包装的资料不同。{_pack_description(order.item_no, submitted)}。"
                                    "请核对品名和纸品规格，确需保留差异时分别选择包装或仅本次使用。")
            raise HTTPException(409,"原包装资料已变化，请重新核对后再确认下单")
        # Each member must independently retain the same permission, identity
        # and duplicate constraints; intent on the new revision may be REUSE.
        master.require_manage(db,user,factory)
        intent(db,user,factory,order.item_no,order.product_name,lines,row.id,row.revision,"COMPLETE")
        for other in _rows(db,factory,order.item_no):
            if other.id!=row.id and _same_paper(json.loads(other.data_json), submitted):
                raise DuplicatePackaging(other, order.item_no, submitted, action)
        shared=True
    else:
        checked = intent(db, user, factory, order.item_no, order.product_name, lines, decision["config_id"],
                         decision["revision"], action, batch_new=batch_new)
        shared_new_id = checked.get("shared_new_id")
    if action=="COMPLETE" and not shared:
        old=json.loads(row.data_json)
        data=merge_completion(old,submitted)
        if data!=old:
            saved = row.id, "补全原包装"
            row.data_json=master.encoded(data);row.revision+=1;row.maintained=1;row.updated_at=now_text()
            _audit(db,user,factory,"MASTER_DATA_SAVED","carton_master",row.id,{"reason":"首次下单补全","before":old,"after":data,"order_id":order.id})
            if batch_completions is not None:
                batch_completions[key]={"submitted":deepcopy(submitted),"revision":row.revision,
                                        "data_json":row.data_json,"order_no":order.order_no}
    elif shared_new_id:
        row = db.get(CartonMasterRecord, shared_new_id)
    elif action=="NEW":
        # Save record only in the formal transaction, with normal master permissions.
        data=MasterSave(factory_id=factory,kind="CONFIG",code=order.item_no,data=submitted,
                        reason="正式下单另存包装")
        out=master.save_record(db,user,data,commit=False)
        row=db.get(CartonMasterRecord,out["id"])
        saved = row.id, "另存新包装"
        if batch_new is not None:
            batch_new[row.id] = {"submitted": submitted, "revision": row.revision, "data_json": row.data_json,
                                 "order_no": order.order_no}
    if row and action!="ONCE":
        order.master_config_id=row.id;order.master_config_revision=row.revision
    _audit(db,user,factory,"PACKAGING_APPLIED","carton_order",order.id,
           {"action":action,"original_config_id":decision["config_id"],"original_revision":decision["revision"],
            "record_id":row.id if row and action!="ONCE" else "", "record_revision":row.revision if row and action!="ONCE" else 0,
            "same_batch_completion":shared,
            **({"shared_new_from_order": batch_new[shared_new_id]["order_no"]} if shared_new_id else {})})
    db.flush()
    return saved
