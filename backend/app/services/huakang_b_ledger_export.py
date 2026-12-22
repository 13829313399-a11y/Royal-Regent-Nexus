"""Read-only, factory-scoped ledger download using the Huakang B unified layout."""
from datetime import date

from fastapi import HTTPException
from sqlalchemy import and_, false, func, inspect, literal, select

from app.models.carton_procurement import CartonImportBatch as Batch
from app.models.customer_order_ledger import OrderLedgerLine as Line
from app.models.huakang_b_jp import JPExport
from app.services import customer_order_queries as queries
from app.services.carton_procurement_imports import B_SCHEDULE_SCAN_ROWS, _number
from app.services.carton_schedule_tracking import normalized
from app.services.huakang_b_heyuan_export import SHIPPED, render_heyuan
from app.services.huakang_b_jp import ledger as jp
from app.services.huakang_b_justplay import Detail, ITEM, MAIN, SECTIONS

TRACE = ("订单编号", "合同", "客PO", "客名", "货号", "子货号", "接单类型", "数量", "已走货", "未走货",
         "货价(HK$)", "金额(HK$)", "截数期", "台账版本", "长货号", "跟单员", "走货状态", "排期状态")


def _missing_so(db, lines, verified):
    """A fallback reference is useful for search, but it is not an order number."""
    ambiguous = {}
    for line in lines.values():
        data = line.data
        # Native JP reports require a real order number. For converted JP rows
        # the exact row proof has already been checked by the enquiry projection.
        if data.get("item_sheet_name") == MAIN or line.id in verified:
            continue
        if normalized(line.reference_no) in {normalized(data.get(k)) for k in ("po_no", "contract_no")}:
            digest = (data.get("import_controls") or {}).get("huakang_b_archive")
            key = digest, line.customer_code, data.get("item_sheet_name"), data.get("id")
            ambiguous.setdefault(key, []).append(line)
    missing = {line.id for group in ambiguous.values() for line in group}
    digests = {key[0] for key in ambiguous if key[0]}
    if not digests or not inspect(db.connection()).has_table(Batch.__tablename__):
        return missing
    # Multi-customer ITEM files share a digest. Verify the customer slice,
    # physical row, complete child and SO before accepting a coincident value.
    batches = select(Batch.source_sha256, Batch.parse_summary_json).where(
        Batch.factory_id == jp.FACTORY, Batch.import_type == "WEEKLY_SCHEDULE",
        Batch.status != "REJECTED", Batch.source_sha256.in_(digests))
    for digest, raw in db.execute(batches.execution_options(yield_per=1)):
        for row in jp._report_rows(raw):
            if row.get("schedule_section") != "PENDING" or row.get("order_type") != "正单":
                continue
            key = (digest, row.get("schedule_customer_code"), row.get("source_sheet"), f"ITEM-{row.get('source_row')}")
            for line in ambiguous.get(key, ()):
                if jp._reference(row) == line.reference_no and normalized(row.get("item_no")) == normalized(line.product_no):
                    missing.discard(line.id)
    return missing


