"""Project confirmed Huaxing BuzzBee PO details onto the editable schedule, once."""
from collections import Counter, defaultdict
from uuid import uuid4

from sqlalchemy import select

from . import buzzbee_schedule as schedule, buzzbee_schedule_excel as excel
from .buzzbee_schedule_space import first_boundary, make_room
from .customer_order_buzzbee import packaging_references
from .customer_order_unified import _number, _number_text
from app.models.buzzbee_schedule import BuzzBeeScheduleBook as Book, BuzzBeeScheduleRow as Row, BuzzBeeScheduleEdit as Edit

LANES = {name: sheet for sheet, name in excel.SHEETS.items() if sheet not in ("order", "review")}
IDENTIFIERS = ("contract_no", "po_no", "reference_no", "product_no", "split_source")


def key_values(data):
    contract, po, ref, sku, split = (str(data.get(f) or "").strip().casefold() for f in IDENTIFIERS)
    return contract, po, "" if ref in (po, contract) else ref, sku, split


def historical_key(cells):
    return key_values({f: cells[f]["v"] for f in IDENTIFIERS if f in cells and cells[f]["t"] not in ("f","protected")})


def sku_family(sku):
    import re
    match = re.fullmatch(r"(\d+)(?:-\d+)?", sku)
    return match[1] if match else sku


def matches(key, other):
    contract, po, reference, sku, split = key
    if not sku or not other[3] or sku_family(sku) != sku_family(other[3]):
        return False
    if sku != other[3] and sku_family(sku) not in (sku, other[3]):
        return False
    if split != other[4]:
        return False
    pairs = ((contract,other[0]), (po,other[1]), (reference,other[2]))
    return any(a and a == b for a,b in pairs) and not any(a and b and a != b for a,b in pairs)


def po_cells(data, columns, sheet, position):
    original_type = data.get("order_type")
    values = {**data,
              "market": data.get("customer_name") or data.get("customer_country"),
              "order_type": "正式PO" if original_type in ("正单", "", None) else original_type,
              "agency": data.get("third_party_inspection"),
              "inspection_date": data.get("customer_q") or data.get("line_q") or data.get("inspection_date")}
    result = {}
    for column in columns:
        field = column["key"]
        value = values.get(field)
        if sheet == "review" and column["label"] == "彩盒编号":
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


def sync_confirmed(db, pairs, actor):
    book = db.get(Book, schedule.BOOK_ID)
    result = dict(initialized=bool(book), added=0, reused=0, pending=0, warnings=[])
    if not book:
        result["warnings"].append("订单已保存。请先初始化华兴 BuzzBee 各客排期，再确认同一 PO 即可补入。")
        result["pending"] = len(pairs)
        return result
    records = list(db.scalars(select(Row)))
    by_sku = defaultdict(list)
    lanes_for_product = defaultdict(set)
    for row in records:
        for identity in dict.fromkeys((historical_key(row.baseline), historical_key(row.cells))):
            if identity[3]:
                by_sku[sku_family(identity[3])].append((row, identity))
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
        family = sku_family(key[3])
        for row, identity in by_sku[family]:
            if matches(key, identity):
                contenders[row.id].add(key)
        for i, value in enumerate(key[:3]):
            if value:
                group = batch_keys[family, i, value]
                for other in group:
                    if key != other and matches(key, other):
                        overlapping.update((key, other))
                group.add(key)
    contested = {row_id for row_id, keys in contenders.items() if len(keys) > 1}
    jobs = []
    boundaries = {}
    claimed = {}
    for receipt in db.scalars(select(Edit).where(Edit.origin == "po")):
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
        token = excel.digest(["confirmed-po", *key])
        if token in seen:
            continue
        seen.add(token)
        # The receipt survives an online edit to the product/PO number and
        # subsequent source variants. It records the physical row IDs adopted.
        receipt = db.get(Edit, token)
        if receipt and receipt.details[0].get("complete"):
            registered = receipt.details[0]["rows"]
            requested_lane = LANES.get(data.get("item_sheet_name"))
            if requested_lane and requested_lane not in registered:
                warn("该 PO 已登记在其他 ITEM 分类，请核对后再处理。")
            else:
                result["reused"] += len(registered)
            continue
        hits = list({r.id:(r, identity) for r,identity in by_sku[sku_family(sku)] if matches(key, identity)}.values())
        candidates = [r for r,_ in hits]
        if key in overlapping or any(r.id in contested for r in candidates):
            warn("同一批的多个明细可能对应同一排期行，请核对完整订单号和货号。")
            continue
        identities = [key, *(identity for _,identity in hits), *(claimed[r.id] for r in candidates if r.id in claimed)]
        if (any(len({k[i] for k in identities if k[i]}) > 1 for i in (0,1,2,4))
                or len({k[3] for k in identities if k[3] != sku_family(sku)}) > 1):
            warn("历史行的订单号、货号版本或拆单来源互相矛盾，请核对后重试。")
            continue
        existing = {row.sheet:row for row in candidates}
        if receipt:
            for sheet, row_id in receipt.details[0]["rows"].items():
                existing[sheet] = db.get(Row, row_id)
        lanes = set(existing) - {"order","review"}
        lane = LANES.get(data.get("item_sheet_name"))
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
        if not lane:
            warn("接单表和正单评审表已登记。请在预览的 ITEM 分类提醒中补录类别后再次确认。")
        targets = ["order", "review"] + ([lane] if lane else [])
        missing = [sheet for sheet in targets if sheet not in existing]
        counts.update(missing)
        for row in existing.values():
            claimed[row.id] = key
        jobs.append((data, key, token, receipt, existing, missing, next(iter(links), token), lane, line.id, online))
    if not jobs:
        return result
    positions = make_room(db, book, records, counts, revision) if counts else {}
    for data, key, token, receipt, existing, missing, link, lane, line_id, online in jobs:
        result["reused"] += len(existing)
        for row in existing.values():
            row.link = link
        for sheet in missing:
            position = positions[sheet]
            positions[sheet] += 1
            cells = po_cells(data, book.layout[sheet]["columns"], sheet, position)
            row = Row(id=uuid4().hex, sheet=sheet, position=position, link=link,
                      identity=excel.key_for(cells), cells=cells, baseline=cells,
                      versions={k:revision for k in cells}, changes={k:"po" for k in cells})
            allowed = {c["key"] for c in book.layout[sheet]["columns"]}
            for field, values in online.items():
                if field in allowed and values[0]["t"] != "f":
                    schedule.write_cell(row, field, values[0], revision, "online")
            db.add(row)
            existing[sheet] = row
            result["added"] += 1
        details = [dict(line_id=line_id, identity=list(key), rows={k:r.id for k,r in existing.items()}, complete=bool(lane))]
        if receipt and receipt.details == details:
            continue
        book.revision = revision
        if receipt:
            receipt.details = details
            schedule.audit(db, book, "po", actor, details)
        else:
            schedule.audit(db, book, "po", actor, details, token)
    db.flush()
    return result
