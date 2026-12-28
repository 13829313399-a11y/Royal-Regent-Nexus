"""Append-only catalog events for the Huakang C semi-finished warehouse."""

import json
import unicodedata
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.services.fabric_procurement_parser import digest, dump
from app.services.semi_paper import voucher_key as identity_key
from app.services.warehouse_operations import FACTORY, ensure_schema, ledger_sequence, lock_warehouse


FIELDS = {
    'PROCESS_STATE': ('position',),
    'PRODUCT': ('style_no', 'part', 'unit_code'),
    'PARTNER': ('partner_type', 'contact', 'phone'),
    'UNIT': (),
}
EVENTS = tuple(f'MASTER_{kind}' for kind in FIELDS)
PARTNER_LABELS = {
    'EXTERNAL_PROCESSOR': '外发加工厂',
    'INTERNAL_WORKSHOP': '内部车间',
    'PACKAGING': '包装部门',
    'SOURCE_DEPT': '来单部门',
}
PRESETS = (
    ('GX-01', '裁片回仓'),
    ('GX-02', '车缝完成'),
    ('GX-03', '充棉完成'),
    ('GX-04', '手工完成'),
    ('GX-05', '待包装'),
    ('GX-06', '返修件'),
)


def catalog(db):
    ensure_schema(db, 'semi')
    current = {}
    statement = (
        select(WarehouseOperation)
        .where(
            WarehouseOperation.factory_id == FACTORY,
            WarehouseOperation.warehouse == 'semi',
            WarehouseOperation.kind.in_(EVENTS),
        )
        .order_by(WarehouseOperation.sequence)
    )
    for row in db.scalars(statement):
        for record in json.loads(row.payload_json)['records']:
            current[record['id']] = record
    return sorted(
        current.values(), key=lambda item: (item['kind'], item.get('position', 0), item['code'].casefold())
    )


def prepare_event(db, actor, payload, kind):
    ensure_schema(db, 'semi')
    lock_warehouse(db, 'semi')
    signature = digest([kind, actor.id, payload.model_dump(mode='json')])
    previous = db.scalar(
        select(WarehouseOperation).where(
            WarehouseOperation.factory_id == FACTORY,
            WarehouseOperation.warehouse == 'semi',
            WarehouseOperation.request_id == str(payload.request_id),
        )
    )
    if not previous:
        return signature, None
    if previous.request_hash != signature or previous.kind != kind:
        raise HTTPException(409, '该请求已用于其他资料或内容，请核对原操作')
    result = json.loads(previous.payload_json)['result']
    db.rollback()
    return signature, result


def append_event(db, actor, payload, kind, signature, evidence, result):
    latest = ledger_sequence(db, 'semi')
    now = business_now()
    db.add(
        WarehouseOperation(
            id='SM-' + uuid4().hex,
            factory_id=FACTORY,
            warehouse='semi',
            sequence=latest + 1,
            request_id=str(payload.request_id),
            request_hash=signature,
            kind=kind,
            business_date=now.date().isoformat(),
            payload_json=dump({**evidence, 'result': result}),
            actor_id=actor.id,
            actor_name=actor.display_name,
            occurred_at=now.isoformat(),
        )
    )
    db.commit()
    return result


def create_record(kind, code, name, status='ACTIVE', **fields):
    return dict(id='SM-' + uuid4().hex, kind=kind, code=code, name=name, status=status, revision=1, **fields)


def norm(v):
    return unicodedata.normalize('NFKC', str(v or '')).strip().casefold()


def unit_names(record):
    return {
        norm(v)
        for v in [
            record['code'],
            record['name'],
            record.get('ledger_name', record['name']),
            *record.get('aliases', []),
        ]
        if v
    }


def _spellings(row):
    values = {row['code']}
    if row['kind'] != 'PRODUCT':
        values.add(row['name'])
    if row['kind'] in {'UNIT', 'PARTNER'}:
        values.update(row.get('aliases', []))
    if row['kind'] == 'UNIT' and row.get('ledger_name'):
        values.add(row['ledger_name'])
    return values


