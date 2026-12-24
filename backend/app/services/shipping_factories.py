"""Physical factories are cargo attributes scoped to a shipping site, never permission scopes."""
import json
import re
import unicodedata
from collections import defaultdict
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import inspect, select
from sqlalchemy.orm import defer, load_only

from app.core.planning_migration_history import SHIPPING_FACTORIES_REVISION
from app.core.time import business_now
from app.models.shipping_mail import ShippingFactoryMapping as Mapping, ShippingMailItem
from app.services.transaction_lock import lock_transaction

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
OptionalName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class CustomerLink(BaseModel):
    model_config = ConfigDict(extra='forbid')
    customer: OptionalName = ''
    tradingHouse: OptionalName = ''
    brand: OptionalName = ''
    country: OptionalName = ''


class FactoryData(BaseModel):
    model_config = ConfigDict(extra='forbid')
    english: Name
    chinese: Name
    local: bool
    aliases: list[Name] = Field(default_factory=list, max_length=60)
    titles: list[Name] = Field(default_factory=list, max_length=60)
    carriers: list[Name] = Field(default_factory=list, max_length=60)
    customers: list[CustomerLink] = Field(default_factory=list, max_length=100)


class Change(BaseModel):
    model_config = ConfigDict(extra='forbid')
    factory_id: str
    action: Literal['save', 'disable', 'enable', 'delete']
    id: str = Field(default='', max_length=64)
    version: int = Field(ge=0)
    data: FactoryData | None = None


_XINGXIN = ('Dong Guan Xingxin Plastic Products Co., Ltd.', '兴信', True)
_HUADENG = ('Dong Guan Huadeng Toys Co., Ltd.', '华登', True)
_DEFAULTS = {
    'huaxing': [_XINGXIN, _HUADENG],
    'huadeng': [_HUADENG, _XINGXIN, ('Sky Castle Industrial Ltd.', 'Sky Castle', False)],
    'huakang-a': [('Huakang A Toys Manufacturing Ltd.', '华康A', True), _XINGXIN, _HUADENG],
    'huakang-b': [('Huakang B Toys Manufacturing Ltd.', '华康B', True), _XINGXIN,
                  ('Prologis Dongguan Warehouse', '普洛斯（东莞）仓', False)],
    'huakang-d': [('Huakang D Toys Manufacturing Ltd.', '华康D', True), _XINGXIN,
                  ('Qingxi Logistics Park', '清溪物流园', False)],
}


def _key(text):
    return re.sub(r'[\s.,，。]+', '', unicodedata.normalize('NFKC', str(text or '')).casefold())


def _names(data):
    return [data['english'], *data['aliases'], *data['titles']]


def _dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def _now():
    return business_now().isoformat(timespec='seconds')


def _available(db):
    return inspect(db.connection()).has_table(Mapping.__tablename__)


def _records(db, site, *, optional=False):
    if not _available(db):
        if optional:
            return {}
        raise HTTPException(503, f'工厂映射表尚未建立，请联系管理员执行迁移 {SHIPPING_FACTORIES_REVISION}')
    query = select(Mapping).where(Mapping.factory_id == site).options(defer(Mapping.history_json))
    records = {row.id: row for row in db.scalars(query)}
    # Keep bootstrap reads side effect free. Persist a default on first edit or first actual use.
    for index, (english, chinese, local) in enumerate(_DEFAULTS.get(site, ())):
        key = f'{site}:d{index}'
        if key not in records:
            titles = ['Dong Guan Hanson Plastic Product Ltd'] if site == 'huaxing' and not index else []
            data = FactoryData(english=english, chinese=chinese, local=local, titles=titles).model_dump()
            records[key] = Mapping(factory_id=site, id=key, version=0, used_at='', history_json='[]',
                                   data_json=_dump({**data, 'active': True}))
    return records


def _public(row):
    return {**json.loads(row.data_json), 'id': row.id, 'version': row.version, 'used': bool(row.used_at)}


def list_mappings(db, user, site):
    from app.services.shipping_mail_service import authorize
    authorize(user, site)
    rows = [_public(row) for row in _records(db, site).values()]
    return sorted((row for row in rows if not row.get('deleted')),
                  key=lambda r: (not r['active'], r['id']))


def history(db, user, site, key):
    from app.services.shipping_mail_service import authorize
    authorize(user, site)
    row = _records(db, site).get(key)
    if not row:
        raise HTTPException(404, '未找到本厂映射')
    return json.loads(row.history_json)[::-1]


