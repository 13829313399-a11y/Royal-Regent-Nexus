"""Post a reconciled cutover using native warehouse records under one factory lock."""
import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.core.time import business_now
from app.models.fabric_procurement import FabricProcurementEvidence, FabricProcurementImport, FabricProcurementLine
from app.schemas.fabric_master import SaveMasterRequest
from app.schemas.fabric_subcontract import Processor
from app.services import fabric_inventory_setup as setup, fabric_master, fabric_subcontract as sub
from app.services import warehouse_operations as wh
from app.services.fabric_cutover_workbook import LOCATION, MATERIAL, PROCESSOR, SUPPLIER, UNIT
from app.services.fabric_procurement_parser import digest, dump, normalize_row
from app.services.fabric_rolls import segments
from app.services.fabric_stock_policy import STATUS_LABELS

MASTER_TYPES = {UNIT: 'UNIT', SUPPLIER: 'SUPPLIER', MATERIAL: 'MATERIAL', LOCATION: 'LOCATION'}
CATEGORIES = {'布料': 'FABRIC', '辅料': 'ACCESSORY', '线': 'THREAD'}
SOURCE_TYPES = {'采购部采购': 'PURCHASE', '仓内自采': 'LOCAL', '客供物料': 'CUSTOMER'}
USAGES = {'本厂用': 'LOCAL_FACTORY', '发印尼': 'INDONESIA'}
STATUSES = {label: key for key, label in STATUS_LABELS.items()}
CURRENCIES = {'CNY', 'HKD', 'USD', 'EUR'}


def require(condition, message):
    if not condition:
        raise HTTPException(422, message)


def member(choices, value, label):
    require(value in choices, f'{label}不符合模板，请核对')
    return choices[value]


def number(value, label, *, zero=False):
    if zero and not value:
        return Decimal(0)
    return wh.quantity(value, label, allow_zero=zero)


def due_date(value):
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise HTTPException(422, '请按 YYYY-MM-DD 填写实际交期') from error


def price(values, unit):
    mode, amount, currency = values['price_kind'], values['price'], values['currency'].upper()
    require(mode in {'计价', '仅备注'}, '计价标识须填写计价或仅备注')
    require(bool(amount) == bool(currency) and (not currency or currency in CURRENCIES),
            '单价与币种应同时填写，币种用 CNY、HKD、USD 或 EUR')
    if mode == '计价':
        require(currency == 'CNY', '计入库存的单价须使用人民币 CNY')
        return dict(unit_price=wh.text(number(amount, '计价单价')), currency=currency, price_unit=unit,
                    price_basis='经确认的切账原币单价')
    if not amount:
        return {'price_basis': '切账仅备注（零金额）'}
    return dict(memo_unit_price=wh.text(number(amount, '备注单价', zero=True)), memo_currency=currency,
                memo_price_unit=unit, price_basis='切账仅备注（零金额）')