class CatalogIndex:
    """One immutable catalog snapshot per preview. Never reused across requests."""

    def __init__(self, rows):
        self.rows = rows
        self.exact = {}
        self.compact = {}
        self.units = {}
        for row in rows:
            kind = row['kind']
            if kind == 'UNIT':
                self.units[row['code']] = row
            names = _spellings(row)
            for name in names:
                self.exact.setdefault((kind, name), []).append(row)
            for key in set(map(identity_key, names)):
                self.compact.setdefault((kind, key), []).append(row)

    def __iter__(self):
        return iter(self.rows)


def catalog_matches(records, family, value):
    # On a legacy collision prefer the original spelling, and return all
    # ambiguous matches so the caller can require explicit resolution.
    if not value:
        return []
    if isinstance(records, CatalogIndex):
        return records.exact.get((family, value)) or records.compact.get((family, identity_key(value)), [])
    matches, exact = [], []
    key = identity_key(value)
    for row in records:
        if row['kind'] != family:
            continue
        names = _spellings(row)
        if value in names:
            exact.append(row)
        elif key in map(identity_key, names):
            matches.append(row)
    return exact or matches


def unit_match(value, records):
    matches = catalog_matches(records, 'UNIT', value)
    if len(matches) > 1:
        raise HTTPException(422, '原单位对应多份资料，请核对单位编码')
    return matches[0] if matches else None


def part_issue(data, product):
    if (
        product.get('part')
        and data.get('part')
        and identity_key(product['part']) != identity_key(data['part'])
    ):
        return '部位与产品档案不一致，请核对原单和产品编码'
    return ''


def validate_material(data, records, *, original_unit='', planned=False):
    # Check *new* independent sources and planned raw materials. Completion of
    # existing releases keeps the original unit, even after deactivation.
    for field, family, label in [
        ('item_code', 'PRODUCT', '产品'),
        ('process_state', 'PROCESS_STATE', '加工状态'),
        ('unit', 'UNIT', '计量单位'),
        ('counterparty', 'PARTNER', '往来单位'),
    ]:
        matches = catalog_matches(records, family, data.get(field))
        if not matches:
            continue
        active = [r for r in matches if r['status'] == 'ACTIVE']
        if (
            family == 'UNIT'
            and len(matches) == 1
            and original_unit
            and matches[0].get('ledger_name', matches[0]['name']) == original_unit
        ):
            data['unit'] = original_unit
            continue
        if not active:
            raise HTTPException(422, f'{"计划投入的" if planned else "所选"}{label}已停用，请核对基础资料')
        if family == 'PARTNER':
            # Selected processors have an immutable id. Never infer a new one by name.
            continue
        if len(matches) > 1:
            raise HTTPException(422, f'{label}对应多份资料，请核对编码')
        row = active[0]
        if family == 'UNIT':
            data[field] = row.get('ledger_name', row['name'])
        elif family == 'PRODUCT':
            if not data.get('release_id') and (issue := part_issue(data, row)):
                raise HTTPException(422, issue)
            data[field] = row['code']
        else:
            data[field] = row['name']


