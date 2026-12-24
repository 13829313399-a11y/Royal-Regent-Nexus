"""Small, read-only projection of the selected product versions in a quotation."""
import re
from decimal import Decimal, DecimalException

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.internal_quote import InternalQuote, InternalQuoteAlternative, InternalQuoteReferenceSet
from app.schemas.internal_quote import (
    InternalQuoteReadinessBlocker, InternalQuoteSeriesPartOut, InternalQuoteSeriesRowOut,
)
from app.services import internal_quote as native
from app.services.internal_quote_calculator import CalculationInputError, decimal_text

# Same accepted full-string forms as parseTargetPrice in priceInputs.ts.
_CURRENCY = r"(HKD|HK\$|HKS|USD|US\$|RMB|CNY|¥|￥)"
_AMOUNT = r"((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)"


def _number(raw):
    try:
        value = Decimal(str(raw))
    except DecimalException:
        return None
    return value if value.is_finite() and value >= 0 else None


def _target_usd(text, hkd_usd, rmb_hkd):
    value = text.strip().upper().replace("，", ",")
    match = re.fullmatch(_CURRENCY + r"\s*" + _AMOUNT, value)
    if match:
        code, raw = match.groups()
    else:
        match = re.fullmatch(_AMOUNT + r"\s*" + _CURRENCY, value)
        if not match:
            return None
        raw, code = match.groups()
    price = Decimal(raw.replace(",", ""))
    if code in {"USD", "US$"}:
        return decimal_text(price)
    if code in {"RMB", "CNY", "¥", "￥"}:
        if not rmb_hkd:
            return None
        price /= rmb_hkd
    return decimal_text(price / hkd_usd) if hkd_usd else None


def _block(row, state, name, reason, code=""):
    row.blockers.append(InternalQuoteReadinessBlocker(
        state=state, section_name=name, reason=reason, section_code=code,
    ))


def _parts(shipping):
    if not isinstance(shipping, dict):
        raise ValueError("invalid saved pricing")
    if shipping.get("pricing_mode") != "component":
        return []
    groups = shipping.get("pricing_groups")
    if not isinstance(groups, list) or not groups:
        raise ValueError("missing component breakdown")
    parts = []
    for index, group in enumerate([*groups, shipping.get("global_pricing")]):
        packaging = index == len(groups)
        if not isinstance(group, dict) or _number(group.get("cost_hkd")) is None or not _number(group.get("markup")):
            raise ValueError("incomplete component breakdown")
        parts.append(InternalQuoteSeriesPartOut(
            kind="packaging" if packaging else "main" if index == 0 else "accessory",
            name="共用包装" if packaging else group["name"],
            cost_hkd=str(group["cost_hkd"]), markup=str(group["markup"]),
        ))
    return parts


def _project(db, user, quote, row, sections, reference):
    fx = native._json_object(reference.snapshot_json).get("fx") if reference else None
    fx = fx if isinstance(fx, dict) else {}
    hkd_usd = _number(fx.get("hkd_usd"))
    rmb_hkd = _number(fx.get("rmb_hkd"))
    try:
        row.target_usd = _target_usd(row.target_text, hkd_usd, rmb_hkd)
    except DecimalException:
        # Historical free text can exceed the precision supported by a price.
        row.target_usd = None
    if not row.frozen:
        readiness = native.quote_readiness(db, quote, sections)
        row.blockers.extend(InternalQuoteReadinessBlocker(**item) for item in readiness["blockers"])
        if not readiness["required_sections"]:
            _block(row, "empty", "参与部门", "未找到参与部门")
        if native.quote_formula_mismatches(quote, sections):
            _block(row, "formula", "公式", "请按当前公式重算", "formula")
    if not reference or not hkd_usd or not rmb_hkd:
        _block(row, "reference", "参考资料", "缺少有效汇率或参考快照，请核对原报价")
    if row.blockers:
        return

    if row.frozen:
        # Never calculate the value of a frozen file using today's formula.
        manifest = native._json_object(quote.final_submission_manifest_json)
        if manifest.get("quote_id") != quote.id or manifest.get("reference_snapshot_id") != reference.id:
            raise ValueError("mismatched frozen summary")
        rr2 = manifest["rr2_cost_summary"]
        if not isinstance(rr2, dict) or not isinstance(rr2.get("t1"), list) or not all(
            isinstance(item, dict) for item in rr2["t1"]
        ):
            raise ValueError("invalid frozen summary")
        cost = _number(manifest["cost_context"]["factory_price_hkd"])
        price = _number(native._authoritative_factory_quote(rr2, []))
    else:
        summary = native.get_quote_summary(db, quote.id, user, read_only=True)
        rr2 = summary["rr2_cost_summary"]
        cost = _number(summary["factory_price_hkd"])
        price = _number(summary["authoritative_factory_quote_hkd"])
    if price is None or cost is None:
        raise ValueError("missing saved price")
    pricing = rr2["shipping_pricing"]
    parts = _parts(pricing)
    # Historical manifests can predate the MOQ selector. Never infer a tier
    # from current defaults when comparing a frozen version.
    row.active_markup_moq = pricing.get("active_markup_moq")
    row.markup = pricing.get("markup")
    row.rmb_hkd, row.hkd_usd = str(rmb_hkd), str(hkd_usd)
    # Compare the same four-place USD amounts that the overview displays.
    usd = decimal_text(price / hkd_usd)
    if row.target_usd is not None:
        row.difference_usd = decimal_text(Decimal(usd) - Decimal(row.target_usd))
    freight = _number(rr2.get("indonesia_freight_hkd"))
    tax = _number(rr2["shipping_pricing"].get("additional_tax_hkd"))
    row.cost_hkd, row.quote_hkd, row.quote_usd = decimal_text(cost), decimal_text(price), usd
    row.indonesia_freight_hkd = decimal_text(freight) if freight is not None else None
    row.additional_tax_hkd = decimal_text(tax) if tax is not None else None
    row.parts = parts


