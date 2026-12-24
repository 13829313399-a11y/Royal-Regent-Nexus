"""Project confirmed PO details onto the registered customer schedule, once."""
from collections import Counter, defaultdict
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from . import buzzbee_schedule as schedule, buzzbee_schedule_excel as excel
from .buzzbee_schedule_space import first_boundary, make_room
from .customer_order_buzzbee import BUZZBEE_SCHEDULE_MAX_MB, packaging_references
from .customer_order_unified import _number, _number_text
from app.models.buzzbee_schedule import BuzzBeeScheduleBook as Book, BuzzBeeScheduleRow as Row, BuzzBeeScheduleEdit as Edit

IDENTIFIERS = ("contract_no", "po_no", "reference_no", "product_no", "split_source")


def key_values(data):
    contract, po, ref, sku, split = (str(data.get(f) or "").strip().casefold() for f in IDENTIFIERS)
    mix = str(data.get("caixing_mix_no") or "").strip().casefold()
    if mix:
        split = excel.digest(["mix",mix,split])
    return contract, po, "" if ref in (po, contract) else ref, sku, split


def historical_key(cells):
    return key_values({f: cells[f]["v"] for f in (*IDENTIFIERS,"caixing_mix_no") if f in cells and cells[f]["t"] not in ("f","protected")})


def sku_family(sku):
    import re
    match = re.fullmatch(r"(\d+)(?:-\d+)?", sku)
    return match[1] if match else sku


def matches(key, other, family_for=sku_family):
    contract, po, reference, sku, split = key
    if not sku or not other[3] or family_for(sku) != family_for(other[3]):
        return False
    if sku != other[3] and family_for(sku) not in (sku, other[3]):
        return False
    if split != other[4]:
        return False
    pairs = ((contract,other[0]), (po,other[1]), (reference,other[2]))
    return any(a and a == b for a,b in pairs) and not any(a and b and a != b for a,b in pairs)


def po_cells(data, columns, sheet, position, buzzbee=True):
    original_type = data.get("order_type")
    values = {**data,
              "market": data.get("customer_name") or data.get("customer_country"),
              "order_type": "正式PO" if buzzbee and original_type in ("正单", "", None) else original_type,
              "agency": data.get("third_party_inspection"),
              "inspection_date": data.get("customer_q") or data.get("line_q") or data.get("inspection_date")}
    if data.get('_huaxing_customer') == 'disney':
        # The ledger keeps its legacy converted HKD facts, but the schedule's
        # HKD column is the independently entered factory price.
        price, qty = _number(data.get('factory_unit_price_hkd')), _number(data.get('quantity'))
        values['unit_price_hkd'] = price
        values['amount_hkd'] = price * qty if price is not None and qty is not None else None
    result = {}
    for column in columns:
        field = column["key"]
        value = values.get(field)
        if buzzbee and sheet == "review" and column["label"] == "彩盒编号":
            value = packaging_references(str(data.get("packaging") or ""), codes_only=True)
        if value is None or value == "":
            continue
        if field in excel.NUMERIC:
            n = _number(value)
            if n is not None:
                result[field] = {"t":"n","v":_number_text(n)}
        elif field in excel.DATES:
            from datetime import date
            text = str(value).strip()
            try:
                result[field] = {"t":"d", "v":date.fromisoformat(text).isoformat()}
            except ValueError:
                result[field] = {"t":"s","v":text}
        else:
            # PO text, including a literal starting with "=", stays text in Excel.
            result[field] = {"t":"s","v":str(value)}
    letters = {c["key"]:c["letter"] + str(position) for c in columns}
    for target, left, op, right in (("carton_count","quantity","/","units_per_carton"),
                                    ("amount_hkd","quantity","*","unit_price_hkd"),
                                    ("amount_usd","quantity","*","unit_price_usd")):
        if target in letters and left in result and right in result and (op != "/" or _number(result[right]["v"])):
            result[target] = {"t":"f","v":"=" + letters[left] + op + letters[right]}
    return result


