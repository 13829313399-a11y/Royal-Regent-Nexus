"""Contract-based source repository, independent of approved QC templates."""
import hashlib
import json
import re
import unicodedata
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import object_session

from app.models.carton_mark import CartonMarkAsset, CartonMarkAssetOrderBinding
from app.models.carton_procurement import CartonAuditEvent, CartonOrder
from app.schemas.carton_mark import CartonMarkAssetOut, CartonMarkAssetOrderOut
from app.services.carton_mark import (
    CartonMarkDocumentConfigurationError, CartonMarkDocumentError,
    extract_excel_document_items, validate_carton_mark_document_file,
)
from app.services.carton_mark_library import _excel_content_type, _now_text


IMAGE_FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
IMAGE_CONTENT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
MAX_ASSET_IMAGE_PIXELS = 40_000_000


def validate_asset_image(file_name, content):
    if not content or len(content) > 20 * 1024 * 1024:
        raise CartonMarkDocumentError("箱唛图片不能为空，单个文件不能超过 20 MB")
    try:
        with Image.open(BytesIO(content)) as image:
            if image.format != IMAGE_FORMATS[Path(file_name).suffix.lower()]:
                raise CartonMarkDocumentError("箱唛图片内容与文件扩展名不符")
            if image.width * image.height > MAX_ASSET_IMAGE_PIXELS:
                raise CartonMarkDocumentError("箱唛图片像素总数不能超过 4000 万，请缩小图片后上传")
            if getattr(image, "n_frames", 1) != 1:
                raise CartonMarkDocumentError("箱唛资料请上传静态图片")
            image.verify()
        # JPEG/WebP verify() alone does not decode every pixel of a truncated file.
        with Image.open(BytesIO(content)) as image:
            image.load()
    except CartonMarkDocumentError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError) as exc:
        raise CartonMarkDocumentError("箱唛图片无法读取，请检查是否损坏；支持 JPG、PNG、WebP") from exc


def identity(value):
    return " ".join(unicodedata.normalize("NFKC", value).strip().split()).casefold()


def target_kind(order):
    # The mark library's public name for a workshop miscellaneous order is MISC.
    return "MISC" if order.order_kind == "WORKSHOP_MISC" else order.order_kind


def purchase_target(row):
    return row["kind"] == "REGULAR" or row.get("main_order") is True


def available_orders(db, factory):
    scope = db.info.get("carton_asset_listing")
    if scope is not None and factory in scope["orders"]:
        return scope["orders"][factory]
    result = list(db.scalars(select(CartonOrder).where(CartonOrder.factory_id == factory,
        CartonOrder.deleted_at.is_(None), CartonOrder.status != "CANCELLED")))
    if scope is not None:
        scope["orders"][factory] = result
    return result


