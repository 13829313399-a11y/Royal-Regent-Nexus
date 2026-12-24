"""Logical quotation membership, separate from immutable version storage."""
import json

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import aliased
from app.services.transaction_lock import lock_transaction

from app.models.internal_quote import (
    InternalQuote, InternalQuoteAlternative, InternalQuoteFamily,
    InternalQuoteExportFile, InternalQuoteArtifactHandoff, InternalQuoteAuditLog,
    InternalQuoteAttachment, InternalQuoteSection,
)


def product_root(db, quote):
    entry = db.get(InternalQuoteAlternative, quote.id)
    root = db.get(InternalQuote, entry.family_id) if entry else quote
    if root is None or root.factory_id != quote.factory_id:
        raise HTTPException(409, "报价方案所属产品不存在或厂区不一致")
    return root


def document_products(db, quote):
    root = product_root(db, quote)
    rows = list(db.scalars(select(InternalQuote).where(
        InternalQuote.factory_id == root.factory_id,
        InternalQuote.batch_id == (root.batch_id or root.id),
    ).order_by(InternalQuote.batch_position, InternalQuote.id)))
    return rows or [root]


def ensure_document_regions(roots, selected):
    """Check actual versions, including alternatives created before region locking."""
    if not any(root.quote_type == "multi_region" for root in roots):
        return
    if ({quote.region_code for quote in selected} != {"mainland", "indonesia"}
            or any(root.region_code != quote.region_code for root, quote in zip(roots, selected, strict=True))):
        raise HTTPException(409, "多地区报价须同时保留大陆价和印尼价，请选择与原产品地区一致的版本")


def document_id(db, quote):
    return document_products(db, quote)[0].id


def lock_documents(db, quotes):
    """Acquire before physical quote/family locks, including multi-target writes."""
    identities = sorted({f"{q.factory_id}:{document_id(db, q)}" for q in quotes})
    for identity in identities:
        lock_transaction(db, "internal-quote-document", identity)


def document_versions(db, quote):
    ids = {row.id for row in document_products(db, quote)}
    ids.update(db.scalars(select(InternalQuoteAlternative.quote_id).where(
        InternalQuoteAlternative.family_id.in_(ids))))
    return list(db.scalars(select(InternalQuote).where(
        InternalQuote.id.in_(ids), InternalQuote.factory_id == quote.factory_id).order_by(InternalQuote.id)))


def document_archive(db, quote):
    # Legacy whole-batch archives did not touch separately stored alternatives.
    owner = next((row for row in document_products(db, quote) if row.status == "archived"), None)
    if owner is None and quote.status == "archived":
        owner = quote
    return {"quote_id": owner.id, "revision": owner.header_revision,
            "reason": owner.archive_reason} if owner else None


def ensure_not_archived(db, quote):
    if document_archive(db, quote):
        raise HTTPException(409, "整单报价已归档，请先在报价首页或方案面板恢复整单，再继续操作")
    entry = db.get(InternalQuoteAlternative, quote.id)
    if entry and entry.archived:
        raise HTTPException(409, "方案版本已归档，请先恢复此版本后操作")


def document_counts(db, quote):
    roots = document_products(db, quote)
    root_ids = [root.id for root in roots]
    variants = list(db.scalars(select(InternalQuoteAlternative).where(
        InternalQuoteAlternative.family_id.in_(root_ids),
        ~InternalQuoteAlternative.quote_id.in_(root_ids),
    )))
    return len(roots), len(roots) + len(variants)


def document_list_condition():
    # Family roots are the product slots. Other versions remain accessible in
    # the document but must never become extra homepage rows or extra products.
    return ~select(InternalQuoteAlternative.quote_id).where(
        InternalQuoteAlternative.quote_id == InternalQuote.id,
        InternalQuoteAlternative.family_id != InternalQuote.id,
    ).exists()


def document_filter_condition(match):
    """A matching product/version finds its document, including old families."""
    root = aliased(InternalQuote)
    version = aliased(InternalQuote)
    entry = aliased(InternalQuoteAlternative)
    return or_(
        match(InternalQuote),
        select(root.id).where(root.factory_id == InternalQuote.factory_id,
                              root.batch_id == InternalQuote.batch_id, match(root)).exists(),
        select(version.id).join(entry, entry.quote_id == version.id).join(root, root.id == entry.family_id).where(
            root.factory_id == InternalQuote.factory_id,
            version.factory_id == InternalQuote.factory_id,
            root.batch_id == InternalQuote.batch_id,
            match(version),
        ).exists(),
    )


def clone_root_id(db, quote):
    """Comparison identity survives removal of any intermediate copy."""
    current = quote
    seen = {quote.id}
    while current.cloned_from_quote_id and current.cloned_from_quote_id not in seen:
        parent = db.get(InternalQuote, current.cloned_from_quote_id)
        if parent is None:
            # The original clone ID is immutable provenance. A deletion event
            # records the root even if the immediate source was itself a copy.
            return db.scalar(select(InternalQuoteAuditLog.detail).where(
                InternalQuoteAuditLog.quote_id == current.id,
                InternalQuoteAuditLog.factory_id == current.factory_id,
                InternalQuoteAuditLog.action == "clone_source_deleted",
            ).limit(1)) or current.id
        if parent.factory_id != quote.factory_id:
            break
        seen.add(parent.id)
        current = parent
    return current.id


