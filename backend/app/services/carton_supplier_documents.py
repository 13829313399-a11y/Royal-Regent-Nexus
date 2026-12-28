"""Released supplier purchase documents and delivery exports."""
import json
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from fastapi import HTTPException
from sqlalchemy import JSON, and_, cast, func, or_, select
from app.services.carton_procurement_export import ORDER_KIND_NAMES
from app.services.carton_purchase_batches import (
    document_line_changes,
    group_purchase_documents,
    load_purchase_batch,
    purchase_batch,
)
from app.models.carton_procurement import (
    CartonAuditEvent,
    CartonOrder,
    CartonOrderLine,
    CartonPurchaseOrderIssue,
)
from app.models.carton_supplier_portal import SupplierCommitment
from app.schemas.carton_supplier_portal import SupplierDocumentExport
from app.services.carton_material_identity import carton_dimension_tokens, dimension_unit, expanded_score_specification
from app.services.carton_procurement import _audit, _lock_receipt_factory, _purchase_order_snapshot

from app.services.carton_supplier_access import VISIBLE_STATES, supplier_access
from app.services.carton_supplier_orders import acceptance_summary

ORDER_IMPORT_EXPORT_FORMAT = "SUPPLIER_ORDER_IMPORT"


def _papers_required_for_purchase_document(snapshot):
    if not snapshot.get("supplier_document_after_acceptance") or snapshot.get("cancellation"):
        return set()
    quantity_key = "required_quantity_delta" if snapshot.get("replenishment") else "after_required_quantity"
    return {str(line["id"]) for line in snapshot.get("lines", [])
            if Decimal(str(line.get(quantity_key, "0"))) > 0}


def _purchase_acceptance_sequences(db, factory, issues, snapshots):
    """Find the first audit sequence at which each version met its own acceptance gate."""
    accepted_at = {}
    remaining = {}
    source_by_issue = {}
    issue_sources = defaultdict(set)
    for issue in issues:
        snapshot = snapshots[issue.id]
        required = _papers_required_for_purchase_document(snapshot)
        replacement = bool(snapshot.get("replenishment"))
        if not required:
            accepted_at[issue.id] = 0  # Legacy documents and stop notices have no gate.
            continue
        remaining[issue.id] = required
        source = ("carton_purchase_order_issue", "SUPPLIER_REPLENISHMENT_ACCEPTED", issue.id) if replacement else (
            "carton_order", "SUPPLIER_PAPER_ACCEPTED", issue.order_id)
        source_by_issue[issue.id] = source
        issue_sources[source[:2]].add(source[2])
    for (entity_type, event_type), identifiers in issue_sources.items():
        ids = list(identifiers)
        for start in range(0, len(ids), 400):
            events = db.execute(select(CartonAuditEvent.entity_id, CartonAuditEvent.detail_json, CartonAuditEvent.sequence).where(
                CartonAuditEvent.factory_id == factory,
                CartonAuditEvent.entity_type == entity_type,
                CartonAuditEvent.event_type == event_type,
                CartonAuditEvent.entity_id.in_(ids[start:start + 400]),
            ).order_by(CartonAuditEvent.sequence))
            for entity_id, detail, sequence in events:
                accepted = json.loads(detail)
                issue_id = accepted.get("issue_id")
                if issue_id not in accepted_at and source_by_issue.get(issue_id) == (entity_type, event_type, entity_id):
                    remaining[issue_id].discard(accepted.get("line_id"))
                    if not remaining[issue_id]:
                        accepted_at[issue_id] = sequence
    # Legacy print proposals can be accepted as a group. That operation records a
    # whole-version response for each member instead of separate paper events.
    # These issues are not members of warehouse confirmation batches.
    printed = [identifier for identifier, lines in remaining.items()
               if lines and snapshots[identifier].get("print_split")]
    if printed:
        from app.services.carton_supplier_changes import response_states
        for identifier, state in response_states(db, factory, "REGULAR", printed).items():
            if any(event["status"] == "ACCEPTED" for event in state["history"]):
                accepted_at[identifier] = 0
    return accepted_at