def recognize_asset(file_name, content, known_contracts):
    # Windows and POSIX upload paths both reduce to a harmless original basename.
    safe_name = Path((file_name or "").replace("\\", "/")).name
    suffix = Path(safe_name).suffix.lower()
    if len(safe_name) > 255:
        raise CartonMarkDocumentError("文件名不能超过 255 个字符")
    if suffix not in IMAGE_FORMATS and suffix not in {".pdf", ".xls", ".xlsx", ".xlsm"}:
        raise CartonMarkDocumentError("箱唛资料仅支持 PDF、Excel、JPG、PNG、WebP")
    kind = "image" if suffix in IMAGE_FORMATS else "pdf" if suffix == ".pdf" else "excel"
    if kind == "image":
        validate_asset_image(safe_name, content)
    else:
        safe_name = validate_carton_mark_document_file(safe_name, content, kind=kind)
    warning = ""
    if kind == "image":
        text = ""
    elif kind == "excel":
        try:
            extracted = extract_excel_document_items(safe_name, content)
            text = "\n".join(item.text for item in extracted.items)
        except CartonMarkDocumentConfigurationError:
            text, warning = "", "正文读取组件未就绪，已按文件名识别，可手工关联。"
    else:
        from pypdf import PdfReader
        try:
            reader = PdfReader(BytesIO(content), strict=False)
            if len(reader.pages) > 100 or not reader.pages:
                raise CartonMarkDocumentError("PDF 页数必须为 1–100 页")
            text = "\n".join((page.extract_text() or "")[:50000] for page in reader.pages)
            if not text.strip():
                warning = "PDF 没有可读取文字，已按文件名识别，可手工关联。"
        except CartonMarkDocumentError:
            raise
        except Exception as exc:
            raise CartonMarkDocumentError("PDF 无法读取，请检查是否损坏或加密") from exc
    raw_stem = unicodedata.normalize("NFKC", Path(safe_name).stem).strip()
    stem = re.sub(r"(?:[ _-]*(?:shipping[ _-]*marks?|carton[ _-]*marks?|箱唛|打印版|正唛|侧唛|照片|图片|初稿|待确认|已确认)|[ _-]+(?:front|side))(?:[ _-]*\(?\d+\)?)?$", "", raw_stem, flags=re.I)
    sources = {}
    original_key = identity(raw_stem)
    lower_stem = stem.casefold()
    for contract in known_contracts:
        if len(contract) >= 5 and identity(contract) == original_key:
            sources.setdefault(original_key, (contract, "filename"))
            continue
        if len(contract) < 5 or contract.casefold() not in lower_stem:
            continue
        if re.search(r"(?<![A-Za-z0-9./-])" + re.escape(contract) + r"(?![A-Za-z0-9./-])", stem, re.I):
            sources.setdefault(identity(contract), (contract, "filename"))
    # Only infer a whole filename when it contains no known contract token.
    if not sources and 5 <= len(stem) <= 128 and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", stem) and re.search(r"\d", stem):
        sources[identity(stem)] = (stem, "filename")
    for candidate in re.findall(r"(?:合同(?:编号|号)?|CONTRACT\s*(?:NO\.?|NUMBER|#)?)\s*[:：#]?\s*([A-Za-z0-9][A-Za-z0-9._/-]{3,127})", text, flags=re.I):
        sources[identity(candidate)] = (candidate, "document")
    normalized_text = unicodedata.normalize("NFKC", text)
    for contract in known_contracts:
        if len(contract) < 5 or contract not in normalized_text:
            continue
        if re.search(r"(?<![\w./-])" + re.escape(contract) + r"(?![\w./-])", normalized_text, re.I):
            sources.setdefault(identity(contract), (contract, "order_contract"))
    values = sorted(sources.values())
    contract, source = values[0] if len(values) == 1 else ("", "")
    if len(values) > 1:
        warning = "识别到多个合同号，请选择订单或手工确认合同号。"
    return dict(file_name=safe_name, kind=kind, contract_number=contract,
                recognition_source=source, candidates=[v[0] for v in values], warning=warning)


def _matching_asset_orders(asset, orders, *, include_opening):
    if getattr(asset,'owner_department',None):
        session=object_session(asset)
        if session:
            from app.services.carton_asset_targets import purchase_order_ids
            identifiers=purchase_order_ids(session,asset,include_opening=include_opening)
            return [order for order in orders if order.id in identifiers]
        identifiers={link.order_id for link in asset.order_bindings}
        if asset.bound_order_id:identifiers.add(asset.bound_order_id)
        return [order for order in orders if order.id in identifiers]
    if asset.recognition_source == "manual_orders":
        identifiers = {link.order_id for link in asset.order_bindings}
        # An empty/deleted explicit selection never falls back to a contract match.
        return [order for order in orders if order.id in identifiers]
    matches = [order for order in orders if
        (getattr(order, "order_kind", "REGULAR") == "REGULAR" or order.id == asset.bound_order_id)
        and identity(order.contract_no) == identity(asset.contract_number)] if asset.contract_number else []
    if asset.recognition_source == "manual_order" or asset.bound_order_id:
        matches = [o for o in matches if o.id == asset.bound_order_id]
    return matches


def matching_asset_orders(asset, orders, *, include_opening=True):
    matched = _matching_asset_orders(asset, orders, include_opening=include_opening)
    if include_opening and not getattr(asset, 'owner_department', None):
        session = object_session(asset)
        if session:
            from app.services.carton_asset_targets import opening_purchase_order_ids
            additions = opening_purchase_order_ids(session, asset) - {order.id for order in matched}
            return [*matched, *(order for order in orders if order.id in additions)]
    return matched