def deletion_reason(db, quote, *, rows=None):
    if rows is None:
        rows = list(db.scalars(select(InternalQuote).where(
            InternalQuote.factory_id == quote.factory_id,
            InternalQuote.batch_id == (quote.batch_id or quote.id),
        ))) or [quote]
    ids = [row.id for row in rows]
    archived_ids = [row.id for row in rows if row.status == "archived"]
    archived_review = archived_ids and db.scalar(select(InternalQuoteSection.id).where(
        InternalQuoteSection.quote_id.in_(archived_ids),
        InternalQuoteSection.status.in_(("pending_review", "na_pending")),
    ).limit(1))
    if archived_review or any(
        row.status in {"released", "fully_approved", "exported", "final_reviewing", "pending_review", "section_reviewing"}
        or row.final_release_status in {"approved", "issued", "pending", "output"}
        or row.final_release_revision > 0 for row in rows
    ):
        return "已提交、已放行或已输出的报价不能删除，请使用归档保留审计记录"
    for model in (InternalQuoteExportFile, InternalQuoteArtifactHandoff):
        if db.scalar(select(model.id).where(model.quote_id.in_(ids)).limit(1)):
            return "已导出或已交接的报价不能删除，请使用归档保留审计记录"
    entries = list(db.scalars(select(InternalQuoteAlternative).where(InternalQuoteAlternative.quote_id.in_(ids))))
    if any(row.issued_at or row.reported_at for row in entries):
        return "已输出或已报客的方案版本不能删除，请使用归档"
    if db.scalar(select(InternalQuoteFamily.id).where(InternalQuoteFamily.selected_quote_id.in_(ids)).limit(1)):
        return "客户采用的版本不能删除，请保留采用记录"
    if db.scalar(select(InternalQuoteAlternative.quote_id).where(
        InternalQuoteAlternative.source_quote_id.in_(ids), ~InternalQuoteAlternative.quote_id.in_(ids),
    ).limit(1)):
        return "已有后续方案或版本，不能删除来源资料，请归档"
    if db.scalar(select(InternalQuoteAlternative.quote_id).where(
        InternalQuoteAlternative.family_id.in_(ids), ~InternalQuoteAlternative.quote_id.in_(ids),
    ).limit(1)):
        return "本产品仍有其他方案版本，请先清理未使用草稿或归档"
    # Only /clone and /clone-document record a matching clone event. History
    # references and unknown legacy links must not silently become deletable.
    independent = select(InternalQuoteAuditLog.id).where(
        InternalQuoteAuditLog.quote_id == InternalQuote.id,
        InternalQuoteAuditLog.factory_id == quote.factory_id,
        InternalQuoteAuditLog.action == "clone",
        InternalQuoteAuditLog.detail == InternalQuote.cloned_from_quote_id,
    ).exists()
    if db.scalar(select(InternalQuote.id).where(
        InternalQuote.cloned_from_quote_id.in_(ids), ~InternalQuote.id.in_(ids),
        or_(InternalQuote.factory_id != quote.factory_id, ~independent),
    ).limit(1)):
        return "其他报价仍引用来源资料，不能删除，请归档"
    # Each history_reference event already contains all whole-product and component
    # sources, including older records without a cloned_from_quote_id. Exclude the
    # deleting batch itself and verify exact IDs, not mentions in a name or remark.
    references = db.scalars(select(InternalQuoteAuditLog.detail).join(
        InternalQuote, InternalQuote.id == InternalQuoteAuditLog.quote_id,
    ).where(
        InternalQuoteAuditLog.action == "history_reference",
        InternalQuoteAuditLog.factory_id == quote.factory_id,
        ~InternalQuoteAuditLog.quote_id.in_(ids),
        or_(*(InternalQuoteAuditLog.detail.contains(key, autoescape=True) for key in ids)),
    ))
    for detail in references:
        try:
            sources = json.loads(detail)
        except (TypeError, ValueError):
            sources = None
        if not isinstance(sources, list) or any(not isinstance(item, dict) or item.get("quote_id") in ids for item in sources):
            return "其他报价的历史产品或配件仍引用来源资料，不能删除，请归档"
    # Legacy single-quote copies could retain embedded image IDs owned by
    # the source. Never remove the last copy of such a file.
    if db.scalar(select(InternalQuoteSection.id).join(
        InternalQuote, InternalQuote.id == InternalQuoteSection.quote_id,
    ).join(
        InternalQuoteAttachment, InternalQuoteAttachment.quote_id == InternalQuote.cloned_from_quote_id,
    ).where(
        InternalQuote.cloned_from_quote_id.in_(ids), ~InternalQuote.id.in_(ids),
        InternalQuoteSection.payload_json.contains(InternalQuoteAttachment.id),
    ).limit(1)):
        return "旧版副本仍引用原报价的附件，不能删除，请归档"
    return ""