def _published_purchase_issues(db, factory, orders, all_issues, snapshots, batches, accepted_at):
    """Release a batch only if all original members were ready before the first replacement."""
    gated_batches = {batch["id"]: batch for identifier, batch in batches.items()
                     if snapshots[identifier].get("supplier_document_after_acceptance")}
    gated_members = {identifier for identifier, batch in batches.items() if batch["id"] in gated_batches}
    published = set(accepted_at) - gated_members
    visible_batches = {identifier: batch for identifier, batch in batches.items() if identifier not in gated_members}
    if not gated_members:
        return published, visible_batches

    replaced_by = {}
    for order in orders:
        later_issue_id = None
        for issue in all_issues[order.id]:  # Descending issue sequence.
            snapshot = snapshots.get(issue.id)
            if snapshot is None or snapshot.get("replenishment"):
                continue
            if issue.id in gated_members and (later_issue_id or order.status == "CANCELLED"):
                replaced_by[issue.id] = later_issue_id
            later_issue_id = issue.id
    issuance_sequences = {}
    replacement_ids = sorted({identifier for identifier in replaced_by.values() if identifier})
    for start in range(0, len(replacement_ids), 400):
        issuance_sequences.update(db.execute(select(CartonAuditEvent.entity_id, func.min(CartonAuditEvent.sequence)).where(
            CartonAuditEvent.factory_id == factory,
            CartonAuditEvent.entity_type == "carton_purchase_order_issue",
            CartonAuditEvent.event_type == "PURCHASE_ORDER_ISSUED",
            CartonAuditEvent.entity_id.in_(replacement_ids[start:start + 400]),
        ).group_by(CartonAuditEvent.entity_id)).all())
    # An already-replaced member without issuance evidence cannot prove it was published.
    cutoff = {identifier: issuance_sequences.get(replacement_id, 0) for identifier, replacement_id in replaced_by.items()}
    for batch in gated_batches.values():
        members = [identifier for identifier in batch["issue_ids"] if batches.get(identifier) == batch]
        broken_at = min((cutoff[identifier] for identifier in members if identifier in cutoff), default=None)
        if len(members) == len(batch["issue_ids"]) and all(
                identifier in accepted_at and (broken_at is None or accepted_at[identifier] < broken_at)
                for identifier in members):
            published.update(members)
            visible_batches.update((identifier, batch) for identifier in members)
        elif broken_at is not None:
            # Once the unopened batch breaks, an unchanged member can stand on its own.
            # A member already replaced by then never served as a purchase document.
            published.update(identifier for identifier in members if identifier in accepted_at and (
                identifier not in cutoff or max(broken_at, accepted_at[identifier]) < cutoff[identifier]))
    return published, visible_batches


def _rebase_supplier_purchase_snapshots(all_issues, snapshots, released_issues):
    """Use the last released version when intervening warehouse versions never became documents."""
    for versions in all_issues.values():
        previous = None
        skipped = False
        for issue in reversed(versions):
            if issue.document_type == "LEGACY_BASELINE":
                previous = _purchase_order_snapshot(issue)
                skipped = False
                continue
            snapshot = snapshots[issue.id]
            if snapshot.get("replenishment"):
                continue
            if issue.id not in released_issues:
                skipped = True
                continue
            if skipped and snapshot.get("supplier_document_after_acceptance"):
                snapshots[issue.id] = dict(snapshot, lines=document_line_changes(
                    snapshot["lines"], (previous or {}).get("lines", [])))
            previous = snapshot
            skipped = False


