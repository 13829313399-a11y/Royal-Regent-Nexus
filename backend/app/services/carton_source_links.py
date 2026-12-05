"""Structured, factory-bound source references for existing receipt evidence."""
import json
from fastapi import HTTPException
from sqlalchemy import select
from app.models.carton_special_requests import SpecialRequest, SpecialShipment, SpecialShipmentLine, SpecialReceiptLink, UnifiedDelivery
from app.models.carton_procurement import CartonReceiptLine, CartonAuditEvent, CartonOrderLine, CartonOrder
from app.models.carton_price_review import CartonPriceReview
from app.models.carton_supplier_portal import SupplierShipment

MANUAL_PAPERS_ADDED = 'WAREHOUSE_DELIVERY_PAPERS_ADDED'


def delivery_extensions(db, factory, group_ids):
    result = {}
    if group_ids:
        for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
                CartonAuditEvent.entity_type == 'carton_unified_delivery', CartonAuditEvent.entity_id.in_(group_ids),
                CartonAuditEvent.event_type == MANUAL_PAPERS_ADDED).order_by(CartonAuditEvent.sequence)):
            result.setdefault(event.entity_id, []).append(json.loads(event.detail_json))
    return result


def delivery_children(db, group, extensions=None):
    children = json.loads(group.children_json)
    if extensions is None:
        extensions = delivery_extensions(db, group.factory_id, [group.id])
    for entry in extensions.get(group.id, []):
        if entry.get('formal_id'):
            children['formal_id'] = entry['formal_id']
        children['special_ids'].extend(entry['special_ids'])
    return children


def ensure_native_shipment_writable(db, shipment, *, delivery_group_id=None):
    group = db.scalar(select(UnifiedDelivery).where(
        UnifiedDelivery.factory_id == shipment.factory_id,
        UnifiedDelivery.supplier_id == shipment.supplier_id,
        UnifiedDelivery.delivery_note_no == shipment.delivery_note_no))
    if group and delivery_children(db, group).get('formal_id') == shipment.id and group.id != delivery_group_id:
        raise HTTPException(409, "此收料属于原混装送货单，请从原单办理")


def delivery_ids(db, factory):
    result = {}
    groups = list(db.scalars(select(UnifiedDelivery).where(UnifiedDelivery.factory_id == factory)))
    extensions = delivery_extensions(db, factory, [group.id for group in groups])
    for group in groups:
        children = delivery_children(db, group, extensions)
        for identifier in [children.get('formal_id'), *children.get('special_ids', [])]:
            if identifier:
                result[identifier] = group.id
    return result


def extra_classifications(db, factory, shipment_ids):
    classifications = {}
    for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
            CartonAuditEvent.event_type == 'SUPPLIER_SHIPMENT_RECEIVED',
            CartonAuditEvent.entity_id.in_(shipment_ids))):
        detail = json.loads(event.detail_json)
        for line in detail.get('acceptance', {}).get('lines', []):
            kind = {'SAMPLE': 'SAMPLE', 'MISC': 'WORKSHOP_MISC', 'GIFT': 'SUPPLIER_GIFT'}.get(line.get('no_order_decision'))
            if kind:
                classifications[(detail.get('receipt_id'), line.get('shipment_line_id'))] = kind
    return classifications


def classified_gift(db, paper, shipment_id=None, shipment_line_id=None):
    if not paper or paper.order_line_id or paper.source_type != "AD_HOC":
        return False
    if paper.customer_code == "__SUPPLIER_GIFT__":
        return True
    if not shipment_id or not shipment_line_id:
        return False
    classifications = extra_classifications(db, paper.factory_id, [shipment_id])
    return classifications.get((paper.receipt_id, shipment_line_id)) == "SUPPLIER_GIFT"