def asset_out(asset, orders, workflow=None, sharing=None):
    from app.services import carton_mark_asset_workflow as lifecycle
    from app.schemas.carton_mark import CartonMarkAssetWorkflow
    if workflow is None:
        session = object_session(asset)
        workflow = lifecycle.current(session, asset) if session else CartonMarkAssetWorkflow()
    matches = matching_asset_orders(asset, orders)
    if sharing is None:
        from app.services.carton_mark_sharing import current
        session = object_session(asset)
        sharing = current(session, asset) if session else {}
    sharing = dict(sharing)
    session = object_session(asset)
    if session:
        from app.services.carton_mark_associations import projection
        sharing['associations'] = projection(session, asset, matches, sharing)
    explicit = asset.recognition_source in {"manual_order", "manual_orders"} or bool(asset.bound_order_id)
    ambiguous = not explicit and len({identity(o.customer_code) for o in matches}) > 1
    status = "AMBIGUOUS" if ambiguous else "BOUND" if matches else "NO_ORDER" if asset.contract_number else "UNBOUND"
    return CartonMarkAssetOut(id=asset.id, factory_id=asset.factory_id, file_name=asset.file_name,
        owner_department=asset.owner_department,owner_supplier_id=asset.owner_supplier_id,asset_purpose=asset.asset_purpose,
        kind=asset.kind, photo_group_id=asset.photo_group_id, size_bytes=asset.size_bytes, sha256=asset.sha256,
        contract_number=asset.contract_number, bound_order_id=asset.bound_order_id,
        bound_order_ids=[link.order_id for link in asset.order_bindings] if asset.recognition_source == "manual_orders" else ([asset.bound_order_id] if asset.bound_order_id else []),
        recognition_source=asset.recognition_source, candidates=json.loads(asset.candidates_json),
        warning=asset.warning, binding_status=status, revision=asset.revision,
        created_by_name=asset.created_by_name, created_at=asset.created_at, workflow=workflow, **sharing,
        orders=[CartonMarkAssetOrderOut(id=o.id, order_no=o.order_no, contract_no=o.contract_no,
            customer_name=o.customer_name, item_no=o.item_no) for o in matches])


def active_asset(db, factory, asset_id):
    asset = db.scalar(select(CartonMarkAsset).where(CartonMarkAsset.id == asset_id,
        CartonMarkAsset.factory_id == factory, CartonMarkAsset.is_archived.is_(False)))
    if asset is None or asset.recognition_source == 'materials_folder':
        raise HTTPException(404, "未找到箱唛原文件")
    return asset


def list_assets(db, factory, order_id=None):
    from app.services import carton_mark_asset_workflow as lifecycle
    from app.schemas.carton_mark import CartonMarkAssetWorkflow
    orders = available_orders(db, factory)
    if order_id and not any(o.id == order_id for o in orders):
        raise HTTPException(404, "未找到本厂订单")
    assets = list(db.scalars(select(CartonMarkAsset).where(CartonMarkAsset.factory_id == factory,
        CartonMarkAsset.is_archived.is_(False), CartonMarkAsset.recognition_source != 'materials_folder').order_by(CartonMarkAsset.created_at.desc(), CartonMarkAsset.id)))
    workflows = lifecycle.states(db, factory, [asset.id for asset in assets])
    from app.services import carton_mark_sharing
    sharing = carton_mark_sharing.states(db, factory, [asset.id for asset in assets])
    result = [asset_out(asset, orders, workflows.get(asset.id, CartonMarkAssetWorkflow()), sharing.get(asset.id, {})) for asset in assets]
    if order_id:
        result = [asset for asset in result if asset.binding_status == "BOUND" and any(o.id == order_id for o in asset.orders)]
    return result


def audit(db, user, asset, event, detail):
    db.add(CartonAuditEvent(id=f"CAE-{uuid4().hex}", factory_id=asset.factory_id,
        event_type=event, entity_type="carton_mark_asset", entity_id=asset.id,
        detail_json=json.dumps(detail, ensure_ascii=False, sort_keys=True), actor_user_id=user.id,
        actor_name=user.display_name, created_at=_now_text()))


