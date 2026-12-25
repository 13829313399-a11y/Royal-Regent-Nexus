"""Read-only receipt coverage, in the frozen BOM unit of each cutting row."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json

from sqlalchemy import inspect
from app.models.warehouse_operations import WarehouseOperation
from app.services import cutting_materials as materials, cutting_ops as c, warehouse_operations as wh


def sources(data, line_id, entries):
    """One balance per ISSUE, even when it was received in several installments."""
    requirements = data['bom']['data']['requirements']
    matched, receipts = {}, defaultdict(list)
    direct = False
    for item in entries.values():
        if item.get('reversed'):
            continue
        payload = item['data']
        if item['kind'] == 'CUTTING_RECEIPT':
            receipts[payload['original_id']].append((item['id'], item['business_date']))
        if item['kind'] != 'REQUEST':
            continue
        frozen = payload.get('cutting_request') or {}
        if frozen.get('line_id') != line_id or not materials.same_order(frozen, data):
            continue
        shared = frozen.get('scope') == 'order'
        direct |= shared
        if shared and frozen.get('target_sets') != data['target_sets']:
            continue
        index = frozen['row']
        if not 0 <= index < len(requirements):
            continue
        need = requirements[index]
        local = frozen['cutting_material']
        if (not need['required_for_cutting'] or payload['unit'] != need['unit']
                or local['id'] != need['material_id'] or local['version'] != need['material_version']):
            continue
        owner = None if shared else (frozen['task_id'], frozen['resource_id'])
        matched[item['id']] = (index, owner)

    balances = []
    for issue_id, links in receipts.items():
        issue = entries.get(issue_id)
        if not issue or issue['kind'] != 'ISSUE' or issue.get('reversed'):
            continue
        source = matched.get(issue['data']['original_id'])
        if source is None:
            continue
        net = Decimal(issue.get('cutting_received_quantity', '0')) - Decimal(issue.get('returned_quantity', '0'))
        if net > 0:
            balances.append((source[0], source[1], issue_id, wh.text(net), sorted(links)))
    balances.sort(key=lambda item: item[2])
    signature = [line_id, data['dispatch_id'], data['bom']['id'], data['bom']['version'], data['target_sets'], balances]
    token = sha256(json.dumps(signature, separators=(',', ':')).encode()).hexdigest()
    return direct, balances, token


def calculate(data, line_id, entries, tasks):
    direct, balances, token = sources(data, line_id, entries)
    needs = data['bom']['data']['requirements']
    pool = defaultdict(Decimal)
    lots = defaultdict(list)
    for row, owner, issue_id, amount, receipts in sorted(balances, key=lambda b: max(r[1] for r in b[4])):
        pool[owner, row] += Decimal(amount)
        lots[owner, row].append([Decimal(amount), receipts, issue_id])

    # Dedicated receipts belong only to the original executor. Use these before
    # drawing down shared quantities, prioritizing actual tasks over estimates.
    summaries = {}
    for task in sorted(tasks, key=lambda t: t.date_basis != 'actual'):
        owner = (task.task_id, task.resource_id)
        evidence = []
        allocated = {}
        rows = []
        supported = task.target_sets
        for index, need in enumerate(needs):
            if not need['required_for_cutting']:
                continue
            per_set = Decimal(need['quantity_per_set'])
            required = per_set * task.target_sets
            dedicated = pool[owner, index]
            shared = pool[None, index]
            available = dedicated + shared
            remaining = required
            for key in ((owner, index), (None, index)):
                for lot in lots[key]:
                    if not remaining:
                        break
                    amount, receipts, issue_id = lot
                    if not amount:
                        continue
                    taken = min(amount, remaining)
                    lot[0] -= taken
                    remaining -= taken
                    pool[key] -= taken
                    allocated[issue_id] = wh.text(taken)
                    evidence.extend(receipts)
            supported = min(supported, int(available // per_set))
            rows.append(dict(row=index, unit=need['unit'], required=wh.text(required),
                             available=wh.text(available), shortage=wh.text(max(Decimal(0), required - available))))
        if not rows:
            supported = 0
        summaries[task.task_id] = dict(rows=rows, allocated=allocated, supported=supported, ready=supported == task.target_sets,
            ids=[r[0] for r in evidence], date=max((r[1] for r in evidence), default=None))
    return dict(direct=direct, snapshot=token, tasks=summaries)


def for_write(db, line_id, data, tasks, snapshot):
    # Historical sites without a fabric ledger can still replay manual preplans.
    if not snapshot and not inspect(db.connection()).has_table(WarehouseOperation.__tablename__):
        return None
    entries = materials.receipt_reader(db)()
    result = calculate(data, line_id, entries, tasks)
    if not snapshot and not result['direct']:
        return None
    c.require(not snapshot or snapshot == result['snapshot'], '签收或退仓记录已变化，请刷新物料核算并重新保存草稿')
    for task in tasks:
        status = result['tasks'][task.task_id]
        count = len(status['ids'])
        task.material_receipt_ids = status['ids']
        task.actual_issue_date = date.fromisoformat(status['date']) if count else None
        task.actual_issue_reference = f'自动关联 {count} 笔有效签收' if count else ''
        if task.days and task.date_basis == 'actual':
            c.require(status['ready'], f"{task.name} 必需料不足，当前可排 {status['supported']} 套，请补签或调整任务套数", 422)
        prefix = '实际核定' if task.date_basis == 'actual' else '预计交期预排'
        task.readiness_basis = f"{prefix}，目标 {task.target_sets} 套，按 BOM 必需料及净签收可支持 {status['supported']} 套"
    return result, entries