def series_overview(db: Session, quote_id: str, user, *, only_current: bool = False) -> list[InternalQuoteSeriesRowOut]:
    anchor = native._get_quote(db, quote_id)
    native.ensure_quote_read(db, user, anchor.factory_id)
    native.ensure_quote_permission(db, user, "internal_quote:summary_read", anchor.factory_id, native.ALL_QUOTE_DEPARTMENTS)
    if only_current:
        roots, selected, warnings = [native.product_root(db, anchor)], [anchor], {}
    else:
        _, roots, selected, warnings = native.select_batch_versions(db, anchor, user)
    if any(q.factory_id != anchor.factory_id for q in selected):
        raise HTTPException(409, "报价产品厂区不一致，请重新读取")
    sections = native._list_quote_sections(db, selected)
    alternatives = {a.quote_id: a for a in db.scalars(select(InternalQuoteAlternative).where(
        InternalQuoteAlternative.quote_id.in_([q.id for q in selected])
    ))}
    references = {ref.id: ref for ref in db.scalars(select(InternalQuoteReferenceSet).where(
        InternalQuoteReferenceSet.id.in_([q.reference_snapshot_id for q in selected])
    ))}
    # Keep scalar snapshots independent of subsequent ORM refreshes.
    versions = {q.id: (q.header_revision, q.status, bool(alternatives.get(q.id) and alternatives[q.id].archived))
                for q in selected}
    root_states = {root.id: (root.header_revision, root.status) for root in roots}
    archived = any(root.status == "archived" for root in roots)
    rows = []
    for root, quote in zip(roots, selected, strict=True):
        alternative = alternatives.get(quote.id)
        row = InternalQuoteSeriesRowOut(
            quote_id=quote.id, header_revision=quote.header_revision, position=root.batch_position or 1,
            product_name=quote.product_name, customer=quote.customer, region_code=quote.region_code or "",
            scenario_name=alternative.scenario_name if alternative else "原方案",
            version_label=quote.version_label, qty=quote.qty, target_text=quote.target_customer_price or "",
            frozen=quote.module_version == "v4" and quote.final_release_status == "issued",
            archived=archived or quote.status == "archived" or bool(alternative and alternative.archived),
        )
        rows.append(row)
        if row.archived:
            _block(row, "archived", "归档", "请先恢复已归档的报价或版本")
            continue
        if root.quote_type == "multi_region" and quote.region_code != root.region_code:
            _block(row, "region", "地区", "方案地区与原产品不一致，请重新选择版本")
            continue
        if quote.id in warnings:
            _block(row, "version", "版本", warnings[quote.id])
            continue
        reference = references.get(quote.reference_snapshot_id)
        if reference and (reference.quote_id != quote.id or reference.factory_id != quote.factory_id):
            reference = None
        try:
            _project(db, user, quote, row, sections.get(quote.id, []), reference)
        except HTTPException as error:
            if error.status_code not in (400, 409):
                raise
            _block(row, "incomplete", "核价", "请打开本款核对已保存的资料")
        except (CalculationInputError, DecimalException, ValueError, KeyError, TypeError):
            _block(row, "incomplete", "核价", "保存的核价资料不完整，请核对原报价")

    # A concurrent edit could have landed between the header and summary reads.
    current = {identity: (revision, status, bool(hidden)) for identity, revision, status, hidden in db.execute(
        select(InternalQuote.id, InternalQuote.header_revision, InternalQuote.status, InternalQuoteAlternative.archived)
        .outerjoin(InternalQuoteAlternative, InternalQuoteAlternative.quote_id == InternalQuote.id)
        .where(InternalQuote.factory_id == anchor.factory_id, InternalQuote.id.in_(versions.keys() | root_states.keys()))
    )}
    if (any(current.get(key) != values for key, values in versions.items())
            or any(current.get(key, ())[:2] != values for key, values in root_states.items())):
        raise HTTPException(409, "读取期间报价已变更，请刷新总览")
    return rows