def save_asset(db, user, factory, content, recognition, options=None):
    from app.services import carton_mark_asset_workflow as lifecycle
    from app.schemas.carton_mark import CartonMarkAssetUploadOptions
    from app.services.carton_mark_sharing import internal_actor
    user = internal_actor(db, user, factory)
    options = options or CartonMarkAssetUploadOptions()
    sha = hashlib.sha256(content).hexdigest()
    from app.services import carton_mark_associations as associations
    metadata = options.model_dump(mode='json')
    request_id, saved = associations.request_event(db, user, factory, options.request_id, 'UPLOAD',
        {'sha256': sha, 'name': recognition['file_name'], 'options': metadata},
        legacy_data={'sha256': sha, 'recognition': recognition, 'options': metadata})
    if saved and 'result' in saved:
        previous = active_asset(db, factory, saved['result']['asset_id'])
        from app.services.carton_mark_sharing import ensure_asset_access
        ensure_asset_access(db, user, previous, write=True)
        db.rollback()
        return asset_out(previous, available_orders(db, factory)), 'duplicate'
    timestamp = _now_text()
    asset = CartonMarkAsset(id=f"CMA-{uuid4().hex}", factory_id=factory,
        file_name=recognition["file_name"], kind=recognition["kind"], content=content,
        content_type=IMAGE_CONTENT_TYPES[Path(recognition["file_name"]).suffix.lower()] if recognition["kind"] == "image"
            else "application/pdf" if recognition["kind"] == "pdf" else _excel_content_type(recognition["file_name"]),
        sha256=sha, size_bytes=len(content), contract_number=recognition["contract_number"],
        recognition_source=recognition["recognition_source"], candidates_json=json.dumps(recognition["candidates"]),
        warning=recognition["warning"], created_by=user.id, created_by_name=user.display_name,
        created_at=timestamp, updated_at=timestamp, revision=1, is_archived=False)
    from app.services import carton_asset_access as ownership
    parent=active_asset(db,factory,options.previous_asset_id) if options.previous_asset_id else None
    if parent and not parent.owner_department:
        from app.services.carton_asset_context import legacy_write_access
        if options.owner_department in ownership.WAREHOUSE_DEPARTMENTS:
            raise HTTPException(409, '历史原件只读，请上传独立新版资料')
        legacy_write_access(user, parent)
    if ownership.enabled() and parent:
        ownership.ensure(db,user,parent,write=True)
        if options.owner_department and options.owner_department!=parent.owner_department:
            raise HTTPException(422,'修改稿必须保留原部门和供应商归属')
        asset.owner_department=parent.owner_department
        asset.owner_supplier_id=parent.owner_supplier_id
        asset.asset_purpose=parent.asset_purpose
    else:
        ownership.legacy(db,user,asset,department=options.owner_department)
    if ownership.enabled() and options.status=='READY':
        if asset.asset_purpose!='MATERIAL':raise HTTPException(422,'内部凭据不是制作资料')
        ownership.ensure(db,user,asset,write=True,confirm=True)
    db.add(asset)
    lifecycle.initialize(db, user, asset, options or CartonMarkAssetUploadOptions())
    from app.services import carton_mark_sharing
    carton_mark_sharing.initialize(db, user, asset, options or CartonMarkAssetUploadOptions())
    if options.targets is not None:
        associations.apply(db, user, asset, options.targets)
    elif ownership.enabled() and asset.owner_department:
        from app.services import carton_asset_targets as quick_targets
        if options.previous_asset_id:
            quick_targets.record(db,user,asset,quick_targets.valid(db,parent,include_opening=False))
        else:
            rows=quick_targets.candidates(db,user,factory,recognition['contract_number']) if recognition['contract_number'] else []
            quick_targets.record(db,user,asset,rows if len(rows)==1 else [])
    if parent and options.targets is None:
        from app.services.carton_asset_context import record_revision_originals
        record_revision_originals(db, user, asset, parent)
    audit(db, user, asset, "CARTON_MARK_ASSET_CREATED", {"sha256": sha, "contract_number": asset.contract_number})
    associations.record_request(db, user, asset, request_id, saved, {'asset_id': asset.id})
    db.commit()
    return asset_out(asset, available_orders(db, factory)), "created"


