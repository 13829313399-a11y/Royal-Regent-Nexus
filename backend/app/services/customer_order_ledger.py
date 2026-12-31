"""Order ledger operations. Existing PO parsers and workbook writers are reused unchanged."""
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from hashlib import sha256
import json
import re
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.models.customer_order_ledger import (
    OrderLedgerLine as Line, OrderLedgerVersion as Version,
    OrderLedgerSource as Source, OrderLedgerLineSource as LineSource,
    OrderLedgerDispatch as Dispatch, OrderLedgerShipment as Shipment,
    OrderLedgerShipmentReversal as Reversal,
    OrderLedgerIdentity as Identity,
)
from app.services.auth import now_text
from app.services.customer_order_regional import is_jakks
from app.services.huaxing_order_legacy.edu_schedule import normalize_edu_item, full_edu_item

RECIPIENTS = {"pmc": ("pmc-warehouse",), "warehouse": ("pmc-warehouse", "warehouse"), "injection": ("production", "molding")}
PUBLIC_FIELDS = (
    "po_no", "contract_no", "product_name_zh", "product_name_en", "quantity",
    "requested_ship_date", "packaging", "units_per_carton", "carton_count",
    "standard", "customer_q", "line_q", "country", "note",
    "manual", "label", "customer_label", "carton_mark", "fabric_label", "date_code",
    "barcode", "parent_product_no", "port", "printing_requirement", "contact",
    "merchandiser", "customer_release_no", "recheck_notice",
)
IMPORT_METADATA_FIELDS = {
    "id", "status", "status_label", "issues", "lineage", "source_po_file_name", "received_date",
    "input_template", "target_template", "item_sheet_name", "source_kind", "import_controls",
    "intake_notice", "related_order_id",
}


def uid() -> str:
    return uuid4().hex


def actor_name(user) -> str:
    return f"{user.display_name or user.username} ({user.id})"