def _schedule_index(db, receipts, lines, verified):
    """Supplement a saved order only from its own account's latest confirmed JP report.

    Historical sections can annotate existing orders. They never add ledger lines.
    """
    if not lines or receipts is None or not inspect(db.connection()).has_table(Batch.__tablename__):
        return {}
    r = receipts.c
    codes = {line.customer_code for line in lines.values()}
    proofs = set(db.execute(select(r.customer, r.digest).where(r.customer.in_(codes)).distinct()))
    latest = select(r.customer, r.batch_id, func.row_number().over(
        partition_by=r.customer, order_by=(r.day.desc(), Batch.created_at.desc(), r.sequence.desc())
    ).label("position")).join_from(receipts, Batch, and_(
        Batch.id == r.batch_id, Batch.source_sha256 == r.digest
    )).where(r.customer.in_(codes), Batch.factory_id == jp.FACTORY, Batch.import_type == "WEEKLY_SCHEDULE",
             Batch.status != "REJECTED").subquery()
    wanted = {}
    for line in lines.values():
        digest = (line.data.get("import_controls") or {}).get("huakang_b_archive")
        if line.data.get("item_sheet_name") != MAIN and line.id not in verified:
            continue
        if (line.customer_code, digest) in proofs:
            key = line.customer_code, line.reference_no, normalized(line.product_no)
            wanted[key] = line.id if key not in wanted else None
    if not wanted:
        return {}
    reports = select(latest.c.customer, Batch.parse_summary_json).join_from(
        latest, Batch, latest.c.batch_id == Batch.id).where(latest.c.position == 1, Batch.factory_id == jp.FACTORY)
    found = {}
    for code, raw in db.execute(reports):
        for row in jp._report_rows(raw, include_history=True):
            key = code, jp._reference(row), normalized(row.get("item_no"))
            if line_id := wanted.get(key):
                # A conflict cannot safely establish inspection or a customer alias.
                found[line_id] = row if line_id not in found else {}
    for line_id, row in found.items():
        contract = normalized(lines[line_id].data.get("contract_no"))
        if contract and row.get("contract_no") and normalized(row["contract_no"]) != contract:
            found[line_id] = {}
    return found


def ledger_snapshot(db, *, customer_code, view, q):
    only = view == "enquiries"
    if only and customer_code:
        raise HTTPException(400, "仅 JP 问单须选择全部客户")
    orders = queries.statement(jp.FACTORY, customer_code=customer_code, view="all" if only else view, q=q)
    receipts = jp._receipts(db)
    if not customer_code and view in ("all", "enquiries") and inspect(db.connection()).has_table(JPExport.__tablename__):
        keys = jp.ledger_keys(db, orders, receipts, only=only, q=q)
    elif only:
        raise HTTPException(503, "华康 B 问单模块尚未初始化")
    else:
        keys = orders.with_only_columns(Line.id, literal(-1).label("pos"), Line.updated_at.label("stamp"),
                                         false().label("conflict")).subquery()
    selected = db.execute(select(keys).order_by(keys.c.stamp.desc(), keys.c.id, keys.c.pos)
                          .limit(B_SCHEDULE_SCAN_ROWS + 1)).all()
    if not selected:
        raise HTTPException(422, "当前筛选没有可导出的台账记录")
    if len(selected) + 8 > B_SCHEDULE_SCAN_ROWS:
        raise HTTPException(422, "明细超过统一排期可回读范围，请缩小筛选范围后分批导出")
    lines = {o.id: o for o in db.scalars(select(Line).where(
        Line.factory_id == jp.FACTORY, Line.id.in_([x.id for x in selected if x.pos == -1])))}
    export_ids = {x.id for x in selected if x.pos != -1}
    exports = {e.id: e for e in db.scalars(select(JPExport).where(
        JPExport.factory_id == jp.FACTORY, JPExport.id.in_(export_ids)))} if export_ids else {}
    # For converted ITEM sheets the saved reference can be a PO or a contract.
    # Require the same evidence of a real SO as the JP enquiry projection.
    converted = [line.id for line in lines.values() if line.data.get("item_sheet_name") != MAIN]
    verified = set(jp._verified_item_ids(db, receipts, (
        Line.factory_id == jp.FACTORY, Line.id.in_(converted),
    ))) if converted and receipts is not None else set()
    missing = _missing_so(db, lines, verified)
    schedule = _schedule_index(db, receipts, lines, verified)
    stages = jp._stages(db, receipts, {x.so for x in selected if x.pos != -1 and x.so and not x.conflict})
    groups = {key: [] for key in (*SECTIONS, SHIPPED)}
    for serial, key in enumerate(selected, 1):
        if key.pos == -1:
            order = lines[key.id]
            record = dict(customer_name=order.customer_name,
                          reference_no=None if order.id in missing else order.reference_no,
                          product_no=order.product_no, quantity=order.quantity, shipped=order.shipped_quantity,
                          version=order.version, status=order.status, data=order.data)
            report = schedule.get(order.id, {})
        else:
            record = jp._line(exports[key.id], key.pos)
            report = {"order_type": stages.get(key.so, {}).get("stage")}
        section, detail = _detail(serial, record, report, key.conflict)
        groups[section].append(detail)
    return groups


