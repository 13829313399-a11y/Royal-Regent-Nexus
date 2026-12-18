"""Download only the exact source of the latest active customer schedule."""

from hashlib import sha256
import json
import re
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent
from app.models.customer_order_ledger import OrderLedgerSource
from app.services.carton_schedule_coverage import customer_of
from app.services.carton_schedule_display_evidence import summary_object

KIND = "carton-weekly-original"


def scoped_source(factory, customer, digest):
    return select(OrderLedgerSource).where(
        OrderLedgerSource.factory_id == factory, OrderLedgerSource.customer_code == customer,
        OrderLedgerSource.sha256 == digest,
    )


def archive(db, factory, customer, name, digest, content):
    if db.scalar(scoped_source(factory, customer, digest).with_only_columns(OrderLedgerSource.id).where(
            OrderLedgerSource.kind == KIND)) is None:
        db.add(OrderLedgerSource(id=uuid4().hex, factory_id=factory, customer_code=customer, sha256=digest,
                                 file_name=name[:255], kind=KIND, content=content))


def accepted_source(read, batch, customer):
    events = read.db.scalars(select(CartonAuditEvent.detail_json).where(
        CartonAuditEvent.factory_id == read.factory, CartonAuditEvent.entity_type == "carton_import_batch",
        CartonAuditEvent.entity_id == batch.id, CartonAuditEvent.event_type == "BUSINESS_SCHEDULE_SYNCED"
    ).order_by(CartonAuditEvent.sequence.desc()))
    for raw in events:
        try:
            details = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(details, dict) and details.get("customer_code") == customer:
            digest = details.get("output_sha256")
            if isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest):
                return digest, details.get("original_filename") or (batch.original_filename if digest == batch.source_sha256 else "")
    return batch.source_sha256, batch.original_filename


def latest_original(read, customer):
    batch = next((batch for batch, _ in read.ordered_entries if batch.status != "REJECTED"
                  and customer_of(data := read.coverage_summary(batch)) == customer
                  and not summary_object(data, "business_source").get("ledger_line_id")), None)
    if batch is None:
        raise HTTPException(404, "当前客户没有有效排期批次")
    digest, filename = accepted_source(read, batch, customer)
    sources = read.db.scalars(scoped_source(read.factory, customer, digest).where(
        OrderLedgerSource.kind.in_((KIND, "schedule", "generated", "uploaded", "UPLOADED", "GENERATED"))))
    for source in sources:
        content = source.content
        if content and sha256(content).hexdigest() == digest:
            return filename or source.file_name, content
    raise HTTPException(404, "原件未留存，请向业务取得这次排期的原文件")