def intake_source_has_more_history(content, records):
    try:
        _, incoming = excel.parse(content, max_mb=BUZZBEE_SCHEDULE_MAX_MB)
    except HTTPException:
        # The native writer may support a layout the online workbook cannot read.
        return True
    registered = Counter((row.sheet, row.identity) for row in records if row.identity)
    supplied = Counter((row["sheet"], row["identity"]) for row in incoming if row["identity"])
    return bool(supplied - registered)


def sync_confirmed(db, pairs, actor, book_id=schedule.BOOK_ID, native_content=None, *, intake_source=None):
    book = db.get(Book, book_id)
    result = dict(initialized=bool(book), added=0, reused=0, pending=0, warnings=[])
    if not book:
        result["warnings"].append("订单已保存。此客户的在线排期尚未初始化，仍可单独生成 Excel 排期。")
        result["pending"] = len(pairs)
        return result
    lanes_by_name = {spec["label"]: key for key, spec in book.layout.items() if key not in ("order", "review")}
    for _, data in pairs:
        choice = data.get("schedule_item_choice")
        if choice and (choice not in lanes_by_name or
                       (data.get("item_sheet_name") in lanes_by_name and data["item_sheet_name"] != choice)):
            raise HTTPException(409, "ITEM 分类或排期模板已改变，请重新核对预览")
    family_for = sku_family if book_id == schedule.BOOK_ID else str
    records = list(db.scalars(select(Row).where(Row.book_id == book_id)))
    download_from_intake = book_id == schedule.BOOK_ID and intake_source is not None and intake_source_has_more_history(
        intake_source, records)
    if download_from_intake:
        result["warnings"].append("本次上传的 BuzzBee 排期含线上未收录的原有订单，下载以本次上传的 Excel 为底稿。"
                                  "线上独有的订单和修改仍可在「各客排期」中查看。")
    by_sku = defaultdict(list)
    lanes_for_product = defaultdict(set)
    for row in records:
        for identity in dict.fromkeys((historical_key(row.baseline), historical_key(row.cells))):
            if identity[3]:
                by_sku[family_for(identity[3])].append((row, identity))
                if row.sheet not in ("order","review"):
                    lanes_for_product[identity[3]].add(row.sheet)
    # Inspect the whole batch before adopting sparse historical rows. File
    # order must never decide which of two different POs owns an old row.
    contenders = defaultdict(set)
    batch_keys = defaultdict(set)
    overlapping = set()
    for line, data in pairs:
        key = key_values(data)
        if line.status != "active" or not key[3] or not any(key[:3]):
            continue
        family = family_for(key[3])
        for row, identity in by_sku[family]:
            if matches(key, identity, family_for):
                contenders[row.id].add(key)
        for i, value in enumerate(key[:3]):
            if value:
                group = batch_keys[family, i, value]
                for other in group:
                    if key != other and matches(key, other, family_for):
                        overlapping.update((key, other))
                group.add(key)
    contested = {row_id for row_id, keys in contenders.items() if len(keys) > 1}
    jobs = []
    boundaries = {}
    claimed = {}
    for receipt in db.scalars(select(Edit).where(Edit.book_id == book_id, Edit.origin == "po")):
        entry = receipt.details[0]
        for row_id in entry["rows"].values():
            claimed[row_id] = entry["identity"]
    seen = set()
    counts = Counter()
    revision = book.revision + 1
    for line, data in pairs:
        key = key_values(data)
        contract, po, ref, sku, split = key
        label = f"{po or contract or ref or '缺订单号'} / {sku or '缺货号'}"
        def warn(message):
            result["pending"] += 1
            result["warnings"].append(f"{label}：{message}")
        if line.status != "active" or not sku or not any(key[:3]):
            warn("请核对订单状态、订单号和货号后再同步排期。")
            continue
        token_key = [line.id] if book_id.endswith("/edu") else key
        token = excel.digest(["confirmed-po", *key] if book_id == schedule.BOOK_ID else [book_id, "confirmed-po", *token_key])
        if token in seen:
            continue
        seen.add(token)
        # The receipt survives an online edit to the product/PO number and
        # subsequent source variants. It records the physical row IDs adopted.
        receipt = db.get(Edit, token)
        if receipt and receipt.details[0].get("complete"):
            registered = receipt.details[0]["rows"]
            if receipt.details[0].get("native_output_required"):
                result["native_output_required"] = True
            requested_lane = lanes_by_name.get(data.get("schedule_item_choice") or data.get("item_sheet_name"))
            if requested_lane and requested_lane not in registered:
                warn("该 PO 已登记在其他 ITEM 分类，请核对后再处理。")
            else:
                result["reused"] += len(registered)
            continue
        if data.get("caixing_mix_no") and any(not other[4] and matches((*key[:4], ""),other,str) and row.id not in claimed
                                                  for row,other in by_sku[sku]):
            warn("排期中同单货号缺少 MIX 编号，无法区分明细，请核对后重试。")
            continue
        if book_id == 'huaxing/edu' and (contract or po):
            from .customer_order_huaxing_unified import edu_identity
            order = edu_identity(contract, po, sku)
            if any(edu_identity(old[0], old[1], old[3]) == order and not matches(key, old, str)
                   for _, old in by_sku[sku]):
                warn('各客排期已有同合同、PO和完整货号的记录，内部编号或原始 PO 写法不同，已保留原行，未重复写入或扣料。')
                continue
        hits = list({r.id:(r, identity) for r,identity in by_sku[family_for(sku)] if matches(key, identity, family_for)}.values())
        candidates = [r for r,_ in hits]
        if key in overlapping or any(r.id in contested for r in candidates):
            warn("同一批的多个明细可能对应同一排期行，请核对完整订单号和货号。")
            continue
        identities = [key, *(identity for _,identity in hits), *(claimed[r.id] for r in candidates if r.id in claimed)]
        if (any(len({k[i] for k in identities if k[i]}) > 1 for i in (0,1,2,4))
                or len({k[3] for k in identities if k[3] != family_for(sku)}) > 1):
            warn("历史行的订单号、货号版本或拆单来源互相矛盾，请核对后重试。")
            continue
        existing = {row.sheet:row for row in candidates}
        if receipt:
            for sheet, row_id in receipt.details[0]["rows"].items():
                existing[sheet] = db.get(Row, row_id)
        lanes = set(existing) - {"order","review"}
        lane = lanes_by_name.get(data.get("schedule_item_choice") or data.get("item_sheet_name"))
        if not lane and len(lanes_by_name) == 1:
            lane = next(iter(lanes_by_name.values()))
        if not lane and len(lanes or lanes_for_product[sku]) == 1:
            lane = next(iter(lanes or lanes_for_product[sku]))
        links = {row.link for row in existing.values() if row.link}
        if (len(candidates) != len({r.sheet for r in candidates}) or len(links) > 1
                or len(lanes) > 1 or lanes and lane and lane not in lanes):
            warn("线上已有多条候选或 ITEM 分类冲突，已保留原行，请核对后重试。")
            continue
        # Do not adopt one member of a group that belongs to a different PO.
        if links and any(r.link in links and r not in existing.values() for r in records):
            warn("已有跨表关联与本次 PO 身份不一致，请核对后重试。")
            continue
        for sheet in existing:
            if sheet not in boundaries:
                spec = book.layout[sheet]
                boundaries[sheet] = (spec["po_boundary"] + spec["po_count"] if "po_boundary" in spec
                                     else first_boundary(sheet, records, spec))
        if any(row.position >= boundaries[sheet] for sheet,row in existing.items()):
            warn("排期已有同单历史分区记录，请核对取消或走货状态；已保留原行。")
            continue
        online = {}
        for row in existing.values():
            for field in excel.SHARED:
                if row.changes.get(field) == "online":
                    online.setdefault(field, []).append(row.cells[field])
        if any(any(not schedule.same(v, values[0]) for v in values) for values in online.values()):
            warn("已在线维护的共享字段在现有工作表中不一致，请先核对。")
            continue
        if not lane and not data.get("_native_mix_heading"):
            warn("接单表和正单评审表已登记。请在预览的 ITEM 分类提醒中补录类别后再次确认。")
        targets = [s for s in ("order", "review", lane) if s in book.layout]
        if "order" not in targets or "review" not in targets:
            warn("上传排期缺少接单表或正单评审表，补齐模板后可再次确认。")
        missing = [sheet for sheet in targets if sheet not in existing]
        counts.update(missing)
        for row in existing.values():
            claimed[row.id] = key
        jobs.append((data, key, token, receipt, existing, missing, next(iter(links), token), lane, line.id, online))
    if not jobs:
        if download_from_intake:
            result["native_output_required"] = True
        return result
    # A projected MIX title belongs above the children in each of their ITEM sheets.
    # Use resolved child jobs so ambiguous details never assign a heading by guesswork.
    if any(job[0].get("_native_mix_heading") for job in jobs):
        def mix_group(data):
            return (data.get("po_no"), data.get("reference_no"), data.get("caixing_mix_no"))
        child_lanes = defaultdict(set)
        for data, _, _, _, _, _, _, lane, _, _ in jobs:
            if lane and data.get("caixing_mix_no") and not data.get("_native_mix_heading"):
                child_lanes[mix_group(data)].add(lane)
        for data, _, _, _, existing, missing, _, _, _, _ in jobs:
            if data.get("_native_mix_heading") and child_lanes[mix_group(data)]:
                desired = child_lanes[mix_group(data)]
                for sheet in list(missing):
                    if sheet not in ("order", "review") and sheet not in desired:
                        missing.remove(sheet)
                        counts[sheet] -= 1
                for sheet in book.layout:
                    if sheet in desired and sheet not in existing and sheet not in missing:
                        missing.append(sheet)
                        counts[sheet] += 1
    native = None
    if counts and native_content and book_id != schedule.BOOK_ID:
        from .customer_schedule_native import ConfirmedWorkbook
        try:
            native = ConfirmedWorkbook(excel.parse(native_content), book.layout)
        except HTTPException:
            result["native_output_required"] = True
    if book_id == 'huaxing/edu' and native_content:
        from .customer_order_edu import sync_mo_balances
        new_lines = {line_id for _, _, _, receipt, existing, missing, _, lane, line_id, _ in jobs
                     if not receipt and not existing and lane and lane in missing}
        result['warnings'].extend(sync_mo_balances(book, records, pairs, new_lines, revision))
    positions = make_room(db, book, records, counts, revision) if counts else {}
    for data, key, token, receipt, existing, missing, link, lane, line_id, online in jobs:
        result["reused"] += len(existing)
        for row in existing.values():
            row.link = link
        destinations = {s:r.position for s,r in existing.items()}
        for sheet in missing:
            destinations[sheet] = positions[sheet]
            positions[sheet] += 1
        origins = native.matching(key) if native else {}
        for sheet in missing:
            position = destinations[sheet]
            cells = po_cells(data, book.layout[sheet]["columns"], sheet, position, book_id == schedule.BOOK_ID)
            if native and not native.copy_cells(sheet, origins, destinations, cells):
                result["native_output_required"] = True
            if data.get("_native_mix_heading"):
                for field in excel.NUMERIC:
                    cells.pop(field,None)
            row = Row(book_id=book.id, id=uuid4().hex, sheet=sheet, position=position, link=link,
                      identity=excel.key_for(cells), cells=cells, baseline=cells,
                      versions={c["key"]:revision for c in book.layout[sheet]["columns"]}, changes={k:"po" for k in cells})
            allowed = {c["key"] for c in book.layout[sheet]["columns"]}
            for field, values in online.items():
                if field in allowed and values[0]["t"] != "f":
                    schedule.write_cell(row, field, values[0], revision, "online")
            db.add(row)
            existing[sheet] = row
            result["added"] += 1
        details = [dict(line_id=line_id, native_output_required=bool(result.get("native_output_required")), identity=list(key), rows={k:r.id for k,r in existing.items()}, complete=bool(lane and "order" in existing and "review" in existing))]
        if receipt and receipt.details == details:
            continue
        book.revision = revision
        if receipt:
            receipt.details = details
            schedule.audit(db, book, "po", actor, details)
        else:
            schedule.audit(db, book, "po", actor, details, token)
    if result.get("native_output_required"):
        result["warnings"].append("部分客户专用公式或字段需在原模板中核对，生成并下载将使用本次客户原版排期。")
    if download_from_intake:
        result["native_output_required"] = True
    db.flush()
    return result