def json_copy(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def digest(value) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def _edu_identity_key(row: dict, product: str, *, legacy_po: bool = False) -> str | None:
    from app.services.huaxing_order_legacy.edu_schedule import normalize_edu_po
    contract, po = (str(row.get(key) or "").strip().casefold() for key in ("contract_no", "po_no"))
    if not legacy_po:
        po = normalize_edu_po(po).casefold()
    return digest(["edu-po", contract, po, product]) if contract or po else None


def identity_for(row: dict, customer: str) -> str:
    product = str(row.get("product_no") or "").strip().casefold()
    if customer == 'caixing' and row.get('caixing_mix_no'):
        return digest(['caixing-mix', str(row.get('reference_no') or row.get('contract_no') or '').strip().casefold(),
                       str(row.get('po_no') or '').strip().casefold(), str(row['caixing_mix_no']).strip().casefold(), product])
    if customer == "edu":
        # EDUHX is allocated from a user's workbook; it is a display reference, not a PO identity.
        identity = _edu_identity_key(row, full_edu_item(product, row.get('source_product_no')).casefold())
        if identity is None:
            raise HTTPException(400, "EDU 保存订单需要客户合同号或客户 PO，不能仅使用底表续编号")
        return identity
    reference = str(row.get("reference_no") or row.get("contract_no") or row.get("po_no") or "").strip().casefold()
    return digest([reference, product])


def resolve_existing_line(db: Session, factory: str, customer: str, row: dict,
                          identity: str | None = None) -> Line | None:
    """Resolve EDU's old suffixed identities without rewriting their stored evidence."""
    identity = identity or identity_for(row, customer)
    alias = db.get(Identity, (factory, customer, identity))
    direct = db.get(Line, alias.line_id) if alias else db.scalar(select(Line).where(
        Line.factory_id == factory, Line.customer_code == customer, Line.identity_key == identity))
    if customer != "edu":
        return direct
    if direct is not None and (direct.factory_id != factory or direct.customer_code != customer):
        raise HTTPException(409, "EDU 订单身份归属异常，请先核对当前厂区台账")

    product = normalize_edu_item(row.get("product_no")).casefold()
    # Every full SKU can own an old annotated-PO identity. Only the evidenced
    # short layout may also match legacy four-digit product representations.
    has_legacy_tail = normalize_edu_item(product + "0000").casefold() == product
    stored_product = func.lower(func.trim(Line.product_no))
    product_scope = or_(stored_product == product, stored_product.like(product + "____")) if has_legacy_tail else stored_product == product
    scoped = {line.id: line for line in db.scalars(select(Line).where(
        Line.factory_id == factory, Line.customer_code == customer,
        product_scope))
        if normalize_edu_item(line.product_no).casefold() == product}
    candidates = {}
    if scoped:
        owned = {line.id: {line.identity_key} for line in scoped.values()}
        complete_identities = {line.id: set() for line in scoped.values()}
        for item in db.scalars(select(Identity).where(Identity.factory_id == factory,
                Identity.customer_code == customer, Identity.line_id.in_(scoped))):
            owned[item.line_id].add(item.identity_key)

        def consider(line_id: str, data: dict) -> None:
            old_product = str(data.get("product_no") or scoped[line_id].product_no).strip().casefold()
            raw = _edu_identity_key(data, old_product)
            normalized = _edu_identity_key(data, normalize_edu_item(old_product).casefold())
            # A snapshot is evidence only for an identity this line actually owns. This also
            # resolves previous contract/PO aliases retained by explicit reconciliation.
            complete = full_edu_item(old_product, data.get('source_product_no')).casefold()
            exact = _edu_identity_key(data, complete)
            legacy = {_edu_identity_key(data, p, legacy_po=True) for p in (old_product, normalize_edu_item(old_product).casefold(), complete)}
            proven = bool(({raw, normalized, exact} | legacy) & owned[line_id])
            if proven and complete != product:
                complete_identities[line_id].add(complete)
            if exact == identity and proven:
                candidates[line_id] = scoped[line_id]

        for line in scoped.values():
            consider(line.id, line.data)
        for line_id, data in db.execute(select(Version.line_id, Version.data).where(Version.line_id.in_(scoped))):
            consider(line_id, data)
        if any(len(complete_identities[line_id]) > 1 for line_id in candidates):
            raise HTTPException(409, "EDU 多条历史订单完整货号来源冲突；不能复用混合了不同尾码的历史记录")
    if direct is not None and direct.id not in candidates:
        raise HTTPException(409, "EDU 多条历史订单身份索引与完整货号证据不一致；不能自动关联")
    wanted = full_edu_item(row.get('product_no'), row.get('source_product_no')).casefold()
    if not candidates:
        same_order = [line for line in scoped.values() if _edu_identity_key(line.data, product) == _edu_identity_key(row, product)]
        uncertain = [line for line in same_order if wanted == product or
            full_edu_item(line.product_no, line.data.get('source_product_no')).casefold() == product]
        if uncertain:
            raise HTTPException(409, "EDU 匹配到多条历史订单或短货号尚未核实；请补充完整货号，不能自动关联")
    if len(candidates) > 1:
        raise HTTPException(409, "EDU 同一客户合同 / PO / 完整货号匹配到多条历史订单，请先核对，不能自动合并或重复建单")
    return next(iter(candidates.values()), None)


def _same_edu_import_representation(key: str, data: dict, line: Line) -> bool:
    if key == 'po_no':
        from app.services.huaxing_order_legacy.edu_schedule import normalize_edu_po
        return normalize_edu_po(data.get(key)).casefold() == normalize_edu_po(line.data.get(key)).casefold()
    if key == "edu_reservation_row":
        return True  # An uploaded workbook coordinate is not a persisted order fact.
    if key in {"source_order_date", "source_ship_date"} and not line.data.get(key):
        return True  # Older previews did not expose this original-source metadata.
    if key == "units_per_carton":
        def pack(value):
            text = str(value or "").strip()
            composite = re.fullmatch(r"\d+\s*/\s*(\d+)", text)
            try:
                result = Decimal(composite[1] if composite else text.replace(",", ""))
                return result if result.is_finite() and result > 0 else None
            except InvalidOperation:
                return None
        old, new = pack(line.data.get(key)), pack(data.get(key))
        return old is not None and old == new
    if key not in {"product_no", "source_product_no"}:
        return False
    old = full_edu_item(line.data.get('product_no') or line.product_no, line.data.get('source_product_no'))
    new = full_edu_item(data.get('product_no'), data.get('source_product_no'))
    return old.casefold() == new.casefold()



def _is_360_legacy_number_mapping(line: Line, data: dict) -> bool:
    """Identify the evidenced old Huakang A mapping for an explicit revision prompt only."""
    if line.factory_id != "huakang-a" or line.customer_code != "360":
        return False
    old = line.data
    text = lambda value: str(value or "").strip().casefold()
    reference = text(data.get("reference_no"))
    release = text(data.get("customer_release_no"))
    return bool(
        re.fullmatch(r"rl-\d+-\d+", reference)
        and release and release != reference
        and text(line.reference_no) == reference == text(old.get("reference_no"))
        and text(line.product_no) == text(data.get("product_no"))
        and text(old.get("po_no")) == reference == text(data.get("contract_no"))
        and text(old.get("contract_no")) == release == text(data.get("production_no"))
        and text(old.get("production_no")) in {"", reference, release}
        and text(old.get("customer_release_no")) in {"", release}
        and text(data.get("po_no")) != reference
    )


def _same_360_shipping_item_representation(key: str, data: dict, line: Line) -> bool:
    """Allow a newly exposed deterministic display code without revising old facts."""
    if (key != "shipping_item" or line.factory_id != "huakang-a" or line.customer_code != "360"
            or line.data.get(key) not in (None, "")):
        return False
    from app.services.customer_order_360_shipping_item import derive_shipping_item
    # Use the persisted product identity, not a proposed replacement, and keep
    # exact string equality so leading zeroes/manual alternatives are protected.
    return data.get(key) == derive_shipping_item(line.product_no)


def _same_jakks_source_metadata(key: str, data: dict, line: Line) -> bool:
    if key not in {'confirmation_no', 'source_line_no'} or not is_jakks(line.factory_id, line.customer_code):
        return False
    old = line.data
    if old.get(key) not in (None, ''):
        return False
    confirmation, source_line = data.get('confirmation_no'), data.get('source_line_no')
    return (bool(confirmation and source_line)
            and line.reference_no == data.get('reference_no') == f'{confirmation}-{source_line}'
            and all(str(old.get(k) or '') == str(data.get(k) or '') and data.get(k)
                    for k in ('contract_no', 'po_no', 'product_no')))


def number(value, *, optional=False) -> Decimal | None:
    if optional and (value is None or str(value).strip() == ""):
        return None
    try:
        result = Decimal(str(value).replace(",", "").strip())
        if not result.is_finite() or result <= 0 or result >= Decimal("100000000000000") or result.as_tuple().exponent < -4:
            raise ValueError()
        return result
    except (InvalidOperation, ValueError):
        raise HTTPException(400, "数量必须大于 0，最多保留 4 位小数，且小于 100 万亿")


def decimal_text(value) -> str:
    return "" if value is None else format(value, "f").rstrip("0").rstrip(".") if "." in format(value, "f") else format(value, "f")


def get_line(db: Session, factory_id: str, line_id: str) -> Line:
    line = db.scalar(select(Line).where(Line.id == line_id, Line.factory_id == factory_id))
    if not line:
        raise HTTPException(404, "当前厂区中没有此订单")
    return line


def lock_line(db: Session, line: Line, expected: int) -> None:
    result = db.execute(update(Line).where(Line.id == line.id, Line.revision == expected).values(
        revision=Line.revision + 1, updated_at=now_text(),
    ), execution_options={"synchronize_session": False})
    if result.rowcount != 1:
        raise HTTPException(409, "订单已被其他操作更新，请刷新后重试")
    db.refresh(line)
    # The revision lock is a SQL UPDATE, so include it in the transaction outbox
    # even when no ORM field is dirty (for example a dispatch-only revision).
    from app.services.qc_dossier_events import mark
    mark(db, line)


def line_out(db: Session, line: Line, *, dispatch_versions=None) -> dict:
    cutting_status = {}
    if dispatch_versions is None:
        sent, current, cutting_sent = db.execute(select(
            select(Dispatch.id).where(Dispatch.line_id == line.id).exists(),
            select(Dispatch.id).where(Dispatch.line_id == line.id, Dispatch.version == line.version).exists(),
            select(Dispatch.id).where(Dispatch.factory_id == line.factory_id, Dispatch.line_id == line.id,
                                      Dispatch.version == line.version, Dispatch.recipient == 'cutting').exists(),
        )).one()
        if line.factory_id == 'huakang-c':
            cutting_status['cutting_dispatched'] = cutting_sent
        dispatch_status = "sent" if current else "changed" if sent else "unsent"
    else:
        dispatch_status = "unsent" if not dispatch_versions else "sent" if line.version in dispatch_versions else "changed"
    remaining = None if line.quantity is None else line.quantity - line.shipped_quantity
    return {
        "id": line.id, "factory_id": line.factory_id, "customer_code": line.customer_code,
        "customer_name": line.customer_name, "reference_no": line.reference_no,
        "product_no": line.product_no, "quantity": decimal_text(line.quantity),
        "shipped_quantity": decimal_text(line.shipped_quantity),
        "remaining_quantity": "0" if line.status == "cancelled" else decimal_text(remaining),
        "status": line.status, "version": line.version, "revision": line.revision,
        "dispatch_status": dispatch_status, **cutting_status,
        "data": line.data, "created_at": line.created_at, "updated_at": line.updated_at,
    }


def record_version(db: Session, line: Line, reason: str, actor: str) -> None:
    db.add(Version(id=uid(), line_id=line.id, version=line.version, data={
        **deepcopy(line.data), "status": line.status,
    }, reason=reason, actor=actor, created_at=now_text()))


def dispatch_out(item: Dispatch) -> dict:
    return {key: getattr(item, key) for key in (
        "id", "line_id", "factory_id", "recipient", "version", "snapshot", "actor",
        "created_at", "received_at", "received_by",
    )} | {"status": "received" if item.received_at else "sent"}


def publish(db: Session, line: Line, recipients, actor: str, reason="", *, receive_first_cutting=False,
            cutting_note_from=None) -> None:
    for recipient in set(recipients):
        existing = db.scalar(select(Dispatch.id).where(Dispatch.line_id == line.id, Dispatch.version == line.version, Dispatch.recipient == recipient))
        if existing:
            continue
        # Downstream sees an explicit operational whitelist, never a whole PO/price payload.
        snapshot = {key: line.data.get(key, "") for key in PUBLIC_FIELDS}
        snapshot.update(factory_id=line.factory_id, customer_code=line.customer_code,
            customer_name=line.customer_name, reference_no=line.reference_no, product_no=line.product_no,
            quantity=decimal_text(line.quantity), status=line.status, version=line.version, change_reason=reason,
            shipped_quantity=decimal_text(line.shipped_quantity),
            remaining_quantity="0" if line.status == "cancelled" else decimal_text(None if line.quantity is None else line.quantity - line.shipped_quantity),
            history_cutoff_date=line.data.get("history_migration", {}).get("cutoff_date", ""))
        item = Dispatch(id=uid(), line_id=line.id, factory_id=line.factory_id, recipient=recipient,
            version=line.version, snapshot=json_copy(snapshot), actor=actor, created_at=now_text(), received_at="", received_by="")
        if receive_first_cutting and recipient == 'cutting':
            from app.services.cutting_orders import add_dispatch_with_first_receipt
            add_dispatch_with_first_receipt(db, item)
        elif cutting_note_from is not None and recipient == 'cutting' and line.factory_id == 'huakang-c':
            from app.services.cutting_orders import add_dispatch_with_note_receipt
            add_dispatch_with_note_receipt(db, item, cutting_note_from)
        else:
            db.add(item)


def _existing_recipients(db: Session, line: Line):
    return db.scalars(select(Dispatch.recipient).where(Dispatch.line_id == line.id).distinct()).all()



def _jakks_contract_transition(line, data, qty):
    """A proven unshipped SUP/formal pair is one order, not two intake variants."""
    if (not is_jakks(line.factory_id, line.customer_code) or line.status != 'active'
            or line.shipped_quantity or qty != line.quantity):
        return ''
    old = line.data
    incoming_sup = data.get('order_type') == '补充合同'
    stored_sup = old.get('order_type') == '补充合同'
    if incoming_sup == stored_sup or data.get('document_kind') == 'cancellation':
        return ''
    for field in ('contract_no', 'po_no', 'reference_no', 'product_no', 'requested_ship_date', 'confirmation_no', 'source_line_no'):
        if not data.get(field) or str(data[field]).strip() != str(old.get(field) or '').strip():
            return ''
    allowed = {'order_type', 'document_kind', 'unit_price_hkd', 'amount_hkd', 'unit_price_usd', 'amount_usd', 'price_basis'}
    if any(old.get(k) not in (None, '') and data.get(k) not in (None, '') and data[k] != old[k]
           for k in data if k not in IMPORT_METADATA_FIELDS and k not in allowed):
        return ''
    return 'upgrade' if stored_sup else 'earlier-supplement'

def _apply_jakks_cancellation(db, row, factory, customer, actor, sources, peers, authorize_dispatch):
    """Amend a uniquely proven original line; notices never create ledger orders."""
    from types import SimpleNamespace
    from .customer_order_jakks_unified import cancellation_matches, is_shipped
    notice_key = digest(['jakks-applied-cancellation', {k: row.get(k) for k in
        ('contract_no','po_no','reference_no','product_no','quantity','requested_ship_date')}])
    alias = db.get(Identity, (factory, customer, notice_key))
    if alias:
        # A replay after explicit restoration is historical evidence, not a new cancellation.
        return db.get(Line, alias.line_id), ''
    scoped = db.scalars(select(Line).where(Line.factory_id == factory, Line.customer_code == customer)).all()
    candidates = []
    for line in scoped:
        if line.data.get('document_kind') == 'cancellation':
            continue  # Preserve old standalone notices as historical evidence.
        candidates.append(SimpleNamespace(line=line, row=line.id, order_type=line.data.get('order_type',''),
            contract_no=line.data.get('contract_no',''), po_no=line.data.get('po_no',''),
            reference_no=line.reference_no, product_no=line.product_no, quantity=line.quantity,
            requested_ship_date=line.data.get('requested_ship_date',''),
            extras={'shipped_evidence': bool(line.shipped_quantity)}))
    matches = cancellation_matches(row, candidates)
    if len(matches) != 1 or is_shipped(matches[0]):
        return None, f"{row.get('reference_no','')}：台账未唯一匹配未走货原订单，取消未应用；未新增订单。"
    target = matches[0]
    claims = {r.get('source_line_no') for r in peers
        if any(m.row == target.row for m in cancellation_matches(r, candidates))}
    if len(claims) > 1:
        return None, f"{row.get('reference_no','')}：多个取消批次对应同一原订单，未改写台账。"
    line = target.line
    if line.status != 'cancelled':
        lock_line(db, line, line.revision)
        if line.shipped_quantity:
            return None, f"{line.reference_no}：原订单已有走货，取消未应用。"
        if _existing_recipients(db, line):
            if authorize_dispatch is None:
                return None, f"{line.reference_no}：原订单已有发送记录，请在台账取消；本次未改写。"
            authorize_dispatch()
        old_facts = {k:v for k,v in line.data.items() if k not in IMPORT_METADATA_FIELDS}
        old_variant = digest(['intake-variant', line.identity_key, old_facts])
        if db.get(Identity, (factory, customer, old_variant)) is None:
            db.add(Identity(factory_id=factory, customer_code=customer, identity_key=old_variant, line_id=line.id))
        line.status = 'cancelled'
        line.data = {**line.data, 'intake_notice': '已按取消 PO 在原订单取消，原数量、资料和历史版本保留。'}
        line.version += 1
        record_version(db, line, '取消 PO 匹配原订单，原位取消', actor)
        publish(db, line, _existing_recipients(db, line), actor, '取消 PO 匹配原订单，原位取消')
    db.add(Identity(factory_id=factory, customer_code=customer, identity_key=notice_key, line_id=line.id))
    # The numbered original-PO identity can also refer to the legacy bare SO.
    normal_key = identity_for(row, customer)
    if db.get(Identity, (factory, customer, normal_key)) is None:
        db.add(Identity(factory_id=factory, customer_code=customer, identity_key=normal_key, line_id=line.id))
    for source in sources:
        if db.get(LineSource, (line.id, source.id)) is None:
            db.add(LineSource(line_id=line.id, source_id=source.id))
    db.flush()
    return line, ''


def _same_zuru_contact_representation(db, key, row, line, sources):
    """Same original PDF, corrected physical cell; do not duplicate or amend an old order."""
    if (key != 'merchandiser' or line.customer_code != 'zuru'
            or not isinstance(row.get('_zuru_legacy_merchandiser'), str)
            or row.get('merchandiser') != row.get('_zuru_source_merchandiser')
            or row['_zuru_legacy_merchandiser'] != line.data.get('merchandiser')):
        return False
    original_name = str(line.data.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
    return any(source.kind != 'schedule' and source.file_name == original_name
               and source.sha256 == row.get('_zuru_source_sha256')
               and db.get(LineSource, (line.id, source.id)) is not None for source in sources)


def _seasons_parser_replay_fields(db, row, line, sources):
    """Prove an old display extraction from the same linked original, not a revision."""
    if line.factory_id not in {'huaxing', 'huakang-d'} or line.customer_code != 'seasons':
        return set()
    legacy, current = row.get('_seasons_legacy_fields'), row.get('_seasons_source_fields')
    if not isinstance(legacy, dict) or not isinstance(current, dict):
        return set()
    original_name = str(line.data.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
    if not any(source.kind != 'schedule' and source.file_name == original_name
               and source.sha256 == row.get('_seasons_source_sha256')
               and db.get(LineSource, (line.id, source.id)) is not None for source in sources):
        return set()
    return {key for key in ('product_name_en', 'product_name_zh', 'packaging', 'standard', 'reference_no', 'po_no', 'production_no')
            if key in legacy and key in current and row.get(key) == current[key]
            and line.data.get(key) == legacy[key]}


def _goliath_parser_replay_fields(db, row, line, sources):
    """Recognize only a source-proven customer-PO extraction correction."""
    if line.factory_id != 'huadeng' or line.customer_code != 'goliath':
        return set()
    legacy, current = row.get('_goliath_legacy_po_no'), row.get('_goliath_source_po_no')
    if (not isinstance(legacy, str) or not isinstance(current, str) or not current
            or legacy == current or row.get('po_no') != current or line.data.get('po_no') != legacy):
        return set()
    original_name = str(line.data.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
    current_name = str(row.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
    if not original_name or current_name != original_name:
        return set()
    if not any(source.kind != 'schedule' and source.file_name == original_name
               and source.sha256 == row.get('_goliath_source_sha256')
               and db.get(LineSource, (line.id, source.id)) is not None for source in sources):
        return set()
    return {'po_no'}


def _disney_parser_replay_fields(db, row, line, sources):
    """Previously omitted USD facts from the same PO are not another order."""
    if line.factory_id not in {'huaxing', 'huakang-d'} or line.customer_code != 'disney':
        return set()
    prices = row.get('_disney_source_prices')
    if (not isinstance(prices, dict) or not prices.get('unit_price_usd')
            or any(row.get(k) != v for k, v in prices.items())
            or any(line.data.get(k) not in (None, '') for k in ('unit_price_usd', 'amount_usd'))
            or any(line.data.get(k) != prices.get(k) for k in ('unit_price_hkd', 'amount_hkd'))):
        return set()
    original_name = str(line.data.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
    current_name = str(row.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
    if not original_name or original_name != current_name:
        return set()
    if not any(source.kind != 'schedule' and source.file_name == original_name
               and source.sha256 == row.get('_disney_source_sha256')
               and db.get(LineSource, (line.id, source.id)) is not None for source in sources):
        return set()
    return {'unit_price_usd', 'amount_usd'}


def _maxx_parser_replay_fields(db, row, line, sources):
    """Newly recognized original USD facts do not create another MAXX order."""
    if (line.factory_id, line.customer_code) != ('huaxing', 'maxx'):
        return set()
    prices = row.get('_maxx_source_usd_prices') or {}
    missing = {field for field in ('unit_price_usd', 'amount_usd')
               if prices.get(field) and row.get(field) == prices[field] and line.data.get(field) in (None, '')}
    return missing if missing and _same_named_po_source(db, line, row, sources) else set()


def _360_price_reference_replay_fields(db, row, line, sources):
    if (line.factory_id, line.customer_code) != ('huakang-a', '360'):
        return set()
    if not row.get('po_price_source') or not isinstance(row.get('po_price_values'), dict):
        return set()
    original_name = str(line.data.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
    current_name = str(row.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
    if not original_name or original_name != current_name:
        return set()
    # Source IDs are looked up by the submitted bytes' SHA256 and document kind.
    # Batch intake links every supplied file to the row. Names therefore have
    # to identify a single original on both the new and historical sides.
    incoming = {source.id for source in sources if source.kind != 'schedule' and source.file_name == current_name}
    if len(incoming) != 1:
        return set()
    linked = set(db.scalars(select(Source.id).join(LineSource, LineSource.source_id == Source.id).where(
        LineSource.line_id == line.id, Source.kind != 'schedule', Source.file_name == original_name,
    )))
    if linked != incoming:
        return set()
    return {'po_price_source', 'po_price_values'}


def _same_named_po_source(db, line, row, sources, *, kind=None):
    name = str(row.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
    previous = str(line.data.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
    if not name or name != previous:
        return False
    incoming = {source.sha256 for source in sources if source.kind != 'schedule'
                and (kind is None or source.kind == kind) and source.file_name == name}
    if len(incoming) != 1:
        return False
    linked = set(db.scalars(select(Source.sha256).join(LineSource, LineSource.source_id == Source.id).where(
        LineSource.line_id == line.id, Source.kind == kind if kind else Source.kind != 'schedule',
        Source.file_name == name,
    )))
    return linked == incoming


_JAKKS_PRICE_FIELDS = ('unit_price_usd', 'amount_usd', 'unit_price_hkd', 'amount_hkd')


def _row_has_manual_override(controls, row_id):
    if controls is None:
        return False
    if not isinstance(controls, dict):
        return True
    overrides = controls.get('manual_overrides')
    if overrides is None or overrides == []:
        return False

    def valid_id(value):
        return isinstance(value, str) and bool(value) and value == value.strip()

    if not isinstance(overrides, list) or not valid_id(row_id):
        return True
    # Archived controls describe the whole batch. A missing row ID cannot
    # prove which order was edited.
    return any(not isinstance(item, dict) or not valid_id(item.get('row_id')) or item['row_id'] == row_id
               for item in overrides)


def _same_jakks_legacy_prices(row, old, qty):
    from .customer_order_unified import _number

    def same_price(key):
        before, after = old.get(key), row.get(key)
        if before in (None, '') or after in (None, ''):
            return before in (None, '') and after in (None, '')
        amount = _number(before)
        return amount is not None and amount == _number(after)

    if all(same_price(key) for key in _JAKKS_PRICE_FIELDS):
        return True
    if (any(old.get(key) not in (None, '') for key in _JAKKS_PRICE_FIELDS[:2])
            or row.get('_huadeng_source_currency') != 'USD' or row.get('_po_price_applied')
            or set(row.get('_schedule_price_fields') or ()) & set(_JAKKS_PRICE_FIELDS)):
        return False

    usd, amount_usd, hkd, amount_hkd = (_number(row.get(key)) for key in _JAKKS_PRICE_FIELDS)
    cents = Decimal('0.01')
    if usd is None or amount_usd is None:
        return False
    try:
        if (qty * usd).quantize(cents, rounding=ROUND_HALF_UP) != amount_usd:
            return False
        if hkd is not None or amount_hkd is not None:
            origin = (row.get('lineage') or {}).get('unit_price_hkd') or ''
            if (not origin.startswith('原单USD单价 · 按接单表P1汇率换算') or hkd is None or amount_hkd is None
                    or (qty * hkd).quantize(cents, rounding=ROUND_HALF_UP) != amount_hkd):
                return False
    except InvalidOperation:
        return False
    # Before Line# was exposed, Jakks stored only the fixed-rate conversion.
    # Reproduce that writer's float rounding to prove both stored HKD fields.
    original_usd = float(usd)
    old_hkd = Decimal(str(round(original_usd * 7.75, 6)))
    old_amount = Decimal(str(round(float(qty) * original_usd * 7.75, 2)))
    return _number(old.get('unit_price_hkd')) == old_hkd and _number(old.get('amount_hkd')) == old_amount


def _jakks_legacy_so_replay(db, row, data, sources, qty, current_line):
    """Claim a source-proven legacy row without changing its stored reference."""
    base = str(row.get('confirmation_no') or '').strip()
    source_line = str(row.get('source_line_no') or '').strip()
    if (not qty or not base or not source_line or row.get('reference_no') != f'{base}-{source_line}'
            or row.get('_jakks_supplementary') or row.get('order_type') == '补充合同'
            or not all(row.get(key) for key in ('contract_no', 'po_no', 'product_no', 'requested_ship_date'))):
        return None
    modern_identity = identity_for(row, 'jakks')
    claim_key = digest(['jakks-legacy-so-replay', modern_identity, row['contract_no'], row['po_no']])
    claim = db.get(Identity, ('huadeng', 'jakks', claim_key))
    if current_line is not None and (
        claim is None or _same_named_po_source(db, current_line, row, sources, kind='formal')
    ):
        return None
    product = str(row['product_no']).strip().casefold()
    candidates = db.scalars(select(Line).where(
        Line.factory_id == 'huadeng', Line.customer_code == 'jakks',
        func.lower(func.trim(Line.reference_no)) == base.casefold(),
        func.lower(func.trim(Line.product_no)) == product,
    ).with_for_update().execution_options(populate_existing=True)).all()
    if not candidates:
        return None

    ignored = IMPORT_METADATA_FIELDS | {
        'reference_no', 'confirmation_no', 'source_line_no', 'quantity', 'order_type', *_JAKKS_PRICE_FIELDS,
    }
    matches = []
    for line in candidates:
        old = line.data
        if (old.get('source_kind') != 'formal'
                or _row_has_manual_override(old.get('import_controls'), old.get('id'))
                or old.get('reference_no') != line.reference_no
                or old.get('confirmation_no') not in (None, '', base) or old.get('source_line_no')
                or old.get('order_type') not in (row.get('order_type'), None, '')
                or (old.get('order_type') in (None, '') and row.get('order_type') not in (None, '', '正单'))
                or line.quantity != qty
                or any(old.get(key) != data.get(key) and (old.get(key), data.get(key)) not in ((None, ''), ('', None))
                       for key in (old.keys() | data.keys()) - ignored)
                or not _same_named_po_source(db, line, row, sources, kind='formal')
                or not _same_jakks_legacy_prices(row, old, qty)):
            continue
        matches.append(line)
    if len(matches) > 1 or claim is not None and len(matches) == 1 and claim.line_id != matches[0].id:
        raise HTTPException(409, f'Jakks {base} / {row["product_no"]} 对应多条旧台账记录，请核对原 PO 行号。')
    if not matches:
        return None

    line = matches[0]
    old_identity = identity_for({**row, 'reference_no': base}, 'jakks')
    aliases = set(db.scalars(select(Identity.identity_key).where(
        Identity.factory_id == 'huadeng', Identity.customer_code == 'jakks', Identity.line_id == line.id,
    )))
    if aliases - {old_identity, line.identity_key, claim_key}:
        raise HTTPException(409, f'Jakks {base} / {row["product_no"]} 的旧台账已关联其他原 PO 行，请核对后重传。')
    if claim is None:
        db.add(Identity(factory_id='huadeng', customer_code='jakks', identity_key=claim_key, line_id=line.id))
        db.flush()
    return line


def _barter_scanned_page(db, row, sources, controls, source_kind):
    """A different reading of one archived scan page is not a second sale."""
    if (row.get('input_template') != 'HUAXING_BARTER_SCANNED_CONTRACT_V1'
            or _row_has_manual_override(controls, row.get('id')) or source_kind != 'formal'):
        return None
    name = row.get('source_po_file_name')
    source = (row.get('lineage') or {}).get('source', '')
    if not name or not re.fullmatch(re.escape(name) + r' · [^·]+ 第 \d+ 页', source or ''):
        return None
    ids = {s.id for s in sources if s.file_name == name and s.kind == source_kind}
    if len(ids) != 1:
        return None
    source_id, = ids
    statement = select(Line).join(LineSource, LineSource.line_id == Line.id).where(
        Line.factory_id == 'huaxing', Line.customer_code == 'barter',
        LineSource.source_id == source_id, Line.data['lineage']['source'].as_string() == source)
    candidates = [old for old in db.scalars(statement) if old.data.get('source_kind') == source_kind
                  and old.data.get('input_template') == row['input_template']
                  and _same_named_po_source(db, old, row, sources, kind=source_kind)]
    if len(candidates) > 1:
        raise HTTPException(409, f'{source} 已对应多条台账，请先复核原记录')
    return candidates[0] if candidates else None


def _barter_previous_parser_line(db, row, data, sources, controls, qty):
    if (row.get('product_no'), row.get('product_name_en')) != ('87292', 'AF QUICK DRAW'):
        return None
    if not qty or not row.get('reference_no') or controls.get('manual_overrides'):
        return None
    line = resolve_existing_line(db, 'huaxing', 'barter', {**row, 'product_no': '88292'})
    if not line or line.product_no != '88292' or line.quantity != qty:
        return None
    old = line.data
    if (old.get('product_no') != '88292' or data.get('source_kind') != old.get('source_kind')
            or (old.get('import_controls') or {}).get('manual_overrides')):
        return None
    allowed = {'product_no'}
    date_code = row.get('date_code')
    date_code_lineage = (row.get('lineage') or {}).get('date_code')
    if (old.get('date_code') in ('', None) and date_code
            and (date_code == row.get('_barter_source_date_code')
                 or date_code_lineage == '当前排期同合同/同产品唯一日期码；原单未可靠识别')):
        allowed.add('date_code')
    if (not data.get('packaging') and (old.get('lineage') or {}).get('packaging')
            == '河源业务统一排期 · 货号 88292 唯一历史值'):
        allowed.add('packaging')
    if any(data.get(key) != old.get(key) for key in (data.keys() | old.keys()) - IMPORT_METADATA_FIELDS - allowed):
        return None
    return line if _same_named_po_source(db, line, row, sources) else None


def _edu_pack_replay_fields(db, row, line, sources, controls):
    """The same PO can gain or lose a derived case pack when the MO template changes."""
    from .customer_order_unified import _number, _number_text

    if (line.factory_id, line.customer_code) != ('huaxing', 'edu') or row.get('_edu_source_case_pack'):
        return set()
    old = line.data
    fields = {'units_per_carton', 'carton_count'}
    for data, options in ((row, controls), (old, old.get('import_controls') or {})):
        if any(edit.get('row_id') == data.get('id') and edit.get('field') in fields | {'product_no', 'quantity'}
               for edit in options.get('manual_overrides') or []):
            return set()
    blank, filled = (old, row) if row.get('units_per_carton') else (row, old)
    # A download used as the next input can prove the same pack from the
    # formal row instead of the MO. Neither source is an edit to the PO.
    derived = (filled.get('lineage') or {}).get('units_per_carton')
    if any(blank.get(key) not in (None, '') for key in fields) or derived not in {
            '同 PO 对应备料行的装箱数', '当前排期同客户合同/PO与货号的唯一装箱数',
            '当前排期同基础货号唯一装箱数；完整货号仍独立识别'}:
        return set()
    pack, qty = _number(filled.get('units_per_carton')), _number(filled.get('quantity'))
    if (not pack or pack <= 0 or not qty or qty <= 0
            or _number(filled.get('carton_count')) != _number(_number_text(qty / pack))
            or not _same_named_po_source(db, line, row, sources, kind='formal')):
        return set()
    return fields


def _schedule_name_only(data):
    if not data.get('product_name_zh'):
        return True
    origin = (data.get('lineage') or {}).get('product_name_zh') or ''
    return origin == 'ZURU 周排期 · 完整货号唯一历史值' or origin.startswith('河源业务统一排期 · 货号 ')


def _same_po_with_or_without_schedule(db, line, row, sources, controls, changed_fields):
    previous_controls = line.data.get('import_controls') or {}
    if bool(previous_controls.get('ledger_only')) == bool(controls.get('ledger_only')):
        # Weekly references may lack the SKU or wrap the same qualifier
        # differently. A name from the reference isn't a change to the signed PO.
        if changed_fields != ['product_name_zh']:
            return False
        if (line.factory_id, line.customer_code) in {('huadeng', 'zuru'), ('huakang-a', 'strottman')}:
            return (line.version == 1 and _schedule_name_only(row) and _schedule_name_only(line.data)
                    and not _row_has_manual_override(controls, row.get('id'))
                    and not _row_has_manual_override(previous_controls, line.data.get('id'))
                    and _same_named_po_source(db, line, row, sources, kind='formal'))
        if (line.factory_id, line.customer_code) != ('huaxing', 'zuru'):
            return False
        for data, options in ((row, controls), (line.data, previous_controls)):
            if any(edit.get('row_id') == data.get('id') and edit.get('field') == 'product_name_zh'
                   for edit in options.get('manual_overrides') or []):
                return False
        names = {re.sub(r'\s+(?=（)', '', data['product_name_zh']) for data in (row, line.data)
                 if data.get('product_name_zh')}
        return len(names) <= 1 and _same_named_po_source(db, line, row, sources, kind='formal')
    # Keep conflicting facts and explicit corrections subject to the ordinary
    # variant rules. Missing schedule-derived data must not duplicate quantity.
    edited = {
        item['field'] for stored, row_id in ((controls, row['id']), (previous_controls, line.data.get('id')))
        for item in stored.get('manual_overrides', []) if item['row_id'] == row_id
    }
    if 'carton_count' in changed_fields and line.customer_code == 'zuru' and row.get('_zuru_source_boxes'):
        from .customer_order_unified import _number
        printed, qty, outer = (_number(row.get(key)) for key in (
            '_zuru_source_boxes', '_zuru_source_quantity', '_zuru_source_outer'))
        source_only, schedule = (row, line.data) if controls.get('ledger_only') else (line.data, row)
        if (qty is not None and outer and outer > 0 and not edited & {'quantity', 'units_per_carton', 'carton_count'}
                and _number(source_only.get('carton_count')) == printed and _number(schedule.get('carton_count')) in {
                    qty / outer, (qty / outer).to_integral_value(rounding='ROUND_CEILING'),
                }):
            changed_fields = [field for field in changed_fields if field != 'carton_count']
    for field in changed_fields:
        if field in edited or (field != 'price_details_text' and row.get(field) not in ('', None)
                               and line.data.get(field) not in ('', None)):
            return False
    return _same_named_po_source(db, line, row, sources)


def _same_huakang_layout_replay(db, line, data, sources, controls):
    """The same original PO can use a blank reference in its review copy."""
    if line.factory_id == "huakang-c" and line.customer_code in {"index", "jazwares", "strottman"}:
        from .customer_order_huakang_c import get_huakang_c_customer_mapping
        from .customer_order_unified import TARGET_TEMPLATE
        review_template = get_huakang_c_customer_mapping(line.customer_code).target_template
        unified_template = TARGET_TEMPLATE
    elif (line.factory_id, line.customer_code) == ("huakang-a", "strottman"):
        from .customer_order_huakang_c import HUAKANG_A_STROTTMAN
        review_template = unified_template = HUAKANG_A_STROTTMAN.target_template
    else:
        return False

    previous = line.data
    legacy, unified = (data, previous) if str(data.get("id", "")).startswith("pending-") else (previous, data)
    if (
        legacy.get("target_template") != review_template
        or not str(legacy.get("id", "")).startswith("pending-")
        or str(unified.get("id", "")).startswith("pending-")
        or unified.get("target_template") != unified_template
        or data.get("source_kind") != previous.get("source_kind")
        or controls.get("manual_overrides")
        or (previous.get("import_controls") or {}).get("manual_overrides")
        or data.get("product_no") != line.product_no
    ):
        return False
    reference = str(legacy.get("contract_no") or legacy.get("po_no") or "").strip()
    if not reference or not (
        legacy.get("reference_no") in (None, "")
        and unified.get("reference_no") == line.reference_no == reference
    ):
        return False
    # These manual-form placeholders are blank in the old review-copy row
    # and may be omitted entirely from the unified row.
    empty_placeholders = {"date_code", "edu_reservation_row", "product_version", "shipping_item"}
    for key in (legacy.keys() | unified.keys()) - IMPORT_METADATA_FIELDS - {"reference_no"}:
        old, new = legacy.get(key), unified.get(key)
        if (key == 'product_name_zh' and line.factory_id == 'huakang-a' and not old
                and _schedule_name_only(unified) and line.version == 1):
            continue
        if old != new and not (key in empty_placeholders and old in (None, "") and new in (None, "")):
            return False
    return _same_named_po_source(db, line, data, sources)


def import_preview(db: Session, *, preview: dict, files: list[tuple[str, bytes, str]], source_kind: str,
                   actor: str, reason: str, controls: dict, reconcile_line: Line | None = None, expected_revision: int | None = None,
                   authorize_dispatch=None, sync_buzzbee=False, native_schedule=None) -> dict:
    factory = preview["factory_id"]
    customer = preview["customer_code"]
    scheduled = []
    jakks_formal = (factory, customer, source_kind) == ('huadeng', 'jakks', 'formal')
    if sync_buzzbee or jakks_formal or (factory, customer) == ('huaxing', 'barter'):
        from .buzzbee_schedule import reserve, book_scope
        reserve(db, book_scope(factory, customer))
    details = [row for row in preview["rows"] if row.get("row_role") != "parent"]
    if (factory, customer) == ('huaxing', 'maxx'):
        from .customer_order_maxx_scope import check_posting
        check_posting(db, details)
    if customer == 'zuru' and factory in ('huakang-a', 'huakang-d'):
        from .zuru_workshops import other_workshop
        if any(other_workshop(factory, row.get('product_no')) for row in details):
            raise HTTPException(400, 'ZURU 货号不属于当前厂区，请核对车间后保存')
    if reconcile_line:
        if customer == 'zuru' and (reconcile_line.data.get('order_type') == '样板单'
                or any(row.get('document_kind') == 'sample' for row in details)):
            raise HTTPException(400, '样板单单独记录，不能按正式 PO 关联或覆盖')
        if any(row.get('document_kind') == 'cancellation' for row in details):
            raise HTTPException(400, '取消通知只能独立归档，不能作为正式 PO 关联或覆盖已有订单')
        if len(details) != 1 or reconcile_line.factory_id != factory or reconcile_line.customer_code != customer:
            raise HTTPException(400, "关联已有订单必须是同厂区、同客户的一条订单明细")
        if expected_revision is None or len(reason.strip()) < 4:
            raise HTTPException(400, "请刷新已有订单，并填写至少 4 个字的关联核对原因")
        lock_line(db, reconcile_line, expected_revision)
        if reconcile_line.status != "active":
            raise HTTPException(409, "已取消订单不能关联新的 PO")
    sources = []
    for name, content, kind in files:
        file_hash = sha256(content).hexdigest()
        source = db.scalar(select(Source).where(Source.factory_id == factory, Source.customer_code == customer,
            Source.sha256 == file_hash, Source.kind == kind))
        if source is None:
            source = Source(id=uid(), factory_id=factory, customer_code=customer, sha256=file_hash,
                file_name=name.replace("\\", "/").split("/")[-1][:255], kind=kind, content=content)
            db.add(source)
            db.flush()
        sources.append(source)
    pending_source_rows: dict[tuple[str, str], int] = {}
    created = 0
    cancellation_warnings = []
    parser_replay_warnings = []
    jakks_legacy_reused = False
    cancellation_rows = [r for r in details if is_jakks(factory, customer) and r.get("document_kind") == "cancellation"]
    lines = []
    seen = set()
    for row in preview["rows"]:
        if row.get("row_role") == "parent":
            continue
        if customer == 'zuru' and (row.get('_zuru_hold') or row.get('_zuru_match_hold')):
            reason_held = row.get('_zuru_hold') or row['_zuru_match_hold']
            cancellation_warnings.append(f"{row['reference_no']} / {row['product_no']} {reason_held}，未写入台账。")
            continue
        if customer == 'zuru' and (row.get('_zuru_cancelled') or row.get('_zuru_completed')):
            section = '取消' if row.get('_zuru_cancelled') else '已完成'
            cancellation_warnings.append(f"{row['reference_no']} / {row['product_no']} 在原排期{section}页，未新增或更改订单。")
            continue
        if row in cancellation_rows:
            line, warning = _apply_jakks_cancellation(db, row, factory, customer, actor, sources,
                cancellation_rows, authorize_dispatch)
            if warning:
                cancellation_warnings.append(warning)
            if line and line.id not in seen:
                lines.append(line)
                seen.add(line.id)
            continue
        reference = str(row.get("reference_no") or row.get("contract_no") or row.get("po_no") or "").strip()
        product = str(row.get("product_no") or "").strip()
        # Missing identity/quantity can be saved as source-backed pending facts.
        # Never invent a PO, product or quantity merely to pass an intake check.
        incomplete_identity = not reference or not product or (
            customer == 'edu' and not any(str(row.get(k) or '').strip() for k in ('contract_no', 'po_no')))
        pending_source = None
        if controls.get('ledger_only'):
            name = str(row.get('source_po_file_name') or '').replace('\\', '/').split('/')[-1][:255]
            row_sources = {source.sha256 for source in sources if source.kind != 'schedule' and source.file_name == name}
            if len(row_sources) == 1:
                source_key = (name, next(iter(row_sources)))
                # Count within the actual source so unrelated source files and
                # corrections to adjacent rows do not change pending identities.
                pending_source_rows[source_key] = pending_source_rows.get(source_key, 0) + 1
                pending_source = (*source_key, pending_source_rows[source_key])
        if incomplete_identity:
            identity = (digest(['incomplete-ledger', *pending_source]) if pending_source else
                        digest(['incomplete-intake', sorted(source.sha256 for source in sources if source.kind != 'schedule'), row['id']]))
        else:
            identity = identity_for(row, customer)
        data = json_copy({key: value for key, value in row.items() if not key.startswith("_")})
        data.update(source_kind=source_kind, import_controls=controls)
        try:
            qty = number(row.get("quantity"), optional=True)
        except HTTPException:
            if reconcile_line:
                raise
            qty = None
        if incomplete_identity or qty is None:
            data['intake_notice'] = '订单资料待补；原始内容已保存，未推测缺失的单号、货号或数量。'
        facts = {key: value for key, value in data.items() if key not in IMPORT_METADATA_FIELDS}
        variant_identity = digest(['intake-variant', identity, facts])
        variant_alias = db.get(Identity, (factory, customer, variant_identity)) if not reconcile_line else None
        matched_variant = variant_alias is not None
        alias = db.get(Identity, (factory, customer, identity))
        try:
            if variant_alias is not None:
                # An earlier source variant owns this retry even if the original
                # order was subsequently revised to the same facts or cancelled.
                identity, alias = variant_identity, variant_alias
                line = db.get(Line, variant_alias.line_id)
            else:
                line = (db.get(Line, alias.line_id) if alias else None) if incomplete_identity else resolve_existing_line(db, factory, customer, row, identity)
        except HTTPException as exc:
            if reconcile_line or customer != 'edu' or exc.status_code != 409 or '多条历史订单' not in str(exc.detail):
                raise
            # Ambiguous historical candidates are never merged or selected for
            # the user. Keep this source separately; mutation APIs stay strict.
            data['intake_notice'] = '匹配到多条历史订单；本次原始明细另存，未关联或覆盖任何历史订单。'
            identity = digest(['ambiguous-intake', identity,
                sorted(source.sha256 for source in sources if source.kind != 'schedule'), row['id']])
            alias = db.get(Identity, (factory, customer, identity))
            line = db.get(Line, alias.line_id) if alias else None
        if not reconcile_line and customer == 'zuru' and factory in ('huakang-a', 'huakang-d'):
            from .zuru_workshops import legacy_reference, plan_identity, short_plan_sku
            if not line and row.get('document_kind') != 'sample' and reference:
                legacy_lines = [old for old in db.scalars(select(Line).where(
                    Line.factory_id == factory, Line.customer_code == customer,
                    Line.product_no == product, Line.data['source_sku'].as_string() == reference))
                    if old.data.get('history_migration') and legacy_reference(
                        old.data.get('contract_no'), old.reference_no, old.data.get('source_sku')) == reference]
                if len(legacy_lines) > 1:
                    raise HTTPException(409, f'{reference} 对应多条历史排期，保留原订单，请先核对。')
                if legacy_lines:
                    line = legacy_lines[0]
            if row.get('document_kind') == 'sample':
                contract = row['contract_no']
                # A migrated ZMPO may not have any explicit line number. Never
                # infer extra demand or overwrite a previously confirmed sample.
                if not line:
                    from .zuru_samples import explicit_reference, schedule_number
                    previous = [old for old in db.scalars(select(Line).where(
                        Line.factory_id == factory, Line.customer_code == customer,
                        func.upper(Line.product_no) == product.upper()))
                        if schedule_number(old.data.get('contract_no')) == contract and
                        explicit_reference(old.data.get('contract_no'), old.reference_no) in ('', reference)]
                    if len(previous) > 1:
                        previous = [old for old in previous if old.quantity == qty and old.id not in seen]
                        if len(previous) != 1:
                            cancellation_warnings.append(f'{reference} / {product} 存在多条历史样板记录，未新增，请核对分行。')
                            continue
                    if previous:
                        line = previous[0]
                if line:
                    if line.id not in seen:
                        seen.add(line.id)
                        lines.append(line)
                    parser_replay_warnings.append(f'{reference} / {product} 样板单已入账，保留已有数量及走货记录，请核对差异。')
                    continue
            link = plan_identity(reference, row.get('contract_no'), product) if factory == 'huakang-d' else None
            if not line and link:
                prior = [old for old in db.scalars(select(Line).where(
                    Line.factory_id == factory, Line.customer_code == customer, Line.reference_no == reference))
                    if old.data.get('history_migration', {}).get('sheet') == '正单'
                    and short_plan_sku(old.product_no)
                    and plan_identity(old.reference_no, old.data.get('contract_no'), old.product_no) == link]
                if len(prior) > 1:
                    raise HTTPException(409, f'{reference} 在生产计划有多个同大货号的记录，请核对后关联')
                if prior:
                    line = prior[0]
        protect_migration = ((customer == 'zuru' and factory in ('huakang-a', 'huakang-d', 'huaxing', 'huadeng'))
                             or (factory, customer) == ('huakang-a', 'strottman'))
        if not reconcile_line and protect_migration and line and line.data.get('history_migration'):
            if line.id not in seen:
                seen.add(line.id)
                lines.append(line)
                parser_replay_warnings.append(
                    f'{reference} / {product} 已从历史排期入账，数量及已走货记录保留。如需变更，请核对并关联已有订单。')
            continue
        if line is None and not reconcile_line and (factory, customer) == ('huaxing', 'barter'):
            previous = _barter_previous_parser_line(db, row, data, sources, controls, qty)
            if previous:
                if previous.id not in seen:
                    lines.append(previous)
                    seen.add(previous.id)
                    parser_replay_warnings.append(
                        f'{reference}：同一原件已保存，旧台账货号为 88292；原单货号为 87292，请核对旧记录。')
                continue
        if not reconcile_line and (factory, customer) == ('huaxing', 'barter'):
            previous = _barter_scanned_page(db, row, sources, controls, source_kind)
            # Only intercept a conflicting reading. An unchanged source must
            # still attach a later schedule and follow normal synchronization.
            differences = [key for key, value in facts.items() if previous.data.get(key) != value] if previous else []
            if previous and (previous != line or previous.quantity != qty or (
                    differences and not _same_po_with_or_without_schedule(db, previous, row, sources, controls, differences))):
                if previous.id not in seen:
                    lines.append(previous)
                    seen.add(previous.id)
                    parser_replay_warnings.append(
                        f'{reference} 同一百德扫描原页已保存，本次识别有差异，保留原台账和走货记录，请复核。')
                continue
        if (line is None and not reconcile_line and (factory, customer) == ('huaxing', 'shushupapa')
                and product == '50002011' and row.get('customer_name') == 'Meijer'
                and row.get('country') == 'USA' and reference):
            # The old PDF parser classified these Meijer source rows as generic
            # Shushupapa and replaced their SKU. Reuse the archived source without
            # changing historical facts or allocating another quantity.
            legacy = resolve_existing_line(db, factory, customer, {**row, 'product_no': '50002010'})
            unchanged = ('contract_no', 'po_no', 'reference_no', 'requested_ship_date',
                         'units_per_carton', 'unit_price_usd', 'amount_usd')
            if (legacy and legacy.status == 'active' and legacy.version == 1
                    and legacy.data.get('customer_name') == 'SHUSHUPAPA' and legacy.quantity == qty
                    and not controls.get('manual_overrides')
                    and not (legacy.data.get('import_controls') or {}).get('manual_overrides')
                    and all(str(row.get(key) or '') == str(legacy.data.get(key) or '') for key in unchanged)
                    and _same_named_po_source(db, legacy, row, sources)):
                if legacy.id not in seen:
                    lines.append(legacy)
                    seen.add(legacy.id)
                    parser_replay_warnings.append(
                        f"{reference}：同一原件已保存，旧台账货号为 50002010；"
                        "原单货号为 50002011，既有台账及走货数量保留，请核对旧记录。")
                continue
        if line is None and not reconcile_line and factory in {'huaxing', 'huakang-d'} and customer == 'seasons':
            legacy_fields = row.get('_seasons_legacy_fields') or {}
            if legacy_fields.get('reference_no') and legacy_fields['reference_no'] != row.get('reference_no'):
                legacy_row = {**row, **legacy_fields}
                previous = resolve_existing_line(db, factory, customer, legacy_row)
                if previous:
                    proven = _seasons_parser_replay_fields(db, row, previous, sources)
                    if previous.quantity == qty and all(key in IMPORT_METADATA_FIELDS or key in proven
                            or value == previous.data.get(key) for key, value in data.items()):
                        line = previous
        replay_fields = _seasons_parser_replay_fields(db, row, line, sources) if line and not reconcile_line else set()
        if line and not reconcile_line:
            replay_fields |= _goliath_parser_replay_fields(db, row, line, sources)
            replay_fields |= _disney_parser_replay_fields(db, row, line, sources)
            replay_fields |= _edu_pack_replay_fields(db, row, line, sources, controls)
            replay_fields |= _maxx_parser_replay_fields(db, row, line, sources)
            replay_fields |= _360_price_reference_replay_fields(db, row, line, sources)
        transition = _jakks_contract_transition(line, data, qty) if line and not reconcile_line else ''
        if transition == 'upgrade':
            lock_line(db, line, line.revision)
            if _jakks_contract_transition(line, data, qty) != 'upgrade':
                raise HTTPException(409, '补充合同已被更新，请刷新后重新导入正式单')
            # Preserve nonempty manual/history fields and all shipment/dispatch
            # records. A new version is available for an explicit later send.
            old_facts = {k:v for k,v in line.data.items() if k not in IMPORT_METADATA_FIELDS}
            old_variant = digest(['intake-variant', identity, old_facts])
            if db.get(Identity, (factory, customer, old_variant)) is None:
                db.add(Identity(factory_id=factory, customer_code=customer, identity_key=old_variant, line_id=line.id))
            merged = deepcopy(line.data)
            merged.update({k:v for k,v in data.items() if v not in (None, '')})
            merged['intake_notice'] = '已将同批补充合同原位转为正式单，未增加数量；历史版本与发送记录保留。'
            line.data = merged
            line.version += 1
            record_version(db, line, '同批补充合同转正式单（合同、PO、Line、货号、数量及货期一致）', actor)
            if db.get(Identity, (factory, customer, variant_identity)) is None:
                db.add(Identity(factory_id=factory, customer_code=customer, identity_key=variant_identity, line_id=line.id))
        cancelled_repeat = False
        if line and is_jakks(factory, customer) and line.status == 'cancelled':
            from types import SimpleNamespace
            from .customer_order_jakks_unified import cancellation_matches
            old = SimpleNamespace(**{**line.data, 'row':line.id, 'reference_no':line.reference_no,
                'product_no':line.product_no, 'quantity':line.quantity})
            cancelled_repeat = bool(cancellation_matches(row, [old]))
        if line and not reconcile_line and variant_alias is None and not transition and not cancelled_repeat:
            ignored = IMPORT_METADATA_FIELDS
            changed_fields = [key for key in data if key not in ignored
                and not (customer == 'edu' and key in {'reference_no', 'production_no'})
                and not (customer == 'edu' and _same_edu_import_representation(key, data, line))
                and not _same_360_shipping_item_representation(key, data, line)
                and not _same_jakks_source_metadata(key, data, line)
                and not _same_zuru_contact_representation(db, key, row, line, sources)
                and key not in replay_fields
                and data.get(key) != line.data.get(key)]
            same_po = (line.quantity == qty and bool(changed_fields)
                       and (_same_po_with_or_without_schedule(db, line, row, sources, controls, changed_fields)
                            or _same_huakang_layout_replay(db, line, data, sources, controls)))
            if (line.quantity != qty or changed_fields) and not same_po:
                # An advisory must not become an unrequested amendment. Keep a
                # separate, idempotent source variant and leave old versions,
                # dispatches and shipment quantities exactly as they were.
                data['intake_notice'] = '同订单编号和货号存在不同资料；本次明细另存，已有订单及走货记录保持不变。'
                data['related_order_id'] = line.id
                identity = digest(['intake-variant', identity, facts])
                alias = db.get(Identity, (factory, customer, identity))
                line = db.get(Line, alias.line_id) if alias else db.scalar(select(Line).where(
                    Line.factory_id == factory, Line.customer_code == customer, Line.identity_key == identity))
                matched_variant = line is not None
            elif (same_po and (factory, customer) in {('huadeng', 'zuru'), ('huakang-a', 'strottman')}
                  and 'product_name_zh' in changed_fields):
                parser_replay_warnings.append(
                    f'{reference} / {product}：同一原件在参考排期中的中文品名不同，请核对。保留原台账品名及数量，不重复入账。')
            elif any(data.get(key) != line.data.get(key) for key in replay_fields):
                if 'po_price_values' in replay_fields:
                    parser_replay_warnings.append(
                        f"{reference} / {product}：同一原件已保存，本次补价可随新排期下载。原台账单价及数量保持原样。")
                else:
                    parser_replay_warnings.append(
                        f"{reference} / {product}：同一原件已保存，本次识别修正未重复新增数量；"
                        '下载排期使用本次识别值，已存台账及历史版本保留，需更正旧记录时请在台账核对修改。')
        if (jakks_formal and not reconcile_line and not matched_variant and not transition and not cancelled_repeat
                and not _row_has_manual_override(controls, row.get('id'))):
            legacy = _jakks_legacy_so_replay(db, row, data, sources, qty, line)
            if legacy is not None:
                jakks_legacy_reused = True
                if legacy.id not in seen:
                    lines.append(legacy)
                    seen.add(legacy.id)
                    parser_replay_warnings.append(
                        f'{reference} / {product}：同一原件在旧台账使用 SO {legacy.reference_no}，'
                        '已复用原记录，未重复新增数量。')
                # The native export preserves the old SO row. Projecting the
                # suffixed source row to the online book could append a copy.
                continue
        if reconcile_line:
            incoming_product = full_edu_item(product, row.get('source_product_no')) if customer == "edu" else product
            existing_product = full_edu_item(reconcile_line.product_no, reconcile_line.data.get('source_product_no')) if customer == "edu" else reconcile_line.product_no
            if incoming_product.casefold() != existing_product.casefold():
                raise HTTPException(409, "正式 PO 货号与已有订单不一致，不能关联")
            if line and line.id != reconcile_line.id:
                raise HTTPException(409, "此 PO 已属于另一条订单，不能合并或覆盖")
            if qty is None or qty < reconcile_line.shipped_quantity:
                raise HTTPException(409, "正式 PO 数量缺失或小于已走货数量")
            line = reconcile_line
            if customer == "edu" and line.identity_key != identity and db.get(Identity, (factory, customer, line.identity_key)) is None:
                # Very early rows may own only their primary identity. Preserve it before
                # a formal PO changes that primary key, so old raw products remain traceable.
                db.add(Identity(factory_id=factory, customer_code=customer, identity_key=line.identity_key, line_id=line.id))
            # Historical opening evidence remains authoritative when a later formal PO supplies new fields.
            for key in ("history_migration", "history_fields", "history_review"):
                if key in line.data:
                    data[key] = deepcopy(line.data[key])
            line.reference_no = reference
            line.identity_key = identity
            line.quantity = qty
            line.data = data
            line.version += 1
            record_version(db, line, reason, actor)
            publish(db, line, _existing_recipients(db, line), actor, reason)
        elif line:
            pass  # Exact re-import: attach source evidence without rewriting the order.
        else:
            line = Line(id=uid(), factory_id=factory, customer_code=customer,
                customer_name=str(preview.get("customer_name") or customer), identity_key=identity,
                reference_no=reference, product_no=product, quantity=qty, shipped_quantity=Decimal(0),
                status="active", version=1, revision=1, data=data, created_at=now_text(), updated_at=now_text())
            db.add(line)
            db.flush()
            record_version(db, line, reason or "保存原始 PO 明细（业务提醒保留）", actor)
            created += 1
        if sync_buzzbee:
            choice = controls.get("schedule_item_choices", {}).get(row.get("id"))
            scheduled.append((line, {**row, "schedule_item_choice": choice} if choice else row))
        if alias is None:
            db.add(Identity(factory_id=factory, customer_code=customer, identity_key=identity, line_id=line.id))
        # Identical attachments share one source even with different file names.
        # With autoflush off a second db.get cannot see the pending association.
        for source_id in dict.fromkeys(source.id for source in sources):
            if db.get(LineSource, (line.id, source_id)) is None:
                db.add(LineSource(line_id=line.id, source_id=source_id))
        db.flush()
        if line.id not in seen:
            lines.append(line)
            seen.add(line.id)
    if not lines and not cancellation_warnings:
        raise HTTPException(400, "当前批次没有可保存的订单明细")
    db.flush()
    schedule_result = {}
    if sync_buzzbee:
        from .buzzbee_schedule_po import sync_confirmed
        intake_source = (next((content for _, content, kind in files if kind == "schedule"), None)
                         if (factory, customer) == ("huaxing", "buzzbee") else None)
        report = sync_confirmed(db, scheduled, actor, book_scope(factory, customer), native_schedule,
                                intake_source=intake_source)
        # Only the native writer preserves QF/MO grouping and new budgets.
        if jakks_legacy_reused or (factory == 'huaxing' and customer in {'seasons', 'edu'}):
            report["native_output_required"] = True
        schedule_result["schedule_sync"] = report
        schedule_warnings = report["warnings"]
    else:
        schedule_warnings = []
    return {**schedule_result, "items": [line_out(db, line) for line in lines], "created_count": created,
            "existing_count": len(lines) - created, "reconciled_count": 1 if reconcile_line else 0,
            "advisory_count": sum(bool(line.data.get("intake_notice")) for line in lines),
            "warnings": cancellation_warnings + schedule_warnings + parser_replay_warnings, "unapplied_count": len(cancellation_warnings)}


def amend(db: Session, line: Line, body, actor: str, *, authorize_dispatch=None) -> None:
    cutting_locked = False
    if line.factory_id == 'huakang-c' and body.note != (line.data.get('note') or ''):
        from app.core.config import settings
        from app.services.transaction_lock import lock_transaction
        if settings.cutting_ops_enabled:
            # Cutting writers (including month close) take the factory lock before the source row.
            lock_transaction(db, 'cutting-master', line.factory_id)
            cutting_locked = True
    lock_line(db, line, body.expected_revision)
    if line.status != "active":
        raise HTTPException(409, "已取消订单不能修改")
    recipients = _existing_recipients(db, line)
    if recipients and authorize_dispatch:
        authorize_dispatch()
    qty = number(body.quantity)
    if qty < line.shipped_quantity:
        raise HTTPException(409, "订单数量不能小于已确认走货数量")
    data = deepcopy(line.data)
    delivery_changed = body.requested_ship_date != str(data.get('requested_ship_date') or '')
    note_only = cutting_locked and qty == line.quantity and not delivery_changed and body.note != (data.get('note') or '')
    previous_version = line.version
    notices = []
    if qty != line.quantity:
        for key in ("carton_count", "cartons", "amount_hkd", "amount_usd", "amount_cny", "factory_amount_hkd", "amount", "total_amount", "total_cartons"):
            if key in data:
                data[key] = ""
        if line.customer_code == "zuru" and "amount_cny" in data:
            from .customer_order_zuru import refresh_cny_notice
            refresh_cny_notice(data)
        if line.factory_id == 'huakang-a' and line.customer_code == '360' and data.get('po_price_source'):
            if isinstance(data.get('po_price_values'), dict):
                data['po_price_values']['amount_usd'] = ''
        if line.factory_id == "huaxing" and line.customer_code == "shushupapa":
            price = data.get("unit_price_usd")
            price_text = "" if price is None else str(price).strip()
            data["price_details_text"] = (
                (f"原 PO 单价 USD {price_text}；" if price_text else "")
                + "数量已调整，美元金额待新 PO 核对"
            )
            data.setdefault("lineage", {})["amount_usd"] = "订单台账数量已调整，美元金额已清空，待新 PO 核对"
        notices.append("数量已调整，原箱数、金额等派生数据已清空，请按新 PO 核对。")
    if delivery_changed:
        for key in ("line_q", "customer_q", "date_code", "inspection_date", "planned_inspection_date", "fcd_date"):
            if key in data:
                data[key] = ""
        notices.append("交期已调整，相关验货日期、FCD 和日期码已清空待复核；请以客户资料重新核对。")
    if notices:
        data["recheck_notice"] = " ".join(dict.fromkeys([str(data.get("recheck_notice") or ""), *notices])).strip()
    data.setdefault("lineage", {}).update(quantity=f"订单台账人工变更 · {actor} · {body.reason}", requested_ship_date=f"订单台账人工变更 · {actor} · {body.reason}")
    line.quantity = qty
    line.data = {**data, "quantity": decimal_text(qty), "requested_ship_date": body.requested_ship_date, "note": body.note}
    line.version += 1
    record_version(db, line, body.reason, actor)
    publish(db, line, recipients, actor, body.reason,
            cutting_note_from=previous_version if note_only else None)
    db.flush()


def cancel(db: Session, line: Line, body, actor: str, *, authorize_dispatch=None) -> None:
    lock_line(db, line, body.expected_revision)
    if line.status == "cancelled":
        raise HTTPException(409, "订单已经取消")
    recipients = _existing_recipients(db, line)
    if recipients and authorize_dispatch:
        authorize_dispatch()
    line.status = "cancelled"
    line.version += 1
    record_version(db, line, body.reason, actor)
    publish(db, line, recipients, actor, body.reason)
    db.flush()


def restore(db: Session, line: Line, body, actor: str, *, authorize_dispatch=None) -> None:
    if line.data.get('document_kind') == 'cancellation':
        raise HTTPException(409, '取消通知属于归档凭证，不能恢复为有效订单；请操作原订单')
    if body.confirmed is not True:
        raise HTTPException(400, "请再次确认恢复此订单明细")
    lock_line(db, line, body.expected_revision)
    if line.status != "cancelled":
        raise HTTPException(409, "只能恢复已取消的订单，请刷新后核对")
    recipients = _existing_recipients(db, line)
    if recipients:
        if not body.notify_recipients:
            raise HTTPException(400, "已发送订单恢复时必须确认通知原接收部门")
        if authorize_dispatch:
            authorize_dispatch()
    # Preserve current quantities, shipment corrections, sources and identities.
    # Restoration is a new status version, never a rollback to an old snapshot.
    line.status = "active"
    line.version += 1
    reason = "恢复已取消订单：" + body.reason
    record_version(db, line, reason, actor)
    publish(db, line, recipients, actor, reason)
    db.flush()


def dispatch(db: Session, line: Line, body, actor: str) -> None:
    if 'cutting' in body.recipients:
        from app.core.config import settings
        from app.services import cutting_orders
        if line.factory_id != 'huakang-c':
            raise HTTPException(422, '裁床接收方仅限华康C')
        if not settings.cutting_ops_enabled or not cutting_orders.schema_ready(db.connection()):
            raise HTTPException(503, '裁床订单接收尚未启用或未完成迁移')
    lock_line(db, line, body.expected_revision)
    if line.status != "active":
        raise HTTPException(409, "已取消订单不能新发送")
    if line.quantity is None or line.quantity <= 0 or not line.data.get("requested_ship_date"):
        raise HTTPException(400, "发送订单前请补齐有效数量和走货期")
    publish(db, line, body.recipients, actor, receive_first_cutting=True)
    db.flush()


def ship(db: Session, line: Line, body, actor: str) -> None:
    qty = number(body.quantity)
    request_hash = digest([line.id, decimal_text(qty), body.ship_date.isoformat(), body.document_no, body.note])
    existing = db.scalar(select(Shipment).where(Shipment.factory_id == line.factory_id, Shipment.idempotency_key == body.idempotency_key))
    if existing:
        if existing.request_hash != request_hash:
            raise HTTPException(409, "本次提交标识已用于不同的走货内容，请重新核对")
        return
    lock_line(db, line, body.expected_revision)
    if line.status != "active":
        raise HTTPException(409, "已取消订单不能确认新的走货")
    if body.ship_date > datetime.now(ZoneInfo("Asia/Shanghai")).date():
        raise HTTPException(400, "实际走货日期不能晚于今天")
    cutoff = line.data.get("history_migration", {}).get("cutoff_date")
    if cutoff and body.ship_date.isoformat() <= cutoff:
        raise HTTPException(400, "该日期已包含在历史期初范围内，请更正期初数量，不能重复登记走货")
    if line.quantity is None or line.shipped_quantity + qty > line.quantity:
        raise HTTPException(409, "走货数量超过订单剩余数量，请核对订单或出货单")
    # A reused document for this line must be corrected through reversal, not double-posted.
    same_document = db.scalar(select(Shipment.id).where(Shipment.line_id == line.id,
        Shipment.document_no == body.document_no, ~Shipment.id.in_(select(Reversal.shipment_id))))
    if same_document:
        raise HTTPException(409, "此订单明细已有相同出货单号，请核对或先更正原走货记录")
    line.shipped_quantity += qty
    db.add(Shipment(id=uid(), line_id=line.id, factory_id=line.factory_id, idempotency_key=body.idempotency_key,
        request_hash=request_hash, quantity=qty, ship_date=body.ship_date.isoformat(), document_no=body.document_no,
        note=body.note, actor=actor, created_at=now_text()))
    db.flush()


def reverse_shipment(db: Session, line: Line, shipment: Shipment, body, actor: str) -> None:
    if db.get(Reversal, shipment.id):
        return
    lock_line(db, line, body.expected_revision)
    line.shipped_quantity -= shipment.quantity
    db.add(Reversal(shipment_id=shipment.id, reason=body.reason, actor=actor, created_at=now_text()))
    db.flush()


def detail(db: Session, line: Line, *, history_limit: int | None = None) -> dict:
    if history_limit is not None and (type(history_limit) is not int or not 1 <= history_limit <= 50):
        raise ValueError("invalid history limit")
    statements = {
        "versions": select(Version).where(Version.line_id == line.id).order_by(Version.version.desc()),
        "dispatches": select(Dispatch).where(Dispatch.line_id == line.id).order_by(Dispatch.created_at.desc()),
        "shipments": select(Shipment).where(Shipment.line_id == line.id).order_by(Shipment.created_at.desc()),
        "sources": select(Source).join(LineSource).where(LineSource.line_id == line.id),
    }
    history_counts = {key: db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
                      for key, stmt in statements.items()} if history_limit is not None else None
    def read(key):
        stmt = statements[key]
        return db.scalars(stmt.limit(history_limit) if history_limit is not None else stmt).all()
    versions, dispatches, shipments, sources = (read(key) for key in statements)
    reversal_query = select(Reversal).join(Shipment).where(Shipment.line_id == line.id)
    if history_limit is not None:
        reversal_query = reversal_query.where(Reversal.shipment_id.in_([s.id for s in shipments]))
    reversals = {item.shipment_id: item for item in db.scalars(reversal_query).all()}
    return {
        "line": line_out(db, line),
        "versions": [{key: getattr(item, key) for key in ("version", "data", "reason", "actor", "created_at")} for item in versions],
        "dispatches": [dispatch_out(item) for item in dispatches],
        "shipments": [{**{key: getattr(item, key) for key in ("id", "ship_date", "document_no", "note", "actor", "created_at")},
            "quantity": decimal_text(item.quantity), "reversed": item.id in reversals,
            "reversal_reason": reversals[item.id].reason if item.id in reversals else "",
            "reversal_actor": reversals[item.id].actor if item.id in reversals else "",
            "reversal_at": reversals[item.id].created_at if item.id in reversals else "",
        } for item in shipments],
        "sources": [{"id": item.id, "file_name": item.file_name, "kind": item.kind} for item in sources],
        **({"history_counts": history_counts} if history_counts is not None else {}),
    }


# Install the transactional outbox for CLI/import entry points as well as HTTP.
from app.services.qc_dossier_events import install as _install_dossier_events
_install_dossier_events()