def line_sources(db, factory, line_ids):
    if not line_ids:
        return {}
    groups = delivery_ids(db, factory)
    result = {}
    query = select(SpecialReceiptLink.receipt_line_id, SpecialShipmentLine, SpecialShipment, SpecialRequest).join(
        SpecialShipmentLine, SpecialShipmentLine.id == SpecialReceiptLink.shipment_line_id).join(
        SpecialShipment, SpecialShipment.id == SpecialShipmentLine.shipment_id).join(
        SpecialRequest, SpecialRequest.id == SpecialShipment.request_id).where(
        SpecialReceiptLink.factory_id == factory, SpecialShipmentLine.factory_id == factory,
        SpecialShipment.factory_id == factory, SpecialRequest.factory_id == factory,
        SpecialReceiptLink.receipt_line_id.in_(line_ids))
    for line_id, paper, shipment, request in db.execute(query):
        frozen = json.loads(paper.snapshot_json)
        result[line_id] = dict(id=request.id, request_no=request.request_no,
            kind=request.kind if request.origin == 'SUPPLIER_EXTRA' else frozen.get('kind', request.kind),
            line_id=paper.request_line_id, shipment_id=shipment.id,
            delivery_id=groups.get(shipment.id, 'SPECIAL:' + shipment.id))
    reviews = list(db.scalars(select(CartonPriceReview).where(CartonPriceReview.factory_id == factory,
        CartonPriceReview.receipt_line_id.in_(line_ids), CartonPriceReview.source_kind == 'REGULAR')))
    classifications = extra_classifications(db, factory, {review.shipment_id for review in reviews})
    papers = {paper.id: paper for paper in db.scalars(select(CartonReceiptLine).where(
        CartonReceiptLine.factory_id == factory, CartonReceiptLine.id.in_(line_ids)))}
    for review in reviews:
        source = dict(delivery_id=groups.get(review.shipment_id, 'FORMAL:' + review.shipment_id))
        paper = papers.get(review.receipt_line_id)
        kind = classifications.get((paper.receipt_id, review.shipment_line_id)) if paper else None
        if kind:
            source['kind'] = kind
        result.setdefault(review.receipt_line_id, source)
    return result


def receipt_sources(db, receipt, papers=None):
    papers = papers if papers is not None else list(db.scalars(select(CartonReceiptLine).where(
        CartonReceiptLine.factory_id == receipt.factory_id, CartonReceiptLine.receipt_id == receipt.id)))
    sources = line_sources(db, receipt.factory_id, [paper.id for paper in papers])
    requests = {source['id']: source for source in sources.values() if source.get('id')}
    identifiers = list(dict.fromkeys(source['delivery_id'] for source in sources.values()))
    if not identifiers:
        shipment = db.scalar(select(SupplierShipment).where(SupplierShipment.factory_id == receipt.factory_id,
            SupplierShipment.receipt_id == receipt.id))
        if shipment:
            identifiers = [delivery_ids(db, receipt.factory_id).get(shipment.id, 'FORMAL:' + shipment.id)]
        else:
            # All-rejected batches have no price review. The shipment's current
            # pointer may have advanced; the immutable acceptance audit keeps
            # the original source for reversed and superseded receipts too.
            events = db.scalars(select(CartonAuditEvent).where(
                CartonAuditEvent.factory_id == receipt.factory_id,
                CartonAuditEvent.entity_type == 'supplier_shipment',
                CartonAuditEvent.event_type.in_(['SUPPLIER_SHIPMENT_RECEIVED', 'SUPPLIER_SHIPMENT_RECEIPT_LINKED'])))
            for event in events:
                if json.loads(event.detail_json).get('receipt_id') != receipt.id:
                    continue
                shipment = db.get(SupplierShipment, event.entity_id)
                if shipment and shipment.factory_id == receipt.factory_id and shipment.supplier_id == receipt.supplier_id:
                    identifiers = [delivery_ids(db, receipt.factory_id).get(shipment.id, 'FORMAL:' + shipment.id)]
                    break
    kinds = {source['kind'] for source in sources.values() if source.get('kind')}
    linked_ids = {paper.order_line_id for paper in papers if paper.order_line_id}
    if linked_ids:
        kinds.update('PURCHASE' if kind == 'REGULAR' else kind for kind in db.scalars(select(CartonOrder.order_kind)
            .join(CartonOrderLine, CartonOrderLine.order_id == CartonOrder.id)
            .where(CartonOrder.factory_id == receipt.factory_id, CartonOrderLine.id.in_(linked_ids)).distinct()))
    if any(not paper.order_line_id and not sources.get(paper.id, {}).get('kind') for paper in papers):
        kinds.add('LEGACY')
    delivery_id = identifiers[0] if len(identifiers) == 1 else None
    group = db.get(UnifiedDelivery, delivery_id) if delivery_id and not delivery_id.startswith(('FORMAL:', 'SPECIAL:')) else None
    original = group
    if delivery_id and delivery_id.startswith('FORMAL:'):
        original = db.get(SupplierShipment, delivery_id[7:])
    return dict(source_requests=list(requests.values()), delivery_id=delivery_id,
        original_delivery_note_no=original.delivery_note_no if original and original.factory_id == receipt.factory_id
        and original.supplier_id == receipt.supplier_id else None,
        business_kinds=sorted(kinds))