def binding_orders(db, factory, user=None):
    from app.services.carton_mark_sharing import ensure_customer
    def allowed(order):
        if user is None: return True
        try: ensure_customer(db, user, order)
        except HTTPException: return False
        return True
    return [CartonMarkAssetOrderOut(id=o.id, order_no=o.order_no, contract_no=o.contract_no,
        customer_name=o.customer_name, item_no=o.item_no)
        for o in sorted(available_orders(db, factory), key=lambda o: (o.contract_no, o.order_no, o.id)) if allowed(o)]


def binding_values(db, factory, payload):
    if payload.order_ids is not None:
        if payload.order_id or payload.contract_number.strip():
            raise HTTPException(422, "多合同关联请只提交所选订单，不同时填写单个合同或订单")
        identifiers = set(payload.order_ids)
        if len(identifiers) != len(payload.order_ids):
            raise HTTPException(422, "关联订单不能重复")
        orders = [order for order in available_orders(db, factory) if order.id in identifiers]
        if len(orders) != len(identifiers):
            raise HTTPException(404, "关联订单不存在、已取消或不属于当前厂区")
        if len({identity(order.customer_code) for order in orders}) != 1:
            raise HTTPException(422, "同一箱唛资料只能关联同一客户的多个合同，请分别维护不同客户的资料")
        return dict(contract_number="", bound_order_id=None, recognition_source="manual_orders", warning="")
    contract = payload.contract_number.strip()
    if payload.order_id:
        order = next((o for o in available_orders(db, factory) if o.id == payload.order_id), None)
        if order is None:
            raise HTTPException(404, "未找到本厂订单")
        if contract and identity(contract) != identity(order.contract_no):
            raise HTTPException(422, "合同号与所选订单不一致")
        contract = order.contract_no
    return dict(contract_number=contract, bound_order_id=payload.order_id,
        recognition_source="manual_order" if payload.order_id else "manual", warning="")


def replace_order_bindings(asset, payload):
    existing = {link.order_id: link for link in asset.order_bindings}
    asset.order_bindings[:] = [existing.get(identifier) or CartonMarkAssetOrderBinding(
        asset_id=asset.id, factory_id=asset.factory_id, order_id=identifier)
        for identifier in sorted(payload.order_ids or [])]


def change_binding(db, user, factory, asset_id, payload):
    from app.services.carton_procurement import _lock_receipt_factory
    _lock_receipt_factory(db, factory)
    asset = active_asset(db, factory, asset_id)
    if asset.photo_group_id:
        raise HTTPException(409, "照片已组成组，请修改整组关联，或先解除分组")
    values = binding_values(db, factory, payload)
    from app.services.carton_mark_sharing import validate_binding_change
    validate_binding_change(db, user, asset, payload)
    before_ids = [link.order_id for link in asset.order_bindings] or ([asset.bound_order_id] if asset.bound_order_id else [])
    try:
        result = db.execute(update(CartonMarkAsset).where(CartonMarkAsset.id == asset.id,
            CartonMarkAsset.factory_id == factory, CartonMarkAsset.photo_group_id.is_(None),
            CartonMarkAsset.revision == payload.revision, CartonMarkAsset.is_archived.is_(False)).values(
                **values, revision=payload.revision + 1, updated_at=_now_text()))
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(409, "资料已被修改，请刷新后重试")
        replace_order_bindings(asset, payload)
        from app.services import carton_asset_targets
        carton_asset_targets.sync_legacy(db,user,asset)
        audit(db, user, asset, "CARTON_MARK_ASSET_BOUND", {"contract_number": values["contract_number"], "order_id": payload.order_id,
              "before_order_ids": before_ids, "order_ids": payload.order_ids})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "目标订单已变化，请刷新后重新关联") from exc
    db.refresh(asset)
    return asset_out(asset, available_orders(db, factory))