def validate_source(db, body, entries):
    records = catalog(db)
    linked = entries.get(body.get('release_id') or '', {})
    original_unit = ''
    if body['kind'] == 'RECEIPT' and linked.get('kind') == 'SEMI_RELEASE' and not linked.get('reversed'):
        original_unit = linked['data'].get('unit', '')
    elif body['kind'] == 'RECEIPT' and body.get('receipt_group_id') and body.get('supplement_of'):
        # A verified shortage may predate electronic releases. Only the delivery
        # service supplies this metadata, after checking identity and open amount.
        receipt = entries.get(body['supplement_of'], {})
        if receipt.get('kind') == 'RECEIPT' and not receipt.get('reversed'):
            original_unit = receipt['data'].get('unit', '')
    elif body['kind'] == 'RECEIPT' and body.get('receipt_group_id') and body.get('replace_receipt_id'):
        # The service has verified the voided line, paper, sender, item,
        # original unit and posting date. No free-form receipt inherits it.
        original = entries.get(body['replace_receipt_id'], {})
        if original.get('kind') == 'RECEIPT' and original.get('reversed'):
            original_unit = original['data'].get('unit', '')
    validate_material(body, records, original_unit=original_unit)
    if body['kind'] == 'TASK':
        seen = set()
        for line in body.get('planned_inputs', []):
            validate_material(line, records, planned=True)
            key = (line['item_code'], line['process_state'], line['unit'])
            if key in seen:
                raise HTTPException(422, '相同料号、状态和单位的原料明细请合为一行')
            seen.add(key)


def canonical_unit(value, records):
    r = unit_match(value, records)
    return r.get('ledger_name', r['name']) if r else value


# These are names, never conversion factors. A known identity cannot be
# converted to a different unit by renaming it, even through a later edit.
SAME_UNIT_SPELLINGS = (
    {'双', '雙', 'pair', 'pairs'},
    {'个', '個', 'piece', 'pieces', 'pc', 'pcs'},
    {'只', '隻'},
    {'片'},
    {'件'},
    {'对', '對'},
    {'支'},
    {'条', '條'},
    {'张', '張'},
    {'组', '組', 'group'},
    {'套', 'set', 'sets'},
    {'卷', 'roll', 'rolls'},
    {'包', 'pack', 'packs'},
    {'箱', 'carton', 'cartons'},
    {'袋', 'bag', 'bags'},
    {'打', 'dozen', 'doz'},
    {'捆', 'bundle', 'bundles'},
    {'盒', 'box', 'boxes'},
    {'码', '碼', 'yard', 'yards', 'yd', 'yds'},
    {'米', '公尺', 'm', 'meter', 'metre'},
    {'厘米', '公分', 'cm'},
    {'毫米', '公厘', 'mm'},
    {'克', '公克', 'g'},
    {'千克', '公斤', 'kg', 'kgs'},
    {'斤'},
    {'吨', '噸', 't'},
    {'平方米', '平方公尺', '平米', 'm2'},
    {'立方米', '立方公尺', '立方', 'm3'},
)


def _unit_family(name):
    return next((group for group in SAME_UNIT_SPELLINGS if norm(name) in group), None)


def same_spelling(a, b):
    return norm(a) == norm(b) or norm(b) in (_unit_family(a) or ())


def can_correct_unit(record, name):
    # Compare against the original ledger name. Unit codes can be arbitrary
    # internal labels, so they never override a recognised physical identity.
    original = record.get('ledger_name') or record['name']
    if same_spelling(original, name) or same_spelling(record['name'], name):
        return True
    if _unit_family(original) or _unit_family(record['name']):
        return False
    # Typo in an unfamiliar local name. Keep digits/ratios fixed and only
    # accept a single edit to the original name. No chaining into a new unit.
    a, b = norm(original), norm(name)
    if not a.isalpha() or not b.isalpha() or abs(len(a) - len(b)) > 1:
        return False
    if min(len(a), len(b)) == 1 and len(a) == len(b):
        return bool(_unit_family(record['code']) and same_spelling(record['code'], name))
    if _unit_family(name) and _unit_family(record['code']) and not same_spelling(record['code'], name):
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    short, long = sorted((a, b), key=len)
    return any(long[:i] + long[i + 1 :] == short for i in range(len(long)))