def _validate(data, key, others):
    names = [_key(name) for name in _names(data)]
    if not all(names) or not _key(data['chinese']) or len(set(names)) != len(names):
        raise HTTPException(422, '工厂名不能为空，英文名称、别名和贸易抬头不能重复')
    carriers = [_key(value) for value in data['carriers']]
    if not all(carriers) or len(set(carriers)) != len(carriers):
        raise HTTPException(422, '请检查运输公司，名称不能为空或重复')
    links = [tuple(_key(v) for v in customer.values()) for customer in data['customers']]
    if any(not any(link[:3]) for link in links) or len(set(links)) != len(links):
        raise HTTPException(422, '关联客户请至少填写客户、洋行或品牌中的一项，不能重复添加相同组合')
    for row in others:
        if row.id == key:
            continue
        other = json.loads(row.data_json)
        if other.get('deleted'):
            continue
        if {*names, _key(data['chinese'])}.intersection(map(_key, [other['chinese'], *_names(other)])):
            raise HTTPException(409, f'名称已属于「{other["chinese"]}」，请在原工厂下添加别名或贸易抬头')


def change(db, user, request: Change):
    from app.services.shipping_mail_service import authorize
    site, key = request.factory_id, request.id
    authorize(user, site, 'write')
    lock_transaction(db, 'shipping-mail-records', site)
    records = _records(db, site)
    row = records.get(key)
    before = json.loads(row.data_json) if row else None
    if key and (not row or before.get('deleted')):
        raise HTTPException(404, '未找到本厂映射')
    if (row.version if row else 0) != request.version:
        raise HTTPException(409, '此映射已被修改，请刷新后重新核对')
    if request.action == 'save' and request.data:
        after = {**request.data.model_dump(), 'active': before['active'] if before else True}
        _validate(after, key, records.values())
        if not row:
            row = Mapping(id=uuid4().hex, factory_id=site, version=0, history_json='[]', used_at='')
    elif row and request.action != 'save' and request.data is None:
        if request.action == 'delete' and row.used_at:
            raise HTTPException(409, '此映射已有单据使用，只能停用')
        after = {**before, 'active': request.action == 'enable'}
        if request.action == 'delete':
            after['deleted'] = True
    else:
        raise HTTPException(422, '请核对工厂映射和操作')
    if before == after:
        return _public(row)
    events = json.loads(row.history_json)
    events.append({'action': request.action if before else 'create', 'version': row.version + 1,
                   'actorId': user.id, 'actor': user.display_name or user.username, 'at': _now(),
                   'before': before, 'after': after})
    row.version += 1
    row.data_json = _dump(after)
    row.history_json = _dump(events)
    db.add(row)
    db.commit()
    return _public(row)


def _value(source, *keys):
    return next((str(source[k]).strip() for k in keys if source.get(k) and str(source[k]).strip()), '')


def _factory_name(source):
    return _value(source, 'actual_factory', 'factory', 'factory_name', 'factoryName', 'vendor', 'manufacturer',
                  'factory_title', 'shipper')


def _match(rows, line, fields):
    # The individual packing line is more specific than a common booking header.
    for source in (line, fields):
        if source.get('factory_ambiguous'):
            return None
        name = _factory_name(source)
        if name:
            found = [row for row in rows if _key(name) in map(_key, [row['chinese'], *_names(row)])]
            return found[0] if len(found) == 1 else None
    columns = {'customer': ('client', 'customer', 'customer_name'), 'tradingHouse': ('trading_house', 'trading_company', 'tradingHouse'),
               'brand': ('brand', 'brand_name'), 'country': ('destination_country', 'country')}
    actual = {key: _key(_value(line, *names) or _value(fields, *names)) for key, names in columns.items()}
    matched = [row for row in rows if any(
        all(not link[key] or _key(link[key]) == actual[key] for key in columns) for link in row['customers']
    )]
    return matched[0] if len(matched) == 1 else None


def suggest(active, fields, items):
    """Resolve without changing parsed mail. No arbitrary carrier when owners disagree."""
    owners = [_match(active, item, fields) for item in (items or [{}])]
    choices = []
    if all(owners):
        choices = [name for name in owners[0]['carriers']
                   if all(_key(name) in map(_key, owner['carriers']) for owner in owners[1:])]
    return owners, choices


