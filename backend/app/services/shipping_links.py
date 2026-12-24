"""Factory-local mail → schedule associations. Origin tasks remain stable for saved documents."""
import json
from hashlib import sha256
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import defer

from app.core.config import settings
from app.models.shipping_mail import ShippingGeneratedDoc, ShippingMailItem, ShippingTask
from app.services.shipping_schedule import accepts_schedule_contract
from app.services.transaction_lock import lock_transaction


def _read(raw, default):
    try:
        value = json.loads(raw or 'null')
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def _key(value):
    text = str(value or '').strip().casefold()
    if text in {'-', '—', '/', '／', 'null', 'none', 'n/a', 'na', '待定', '待补', '未填合同号', '无', '未填', '无so号', '未填so号'}:
        return ''
    return text


def _rows(raw):
    return [row for row in _read(raw, []) if isinstance(row, dict)]


def _packing(task):
    return (task.source_group_key or '').startswith('packing-')


def confirmed_mail_sos(db, factory_id, tasks):
    """Only linked mail can supply a truck footer. A schedule reference can be a PO."""
    linked = [task for task in tasks if task.factory_id == factory_id and task.mail_item_id
              and task.source in ('mail', 'schedule')]
    ids = list({task.mail_item_id for task in linked})
    mail = ShippingMailItem
    fields = {}
    for start in range(0, len(ids), 500):
        query = select(mail.id, mail.fields_json).where(
            mail.factory_id == factory_id, mail.status == 'confirmed', mail.id.in_(ids[start:start + 500]),
        )
        for item_id, raw in db.execute(query):
            fields[item_id] = _read(raw, {})
    result = {}
    for task in linked:
        source = fields.get(task.mail_item_id)
        if source is None:
            continue
        # Packing imports group one attachment into separate tasks by recognized booking.
        number = task.so_number if _packing(task) else next(
            (source.get(key) for key in ('so_number', 'booking_no', 'container_so') if _key(source.get(key))), '')
        if isinstance(number, (str, int)) and not isinstance(number, bool) and _key(number):
            result[task.id] = str(number).strip()
    return result


def _ids(item):
    return [key for key in _read(item.task_ids_json, []) if isinstance(key, str)]


def _cargo(row):
    return (_key(row.get('contract_no')), _key(row.get('product_code')), _key(row.get('customer_po') or row.get('po_no')))


def choice_revision(task):
    values = (task.id, task.factory_id, task.so_number, task.customer, task.port, task.planned_ship_date,
              task.status, task.items_json, task.mail_item_id, task.updated_at)
    return sha256(json.dumps(values).encode()).hexdigest()


def _mail_rows(item):
    # Previously copied factory/ledger lines are not independent evidence of the booking.
    supplied = any(str(w).startswith('已按合同号 ') and '带出' in str(w) for w in _read(item.warnings_json, []))
    return [] if supplied else _rows(item.items_json)


def _evidence(item):
    fields = _read(item.fields_json, {})
    rows = _mail_rows(item)
    header = _cargo(fields)
    keys = {tuple(v or header[i] for i, v in enumerate(_cargo(row))) for row in rows}
    return _key(fields.get('so_number')), keys or {header}


def _compatible(left, right):
    return all(not a or not b or a == b for a, b in zip(left, right))


def _pairs(key):
    return {(i, j, key[i], key[j]) for i, j in ((0, 1), (1, 2), (0, 2)) if key[i] and key[j]}


@dataclass
class Match:
    status: str
    reason: str
    choices: tuple = ()

    @property
    def target(self):
        return self.choices[0] if self.status == 'ready' else None