def _usage_map(stock, entries, records, locations):
    # Index once. Do not replay every stock movement once per product or bin.
    from collections import defaultdict
    from app.services import (
        warehouse_operations as wh,
        semi_inventory_ledger as ledger,
        semi_handoffs as hand,
    )

    index = defaultdict(set)
    for r in records:
        kind = r['kind']
        if kind == 'UNIT':
            names = unit_names(r)
        elif kind == 'PRODUCT':
            names = {r['code']}
        else:
            names = {r['name'], r['code'], *r.get('aliases', [])}
        for name in names:
            if name:
                index[kind, norm(name)].add(r['id'])
        if kind == 'PARTNER':
            index['PARTNER_ID', r['id']].add(r['id'])
    for place in locations:
        index['LOCATION', place['id']].add(place['id'])

    def identities(d):
        if not isinstance(d, dict):
            return set()
        partner = (
            (d.get('processor_snapshot') or {}).get('id')
            or d.get('processor_id')
            or d.get('semi_processor_id')
        )
        result = set()
        for key, value in [
            ('UNIT', norm(d.get('unit'))),
            ('PRODUCT', norm(d.get('item_code'))),
            ('PROCESS_STATE', norm(d.get('process_state'))),
            ('LOCATION', d.get('location_id')),
            ('PARTNER_ID', partner),
        ]:
            if value:
                result.update(index.get((key, value), ()))
        if not partner:
            for name in ('counterparty', 'processor_name', 'source_department'):
                if d.get(name):
                    result.update(index.get(('PARTNER', norm(d[name])), ()))
        return result

    related, batches = defaultdict(list), defaultdict(list)
    received = defaultdict(Decimal)
    for row in entries.values():
        d = row['data']
        # Price records also refer to the original catalog identity. Return
        # usage counts only. Never send quote details through the catalog.
        if row['kind'] == 'SEMI_FEE_QUOTE':
            ids = identities(d.get('result'))
        elif row['kind'] in wh.INTERNAL_RECORDS | ledger.META:
            continue
        else:
            ids = identities(d) | identities(row.get('batch_snapshot'))
            for line in d.get('planned_inputs', []) or []:
                ids.update(identities(line))
            if (
                row['kind'] in {'RECEIPT', 'F2_SPLIT'}
                and not row.get('reversed')
                and d.get('release_id')
                and d.get('receipt_class', 'NORMAL') == 'NORMAL'
            ):
                received[d['release_id']] += wh.decimal(d['quantity'])
        for key in ids:
            related[key].append(row)

    for batch in stock.values():
        if wh.decimal(batch['quantity']) > 0:
            for key in identities(batch):
                batches[key].append(batch)

    impacts = {}
    for record in [*records, *locations]:
        key = record['id']
        totals = defaultdict(Decimal)
        for b in batches[key]:
            totals[b['unit']] += wh.decimal(b['quantity'])
        pending = []
        for row in related[key]:
            if row.get('reversed') or row.get('closed'):
                continue
            d = row['data']
            if row['kind'] in {'TASK', 'REWORK_SEND'}:
                quantity = hand.balance(row, 'received_quantity')
            elif row['kind'] == 'PACK_SEND':
                quantity = hand.balance(row, 'received_quantity', 'returned_quantity', 'closed_quantity')
            elif row['kind'] == 'REQUEST':
                quantity = hand.balance(row, 'issued_quantity')
            elif row['kind'] == 'SEMI_RELEASE':
                quantity = wh.decimal(d['quantity']) - received[row['id']]
            else:
                continue
            if quantity > 0:
                pending.append(
                    dict(
                        id=row['id'],
                        source_no=d.get('source_no', ''),
                        quantity=wh.text(quantity),
                        unit=d.get('unit', ''),
                    )
                )
        token = wh.digest(
            [
                key,
                record['revision'],
                [r['id'] for r in related[key]],
                [(b['id'], b['quantity']) for b in batches[key]],
                pending,
            ]
        )
        impacts[key] = dict(
            document_count=len(related[key]),
            stock_batches=len(batches[key]),
            stock_totals=[dict(unit=k, quantity=wh.text(v)) for k, v in sorted(totals.items())],
            unfinished_count=len(pending),
            unfinished=pending[:30],
            version=token,
        )
    return impacts