class Posting:
    def __init__(self, db, actor, state, stock, entries, cutoff, source_no, import_id):
        self.db, self.actor, self.state = db, actor, state
        self.stock, self.entries, self.cutoff = stock, entries, cutoff
        self.source_no, self.import_id = source_no, import_id
        self.masters = {(row.kind, row.code.casefold()): fabric_master.record_data(row) for row in fabric_master.records(db)}
        self.processors = {part['code'].casefold(): part for part in sub.indexed(entries, sub.PROCESSOR, 'id').values()}
        self.physical = {setup.physical_key(part) for part in stock.values()}
        self.rolls = {(part['item_code'], part['lot'], part['roll_no']) for part in stock.values() if part['roll_no']}
        self.purchase = list(db.scalars(select(FabricProcurementLine).where(FabricProcurementLine.factory_id == wh.FACTORY)))
        self.purchase_keys = {(line.order_no.casefold(), line.material_code.casefold(), line.supplier.casefold())
                              for line in self.purchase if line.status != 'WITHDRAWN'}
        self.purchase_lines = {(line.order_no.casefold(), json.loads(line.payload_json).get('cutover_line', '').casefold())
                               for line in self.purchase if line.status != 'WITHDRAWN'}
        self.orders = {order['source_no'].casefold() for order in sub.indexed(entries, sub.ORDER, 'id').values()}
        self.checked = set()
        self.openings = []
        self.purchase_import = None

    def append(self, kind, facts):
        row = setup.append(self.db, self.actor, self.stock, self.entries, kind, facts, self.cutoff, uuid4(),
                           digest(['fabric-live-cutover', self.import_id]))
        return row.id

    def origin(self, row):
        fields = row.values
        return dict(import_id=self.import_id, sheet=row.sheet, row_number=row.row,
                    old_sheet=fields['old_sheet'], old_row=int(fields['old_row']), source_id=fields['source_id'])

    def active(self, kind, code, label):
        found = self.masters.get((kind, code.casefold()))
        require(found and found['status'] == 'ACTIVE', f'{label}不存在或未启用')
        return found

    def master(self, row):
        v = row.values
        kind = MASTER_TYPES[row.sheet]
        detail = {}
        if row.sheet in (MATERIAL, LOCATION):
            detail['category'] = member(CATEGORIES, v['category'], '物料分类')
        if row.sheet == MATERIAL:
            unit = self.active('UNIT', v['unit'], '库存单位')
            detail.update(unit=unit['name'], spec=v['spec'], color=v['color'])
        if row.sheet == LOCATION:
            detail['warehouse'] = v['warehouse']
        if row.sheet == SUPPLIER:
            detail.update(contact=v['contact'], phone=v['phone'])
        key = kind, v['code'].casefold()
        original = self.masters.get(key)
        if original:
            require(original['status'] == 'ACTIVE' and original['name'] == v['name']
                    and all(not value or original['data'].get(field) == value for field, value in detail.items()),
                    '编码已有不同资料，请核对现有主档')
            return dict(target=original['id'], action='LINKED')
        command = SaveMasterRequest(factory_id=wh.FACTORY, request_id=uuid4(), kind=kind, code=v['code'],
                                    name=v['name'], status='ACTIVE', data=detail)
        saved = fabric_master.save(self.db, self.actor, command, state=self.state)
        self.masters[key] = saved
        return {'target': saved['id']}

    def processor(self, row):
        v = row.values
        command = Processor(factory_id=wh.FACTORY, request_id=uuid4(), expected_revision=0,
                            code=v['code'], name=v['name'], processes=v['processes'].replace(',', '、').split('、'),
                            contact=v['contact'], phone=v['phone'])
        key = v['code'].casefold()
        if original := self.processors.get(key):
            require(original['active'] and original['name'] == v['name']
                    and set(command.processes) <= set(original['processes']), '加工厂编码已有不同资料')
            return dict(target=original['id'], action='LINKED')
        saved = sub.save_processor(command, self.entries)
        saved['cutover'] = self.origin(row)
        self.append(sub.PROCESSOR, saved)
        self.processors[key] = saved
        return {'target': saved['id']}

    def opening(self, row):
        v = row.values
        material = self.active('MATERIAL', v['code'], '物料')
        unit, category = material['data']['unit'], material['data']['category']
        place = self.active('LOCATION', v['place'], '仓位')
        location = wh.locations.resolve(self.db, 'fabric', place['id'])
        wh.locations.validate_category(location, category)
        source_type = member(SOURCE_TYPES, v['source_type'], '来源分类')
        usage = member(USAGES, v['usage'], '用途')
        status = member(STATUSES, v['status'], '库存状态')
        amount = number(v['quantity'], '净结存')
        pricing = price(v, unit)
        require(source_type != 'CUSTOMER' or not pricing.get('unit_price'), '客供物料只允许仅备注计价')
        require(bool(v['voucher']), '请填写原凭证号')
        require(bool(v['lot'] and v['roll']) if category == 'FABRIC' else not (v['lot'] or v['roll']),
                '布料须填写缸号和实体卷号，辅料与线使用数量')
        customer = v['customer']
        require(source_type != 'CUSTOMER' or not v['supplier'], '客供物料不填写采购供应商')
        supplier = self.active('SUPPLIER', v['supplier'], '原供应商') if v['supplier'] else {}
        fields = dict(item_code=material['code'], item_name=material['name'], unit=unit, material_category=category,
                      location_id=location['id'], location_snapshot=location, location=location['label'],
                      location_code=location['code'], warehouse=location['warehouse'], quantity=wh.text(amount),
                      lot=v['lot'], roll_no=v['roll'], production_no=v['release'], customer_name=customer,
                      style_no='', material_detail=material['data'].get('spec') or material['name'],
                      source_no=self.source_no, source_line=v['source_id'], source_system='OPENING',
                      process_state='', counterparty=supplier.get('name', ''), receipt_supplier_id=supplier.get('id', ''),
                      reason=v['remark'], import_id=self.import_id,
                      source_type=source_type, usage=usage, inventory_status=status, physical_roll=category == 'FABRIC',
                      cutover={**self.origin(row), 'voucher': v['voucher']}, row_number=row.row, **pricing)
        if status == 'COMMON':
            require(v['original_customer'] and v['release'] and v['remark'], '共用须填写原客户、原放产和依据')
            fields.update(customer_name='共用', shared_ownership=True, stock_policy_history=[dict(
                id=self.import_id + ':' + v['source_id'], action='STATUS', inventory_status='COMMON', shared_ownership=True,
                original_customer=v['original_customer'], original_customers=[v['original_customer']], original_production_no=v['release'],
                business_date=self.cutoff.isoformat(), reason=v['remark'], approved_by=self.actor.display_name,
                cutover={'import_id': self.import_id})])
        else:
            require(customer != '共用', '共用客户必须使用共用状态')
        if category == 'FABRIC':
            roll_key = material['code'], v['lot'], v['roll']
            require(roll_key not in self.rolls, '实体卷号在同物料和缸号已有记录')
        fields['valuation_segments'] = segments(amount if pricing.get('unit_price') else Decimal(0),
                                                Decimal(0) if pricing.get('unit_price') else amount)
        key = setup.physical_key(fields)
        require(key not in self.physical, '实物批次已有库存记录，请核对原单或办理盘点')
        fields['line_fingerprint'] = digest(fields)
        target = self.append('OPENING', fields)
        self.physical.add(key)
        if category == 'FABRIC':
            self.rolls.add(roll_key)
        self.openings.append({**fields, 'action': 'NEW', 'target': target})
        return {'target': target}

    def in_transit(self, row):
        v = row.values
        material = self.active('MATERIAL', v['code'], '物料')
        supplier = self.active('SUPPLIER', v['supplier'], '供应商')
        source_type = member({'采购部采购': 'PURCHASE', '仓内自采': 'LOCAL'}, v['source_type'], '在途来源分类')
        usage = member(USAGES, v['usage'], '用途')
        require(v['voucher'] and v['line'], '请填写原采购或自采单号及原明细号')
        require(not v['price'] or v['currency'].upper() in CURRENCIES, '已确认单价须填写原币')
        require(not v['currency'] or v['price'], '有币种时须填写原币单价')
        require(source_type != 'LOCAL' or (v['price'] and v['currency'].upper() == 'CNY'), '仓内自采在途须填写人民币单价')
        price_text = wh.text(number(v['price'], '原币单价')) if v['price'] else ''
        key = v['voucher'].casefold(), material['code'].casefold(), supplier['name'].casefold()
        line_key = v['voucher'].casefold(), v['line'].casefold()
        require(line_key not in self.purchase_lines
                and (key not in self.purchase_keys or any(order == line_key[0] and original for order, original in self.purchase_lines)),
                '原采购明细可能已在待收台账，请核对原单')
        same_live = any((line.order_no.casefold(), line.material_code.casefold(), line.supplier.casefold()) == key
                        and line.status != 'WITHDRAWN' and not json.loads(line.payload_json).get('cutover_line')
                        for line in self.purchase)
        require(not same_live, '原采购明细可能已在待收台账，请核对原单')
        unit = material['data']['unit']
        remaining = number(v['quantity'], '待收数量')
        require(bool(v['ordered']) == bool(v['received']), '原订和原账已收应一起填写')
        original_ordered = number(v['ordered'], '原订数量') if v['ordered'] else remaining
        previous_received = number(v['received'], '原账已收数量', zero=True)
        require(original_ordered - previous_received == remaining, '原订减原账已收须等于本次待收数量')
        original_id = v['line'] if source_type == 'PURCHASE' else v['voucher'] + '/' + v['line']
        facts, identity, errors, warnings = normalize_row(dict(source_line_id=original_id, order_no=v['voucher'],
            supplier=supplier['name'], production_no=v['release'], release_no=v['release'], material_code=material['code'],
            material_name=material['name'], unit=unit, ordered_quantity=wh.text(remaining),
            reported_received_quantity='0', unit_price=price_text, currency=v['currency'].upper(), supplier_reply=due_date(v['expected']),
            customer_name=v['customer']), 'PENDING')
        require(not errors, '；'.join(errors))
        facts.update(source_type=source_type, usage=usage, material_category=material['data']['category'],
                     cutover_line=v['line'], source_document_no=v['voucher'], cutover=self.origin(row),
                     cutover_ordered=wh.text(original_ordered), cutover_received=wh.text(previous_received))
        require(not any(line.identity_key == identity for line in self.purchase), '采购来源明细 ID 已重复')
        if not self.purchase_import:
            now = business_now().isoformat()
            self.purchase_import = FabricProcurementImport(id=uuid4().hex, factory_id=wh.FACTORY, request_id=uuid4().hex,
                request_hash=digest([self.import_id]), source_name='活账切账 · 在途待收', actor_id=self.actor.id,
                actor_name=self.actor.display_name, occurred_at=now, result_json='{}')
            self.db.add(self.purchase_import)
        before_json, data = '{}', dump(facts)
        line = FabricProcurementLine(id=uuid4().hex, factory_id=wh.FACTORY, identity_key=identity, ordinal=1, status='PENDING',
            order_no=v['voucher'], supplier=supplier['name'], material_code=material['code'], production_no=v['release'],
            payload_json=data, revision=1, updated_at=self.purchase_import.occurred_at)
        self.db.add(line)
        self.db.flush()
        self.db.add(FabricProcurementEvidence(id=uuid4().hex, factory_id=wh.FACTORY, line_id=line.id,
            import_id=self.purchase_import.id, sheet=row.sheet, row_number=row.row, before_json=before_json, after_json=data,
            raw_json=dump({'values': v, 'warnings': warnings})))
        self.purchase.append(line)
        self.purchase_keys.add(key)
        self.purchase_lines.add(line_key)
        return {'target': line.id}

    def followup(self, row, balance):
        from app.services.cutting_materials import SOURCE

        v = row.values
        key = v['kind'], v['voucher']
        require(key not in self.checked, '同一纸单余额只能承接一次')
        target_kind = 'SUPPLIER_RETURN' if v['kind'] == '已退待补' else 'ISSUE'
        old_documents = {v['voucher'].strip().casefold()}
        if target_kind == 'SUPPLIER_RETURN':
            old_documents.add(v['reference'].strip().casefold())
        for existing in self.entries.values():
            body = existing['data']
            if existing['kind'] == target_kind and old_documents.intersection({
                    existing['id'].casefold(), body.get('source_no', '').strip().casefold(),
                    body.get('previous_source_no', '').strip().casefold()}):
                raise HTTPException(409, '原凭证已在系统登记，不能重复承接；未办的原单请选择系统接续')
        snapshot = self.active('MATERIAL', v['code'], '原单物料')
        unit, category = snapshot['data']['unit'], snapshot['data']['category']
        pricing = price(v, unit)
        material = dict(item_code=snapshot['code'], item_name=snapshot['name'], unit=unit, material_category=category,
                        quantity=wh.text(balance), lot='', roll_no='', process_state='', production_no='',
                        customer_name=v['customer'], reason=v['remark'])
        identifiers = dict(source_no=v['voucher'], source_line=v['source_id'], carry_kind=v['kind'],
                           cutover_carry=self.origin(row), original_id=v['reference'])
        if v['kind'] == '已退待补':
            supplier = self.active('SUPPLIER', v['supplier'], '原退货供应商')
            kind = 'SUPPLIER_RETURN'
            material.update(counterparty=supplier['name'], receipt_supplier_id=supplier['id'])
            identifiers.update(source_system='CUTOVER', supplier_return_policy='SUPPLIER_FREE')
        else:
            kind = 'ISSUE'
            request = self.entries.get(v['reference'], {})
            demand = request.get('data', {})
            require(request.get('kind') == 'REQUEST' and demand.get('cutting_request'),
                    '裁床纸单承接须提供真实裁床领料申请 ID')
            require(demand['item_code'] == snapshot['code'] and demand['unit'] == unit,
                    '纸单物料或单位与裁床申请不符')
            require(self.cutoff.isoformat() >= request['business_date'], '切账不能早于原裁床申请日期')
            material.update(counterparty=demand['counterparty'], production_no=demand.get('production_no', ''))
            identifiers.update(source_system=SOURCE)
        basis = wh.text(balance)
        initial = dict(**material, id=v['source_id'], original_batch_id=v['source_id'], location='',
                       source_document=v['voucher'], pricing=pricing, received_on=self.cutoff.isoformat())
        paid = Decimal(basis) if pricing.get('unit_price') else Decimal(0)
        target = self.append(kind, dict(**material, **identifiers, **pricing, batch_snapshot=initial,
                                        moved_segments=segments(paid, balance - paid)))
        self.checked.add(key)
        return target

    def subcontract_part(self, row):
        v = row.values
        processor = self.processors.get(v['processor'].casefold())
        process = v['process']
        require(process in ('贴合', '捆条') and processor and processor['active'] and process in processor['processes'],
                '请选择已启用且工艺一致的贴合或捆条加工厂')
        raw = number(v['raw'], '待结转原料数量', zero=True)
        raw_outside = number(v['raw_outside'], '加工厂实物余料', zero=True)
        undelivered = number(v['quantity'], '尚未送达数量', zero=True)
        uncounted = number(v['uncounted'], '已送待点收数量', zero=True)
        require(v['voucher'] and raw + undelivered + uncounted > 0, '请填写委外原单号及正数未办余额')
        require(raw_outside <= raw, '加工厂实物原料不能超过待结转原料')
        require(not raw or bool(v['send_voucher']), '待结转原料须填原实发凭证号')
        origin = self.active('MATERIAL', v['code'], '委外原料') if raw else None
        output = self.active('MATERIAL', v['output'], '应回物料') if undelivered + uncounted else None
        require(process != '捆条' or all(material['data']['unit'] == '码' for material in (origin, output) if material),
                '捆条原料与产物均须以码记账')
        pricing = price(v, origin['data']['unit']) if origin else {}
        require(origin or v['price_kind'] in ('', '仅备注'), '有计价成本的余额须填写原实发数量')
        return dict(row=row, processor=processor, due=due_date(v['expected']), raw=raw, raw_outside=raw_outside,
                    remaining=undelivered + uncounted, uncounted=uncounted, origin=origin, output=output, pricing=pricing)

    def subcontract(self, parts):
        first = parts[0]
        v = first['row'].values
        order_key = v['voucher'].casefold()
        require(order_key not in self.orders, '委外原单号已存在，不能重复承接')
        require(all(part['processor']['id'] == first['processor']['id'] and part['due'] == first['due']
                    and part['row'].values['process'] == v['process'] for part in parts),
                '同张委外的加工厂、工艺和交期须一致')
        old_sends = [(part['row'].values['send_voucher'], part['origin']['id']) for part in parts if part['origin']]
        require(len(old_sends) == len(set(old_sends)), '同一原料实发明细请只填一次，其他行填写应回产物即可')
        returns = {}
        for part in parts:
            if original := part['output']:
                line = returns.setdefault(original['id'], dict(id=original['id'], item_code=original['code'],
                    item_name=original['name'], unit=original['data']['unit'],
                    material_category=original['data']['category'], planned='0'))
                line['planned'] = wh.text(Decimal(line['planned']) + part['remaining'])
        require(bool(returns), '该委外单没有尚未送达或已送待点收的产物')
        outworks = []
        for part in parts:
            if original := part['origin']:
                fields = part['row'].values
                identifier = 'CZ-' + uuid4().hex[:18]
                snapshot = dict(id=identifier, original_batch_id=identifier, item_code=original['code'], item_name=original['name'],
                    material_category=original['data']['category'], unit=original['data']['unit'], customer_name=fields['customer'],
                    production_no=fields['release'], lot='', roll_no='', source_document=fields['send_voucher'],
                    source_no=fields['send_voucher'], pricing=part['pricing'], planned=wh.text(part['raw']),
                    cutover_raw_outside=wh.text(part['raw_outside']), location='切账时已在加工厂')
                outworks.append((part, snapshot))
        order = 'WW-' + uuid4().hex[:16].upper()
        day = self.cutoff.isoformat()
        owners = {part['row'].values['customer'] for part in parts}
        self.append(sub.ORDER, dict(id=order, process=v['process'], processor=first['processor'], warehouse='fabric',
            business_date=day, due_date=first['due'], source_no=v['voucher'],
            customer_name=next(iter(owners)) if len(owners) == 1 else '', previous_order_id='',
            outputs=list(returns.values()), inputs=[snapshot for _, snapshot in outworks],
            trace_attribution=v['process'] == '贴合' and bool(outworks), cutover=self.origin(first['row'])))
        for part, batch in outworks:
            source = self.origin(part['row'])
            paid = part['raw'] if part['pricing'].get('unit_price') else Decimal(0)
            snapshot = self.append('SUB_CUTOVER_RAW', dict(batch_snapshot=batch, quantity=batch['planned'],
                cutover=source, moved_segments=segments(paid, part['raw'] - paid)))
            self.append(sub.ACTION, dict(order_id=order, kind='SEND', target_id=batch['id'], stock_id=snapshot,
                voucher=batch['source_no'], business_date=day, quantity=batch['planned'],
                batch=batch, unit=batch['unit'], cutover=source, item_name=batch['item_name'],
                destination=first['processor']['name']))
        for part in parts:
            if part['uncounted']:
                output = returns[part['output']['id']]
                self.append(sub.ACTION, dict(order_id=order, kind='DELIVER', target_id=output['id'], output_id=output['id'],
                    voucher=v['voucher'], business_date=day, quantity=wh.text(part['uncounted']), unit=output['unit'],
                    item_name=output['item_name'], cutover=self.origin(part['row'])))
        self.orders.add(order_key)
        return {'target': order}
