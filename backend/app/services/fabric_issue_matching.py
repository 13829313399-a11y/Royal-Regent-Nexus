"""Review direct fabric issues under the posting lock, before any stock changes."""
import json
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import uuid5

from fastapi import HTTPException
from sqlalchemy import select

from app.core.time import business_now
from app.models.material_handover import HandoverDocument
from app.services import material_handover as handover, warehouse_operations as wh
from app.services.fabric_pending_requests import _json
from app.services.material_handover_receipts import reversals_by_receipt


def lock(db, review, originals=()):
    # Cutting master and order lines must precede the shared factory lock.
    from app.services.fabric_roll_issues import lock_requests
    ids = set(originals)
    if review:
        ids.update(c.document_id for c in review.choices if c.source == 'REQUEST')
    return lock_requests(db, ids)


@dataclass
class IssuePlan:
    metadata: dict = field(default_factory=dict)
    documents: dict = field(default_factory=dict)

    def finish(self, db, actor, payload, movements):
        """Record the handover audit trail once per document in this same transaction."""
        if not self.documents:
            return
        access = handover.staff(actor, 'operate')
        _, entries = wh.projection(db, 'fabric')
        for uid, row in self.documents.items():
            posted = [m for m in movements if m['data'].get('handover_document_id') == uid]
            row.revision += 1
            row.updated_at = business_now().isoformat()
            db.flush()
            event_id = uuid5(payload.request_id, f'direct-issue:{uid}')
            detail = {'operation_ids': [m['id'] for m in posted], 'stock_request_id': str(payload.request_id),
                      'selections': {
                'request_id': str(event_id), 'business_date': payload.business_date.isoformat(),
                'lines': [dict(line_id=m['data']['handover_line_id'], batch_id=m['data']['batch_id'],
                               quantity=m['data']['quantity']) for m in posted]}}
            handover.event(db, access, row, 'POST', event_id,
                           wh.digest(['direct-issue', uid, actor.id, detail]), detail,
                           handover.output(db, row, entries=entries, manual_links={}))


def _key(party, data):
    return party.strip(), data.get('item_code'), data.get('unit'), data.get('material_category')


def _sources(db, actor, entries, keys):
    """Group effective requests and handover lines once, independent of dashboard pagination."""
    from app.services.fabric_roll_issues import approval_index
    access = handover.staff(actor, 'operate')
    awaiting = {uid for approval in approval_index(entries).values() if approval['status'] == 'PENDING'
                for uid in approval['request_ids']}
    sources = defaultdict(list)
    amounts = defaultdict(lambda: defaultdict(Decimal))
    for entry in entries.values():
        if entry.get('reversed'):
            continue
        data = entry['data']
        if entry['kind'] == 'ISSUE' and data.get('handover_document_id'):
            amounts[data['handover_document_id']][data['handover_line_id']] += wh.decimal(data['quantity'])
        if entry['kind'] != 'REQUEST' or entry.get('closed'):
            continue
        key = _key(data['counterparty'], data)
        if key not in keys:
            continue
        remaining = wh.decimal(data['quantity']) - wh.decimal(entry['issued_quantity'])
        if remaining <= 0:
            continue
        cutting = data.get('cutting_request') or {}
        option = dict(source='REQUEST', document_id=entry['id'], line_id='', source_no=data.get('source_no', ''),
                      order_no=cutting.get('order_no') or data.get('production_no', ''),
                      task_name=cutting.get('task_name', ''), business_date=entry['business_date'],
                      remaining=wh.text(remaining), awaiting=entry['id'] in awaiting)
        sources[key].append((option, data, None))

    last_correction = defaultdict(str)
    for original_id, reversal in reversals_by_receipt(entries).items():
        original = entries.get(original_id, {}).get('data', {})
        if original.get('handover_document_id'):
            key = (original['handover_document_id'], original['handover_line_id'])
            last_correction[key] = max(last_correction[key], reversal['business_date'])
    doc = HandoverDocument
    body = _json(db, doc.data_json)
    query = select(doc).where(doc.factory_id == wh.FACTORY, doc.status == 'CONFIRMED',
        handover.document_scope(db, access), body['kind'].as_string() == 'ISSUE',
        body['counterparty'].as_string().in_({key[0] for key in keys})).order_by(doc.id)
    for row in db.scalars(query.execution_options(populate_existing=True)):
        data = json.loads(row.data_json)
        progress, _ = handover.document_progress(data['lines'], amounts[row.id])
        for position, line in enumerate(data['lines'], 1):
            key = _key(data['counterparty'], line)
            remaining = progress[line['id']]['remaining']
            if key not in keys or wh.decimal(remaining) <= 0:
                continue
            option = dict(source='HANDOVER', document_id=row.id, line_id=line['id'], position=position,
                          source_no=data['source_no'], order_no=line.get('production_no') or data.get('production_no', ''),
                          business_date=data['document_date'], revision=row.revision, code_version=row.code_version,
                          remaining=remaining, corrected_on=last_correction[row.id, line['id']])
            sources[key].append((option, line, row))
    return sources


def _matches(batch, line, paper, item):
    if not paper:
        if not wh.same_item(batch, line):
            return False
    elif any(line.get(k) and line[k] != batch.get(k) for k in ('lot', 'roll_no')):
        return False
    if line.get('cutting_request') or getattr(item, 'mode', None):
        return batch['item_name'] == line['item_name']
    return True


