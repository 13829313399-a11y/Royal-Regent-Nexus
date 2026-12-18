"""Returnable cores. A receipt freezes the supplier and factor for all descendant batches."""
import json
from collections import defaultdict
from unicodedata import normalize
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from uuid import uuid5

from fastapi import HTTPException
from sqlalchemy import inspect, select

from app.core.time import business_now
from app.schemas.fabric_spools import EmptySpoolBatch
from app.models.fabric_master import FabricMasterRecord
from app.models.fabric_spools import FabricSpoolFlow
from app.services.fabric_spools import FACTORY, _lock_ledger, ensure_schema

LABELS = {
    'RECEIPT': '收线入库', 'ISSUE': '发线出库', 'RETURN': '带线退料',
    'SUPPLIER_RETURN': '带线退供', 'SUPPLIER_REPLACEMENT': '供应商补回',
    'STOCKTAKE': '带线盘差', 'COLLECT': '收回空筒', 'SEND_BACK': '退空筒给供应商',
}


def _check_schema(db):
    ensure_schema(db)
    if not inspect(db.connection()).has_table(FabricSpoolFlow.__tablename__):
        raise HTTPException(503, '线筒台账尚未升级，请执行 20261213_fabric_spool_flow 迁移')


def _key(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def _document(row):
    return dict(json.loads(row.payload_json), id=row.id, business_date=row.business_date, sequence=row.sequence)


def _rows(db):
    return [_document(row) for row in db.scalars(select(FabricSpoolFlow).where(
        FabricSpoolFlow.factory_id == FACTORY).order_by(FabricSpoolFlow.business_date, FabricSpoolFlow.sequence))]


def _totals():
    return dict(variance=0, received=0, issued=0, collected=0, sent_back=0, full=0, outside=0, empty=0, due=0)


def _apply(balance, entry):
    kind, qty = entry['kind'], entry['quantity']
    if kind in ('RECEIPT', 'SUPPLIER_REPLACEMENT', 'SUPPLIER_RETURN'):
        balance['received'] += -qty if kind == 'SUPPLIER_RETURN' else qty
    elif kind in ('ISSUE', 'RETURN'):
        balance['issued'] += -qty if kind == 'RETURN' else qty
    elif kind == 'COLLECT':
        balance['collected'] += qty
    elif kind == 'SEND_BACK':
        balance['sent_back'] += qty
    elif kind == 'STOCKTAKE':
        balance['variance'] += qty
    balance['full'] = balance['received'] - balance['issued'] + balance['variance']
    balance['outside'] = balance['issued'] - balance['collected']
    balance['empty'] = balance['collected'] - balance['sent_back']
    balance['due'] = balance['received'] - balance['sent_back']


def _project(entries):
    suppliers, recipients, total = {}, {}, _totals()
    reversed_ids = {row['original_id'] for row in entries if row['quantity'] < 0 and row['kind'] in ('COLLECT', 'SEND_BACK')}
    for event in entries:
        event['reversible'] = event['kind'] in ('COLLECT', 'SEND_BACK') and event['quantity'] > 0 and event['id'] not in reversed_ids
        event.pop('signature', None)
        event['label'] = ('冲销 · ' if event['quantity'] < 0 and event['kind'] != 'STOCKTAKE' else '') + LABELS[event['kind']]
        supplier, recipient = event['supplier'], event['recipient']
        supplier_id = event.get('supplier_id', '')
        sid = _key('id', supplier_id) if supplier_id else _key('name', supplier)
        s = suppliers.setdefault(sid, dict(account=sid, supplier=supplier, supplier_id=supplier_id, **_totals()))
        if event['kind'] == 'RECEIPT' and event['quantity'] > 0:
            s['supplier'] = supplier
        _apply(s, event)
        _apply(total, event)
        event['supplier_account'] = sid
        event['balance'] = s['due']
        if recipient:
            rid = _key(sid, recipient)
            r = recipients.setdefault(rid, dict(account=rid, supplier=supplier, supplier_id=supplier_id, recipient=recipient, **_totals()))
            _apply(r, event)
            event['recipient_account'] = rid
            if r['outside'] < 0:
                raise HTTPException(409, f"{event['business_date']} {recipient} 的收回量超过净发筒数，请核对退料、空筒和日期")
        if min(s['empty'], s['full'], s['due']) < 0:
            raise HTTPException(409, f"{event['business_date']} {supplier} 的仓内筒数不足，请核对收发和退筒日期")
    for r in recipients.values():
        sid = _key('id', r['supplier_id']) if r['supplier_id'] else _key('name', r['supplier'])
        r['supplier'] = suppliers[sid]['supplier']
    return dict(totals=total, suppliers=sorted(suppliers.values(), key=lambda r: -r['due']),
                recipients=sorted(recipients.values(), key=lambda r: -r['outside']),
                entries=entries[::-1], revision=len(entries), business_date=business_now().date().isoformat())


def ledger(db, *, for_posting=False):
    _check_schema(db)
    report = _project(_rows(db))
    if for_posting:
        return report
    return _display_names(report)


def _display_names(report):
    # Keep the immutable name for posting. Only disambiguate visible names,
    # including an exact-name account created before a supplier had a master ID.
    names = defaultdict(set)
    rows = report['suppliers'] + report['recipients'] + report['entries']
    for row in rows:
        names[normalize('NFKC', row['supplier']).casefold()].add(row.get('supplier_id') or '')
    for row in rows:
        if len(names[normalize('NFKC', row['supplier']).casefold()]) > 1:
            tag = '档案 ' + row['supplier_id'] if row.get('supplier_id') else '未关联档案'
            row['supplier'] = f"{row['supplier']}（{tag}）"
    return report


def monthly(db, month, search=''):
    """Replay only through the selected calendar month, including dated reversals."""
    _check_schema(db)
    entries = _rows(db)
    report = _display_names(_project([e for e in entries if e['business_date'][:7] <= month]))
    changes = defaultdict(_totals)
    for event in report['entries']:
        if event['business_date'][:7] != month:
            continue
        _apply(changes[event['supplier_account']], event)
        if event.get('recipient_account'):
            _apply(changes[event['recipient_account']], event)

    term = normalize('NFKC', search.strip()).casefold()

    def group(accounts, balance, incoming, outgoing):
        rows = []
        totals = dict(opening=0, increase=0, decrease=0, closing=0)
        for account in accounts:
            key = account['account']
            if not account[balance] and key not in changes:
                continue
            if term and not any(term in normalize('NFKC', account.get(field, '')).casefold()
                                for field in ('supplier', 'recipient')):
                continue
            movement = changes[key]
            # The same signed movement rules drive the live book and both monthly balances.
            values = dict(opening=account[balance] - movement[balance], increase=movement[incoming],
                          decrease=movement[outgoing], closing=account[balance])
            for field, value in values.items():
                totals[field] += value
            rows.append(dict(account=key, supplier=account['supplier'], supplier_id=account['supplier_id'],
                             recipient=account.get('recipient', ''), **values))
        return dict(rows=rows, totals=totals)

    return dict(month=month, revision=len(entries), search=search.strip(),
                suppliers=group(report['suppliers'], 'due', 'received', 'sent_back'),
                recipients=group(report['recipients'], 'outside', 'issued', 'collected'))


def _append(db, actor, identifier, day, fields, *, existing=None):
    if existing is None:
        _check_schema(db)
        _lock_ledger(db)
        existing = _rows(db)
    _append_many(db, actor, day, [(identifier, fields)], existing)


def _append_many(db, actor, day, movements, existing):
    occurred_at = business_now().isoformat()
    additions = []
    for identifier, fields in movements:
        fields.update(actor=actor.display_name, occurred_at=occurred_at)
        row = FabricSpoolFlow(id=identifier, factory_id=FACTORY, business_date=day, sequence=len(existing)+1,
                              payload_json=json.dumps(fields, ensure_ascii=False))
        existing.append(_document(row))
        additions.append(row)
    # Replay the complete history once, including days after any backdated handoff.
    _project(sorted(existing, key=lambda r: (r['business_date'], r['sequence'])))
    db.add_all(additions)
    db.flush()


def _rule(db, item, unit, supplier, category, supplier_id):
    master = db.scalar(select(FabricMasterRecord).where(
        FabricMasterRecord.factory_id == FACTORY, FabricMasterRecord.kind == 'MATERIAL',
        FabricMasterRecord.code == item, FabricMasterRecord.status == 'ACTIVE'))
    data = json.loads(master.data_json) if master else {}
    if data.get('category') != 'THREAD' or not data.get('spools_per_unit'):
        return None
    if category != 'THREAD':
        raise HTTPException(422, '该料号已启用线筒回收，请核对来单的物料分类和料号')
    if not supplier_id:
        from app.services.fabric_supplier_identity import receipt_supplier
        supplier_id = getattr(receipt_supplier(db, supplier), 'id', '')
    if data.get('unit') != unit or not supplier.strip():
        raise HTTPException(422, '回收线筒需要明确供线单位及与档案一致的库存单位')
    return dict(factor=int(data['spools_per_unit']), supplier=supplier.strip(), supplier_id=supplier_id, item_code=item,
                unit=unit, revision=master.revision)


def _count(quantity, rule):
    amount = Decimal(quantity) * rule['factor']
    if amount <= 0 or amount != int(amount) or amount > 1_000_000_000:
        raise HTTPException(422, '请核对实收实发量与线筒换算，筒数须为正整数且不超过十亿')
    return int(amount)


def receive(db, actor, receipt, facts, payload, category):
    if not Decimal(receipt.quantity):
        return
    rule = _rule(db, facts['material_code'], receipt.unit, facts.get('supplier', ''), category,
                 (payload['master_references'].get('supplier') or {}).get('id', ''))
    if rule:
        for line in payload['receipt_lines']:
            if line.get('batch_id'):
                _count(line['accepted_quantity'], rule)
        payload['spool_rule'] = rule
        _append(db, actor, 'FR-' + receipt.id, receipt.receipt_date, dict(
            kind='RECEIPT', quantity=_count(receipt.quantity, rule), supplier=rule['supplier'], supplier_id=rule['supplier_id'], recipient='',
            item_code=rule['item_code'], source_no=payload.get('delivery_reference') or receipt.delivery_reference,
            note='', original_id=''))


def warehouse(db, actor, entry, entries):
    data, kind = entry['data'], entry['kind']
    if kind == 'CORRECTION':
        if not inspect(db.connection()).has_table(FabricSpoolFlow.__tablename__):
            return
        original = db.get(FabricSpoolFlow, data['original_id'])
        if original and original.factory_id == FACTORY:
            fields = json.loads(original.payload_json)
            fields.update(quantity=-fields['quantity'], original_id=original.id, note=data.get('reason', ''))
            _append(db, actor, entry['id'], entry['business_date'], fields)
        return
    if kind == 'RECEIPT':
        if data.get('subcontract_order_id'):
            return
        rule = _rule(db, data['item_code'], data['unit'], data['counterparty'], data.get('material_category'),
                     data.get('handover_supplier_id') or data.get('receipt_supplier_id'))
    elif kind in ('ISSUE', 'RETURN', 'SUPPLIER_RETURN', 'TRANSFER', 'STOCKTAKE'):
        rule = entry.get('batch_snapshot', {}).get('spool_rule')
    elif kind == 'SUPPLIER_REPLACEMENT':
        rule = entries[data['original_id']].get('batch_snapshot', {}).get('spool_rule')
    else:
        return
    if not rule:
        return
    amount = Decimal(data['quantity'])
    if kind == 'STOCKTAKE' and not amount:
        return
    quantity = _count(abs(amount), rule) * (-1 if amount < 0 else 1)
    if kind == 'TRANSFER':
        return
    recipient = data['counterparty'].strip() if kind in ('ISSUE', 'RETURN') else ''
    if kind in ('ISSUE', 'RETURN') and not recipient:
        raise HTTPException(422, '发线须明确领用方，才能追踪空筒')
    data['spool_rule'] = rule
    data['spool_count'] = quantity
    _append(db, actor, entry['id'], entry['business_date'], dict(
        kind=kind, quantity=quantity, supplier=rule['supplier'], supplier_id=rule.get('supplier_id', ''), recipient=recipient, item_code=rule['item_code'],
        source_no=data.get('source_no', ''), note=data.get('reason', ''), original_id=data.get('original_id', '')))


def handoff(db, actor, payload):
    _check_schema(db)
    identifier = 'EMPTY-' + str(payload.request_id)
    digest = sha256((actor.id + payload.model_dump_json()).encode()).hexdigest()
    try:
        _lock_ledger(db)
        saved = db.get(FabricSpoolFlow, identifier)
        if saved:
            if json.loads(saved.payload_json)['signature'] != digest:
                raise HTTPException(409, '该请求已登记过其他交接，请刷新核对')
            db.rollback()
            return {'id': identifier}
        report = ledger(db, for_posting=True)
        if report['revision'] != payload.revision:
            raise HTTPException(409, '线筒余额已更新，请刷新核对后再登记')
        if payload.business_date > business_now().date():
            raise HTTPException(422, '业务日期不能晚于今天')
        rows = report['recipients' if payload.action == 'COLLECT' else 'suppliers']
        by_account = {row['account']: row for row in rows}
        batch = isinstance(payload, EmptySpoolBatch)
        lines = payload.lines if batch else [payload]
        reverse_id = '' if batch else payload.reverse_id
        movements = []
        for index, line in enumerate(lines):
            account = by_account.get(line.account)
            if not account:
                raise HTTPException(409, f'第 {index + 1} 行未找到对应的线筒往来，请核对对象')
            quantity = line.quantity
            source_no = str(payload.request_id) if batch else ''
            if reverse_id:
                target = next((r for r in report['entries'] if r['id'] == reverse_id), None)
                key = 'recipient_account' if payload.action == 'COLLECT' else 'supplier_account'
                if not target or not target['reversible'] or target['kind'] != payload.action or target[key] != line.account:
                    raise HTTPException(409, '原交接不匹配或已冲销，请刷新流水')
                if not payload.note or target['quantity'] != quantity or target['business_date'] > payload.business_date.isoformat():
                    raise HTTPException(422, '请填写冲销原因，日期不能早于原交接，须整笔冲销')
                quantity = -quantity
                source_no = target.get('source_no', '')
            # The first row identifies the atomic request. Each line keeps its own reversible movement.
            movement_id = identifier if not index else 'EMPTY-' + str(uuid5(payload.request_id, str(index)))
            movements.append((movement_id, dict(
                kind=payload.action, quantity=quantity, supplier=account['supplier'], supplier_id=account['supplier_id'],
                recipient=account.get('recipient', ''), item_code='', source_no=source_no,
                original_id=reverse_id, note=payload.note, signature=digest)))
        _append_many(db, actor, payload.business_date.isoformat(), movements, report['entries'])
        db.commit()
        return {'id': identifier}
    except Exception:
        db.rollback()
        raise


def export_monthly(report):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    book = Workbook()
    book.remove(book.active)
    for key, title, parties, labels in (
        ('suppliers', '应退供应商', ['供应商'], ['月初应退', '本月净收线', '本月退空筒', '月末应退']),
        ('recipients', '领用方待交回', ['领用方', '供应商'], ['月初待收', '本月净发线', '本月收回空筒', '月末待收']),
    ):
        sheet = book.create_sheet(title)
        group = report[key]
        sheet.append([report['month'], '单位：筒', '筛选：' + (report['search'] or '全部'), '按业务日期统计，含冲销'])
        sheet.append([*parties, *labels, '供线方档案编号'])
        for index, row in enumerate(group['rows'], 3):
            names = [row['recipient'], row['supplier']] if key == 'recipients' else [row['supplier']]
            sheet.append([*names, row['opening'], row['increase'], row['decrease'], row['closing'],
                          row['supplier_id'] or '未关联档案'])
            for column in [*range(1, len(names) + 1), len(names) + 5]:
                sheet.cell(index, column).data_type = 's'
        sheet.auto_filter.ref = f'A2:{sheet.cell(2, sheet.max_column).column_letter}{sheet.max_row}'
        if group['rows']:
            totals = group['totals']
            sheet.append(['合计', *([''] * (len(parties) - 1)), totals['opening'], totals['increase'],
                          totals['decrease'], totals['closing']])
        sheet.freeze_panes = 'A3'
        for cell in sheet[2]:
            cell.font = Font(bold=True)
            sheet.column_dimensions[cell.column_letter].width = 30
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def export(report):
    from openpyxl import Workbook
    book = Workbook()
    book.remove(book.active)
    for name, rows, keys, labels in [
        ('领用方', report['recipients'], ['recipient','supplier','issued','collected','outside'],
         ['领用方','供线方','净发','已收空筒','待收']),
        ('供应商', report['suppliers'], ['supplier','received','full','outside','empty','sent_back','due','variance'],
         ['供线方','净收线','在仓带线','在外','仓内空筒','已退空筒','应退','带线盘差']),
        ('收发流水', report['entries'], ['business_date','label','supplier','recipient','item_code','quantity','source_no','id','original_id','actor','note'],
         ['业务日期','业务','供线方','领用方','物料编号','筒数','凭证号','记录编号','关联原单','经办人','备注']),
    ]:
        sheet = book.create_sheet(name)
        sheet.append([*labels, '供线方档案编号'])
        for index, row in enumerate(rows, 2):
            sheet.append([row.get(key, '') for key in keys] + [row.get('supplier_id') or '未关联档案'])
            for cell in sheet[index]:
                if isinstance(cell.value, str):
                    cell.data_type = 's'
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = sheet.dimensions
        for column in sheet[1]:
            sheet.column_dimensions[column.column_letter].width = 30
    output = BytesIO()
    book.save(output)
    return output.getvalue()