def _active(db, site):
    return [data for data in map(_public, _records(db, site, optional=True).values()) if data['active']]


def owner_key(db, site):
    """Keep different factories separate, including unmapped names. Never persist a live match on a schedule."""
    rows = [row for row in map(_public, _records(db, site, optional=True).values()) if not row.get('deleted')]
    active = [row for row in rows if row['active']]

    def identity(line, customer=''):
        # Retired names still identify a split for deduplication, never for assigning a new sheet.
        owner = _match(rows if _factory_name(line) else active, line, {'customer': customer})
        if owner:
            return 'id:' + owner['id']
        name = _key(_factory_name(line))
        return 'name:' + name if name else ''
    return identity


def schedule_owners(db, site, lines):
    if not lines:
        return lines
    active = _active(db, site)
    for line in lines:
        owner = _match(active, line, {})
        if owner:
            line.update(actualFactoryId=owner['id'], factoryVersion=owner['version'])
        elif _factory_name(line) or line.get('factory_ambiguous'):
            line['factoryReview'] = True
    return lines


def mail_suggestions(db, site, payloads):
    if not payloads:
        return payloads
    active = _active(db, site)
    for payload in payloads:
        owners, carriers = suggest(active, payload.get('fields') or {}, payload.get('items') or [])
        # Keep the original OCR/packing records identical to the evidence imported into the schedule.
        assignments = [
            {'actualFactoryId': owner['id'], 'factoryVersion': owner['version']} if owner else
            {'factoryReview': True} if _factory_name(line) else {}
            for line, owner in zip(payload.get('items') or [], owners)
        ]
        if any(assignments):
            payload['factoryAssignments'] = assignments
        matches = list(dict.fromkeys(row['chinese'] for row in owners if row))
        if matches:
            payload['factoryMatch'] = {'names': matches, 'carriers': carriers}
    return payloads


def _context(task, fields):
    return {**fields, 'customer': fields.get('customer') or task.customer,
            'destination_country': fields.get('destination_country') or task.destination_country}


def schedule_evidence(db, site, tasks, *, booking=None):
    """Read current packing evidence in batches so lookups and drafts see the same splits."""
    from app.services.shipping_links import _read, _rows
    linked = {t.id: t for t in tasks if t.factory_id == site and t.source == 'schedule' and t.mail_item_id}
    if not linked:
        return {}
    ids = list({t.mail_item_id for t in linked.values()})
    active = _active(db, site)
    mails = {}
    for start in range(0, len(ids), 500):
        query = select(ShippingMailItem).where(
            ShippingMailItem.factory_id == site, ShippingMailItem.id.in_(ids[start:start + 500]),
            ShippingMailItem.status == 'confirmed',
        ).options(load_only(ShippingMailItem.id, ShippingMailItem.items_json, ShippingMailItem.fields_json,
                            ShippingMailItem.warnings_json))
        mails.update((mail.id, mail) for mail in db.scalars(query))
    result = {}
    for task in linked.values():
        mail = mails.get(task.mail_item_id)
        # A schedule can retain a contract/PO placeholder even after another booking was linked.
        fields = _read(mail.fields_json, {}) if mail else {}
        if booking is not None and _value(fields, 'so_number').casefold() != booking.strip().casefold():
            result[task.id] = []
            continue
        if not mail:
            continue
        lines = _linked_items(mail, fields, _rows(task.items_json), active)
        context = _context(task, fields)
        for line in lines:
            if _factory_name(line) or line.get('factory_ambiguous'):
                continue
            owner = _match(active, line, context)
            if owner:
                line['factory'] = owner['english']
            elif _factory_name(context) or context.get('factory_ambiguous'):
                line['factory_ambiguous'] = '1'
        result[task.id] = lines
    return result