def usage(stock, entries, record, location=False):
    return _usage_map(stock, entries, [] if location else [record], [record] if location else [])[
        record['id']
    ]


def catalog_impact(db, records, places):
    from app.services import warehouse_operations as wh

    stock, entries = wh.projection(db, 'semi')
    impacts = _usage_map(stock, entries, records, places)
    return (
        [dict(r, usage=impacts[r['id']]) for r in records],
        [dict(r, usage=impacts[r['id']]) for r in places],
    )


def save(db, actor, payload):
    kind = payload.kind
    event = f'MASTER_{kind}'
    signature, retry = prepare_event(db, actor, payload, event)
    if retry is not None:
        return retry
    records = catalog(db)
    old = next((item for item in records if item['id'] == payload.id and item['kind'] == kind), None)
    if (payload.id and not old) or payload.expected_revision != (old['revision'] if old else 0):
        raise HTTPException(409, '该条资料已变化，请刷新后修改')
    if old and old['code'] != payload.code:
        raise HTTPException(422, '已建资料的编码不能修改')
    if not old and any(
        item['kind'] == kind and identity_key(item['code']) == identity_key(payload.code) for item in records
    ):
        raise HTTPException(409, '该类型下已存在相同编码，请在原资料维护')
    impact = None
    if old:
        from app.services import warehouse_operations as wh

        stock, entries = wh.projection(db, 'semi')
        impact = usage(stock, entries, old)
    if kind in {'UNIT', 'PROCESS_STATE'}:
        maximum = 32 if kind == 'UNIT' else 64
        if len(payload.name) > maximum:
            raise HTTPException(422, f'名称不能超过 {maximum} 字')
        if (
            old
            and old['name'] != payload.name
            and impact
            and (impact['document_count'] or impact['stock_batches'])
        ):
            if kind != 'UNIT' or not can_correct_unit(old, payload.name):
                raise HTTPException(422, '已用名称不能改成不同计量或加工状态；请保留原资料')
            if not payload.rename_confirmed or not payload.rename_reason:
                raise HTTPException(422, '已用同义单位更名须确认前后及原账影响并填写原因')
            if payload.impact_version != impact['version']:
                raise HTTPException(409, '原单或结余已变化，请重新核对更名影响')
        changed_name = not old or old['name'] != payload.name
        if (
            kind == 'UNIT'
            and changed_name
            and any(
                item['kind'] == 'UNIT'
                and item['id'] != payload.id
                and (
                    {identity_key(payload.name), identity_key(payload.code)}
                    & set(map(identity_key, unit_names(item)))
                )
                for item in records
            )
        ):
            raise HTTPException(409, '不能将单位名称与其他单位编码、旧名称或同名资料合并')
        if changed_name and any(
            item['kind'] == kind
            and item['id'] != payload.id
            and identity_key(item['name']) == identity_key(payload.name)
            for item in records
        ):
            raise HTTPException(409, '该类型下已存在相同名称，请在原资料维护')
    fields = {field: getattr(payload, field) for field in FIELDS[kind]}
    if kind == 'PARTNER':
        if (
            old
            and impact
            and (impact['document_count'] or impact['stock_batches'])
            and old.get('partner_type') != payload.partner_type
        ):
            raise HTTPException(422, '已用往来身份类型不可改换，请建独立身份')
        # A pre-existing legacy duplicate may update only its own non-identity contact fields.
        # Never create a new duplicate, rename into one, or change its type into one.
        identity_changed = (
            not old or old['name'] != payload.name or old.get('partner_type') != payload.partner_type
        )
        if identity_changed and any(
            x['kind'] == 'PARTNER'
            and x['id'] != payload.id
            and x.get('partner_type') == payload.partner_type
            and identity_key(payload.name)
            in {identity_key(x['name']), *map(identity_key, x.get('aliases', []))}
            for x in records
        ):
            raise HTTPException(409, '同类往来单位名称重复，请维护原资料')
        if not payload.partner_type:
            raise HTTPException(422, '请选择往来单位类型')
        fields['partner_type_label'] = PARTNER_LABELS[payload.partner_type]
    if kind == 'PRODUCT' and payload.unit_code and (not old or payload.unit_code != old.get('unit_code')):
        if not any(
            item['kind'] == 'UNIT' and item['code'] == payload.unit_code and item['status'] == 'ACTIVE'
            for item in records
        ):
            raise HTTPException(422, '请选择已启用的默认单位')
    if kind == 'PRODUCT':
        if (
            old
            and impact
            and (impact['document_count'] or impact['stock_batches'])
            and (norm(old.get('part')) != norm(payload.part) or old.get('unit_code', '') != payload.unit_code)
        ):
            raise HTTPException(422, '已用产品的部位或计量身份不能改写；请另建明确资料')
        identity = (payload.style_no, payload.part, payload.name)
        if (
            payload.style_no
            and payload.part
            and (not old or identity != (old.get('style_no'), old.get('part'), old['name']))
            and any(
                r['kind'] == 'PRODUCT'
                and r['id'] != payload.id
                and (identity_key(r.get('style_no')), identity_key(r.get('part')), identity_key(r['name']))
                == tuple(map(identity_key, identity))
                for r in records
            )
        ):
            raise HTTPException(409, '同款同部位同规格已建档，请使用原资料')
    record = create_record(kind, payload.code, payload.name, payload.status, **fields)
    if payload.source_evidence:
        record['source_evidence'] = payload.source_evidence
    elif old and old.get('source_evidence'):
        record['source_evidence'] = old['source_evidence']
    if kind == 'PARTNER' and old and old['name'] != payload.name:
        record['aliases'] = sorted(set([*old.get('aliases', []), old['name']]) - {payload.name})
    elif kind == 'PARTNER' and old and old.get('aliases'):
        record['aliases'] = old['aliases']
    if kind == 'UNIT':
        used = bool(impact and (impact['document_count'] or impact['stock_batches']))
        if old and used:
            record['ledger_name'] = old.get('ledger_name', old['name'])
            record['aliases'] = sorted(set([*old.get('aliases', []), old['name']]) - {payload.name})
        else:
            record['ledger_name'] = payload.name
            record['aliases'] = (
                sorted(
                    v
                    for v in set([*(old or {}).get('aliases', []), (old or {}).get('name', '')])
                    - {payload.name, ''}
                    if same_spelling(v, payload.name)
                )
                if old
                else []
            )

    if old:
        record.update(id=old['id'], revision=old['revision'] + 1)
    return append_event(
        db,
        actor,
        payload,
        event,
        signature,
        {
            'records': [record],
            'before': old,
            'impact_before': impact,
            'source_evidence': payload.source_evidence,
            'rename_reason': payload.rename_reason,
        },
        record,
    )


def create_presets(db, actor, payload):
    event = 'MASTER_PROCESS_STATE'
    signature, retry = prepare_event(db, actor, payload, event)
    if retry is not None:
        return retry
    records = [item for item in catalog(db) if item['kind'] == 'PROCESS_STATE']
    names = {identity_key(item['name']) for item in records}
    codes = {identity_key(item['code']) for item in records}
    additions = []
    for order, (code, name) in enumerate(PRESETS, 1):
        if identity_key(name) in names:
            continue
        if identity_key(code) in codes:
            raise HTTPException(409, f'预置编码 {code} 已用于其他加工状态，请在现有资料核对')
        additions.append(create_record('PROCESS_STATE', code, name, position=order * 10))
    result = {'records': additions, 'skipped': len(PRESETS) - len(additions)}
    return append_event(db, actor, payload, event, signature, {'records': additions}, result)