def change_photo_group(db, user, factory, payload, *, group_id=None, ungroup=False):
    """Every group writer updates all active members with their original revisions.

    Whole-group membership and sorted CAS writes serialize merges, binding and
    dissolving without letting a partially filtered client silently split a group.
    """
    from app.services.carton_procurement import _lock_receipt_factory
    _lock_receipt_factory(db, factory)
    references = {ref.id: ref.revision for ref in payload.assets}
    if len(references) != len(payload.assets):
        raise HTTPException(422, "照片不能重复选择")
    selected = list(db.scalars(select(CartonMarkAsset).where(
        CartonMarkAsset.factory_id == factory, CartonMarkAsset.id.in_(references),
        CartonMarkAsset.is_archived.is_(False)).order_by(CartonMarkAsset.id)))
    from app.services.carton_mark_sharing import ensure_asset_access
    for asset in selected: ensure_asset_access(db, user, asset, write=True)
    if len(selected) != len(references):
        raise HTTPException(404, "未找到本厂有效照片，请刷新后重试")
    if any(asset.kind != "image" for asset in selected):
        raise HTTPException(422, "照片组只能包含图片原文件")
    if group_id and any(asset.photo_group_id != group_id for asset in selected):
        raise HTTPException(409, "照片组已变化，请刷新后重试")
    previous_groups = {asset.photo_group_id for asset in selected if asset.photo_group_id}
    grouped_members = set(db.scalars(select(CartonMarkAsset.id).where(
        CartonMarkAsset.factory_id == factory, CartonMarkAsset.photo_group_id.in_(previous_groups),
        CartonMarkAsset.is_archived.is_(False)))) if previous_groups else set()
    if not grouped_members <= set(references):
        raise HTTPException(409, "请选中已有照片组的全部照片后操作")
    if not group_id and len(selected) < 2:
        raise HTTPException(422, "请选择至少两张照片组成组")
    values = {} if ungroup else binding_values(db, factory, payload)
    if not ungroup:
        from app.services.carton_mark_sharing import validate_binding_change
        for asset in selected: validate_binding_change(db, user, asset, payload)
    target = None if ungroup else group_id or f"CMP-{uuid4().hex}"
    timestamp = _now_text()
    try:
        for asset in selected:
            revision = references[asset.id]
            result = db.execute(update(CartonMarkAsset).where(
                CartonMarkAsset.id == asset.id, CartonMarkAsset.factory_id == factory,
                CartonMarkAsset.revision == revision, CartonMarkAsset.is_archived.is_(False),
                CartonMarkAsset.photo_group_id == asset.photo_group_id).values(
                    **values, photo_group_id=target, revision=revision + 1, updated_at=timestamp))
            if result.rowcount != 1:
                raise HTTPException(409, "照片已被修改，整组未保存，请刷新后重试")
            if not ungroup:
                replace_order_bindings(asset, payload)
                from app.services import carton_asset_targets
                carton_asset_targets.sync_legacy(db,user,asset)
            audit(db, user, asset, "CARTON_MARK_PHOTO_UNGROUPED" if ungroup else "CARTON_MARK_PHOTO_GROUP_SAVED",
                {"photo_group_id": target, "previous_groups": sorted(previous_groups),
                 "contract_number": values.get("contract_number", asset.contract_number),
                 "order_id": values.get("bound_order_id", asset.bound_order_id),
                 "order_ids": [link.order_id for link in asset.order_bindings]})
        db.commit()
    except (IntegrityError, HTTPException) as exc:
        db.rollback()
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(409, "关联订单已变化，整组未保存，请刷新后重试") from exc
    orders = available_orders(db, factory)
    for asset in selected:
        db.refresh(asset)
    return [asset_out(asset, orders) for asset in selected]


def archive_asset(db, user, factory, asset_id, revision):
    from app.services.carton_procurement import _lock_receipt_factory
    _lock_receipt_factory(db, factory)
    asset = active_asset(db, factory, asset_id)
    from app.services.carton_mark_sharing import ensure_asset_access
    ensure_asset_access(db, user, asset, write=True)
    result = db.execute(update(CartonMarkAsset).where(CartonMarkAsset.id == asset.id,
        CartonMarkAsset.revision == revision, CartonMarkAsset.is_archived.is_(False)).values(
            is_archived=True, photo_group_id=None, revision=revision + 1, updated_at=_now_text()))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "资料已被修改，请刷新后重试")
    audit(db, user, asset, "CARTON_MARK_ASSET_ARCHIVED", {"revision": revision})
    db.commit()