class ScheduleIndex:
    """Index exact references and pairs from the same line, never cross-product columns."""
    def __init__(self, factory, tasks):
        self.factory = factory
        self.by_so = defaultdict(set)
        self.by_pair = defaultdict(set)
        self.lines = {}
        self.reference = {}
        for task in tasks:
            if task.source != 'schedule' or task.factory_id != factory:
                continue
            rows = {_cargo(row) for row in _rows(task.items_json)
                    if accepts_schedule_contract(factory, row.get('contract_no'))}
            if not rows and factory == 'huakang-a':
                continue
            self.lines[task] = rows
            so = _key(task.so_number)
            # Both schedule importers can substitute a contract or PO for an absent SO.
            self.reference[task] = '' if any(so in (contract, po) for contract, _, po in rows) else so
            if self.reference[task]:
                self.by_so[so].add(task)
            for row in rows:
                for pair in _pairs(row):
                    self.by_pair[pair].add(task)

    def compatible(self, task, so, keys):
        if task not in self.lines or (so and self.reference[task] and self.reference[task] != so):
            return False
        lines = self.lines[task]
        strong = [k for k in keys if _pairs(k) and accepts_schedule_contract(self.factory, k[0])]
        if any(not any(_compatible(k, line) and _pairs(k) & _pairs(line) for line in lines) for k in strong):
            return False
        return not lines or all(any(_compatible(k, line) for line in lines) for k in keys)

    def find(self, so, keys):
        exact = self.by_so.get(so, set()) if so else set()
        strong = [k for k in keys if _pairs(k) and accepts_schedule_contract(self.factory, k[0])]
        candidates = set(exact)
        if not exact and strong:
            for k in strong:
                for pair in _pairs(k):
                    candidates.update(self.by_pair.get(pair, ()))
        if not candidates:
            return Match('waiting', '暂无匹配排期。请核对完整 SO，或补齐同一行的合同号、备案货号和 PO 后再导入。')
        acceptable = [task for task in candidates if self.compatible(task, so, keys)]
        ordered = tuple(sorted(acceptable or candidates, key=lambda t: (t.planned_ship_date, t.id)))
        if not acceptable:
            return Match('conflict', 'SO 或货物编号与排期不一致，请核对合同、货号和 PO。', ordered)
        if len(acceptable) != 1:
            return Match('ambiguous', f'有 {len(acceptable)} 条候选排期，请核对客户与走货日期。', ordered)
        target = ordered[0]
        if target.status in ('cancelled', 'completed'):
            return Match('conflict', '排期已取消或完成，不能自动关联。', ordered)
        if target.mail_item_id:
            return Match('conflict', '排期已关联其他邮件，保留原关联，请核对是否为改订。', ordered)
        return Match('ready', '本厂完整 SO 唯一匹配' if exact else '本厂同一行货物编号组合唯一匹配', ordered)


def visible_tasks(tasks):
    """Collapse a paired placeholder in the schedule only. Its document foreign keys never move."""
    tasks = list(tasks)
    paired = {(t.factory_id, t.mail_item_id) for t in tasks if t.source == 'schedule' and t.mail_item_id}
    schedules = {(t.factory_id, t.id) for t in tasks if t.source == 'schedule'}
    return [t for t in tasks if not (t.source == 'mail' and not _packing(t) and (
        (t.factory_id, t.mail_item_id) in paired or
        (not t.mail_item_id and (t.factory_id, t.source_group_key) in schedules)
    ))]


def draft_task(db, task, fields):
    """Resolve current schedule data for a new draft without dirtying either stored task."""
    if not task.mail_item_id or _packing(task):
        return task
    schedule = task
    if task.source == 'mail':
        matches = db.scalars(select(ShippingTask).where(
            ShippingTask.factory_id == task.factory_id, ShippingTask.source == 'schedule',
            ShippingTask.mail_item_id == task.mail_item_id,
        ).limit(2)).all()
        if len(matches) != 1:
            return task
        schedule = matches[0]
    if schedule.source != 'schedule':
        return task
    mail = db.scalar(select(ShippingMailItem).where(
        ShippingMailItem.id == task.mail_item_id, ShippingMailItem.factory_id == task.factory_id,
    ))
    if schedule.status == 'cancelled':
        raise HTTPException(409, '关联排期已取消，请先核对')
    if mail and not ScheduleIndex(task.factory_id, [schedule]).compatible(schedule, *_evidence(mail)):
        raise HTTPException(409, '邮件与最新排期的编号不一致，请先核对关联')
    view = ShippingTask(**{col.name: getattr(schedule, col.name) for col in ShippingTask.__table__.columns})
    view.id = task.id
    view.so_number = str(fields.get('so_number') or task.so_number)
    if not _rows(view.items_json):
        view.items_json = task.items_json
    return view


def _can_share(original, item):
    if not original or original.status != 'confirmed':
        return False
    return _can_share_fields(original, item)