def _blocked(payload, item, option, line):
    if option.get('awaiting'):
        return '该申请有待审批的拟发卷，请先核对原申请。'
    day = payload.business_date.isoformat()
    if day < option['business_date'] or day < option.get('corrected_on', ''):
        return '实发日期早于原单或冲销日期，请核对。'
    if line.get('cutting_request'):
        if getattr(payload, 'issue_destination', None) or getattr(payload, 'destination', None):
            return '裁床申请须发往原领用方。'
        if getattr(item, 'allocations', None):
            return '裁床申请不能另作放产单分配。'
    if wh.quantity(item.quantity, '本次实发') > wh.decimal(option['remaining']):
        return '超过待发量，请调整数量或从原单办理。'
    return ''


def _paper_metadata(payload, row, line_id, index):
    data = handover.HandoverData.model_validate_json(row.data_json)
    line = next(line for line in data.lines if line.id == line_id)
    return dict(source_system='MATERIAL_HANDOVER', source_no=data.source_no, source_version=str(row.code_version),
                source_line=f'{row.id}:{line.id}:{wh.digest([str(payload.request_id), index])[:24]}',
                production_no=line.production_no or data.production_no, handover_document_id=row.id,
                handover_line_id=line.id, handover_code_version=row.code_version,
                handover_line_snapshot=line.model_dump(mode='json'), handover_supplier_id='',
                handover_contract_no=line.contract_no or data.contract_no,
                handover_product_no=line.product_no or data.product_no,
                handover_request_id=str(uuid5(payload.request_id, f'direct-issue:{row.id}')),
                direct_source_no=getattr(payload, 'source_no', ''))


def prepare(db, actor, payload, stock, entries):
    plan = IssuePlan()
    review = payload.issue_review
    items = getattr(payload, 'items', [payload])
    candidates = {}
    for index, item in enumerate(items):
        if getattr(payload, 'original_id', '') or getattr(item, 'original_id', ''):
            continue
        batch = wh.batch_for(stock, item.batch_id)
        party = getattr(item, 'counterparty', '') or payload.counterparty
        if party:
            candidates[index] = (_key(party, batch), batch)
    sources = _sources(db, actor, entries, {k for k, _ in candidates.values()}) if candidates else {}
    rows, available = [], {}
    for index, (key, batch) in candidates.items():
        item = items[index]
        options = []
        for option, line, paper in sources.get(key, []):
            if not _matches(batch, line, paper, item):
                continue
            description = ' · '.join(filter(None, (line.get('item_name'), line.get('specification'),
                                                     line.get('color'), line.get('purpose'))))
            choice = dict(option, description=description, blocked=_blocked(payload, item, option, line))
            options.append(choice)
            available[index, choice['source'], choice['document_id'], choice['line_id']] = (choice, line, paper)
        if options:
            options.sort(key=lambda option: option['business_date'], reverse=True)
            rows.append(dict(index=index, batch_id=item.batch_id, item_name=batch['item_name'], item_code=batch['item_code'],
                             lot=batch.get('lot', ''), roll_no=batch.get('roll_no', ''), location=batch.get('location', ''),
                             quantity=wh.text(wh.quantity(item.quantity, '本次实发')), unit=batch['unit'],
                             counterparty=key[0], options=options))
    if not rows:
        if review:
            raise HTTPException(409, '原待发领料单已变化，整单未出库，请刷新后重新核对。')
        return plan
    token = wh.digest([actor.id, payload.model_dump(mode='json', exclude={'issue_review'}), rows])
    if not review or review.token != token:
        message = '找到待发领料单，尚未出库。' if not review else '领料单已变化，尚未出库，请重新选择。'
        raise HTTPException(409, dict(code='ISSUE_MATCH_REQUIRED', message=message, token=token,
                                      rows=rows, total=len(items)))
    if sorted(c.index for c in review.choices) != [row['index'] for row in rows]:
        raise HTTPException(422, '请逐批确认是否关联领料单，每批只能选择一次。')
    totals = defaultdict(Decimal)
    for c in review.choices:
        metadata = plan.metadata[c.index] = {'issue_match_origin': c.source}
        if c.source == 'DIRECT' and not c.document_id and not c.line_id:
            continue
        selected = available.get((c.index, c.source, c.document_id, c.line_id))
        if not selected:
            raise HTTPException(409, '领料单或明细与本批不匹配，请重新核对。')
        option, line, paper = selected
        if option['blocked']:
            raise HTTPException(422, option['blocked'])
        key = c.source, c.document_id, c.line_id
        totals[key] += wh.quantity(items[c.index].quantity, '本次实发')
        if totals[key] > wh.decimal(option['remaining']):
            raise HTTPException(409, '多批合计超过所选领料明细待发量，整单未出库，请调整实发数量。')
        if paper:
            plan.documents[c.document_id] = paper
            metadata.update(_paper_metadata(payload, paper, c.line_id, c.index))
        else:
            metadata.update(original_id=c.document_id, production_no=line.get('production_no', ''))
            if not getattr(payload, 'purpose', '') and line.get('purpose'):
                metadata['purpose'] = line['purpose']
    return plan