def _day(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return value


def _detail(serial, record, report, conflict):
    data = record["data"]
    enquiry = record["status"] == "enquiry"
    cancelled = record["status"] == "cancelled" or data.get("document_kind") == "cancellation"
    inspected = report.get("schedule_section") == "INSPECTED" and report.get("order_type") == "正单"
    qty, shipped = _number(record["quantity"]), record.get("shipped")
    complete = not enquiry and qty is not None and qty > 0 and shipped >= qty
    remaining = 0 if cancelled else None if enquiry or qty is None else qty - shipped
    section = ("问单" if enquiry else "取消单" if cancelled else SHIPPED if complete else
               "华康B已验货" if inspected else MAIN)
    kind = section if section in ("问单", "取消单") else "正单"
    shipping = None if enquiry else "已走货" if complete else "部分走货" if shipped else "未走货"
    inspection = "已验货" if inspected else None
    stage = inspection or report.get("order_type")
    issues = []
    if conflict or stage == "编号待核对":
        issues.append("订单编号有多个候选，未自动关联")
    if stage == "取消单" and not cancelled:
        issues.append("原排期标为取消单，台账尚未取消，请核对")
    # The display reference of an unnumbered enquiry may be a PO, never an SO.
    so = data.get("order_number") if enquiry else record["reference_no"]
    if not so and not enquiry:
        issues.append("原订单编号缺失或无法核实，SO 留空，客 PO 与合同独立保留")
    customer = report.get("source_customer_name") or record["customer_name"]
    child = data.get("child_product_no") if enquiry else record["product_no"]
    parent = data.get("parent_product_no", record["product_no"])
    price, amount = _number(data.get("unit_price_hkd")), _number(data.get("amount_hkd"))
    if enquiry and price is not None:
        issues.append("问单单价待核对")
    due = _day(data.get("requested_ship_date"))
    raw = (so, data.get("contract_no"), data.get("po_no"), customer, parent, child, kind,
           qty, shipped, remaining, price, amount, due, record.get("version"), data.get("long_code"),
           data.get("merchandiser"), shipping, stage)
    fields = {
        "客出单日期": _day(data.get("received_date")), "订单类型": kind, "生产单号": data.get("production_no"),
        "Contract No.": data.get("contract_no"), "SO#/Reference": so, "P/O#:": data.get("po_no"),
        "客名": customer, "产品编号": parent, "产品中文名称": data.get("product_name_zh") or data.get("product_name"),
        "产品英文名称": data.get("product_name_en"), "數量": qty, "箱唛": data.get("carton_mark"),
        "日期码": data.get("date_code"), "抽板日期": _day(data.get("sampling_date")),
        "验货日期": _day(data.get("line_q") or data.get("planned_inspection_date")), "客要求走货期": due,
        "备注": data.get("note"), "国家": data.get("country"), "子货号": child,
        "报关货号": data.get("customs_item") or report.get("customs_item_no"),
        "包装版本（原表）": data.get("product_version"), "验货状态": inspection, "走货状态": shipping,
        "生产备注": data.get("production_note"), "来源工作表": MAIN if section == SHIPPED else section,
        "原表行号": serial,
    }
    for column, key in (("装箱", "units_per_carton"), ("箱数", "carton_count")):
        parsed = _number(data.get(key))
        fields[column] = parsed if parsed is not None else data.get(key)
    item = [fields.get(header) for header in ITEM]
    return section, Detail(serial, raw, item, price, amount, issues)


def export_ledger_heyuan(groups):
    # A filtered snapshot must not claim to be a complete JP source report.
    return render_heyuan([(name, TRACE, rows) for name, rows in groups.items()],
                         "按当前筛选导出全部匹配记录。未入账的原表历史行不在此列。", "华康B · 订单台账", ledger=True)