def _can_share_fields(original, item):
    a, b = _read(original.fields_json, {}), _read(item.fields_json, {})
    # An omitted or changed depot must not inherit an earlier booking's pickup instructions.
    if any(_key(a.get(key)) != _key(b.get(key)) for key in (
        'terminal_address', 'empty_pickup', 'terminal_address_conflict', 'empty_pickup_conflict', 'origin_port_edited',
    )):
        return False
    # Different sailing, dates, cargo or carrier can indicate a rebooking or a separate load.
    for key in ('contract_no', 'po_no', 'vessel_name', 'voyage_no', 'transport_company', 'container_type',
                'cutoff_date', 'si_deadline', 'ship_date', 'destination_country', 'port', 'from_port', 'terminal',
                'container_so', 'booking_no', 'brand', 'shipper', 'consignee', 'factory_name', 'factory_ambiguous',
                'trading_house', 'customer', 'shipment_id', 'other_reference_2',
                'delivery_reference', 'delivery_customer'):
        if _key(b.get(key)) and _key(a.get(key)) != _key(b.get(key)):
            return False
    old_so, old_keys = _evidence(original)
    so, keys = _evidence(item)
    if not so or so != old_so or not (keys == old_keys or keys == {('', '', '')}):
        return False
    def quantities(mail):
        return sorted((_cargo(r), str(r.get('quantity') or ''), str(r.get('cartons') or ''),
                       _key(r.get('factory') or r.get('factory_name') or r.get('vendor')),
                       *(_key(r.get(k)) for k in ('client', 'customer', 'trading_house', 'brand', 'country')))
                      for r in _mail_rows(mail))
    incoming = quantities(item)
    return not incoming or quantities(original) == incoming


def verified_ids(item, tasks, mails):
    """Old forward pointers can outlive a rebooking. Validate the current owner both ways."""
    if item.status != 'confirmed':
        return []
    valid = []
    for key in _ids(item):
        task = tasks.get(key)
        if not task or task.factory_id != item.factory_id:
            continue
        owner = mails.get(task.mail_item_id)
        if (task.mail_item_id == item.id or
                (not _packing(task) and owner and owner.factory_id == item.factory_id and _can_share(owner, item))):
            valid.append(key)
    return valid


def verified_item_links(db, factory_id, items):
    keys = {key for item in items for key in _ids(item)}
    if not keys:
        return {}
    tasks = {t.id: t for t in db.scalars(select(ShippingTask).where(
        ShippingTask.factory_id == factory_id, ShippingTask.id.in_(keys),
        ShippingTask.source.in_(('mail', 'schedule')),
    ))}
    owners = {t.mail_item_id for t in tasks.values() if t.mail_item_id}
    mails = {m.id: m for m in db.scalars(select(ShippingMailItem).where(
        ShippingMailItem.factory_id == factory_id, ShippingMailItem.id.in_(owners),
    ).options(defer(ShippingMailItem.trace_json)))}
    return {item.id: verified_ids(item, tasks, mails) for item in items}


def _stamp(item, task, schedule, reason, actor):
    now = datetime.now().isoformat(timespec='seconds')
    ids = list(dict.fromkeys([task.id, schedule.id] if schedule else [task.id]))
    item.status = 'confirmed'
    item.task_ids_json = json.dumps(ids)
    item.updated_at = now
    trace = _read(item.trace_json, [])
    trace.append({'rule_id': 'SHIP-LINK-001', 'result': {
        'task_ids': ids, 'reason': reason, 'actor': actor, 'at': now,
    }})
    item.trace_json = json.dumps(trace, ensure_ascii=False)


def _attach(item, schedule, origin, planned, reason, actor):
    fields = _read(item.fields_json, {})
    schedule.mail_item_id = item.id
    for key in ('container_type', 'destination_country', 'port', 'si_deadline', 'cutoff_date'):
        value = fields.get(key) or (fields.get('from_port') if key == 'port' else '')
        if not getattr(schedule, key) and value:
            setattr(schedule, key, str(value).strip()[:getattr(ShippingTask, key).type.length])
    if not schedule.planned_ship_date:
        schedule.planned_ship_date = planned or ''
    schedule.updated_at = datetime.now().isoformat(timespec='seconds')
    _stamp(item, origin or schedule, schedule, reason, actor)