def _document_projection(db, user, factory):
    """Released purchase documents and supplier-authored notes within one authorized factory."""
    supplier = supplier_access(db, user, factory)
    orders = db.scalars(select(CartonOrder).where(
        CartonOrder.factory_id == factory, CartonOrder.supplier_id == supplier.id,
        CartonOrder.status.in_(VISIBLE_STATES))).all()
    order_ids = [order.id for order in orders]
    papers, commitments, all_issues = defaultdict(list), defaultdict(list), defaultdict(list)
    for start in range(0, len(order_ids), 400):
        identifiers = order_ids[start:start + 400]
        for paper in db.scalars(select(CartonOrderLine).where(CartonOrderLine.factory_id == factory, CartonOrderLine.order_id.in_(identifiers))):
            papers[paper.order_id].append(paper)
        for commitment, order_id in db.execute(select(SupplierCommitment, CartonOrderLine.order_id).join(
                CartonOrderLine, CartonOrderLine.id == SupplierCommitment.order_line_id).where(
                SupplierCommitment.factory_id == factory, CartonOrderLine.factory_id == factory,
                CartonOrderLine.order_id.in_(identifiers))):
            commitments[order_id].append(commitment)
        for issue in db.scalars(select(CartonPurchaseOrderIssue).where(
                CartonPurchaseOrderIssue.factory_id == factory, CartonPurchaseOrderIssue.order_id.in_(identifiers))
                .order_by(CartonPurchaseOrderIssue.issue_sequence.desc())):
            all_issues[issue.order_id].append(issue)
    acceptances = {order.id: acceptance_summary(db, order, papers[order.id], projection={
        "issues": all_issues[order.id], "commitments": commitments[order.id]}) for order in orders}
    result = []
    native_kinds = {order.id: order.order_kind for order in orders}
    batches, snapshots = {}, {}
    if order_ids:
        issues = sorted((issue for versions in all_issues.values() for issue in versions
                         if issue.document_type != "LEGACY_BASELINE"),
                        key=lambda issue: issue.generated_at, reverse=True)
        snapshots = {issue.id: _purchase_order_snapshot(issue) for issue in issues}
        batches = {issue.id: batch for issue in issues if (batch := purchase_batch(issue))}
        accepted_at = _purchase_acceptance_sequences(db, factory, issues, snapshots)
        released_issues, batches = _published_purchase_issues(
            db, factory, orders, all_issues, snapshots, batches, accepted_at)
        _rebase_supplier_purchase_snapshots(all_issues, snapshots, released_issues)
        for issue in issues:
            if issue.id not in released_issues:
                continue
            snapshot = snapshots[issue.id]
            header = snapshot.get("order", {})
            order_kind = header.get("order_kind") or native_kinds[issue.order_id]
            business_kind = "MISC" if order_kind == "WORKSHOP_MISC" else order_kind
            acceptance = dict(acceptances[issue.order_id])
            if snapshot.get("replenishment"):
                from app.services import carton_replenishment_supplier as replacement
                source = next(item for item in replacement.sources(db, db.get(CartonOrder, issue.order_id)) if item["issue_id"] == issue.id)
                acceptance = replacement.acceptance(source)
                if source.get("cancelled"):
                    acceptance.update(status="CANCELLED", label="补单已撤销，停止供应")
            elif acceptance["issue_id"] != issue.id:
                acceptance.update(status="HISTORICAL", label="旧版本，接单需核实", accepted_line_count=0, accepted_at="", delivery_differences=[])
            acceptance.update(issue_id=issue.id, document_no=issue.document_no)
            result.append({
                "id": issue.id, "kind": "PURCHASE", "factory_id": factory,
                "document_no": issue.document_no, "document_type": issue.document_type,
                "date": issue.generated_at[:10], "created_at": issue.generated_at,
                "status": "已生成", "replenishment": bool(snapshot.get("replenishment")),
                "is_cancellation": bool(snapshot.get("cancellation")) or acceptance["status"] == "CANCELLED",
                "supplier_acceptance": acceptance,
                "orders": [{
                    "order_kind": business_kind,
                    "order_no": issue.order_no, "customer_name": header.get("customer_name") or "",
                    "contract_no": header.get("contract_no") or "", "customer_po": header.get("customer_po") or "",
                    "item_no": header.get("item_no") or "", "product_name": header.get("product_name") or "",
                    "order_date": header.get("order_date") or "",
                    "planned_date": snapshot.get("after_due_date") or "",
                    "note": header.get("note") or "",
                }],
                "lines": [{
                    "order_kind": business_kind,
                    "order_no": issue.order_no, "child_no": f"{issue.order_no}/{int(line.get('line_no', 0)):02d}",
                    **({"item_no": line.get("item_no") or ""} if business_kind in {"SAMPLE", "MISC"} else {}),
                    "packaging_type": line.get("packaging_type", ""),
                    "paper_quality": line.get("paper_quality", ""),
                    "specification": line.get("specification", ""),
                    "process_note": line.get("process_note", ""),
                    "unit": line.get("unit", ""),
                    "before_quantity": str(line.get("before_required_quantity", "0")),
                    "change_quantity": str(line.get("required_quantity_delta", "0")),
                    "quantity": str(line.get("after_required_quantity", "0")),
                } for line in snapshot.get("lines", [])],
            })
            if snapshot.get("replenishment"):
                item_numbers = {line["id"]: line.get("item_no") or "" for line in snapshot.get("lines", [])}
                result[-1]["lines"] = [dict(line, order_kind=business_kind, order_no=issue.order_no,
                    **({"item_no": item_numbers.get(line["id"], "")} if business_kind in {"SAMPLE", "MISC"} else {}),
                    quantity=line["required_quantity"], change_quantity=line["required_quantity"], before_quantity="0") for line in source["lines"]]
                result[-1]["responsibility"] = source["responsibility"]
    result = group_purchase_documents(result, batches)
    for document in result:
        sources = document.get("source_documents")
        if not sources or document["supplier_acceptance"]["status"] == "ACCEPTED":
            continue
        member_snapshots = [snapshots[source["id"]] for source in sources]
        if all(snapshot.get("supplier_document_after_acceptance") for snapshot in member_snapshots):
            # The batch was only published after every member accepted its original version.
            # Preserve that fact without treating the historical versions as current.
            count = sum(len(_papers_required_for_purchase_document(snapshot)) for snapshot in member_snapshots)
            document["supplier_acceptance"].update(
                status="HISTORICAL", label="原合并单已接齐，请核对当前版本",
                accepted_line_count=count, total_line_count=count)
    from app.services.carton_special_purchase import supplier_documents
    result.extend(supplier_documents(db, user, factory))
    from app.services.carton_unified_deliveries import workspace as unified_workspace
    for group in unified_workspace(db, user, factory, external=True)["items"]:
        visible = group["formal"] or {}
        special_by_id = {row["id"]: row for row in group["special"]}
        def business_kind(line):
            if line.get("business_kind"):
                return line["business_kind"]
            if line["source_kind"] == "FORMAL":
                if line.get("source_type") == "AD_HOC_REVIEW":
                    return "UNKNOWN"
                return "REGULAR" if line.get("source_type") == "FORMAL_ORDER" or line.get("order_line_id") else "UNKNOWN"
            source = special_by_id.get(line.get("special_request_id"))
            if not source or source.get("origin") == "SUPPLIER_EXTRA" and not any(shipment.get("receipts") for shipment in source["shipments"]):
                return "UNKNOWN"
            return {"SAMPLE": "SAMPLE", "WORKSHOP_MISC": "MISC"}.get(source.get("kind"), "UNKNOWN")
        orders_by_no = {}
        for line in group["lines"]:
            if not line.get("order_no"):
                continue
            orders_by_no.setdefault(line["order_no"], {
                "order_kind": business_kind(line),
                "order_no": line["order_no"], "customer_name": line.get("customer_name", ""),
                "contract_no": line.get("contract_no", ""), "customer_po": line.get("customer_po", ""),
                "item_no": line.get("item_no", ""), "product_name": "", "order_date": "", "planned_date": "",
            })
        result.append({
            "id": group["id"].removeprefix("FORMAL:"), "kind": "DELIVERY", "factory_id": factory,
            "document_no": group["delivery_note_no"], "document_type": "DELIVERY",
            "date": group["delivery_date"], "created_at": group["created_at"],
            "status": group["status"], "replenishment": False,
            "source_filename": group.get("source_filename") or visible.get("source_filename", ""),
            "source_sha256": group.get("source_sha256") or visible.get("source_sha256", ""),
            "orders": list(orders_by_no.values()),
            "unmatched_line_count": sum(line.get("source_type") == "AD_HOC_REVIEW" for line in group["lines"]),
            "lines": [{
                "order_kind": business_kind(line),
                **{key: line.get(key, "") for key in (
                    "order_no", "child_no", "contract_no", "item_no", "customer_name",
                    "packaging_type", "paper_quality", "specification", "unit", "source_kind")},
                "quantity": line["quantity"], "received_quantity": str(line.get("received_quantity") or "0"),
                "rejected_quantity": str(line.get("rejected_quantity") or "0"), "effective_quantity": str(line.get("effective_quantity") or "0"),
            } for line in group["lines"]],
        })
    if result:
        purchase_ids = [row["id"] for row in result if row["kind"] == "PURCHASE" and not row.get("is_batch")]
        batch_ids = [row["id"] for row in result if row.get("is_batch")]
        special_version_ids = [row["id"] for row in result if row.get("special_request_id")]
        delivery_ids = [row["id"] for row in result if row["kind"] == "DELIVERY"]
        export_format = (func.json_extract(CartonAuditEvent.detail_json, "$.format")
                         if db.get_bind().dialect.name == "sqlite"
                         else cast(CartonAuditEvent.detail_json, JSON)["format"].as_string())
        order_import = export_format == ORDER_IMPORT_EXPORT_FORMAT
        export_records = {
            (entity_type, entity_id): (count, import_count, last_import_at)
            for entity_type, entity_id, count, import_count, last_import_at in db.execute(
                select(CartonAuditEvent.entity_type, CartonAuditEvent.entity_id,
                       func.count(CartonAuditEvent.id),
                       func.count(CartonAuditEvent.id).filter(order_import),
                       func.max(CartonAuditEvent.created_at).filter(order_import)).where(
                    CartonAuditEvent.factory_id == factory,
                    CartonAuditEvent.event_type == "SUPPLIER_DOCUMENT_EXPORTED",
                    or_(and_(CartonAuditEvent.entity_type == "carton_purchase_order_issue",
                            CartonAuditEvent.entity_id.in_(purchase_ids)),
                        and_(CartonAuditEvent.entity_type == "carton_special_version",
                             CartonAuditEvent.entity_id.in_(special_version_ids)),
                        and_(CartonAuditEvent.entity_type == "supplier_shipment",
                             CartonAuditEvent.entity_id.in_(delivery_ids)),
                        and_(CartonAuditEvent.entity_type == "carton_purchase_order_batch",
                             CartonAuditEvent.entity_id.in_(batch_ids))),
                ).group_by(CartonAuditEvent.entity_type, CartonAuditEvent.entity_id)).all()
        }
        for row in result:
            entity_type = _document_entity_type(row)
            count, import_count, last_import_at = export_records.get((entity_type, row["id"]), (0, 0, None))
            row.update(export_count=count, order_import_export_count=import_count, order_import_last_export_at=last_import_at)
    return sorted(result, key=lambda item: (item["created_at"], item["document_no"]), reverse=True), snapshots