def _linked_items(mail, fields, items, active):
    """Join original packing evidence to a schedule by cargo keys, never by position."""
    from app.services.shipping_links import _cargo, _compatible, _mail_rows
    by_code = defaultdict(list)
    defaults = _cargo(fields)
    for source in _mail_rows(mail):
        key = tuple(v or defaults[i] for i, v in enumerate(_cargo(source)))
        if key[1] and (key[0] or key[2]):
            by_code[key[1]].append((key, source))
    forward = []
    reverse = defaultdict(list)
    for index, line in enumerate(items):
        key = _cargo(line)
        candidates = [row for other, row in by_code.get(key[1], ()) if _compatible(key, other)
                      and ((key[0] and other[0]) or (key[2] and other[2]))]
        forward.append(candidates)
        for row in candidates:
            reverse[id(row)].append(index)

    result = []
    for index, (line, candidates) in enumerate(zip(items, forward)):
        if not candidates:
            result.append(line)
            continue
        if len(candidates) > 1 or len(reverse[id(candidates[0])]) > 1:
            # Both directions must be unique. A single packing row cannot supply two factories.
            exact = [row for row in candidates if line.get('quantity') is not None
                     and row.get('quantity') == line['quantity']
                     and [i for i in reverse[id(row)] if items[i].get('quantity') == line['quantity']] == [index]]
            if len(exact) != 1:
                uncertain = any(_factory_name(row) or _match(active, row, {}) for row in candidates)
                result.append({**line, 'factory_ambiguous': '1'} if uncertain else line)
                continue
            candidates = exact
        # An ambiguous or unknown supplier must never fall through to a different brand default.
        source = candidates[0]
        owner = _match(active, source, {}) if _factory_name(source) else None
        original = _match(active, line, {}) if _factory_name(line) else None
        if _factory_name(source) and not owner:
            result.append({**line, 'factory_ambiguous': '1'})
        elif owner:
            conflict = (original and original['id'] != owner['id']) or (_factory_name(line) and not original)
            result.append({**line, 'factory_ambiguous': '1'} if conflict else {**line, 'factory': owner['english']})
        else:
            result.append({**{k: v for k, v in source.items() if k in ('client', 'trading_house', 'country', 'brand') and v},
                           **{k: v for k, v in line.items() if v not in (None, '')}})
    return result


def apply_draft(db, task, fields, header, lines):
    """Attach a proposed factory to each line before saving a new document."""
    items = json.loads(task.items_json or '[]')
    context = _context(task, fields)
    active = _active(db, task.factory_id)
    if task.source == 'schedule' and task.mail_item_id and items:
        mail = db.get(ShippingMailItem, task.mail_item_id)
        if mail and mail.factory_id == task.factory_id and mail.status == 'confirmed':
            items = _linked_items(mail, fields, items, active)
    owners, carriers = suggest(active, context, items)
    for line, owner, source in zip(lines, owners, items or [{}]):
        if owner:
            line.update(actualFactoryId=owner['id'], factoryVersion=owner['version'])
        elif _factory_name(source) or _factory_name(context) or source.get('factory_ambiguous') or context.get('factory_ambiguous'):
            line['factoryReview'] = True
    carrier_key = next((k for k in ('transportCompany', 'transport') if k in header), None)
    if carrier_key and not header[carrier_key] and len(carriers) == 1:
        from app.services.shipping_loading import format_table_name
        old_title = format_table_name('', header.get('originPort') or '')
        header[carrier_key] = header['factoryCarrier'] = carriers[0]
        if not lines and not items:
            header.update(actualFactoryId=owners[0]['id'], factoryVersion=owners[0]['version'])
        if 'tableName' in header and header['tableName'] in ('', old_title):
            header['tableName'] = format_table_name(carriers[0], header.get('originPort') or '')


def capture(db, site, lines, *, generated=False):
    """Validate selections under the same lock as edits. Never trust client snapshot data."""
    if not isinstance(lines, list) or any(not isinstance(line, dict) for line in lines):
        raise HTTPException(422, '请核对明细格式')
    chosen = []
    for line in lines:
        if not generated:
            line.pop('factoryReview', None)
        line.pop('factorySnapshot', None)
        if line.get('actualFactoryId'):
            chosen.append(line)
        else:
            line.pop('actualFactoryId', None)
            line.pop('factoryVersion', None)
    if not chosen:
        return
    lock_transaction(db, 'shipping-mail-records', site)
    records = _records(db, site)
    for line in chosen:
        key = line['actualFactoryId']
        row = records.get(key) if isinstance(key, str) else None
        if not row or not json.loads(row.data_json)['active']:
            raise HTTPException(409, '明细所属工厂已停用或不存在，请重新选择')
        if row.version != line.get('factoryVersion'):
            raise HTTPException(409, '明细所属工厂已修改，请核对后重新选择')
        line['factorySnapshot'] = {**json.loads(row.data_json), 'id': key, 'version': row.version}
        if not row.used_at:
            row.used_at = _now()
            db.add(row)
    db.flush()