class Linker:
    """One factory and one transaction. Both interactive and IMAP confirmations use this index."""
    def __init__(self, db, factory):
        self.db, self.factory = db, factory
        self._document_tasks = None
        records = db.scalars(select(ShippingTask).where(
            ShippingTask.factory_id == factory, ShippingTask.source.in_(('mail', 'schedule')),
        )).all()
        self.tasks = {t.id: t for t in records}
        self.schedules = {t.mail_item_id: t for t in records if t.source == 'schedule' and t.mail_item_id}
        self.origins = {t.mail_item_id: t for t in records if t.source == 'mail' and t.mail_item_id and not _packing(t)}
        self.by_so = defaultdict(list)
        self.mails = {m.id: m for m in db.scalars(select(ShippingMailItem).where(
            ShippingMailItem.factory_id == factory, ShippingMailItem.status == 'confirmed',
        ).options(defer(ShippingMailItem.trace_json)))}
        for mail in self.mails.values():
            if mail.id in self.schedules or mail.id in self.origins:
                self.by_so[_key(_read(mail.fields_json, {}).get('so_number'))].append(mail)

    @cached_property
    def index(self):
        # Confirming independent mail does not need to index factory cargo.
        return ScheduleIndex(self.factory, self.tasks.values())

    def evaluate(self, item):
        so, keys = _evidence(item)
        if item.status == 'confirmed' and self.owner(item) is None:
            return Match('missing', '原关联任务已缺失或归属已变，请核对历史邮件和排期。')
        if item.status not in ('pending', 'confirmed'):
            return Match('pending', '请先完成邮件识别和人工核对。')
        if item.status == 'confirmed' and _packing(self.owner(item)):
            return Match('packing', '装箱明细按订舱号分组，保留各组原始关系。')
        if not so:
            return Match('pending', '缺少有效订舱号，请核对邮件。')
        if item.status == 'pending':
            return Match('pending', '邮件尚未确认，请先核对邮件资料。')
        owner = self.owner(item)
        schedule = self.schedules.get(owner.mail_item_id)
        if schedule:
            if schedule.status == 'cancelled' or owner.status == 'cancelled':
                return Match('conflict', '原任务或排期已取消，保留关联供核对。', (schedule,))
            if not self.index.compatible(schedule, so, keys):
                return Match('conflict', '邮件与最新排期的编号不一致，保留原关联，请核对。', (schedule,))
            return Match('matched', '已关联本厂工厂排期', (schedule,))
        if not settings.shipping_mail_schedule_linking_enabled:
            return Match('independent', '此邮件有独立的 SO 任务，未关联工厂排期。')
        if owner.status in ('completed', 'cancelled'):
            return Match('conflict', '邮件任务已完成或取消，未改动。')
        if len(self.by_so.get(so, ())) > 1:
            return Match('conflict', '同一 SO 有多份独立邮件任务，请核对改订或分批记录。')
        return self.index.find(so, keys)

    def owner(self, item):
        direct = self.origins.get(item.id) or self.schedules.get(item.id)
        if direct:
            return direct
        return next((self.tasks[k] for k in verified_ids(item, self.tasks, self.mails)), None)

    def confirm_all(self, pending, actor):
        """Create mail tasks independently unless schedule linking was explicitly enabled."""
        if not settings.shipping_mail_schedule_linking_enabled:
            return [self._confirm(item, planned, actor, Match('independent', '邮件独立建立 SO 任务'))
                    for item, planned in pending]
        candidates, claims, bookings = {}, defaultdict(set), defaultdict(list)
        for group in self.by_so.values():
            for previous in group:
                if previous.id in self.origins and previous.id not in self.schedules:
                    match = self.evaluate(previous)
                    if match.target:
                        claims[match.target.id].add(_evidence(previous)[0])
        for item, _ in pending:
            so, keys = _evidence(item)
            match = self.index.find(so, keys)
            candidates[item.id] = match
            bookings[so].append(item)
            if match.target:
                claims[match.target.id].add(so)
        conflicts = {so for so, group in bookings.items()
                     if any(not _can_share_fields(group[0], other) or not _can_share_fields(other, group[0])
                            for other in group[1:])}
        results = []
        for item, planned in pending:
            match = candidates[item.id]
            if _evidence(item)[0] in conflicts or (match.target and len(claims[match.target.id]) > 1):
                match = Match('conflict', '多份邮件争用同一排期，请核对分批或改订。')
            results.append(self._confirm(item, planned, actor, match))
        return results

    def _confirm(self, item, planned, actor, match):
        from app.services.shipping_mail_service import _new_task
        fields = _read(item.fields_json, {})
        so, _ = _evidence(item)
        if not so:
            raise HTTPException(422, '请补充有效的 SO/BN 订舱号')
        if item.id in self.origins or item.id in self.schedules:
            raise HTTPException(409, '此邮件已有任务，请刷新核对')
        previous = self.by_so[so]
        if not settings.shipping_mail_schedule_linking_enabled:
            # A historical direct link and a mail task paired later both lead to
            # a factory schedule. Only reuse independent mail tasks for duplicates.
            previous = [m for m in previous if m.id in self.origins and m.id not in self.schedules]
        if len(previous) == 1 and _can_share(previous[0], item):
            owner = self.owner(previous[0])
            schedule = self.schedules.get(previous[0].id)
            if owner and owner.status not in ('cancelled', 'completed') and (
                    not schedule or schedule.status not in ('cancelled', 'completed')):
                _stamp(item, owner, schedule, '同 SO 且邮件资料一致，复用原任务', actor)
                return owner, False
        if previous and settings.shipping_mail_schedule_linking_enabled:
            match = Match('conflict', '同一 SO 的邮件资料有差异，请核对是否为改订。')
        schedule = match.target
        if schedule and self._has_documents(schedule):
            match = Match('conflict', '排期已有留存单据，请核对原单。', (schedule,))
            schedule = None
        if schedule:
            _attach(item, schedule, None, planned.isoformat(), match.reason, actor)
            self.schedules[item.id] = schedule
            task = schedule
        else:
            task = _new_task(factory_id=self.factory, fields=fields, items=_rows(item.items_json), source='mail',
                             mail_item_id=item.id, warnings=_read(item.warnings_json, []), planned=planned)
            self.db.add(task)
            self.tasks[task.id] = task
            self.origins[item.id] = task
            _stamp(item, task, None, match.reason, actor)
        self.by_so[so].append(item)
        self.mails[item.id] = item
        return task, True

    def _has_documents(self, schedule):
        if self._document_tasks is None:
            self._document_tasks = set(self.db.scalars(select(ShippingGeneratedDoc.task_id).where(
                ShippingGeneratedDoc.factory_id == self.factory,
            ).distinct()))
        return schedule.id in self._document_tasks

    def proposals(self):
        result = {}
        claims = defaultdict(list)
        for group in self.by_so.values():
            for item in group:
                match = self.evaluate(item)
                result[item.id] = (item, match)
                if match.target:
                    claims[match.target.id].append(item)
        for key, items in claims.items():
            if len(items) > 1:
                for item in items:
                    result[item.id] = (item, Match('conflict', '多封邮件指向同一排期，请核对分批或改订。', (self.tasks[key],)))
            elif self._has_documents(self.tasks[key]):
                result[items[0].id] = (items[0], Match('conflict', '排期已有留存单据，请核对原单。', (self.tasks[key],)))
        return result

    def reconcile(self, actor, item_id='', schedule_id='', revision='', imported_ids=None):
        if not settings.shipping_mail_schedule_linking_enabled:
            raise HTTPException(409, '邮件与工厂排期自动关联已关闭，请刷新页面')
        proposals = self.proposals()
        if item_id and item_id not in proposals:
            raise HTTPException(404, '未找到本厂已确认的邮件任务')
        count = 0
        for item, match in proposals.values():
            if item_id and item.id != item_id:
                continue
            target = match.target
            if schedule_id:
                target = next((t for t in match.choices if t.id == schedule_id), None)
                if (match.status != 'ambiguous' or not target or target.mail_item_id
                        or revision != choice_revision(target)
                        or target.status in ('completed', 'cancelled') or self._has_documents(target)):
                    raise HTTPException(409, '候选排期已变化或不可用，请刷新核对')
                match = Match('ready', '人工核对后选择候选排期')
            if not target or (imported_ids is not None and target.id not in imported_ids):
                continue
            origin = self.origins[item.id]
            if origin.source_group_key == target.source_group_key:
                # Flush the old empty key before assigning the same mail to a legacy schedule.
                origin.source_group_key = 'mail-origin'
                self.db.flush()
            _attach(item, target, origin, origin.planned_ship_date, match.reason, actor)
            self.schedules[item.id] = target
            count += 1
        return count


def reconcile_import(db, factory, actor, imported_ids):
    if not settings.shipping_mail_schedule_linking_enabled:
        return 0
    db.flush()
    if not db.scalar(select(ShippingTask.id).where(
        ShippingTask.factory_id == factory, ShippingTask.source == 'mail',
        ShippingTask.mail_item_id.is_not(None), ~ShippingTask.source_group_key.startswith('packing-'),
    ).limit(1)):
        return 0
    return Linker(db, factory).reconcile(actor, imported_ids=set(imported_ids))


def rematch(db, user, factory, item_id='', schedule_id='', revision=''):
    from app.services.shipping_mail_service import authorize
    authorize(user, factory, 'write')
    if schedule_id and not item_id:
        raise HTTPException(422, '请选择待关联邮件')
    lock_transaction(db, 'shipping-mail-records', factory)
    count = Linker(db, factory).reconcile(user.id, item_id, schedule_id, revision)
    db.commit()
    return {'matched': count}