def documents(db, user, factory):
    rows, _ = _document_projection(db, user, factory)
    return rows


def _excel_text(value):
    text = str(value or "")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def _purchase_remark(*values):
    parts = []
    for value in values:
        note = (value or "").strip()
        if note and note not in parts:
            parts.append(note)
    return "；".join(parts)


def _document_entity_type(row):
    if row.get("special_request_id"):
        return "carton_special_version"
    if row.get("is_batch"):
        return "carton_purchase_order_batch"
    return "carton_purchase_order_issue" if row["kind"] == "PURCHASE" else "supplier_shipment"


def _record_document_export(db, user, row, **details):
    _audit(db, user, row["factory_id"], "SUPPLIER_DOCUMENT_EXPORTED", _document_entity_type(row), row["id"],
           {"document_no": row["document_no"], "kind": row["kind"], **details})


def export_documents(db, user, payload: SupplierDocumentExport):
    visible_by_factory = {}
    selected = []
    for item in payload.documents:
        if item.factory_id not in visible_by_factory:
            visible_by_factory[item.factory_id] = {
                (row["kind"], row["id"]): row for row in documents(db, user, item.factory_id)
            }
        row = visible_by_factory[item.factory_id].get((item.kind, item.id))
        if row is None:
            raise HTTPException(404, "所选单据不存在或不属于当前供应商")
        selected.append(row)
    workbook = Workbook()
    workbook.remove(workbook.active)
    for kind, title, headers in (
        ("PURCHASE", "采购单", ["厂区", "采购单号", "生成日期", "变更类型", "订单号", "客户", "合同号",
                              "客户PO", "货号", "计划交期", "纸品子单", "纸品类型", "纸质", "规格",
                              "变更前", "本次变化", "变更后", "单位", "原采购单号"]),
        ("DELIVERY", "送货单", ["送货厂区", "送货单号", "送货日期", "仓库状态", "订单号", "客户", "合同号",
                              "客户PO", "货号", "纸品子单", "纸品类型", "纸质", "规格",
                              "发货数量", "仓库实收", "单位"]),
    ):
        subset = [row for row in selected if row["kind"] == kind]
        if not subset:
            continue
        sheet = workbook.create_sheet(title)
        sheet.append(headers)
        sheet.freeze_panes = "A2"
        paper_identities = []
        for document in subset:
            orders = {row["order_no"]: row for row in document["orders"]}
            for line in document["lines"]:
                order = orders.get(line["order_no"], {})
                remark = ""
                if kind == "PURCHASE":
                    business_kind = line.get("order_kind") or order.get("order_kind") or "UNKNOWN"
                    child_item = (line.get("item_no") or "") if business_kind in {"SAMPLE", "MISC"} else ""
                    paper_identities.append((business_kind, child_item))
                    values = [
                        document["factory_id"], document["document_no"], document["date"],
                        "取消采购通知：停止后续生产和送货" if document.get("is_cancellation") else "补单" if document["replenishment"] else document["document_type"],
                        line["order_no"], order.get("customer_name"), order.get("contract_no"),
                        order.get("customer_po"), order.get("item_no") or child_item, order.get("planned_date"),
                        line["child_no"], line["packaging_type"], line["paper_quality"],
                        line["specification"], line["before_quantity"], line["change_quantity"],
                        line["quantity"], line["unit"], line.get("source_document_no", document["document_no"]),
                    ]
                    remark = _purchase_remark(order.get("note"), line.get("process_note"))
                else:
                    values = [
                        document["factory_id"], document["document_no"], document["date"],
                        document["status"], line["order_no"], order.get("customer_name") or line.get("customer_name"),
                        order.get("contract_no") or line.get("contract_no"), order.get("customer_po"), order.get("item_no") or line.get("item_no"),
                        line["child_no"], line["packaging_type"], line["paper_quality"],
                        line["specification"], line["quantity"], line["received_quantity"], line["unit"],
                    ]
                numeric_columns = {14, 15, 16} if kind == "PURCHASE" else {13, 14}
                cells = []
                for index, value in enumerate(values):
                    if index in numeric_columns:
                        try:
                            cells.append(float(Decimal(str(value))))
                            continue
                        except (ValueError, ArithmeticError):
                            pass
                    cells.append(_excel_text(value))
                sheet.append(cells)
                if remark:
                    remark_column = len(headers) + 1
                    sheet.cell(1, remark_column, "备注")
                    sheet.cell(sheet.max_row, remark_column, _excel_text(remark)).alignment = Alignment(wrap_text=True)
        if any(kind_code in {"SAMPLE", "MISC"} for kind_code, _ in paper_identities):
            # Keep all existing columns (including an optional remark) in their original positions.
            column = sheet.max_column + 1
            sheet.cell(1, column, "订单类型")
            sheet.cell(1, column + 1, "纸品子货号")
            for row_no, (kind_code, child_item) in enumerate(paper_identities, 2):
                sheet.cell(row_no, column, ORDER_KIND_NAMES.get(kind_code, "待分类"))
                sheet.cell(row_no, column + 1, _excel_text(child_item))
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="087F74")
            cell.alignment = Alignment(wrap_text=True)
        sheet.auto_filter.ref = sheet.dimensions
        for column in sheet.columns:
            letter = column[0].column_letter
            sheet.column_dimensions[letter].width = min(30, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    content = output.getvalue()
    for row in selected:
        _record_document_export(db, user, row)
    db.commit()
    return content

SUPPLIER_ORDER_IMPORT_HEADERS = [
    "客户单号", "客户料号", "型号", "长", "宽", "高", "数量", "材质名称", "箱型",
    "尺寸单位", "单价", "交期", "生产备注", "送货备注", "单位", "生产长", "生产宽",
    "生产高", "备注1", "备注2", "备注3",
]


def _dongkang_remark(document_no, order_note, paper_note, replacement_note):
    # Remove only the two default messages from orderFromSupplierDelivery.
    # Operators can add real instructions before or after either message.
    delivery_no = r"(?:(?!送货单 )[^\r\n；;。]){1,128}?"
    order_note = re.sub(
        rf"补录供应商送货单 {delivery_no} 的正式需求；来源行 [\w:-]+。本次送货数量不代表整张订单需求。[；;]?",
        "", order_note or "",
    ).strip(" \t\r\n；;")
    paper_note = re.sub(
        rf"送货单 {delivery_no} 本次已送 \d+(?:\.\d+)? [^\s；;。]+；总需求另行核对(?=$|[。；;，,\s])[。；;]?",
        "", paper_note or "",
    ).strip(" \t\r\n；;")
    return _purchase_remark(document_no, order_note, paper_note, replacement_note)


def _dongkang_production_remark(process_note: str | None) -> str:
    note = re.sub(r"^(?:\s*工艺备注\s*[:：]\s*)+", "", process_note or "").strip()
    return f"工艺备注：{note}" if note else ""


def _supplier_import_dimensions(specification: str, document_no: str) -> list[float | None]:
    value = str(specification or "").strip()
    parsed = carton_dimension_tokens(value)
    if parsed is None:
        raise HTTPException(422, f"采购单 {document_no} 的规格“{value or '空'}”无法拆成长、宽、高；请先在纸箱采购单补正规格")
    dimensions = [float(part) for part in parsed[0]]
    if any(part <= 0 for part in dimensions):
        raise HTTPException(422, f"采购单 {document_no} 的规格尺寸必须大于 0")
    return dimensions + [None] * (3 - len(dimensions))


def export_supplier_order_import(db, user, payload: SupplierDocumentExport):
    """Dongkang ERP rows use the released document's deltas, including B replacements."""
    if len({selection.factory_id for selection in payload.documents}) != 1:
        raise HTTPException(422, "对方导入模板一次只能包含一个送货厂区；请按厂区分别导出")
    _lock_receipt_factory(db, payload.documents[0].factory_id)
    visible_by_factory = {}
    snapshots_by_factory = {}
    issue_rows = []
    selected = []
    for selection in payload.documents:
        if selection.kind != "PURCHASE":
            raise HTTPException(422, "对方订单导入模板只能选择采购单")
        if selection.factory_id not in visible_by_factory:
            rows, snapshots = _document_projection(db, user, selection.factory_id)
            visible_by_factory[selection.factory_id] = {
                row["id"]: row for row in rows if row["kind"] == "PURCHASE"
            }
            snapshots_by_factory[selection.factory_id] = snapshots
        document = visible_by_factory[selection.factory_id].get(selection.id)
        if document is None:
            raise HTTPException(404, "所选采购单不存在或不属于当前供应商")
        if document.get("special_request_id") or any(row.get("order_kind", "REGULAR") != "REGULAR" for row in document["orders"]):
            raise HTTPException(422, "样板和杂单请下载采购单；东康正单导入模板要求真实合同及货号，不能用需求单号代填")
        if document.get("is_cancellation"):
            raise HTTPException(422, f"{document['document_no']} 是取消采购通知，请在东康 ERP 停止或关闭原单；请下载原始通知，不能作为新增订单导入")
        if document["supplier_acceptance"]["status"] != "ACCEPTED" and not payload.acknowledge_unaccepted:
            raise HTTPException(409, f"采购单 {document['document_no']}：{document['supplier_acceptance']['label']}；请核对当前版本和接单状态，确认后再导出。导出不会自动接单")
        selected.append(document)
        if document.get("is_batch"):
            _batch, sources = load_purchase_batch(db, selection.factory_id, selection.id)
        else:
            issue = db.get(CartonPurchaseOrderIssue, selection.id)
            if issue is None or issue.factory_id != selection.factory_id:
                raise HTTPException(404, "采购单生成快照不存在")
            sources = [issue]
        snapshots = snapshots_by_factory[selection.factory_id]
        issue_rows.extend((issue, snapshots[issue.id], document) for issue in sources)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "006 (2)"
    sheet.append(SUPPLIER_ORDER_IMPORT_HEADERS)
    sheet.freeze_panes = "A2"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="087F74")
    for issue, snapshot, document in issue_rows:
        header = snapshot.get("order", {})
        lines = snapshot.get("lines", [])
        if not isinstance(header, dict) or not isinstance(lines, list):
            raise HTTPException(422, f"采购单 {issue.document_no} 的生成快照不完整")
        replenishment = snapshot.get("replenishment")
        if replenishment and (not isinstance(replenishment, dict)
                              or replenishment.get("responsibility") not in {"OWN", "SUPPLIER"}):
            raise HTTPException(422, f"采购单 {issue.document_no} 的补单责任不明确，请先核对生成快照")
        changes = [Decimal(str(line.get("required_quantity_delta") or 0)) for line in lines]
        if any(change < 0 for change in changes) or not any(change > 0 for change in changes):
            raise HTTPException(422, f"采购单 {issue.document_no} 含减量或仅交期变更，不能作为新增订单导入；请单独与供应商处理变更")
        contract_no = str(header.get("contract_no") or "").strip()
        item_no = str(header.get("item_no") or "").strip()
        if not contract_no or not item_no:
            raise HTTPException(422, f"采购单 {issue.document_no} 缺少合同号或货号")
        try:
            promised_date = date.fromisoformat(str(snapshot.get("after_due_date") or ""))
        except ValueError as exc:
            raise HTTPException(422, f"采购单 {issue.document_no} 缺少有效交期") from exc
        for line, change in zip(lines, changes):
            if change <= 0:
                continue
            specification = str(line.get("specification") or "")
            declared_unit = str(line.get("dimension_unit") or "").strip().lower()
            if declared_unit and declared_unit not in {"cm", "厘米", "in", "inch", "英寸"}:
                raise HTTPException(422, f"采购单 {issue.document_no} 的尺寸单位为 {declared_unit}，请核对后再导出对方模板")
            expanded = expanded_score_specification(specification, str(line.get("packaging_type") or ""))
            parsed_dimensions = carton_dimension_tokens(specification)
            suffix_unit = dimension_unit(specification) if expanded else (
                dimension_unit(parsed_dimensions[1]) if parsed_dimensions else ""
            )
            if suffix_unit == "mm":
                raise HTTPException(422, f"采购单 {issue.document_no} 的规格尺寸单位为 mm，请核对后再导出对方模板")
            supplier_unit = ("cm" if declared_unit in {"cm", "厘米"} else "inch") if declared_unit else (suffix_unit or "cm")
            if suffix_unit and suffix_unit != supplier_unit:
                raise HTTPException(422, f"采购单 {issue.document_no} 的规格单位与尺寸单位不一致，请先核对")
            length, width, height = _supplier_import_dimensions(expanded or specification, issue.document_no)
            production_note = _dongkang_production_remark(line.get("process_note"))
            if expanded and specification not in production_note:
                prefix = production_note + "；" if production_note else "工艺备注："
                production_note = f"{prefix}压线规格：{specification}"
            replacement_note = ""
            if replenishment:
                responsibility = replenishment["responsibility"]
                settlement_note = "供应商免费换补" if responsibility == "SUPPLIER" else "我方按实收结算"
                from app.services.carton_replenishment_supplier import commitment as b_commitment
                promise = b_commitment(db, issue.factory_id, issue.id, str(line["id"])).get("promised_date")
                promised_date = date.fromisoformat(promise or str(snapshot["after_due_date"]))
                replacement_note = settlement_note + "，送货单注明补单号"
                if not promise:
                    replacement_note += "，交期待确认"
            unit_price = 0 if replenishment and replenishment["responsibility"] == "SUPPLIER" else float(
                Decimal(str(line.get("unit_price") or 0)))
            sheet.append([
                _excel_text(contract_no), _excel_text(item_no), _excel_text(header.get("product_name")),
                length, width, height, float(change), _excel_text(line.get("paper_quality")),
                _excel_text(line.get("packaging_type")), supplier_unit, unit_price,
                promised_date, _excel_text(production_note), None,
                _excel_text(line.get("unit")), None, None, None,
                _excel_text(_dongkang_remark(issue.document_no, header.get("note"), line.get("note"), replacement_note)),
                _excel_text(document["document_no"]) if document.get("is_batch") else "", "",
            ])
            sheet.cell(sheet.max_row, 12).number_format = "yyyy-mm-dd"
            sheet.cell(sheet.max_row, 13).alignment = Alignment(wrap_text=True)
            sheet.cell(sheet.max_row, 19).alignment = Alignment(wrap_text=True)
    sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        column[0].parent.column_dimensions[column[0].column_letter].width = min(30, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    for document in selected:
        _record_document_export(db, user, document, format=ORDER_IMPORT_EXPORT_FORMAT,
            acknowledge_unaccepted=payload.acknowledge_unaccepted,
            acceptance_status=document["supplier_acceptance"]["status"])
    db.commit()
    return output.getvalue()
