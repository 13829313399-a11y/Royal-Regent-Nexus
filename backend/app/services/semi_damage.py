"""One incident per processor and paper. Decisions do not post stock or record payments."""

from decimal import Decimal
from app.services.semi_paper import voucher_key

from fastapi import HTTPException

REPORT = 'SEMI_FEE_DAMAGE_REPORT'
REVIEW = 'SEMI_FEE_DAMAGE_REVIEW'
CREDIT = 'SEMI_FEE_DEDUCTION'
VOID_CREDIT = 'SEMI_FEE_VOID_DEDUCTION'
LABELS = {
    'PENDING': '待协商',
    'DEDUCTION': '约定抵扣加工费',
    'DIRECT_PAYMENT': '直接赔款交财务',
    'REPLACEMENT': '实物赔料另收',
    'WAIVED': '协商后不索赔',
    'CANCELLED': '登记有误已作废',
}


def incidents(entries, through=''):
    records, credits = {}, {}
    for row in entries.values():
        if through and row['business_date'] > through:
            continue
        kind = row['kind']
        if kind not in (REPORT, REVIEW, CREDIT, VOID_CREDIT):
            continue
        data = row['data']['result']
        if kind == REPORT:
            records[row['id']] = {
                'id': row['id'],
                'business_date': row['business_date'],
                'actor_name': row['actor_name'],
                'task_id': data['fee_task_id'],
                'task_no': data['task_no'],
                'processor_id': data['processor_id'],
                'processor': data['processor'],
                'item_code': data['item_code'],
                'item_name': data['item_name'],
                'source_no': data['source_no'],
                'reason': data['reason'],
                'repair_id': data.get('repair_id', ''),
                'repair_no': data.get('repair_no', ''),
                'status': 'PENDING',
                'updated': row['business_date'],
            }
        elif kind == VOID_CREDIT:
            incident = credits.get(data['target_id'])
            if incident:
                incident.pop('decision', None)
                incident.update(status='PENDING', updated=row['business_date'])
        elif data.get('damage_id') in records:
            incident = records[data['damage_id']]
            incident.update(
                status='DEDUCTION' if kind == CREDIT else data['damage_outcome'],
                updated=row['business_date'],
                decision={
                    'id': row['id'],
                    'business_date': row['business_date'],
                    'actor_name': row['actor_name'],
                    'source_no': data['source_no'],
                    'reason': data['reason'],
                    'amount': data.get('amount'),
                },
            )
            if kind == CREDIT:
                credits[row['id']] = incident
    return list(records.values())


def visible(entries, processor_id='', task_id='', start='', end='', *, signed=False):
    # Operational follow-up keeps open cases from earlier months. The frozen copy
    # has the status at signing and is never reprojected on read.
    result = []
    for item in incidents(entries, end if signed else ''):
        if processor_id and item['processor_id'] != processor_id or task_id and item['task_id'] != task_id:
            continue
        if end and item['business_date'] > end:
            continue
        if start and item['updated'] < start and item['status'] != 'PENDING':
            continue
        result.append(item)
    return sorted(result, key=lambda item: (item['status'] != 'PENDING', item['processor'], item['task_no']))


def _check_paper(entries, paper, party_id, case_id):
    key = voucher_key(paper)
    if not key:
        raise HTTPException(422, '请填写真实凭证号')
    cancelled = {
        r['data']['result']['damage_id']
        for r in entries.values()
        if r['kind'] == REVIEW and r['data']['result']['damage_outcome'] == 'CANCELLED'
    }
    for row in entries.values():
        if row['kind'] not in (CREDIT, REPORT, REVIEW) or row['id'] == case_id:
            continue
        if row['id'] in cancelled:
            continue
        data = row['data']['result']
        if row['kind'] == REVIEW and data['damage_outcome'] == 'CANCELLED':
            continue
        if voucher_key(data['source_no']) != key:
            continue
        source = entries.get(data['fee_task_id'], {}).get('data', {})
        owner = (source.get('processor_snapshot') or {}).get('id') or data.get('processor_id')
        if owner == party_id:
            raise HTTPException(409, '这张凭证已在该加工厂登记，请核对已有损坏记录和赔偿凭证')


def _task(entries, p, day):
    task = entries.get(p.task_id)
    if (
        not task
        or task.get('reversed')
        or task['kind'] != 'TASK'
        or task['data'].get('task_origin') != 'EXTERNAL'
        or day < task['business_date']
    ):
        raise HTTPException(422, '请选择有效委外原单及合法日期')
    owner = (task['data'].get('processor_snapshot') or {}).get('id')
    if not owner:
        raise HTTPException(422, '委外原单未明确加工厂，不能办理赔偿')
    if p.processor_id and p.processor_id != owner:
        raise HTTPException(422, '所选加工厂与原凭证不一致，请返回原单核对')
    return task, owner


def prepare(db, actor, entries, p, day):
    from app.models.warehouse_operations import WarehouseOperation
    from app.services import semi_fees as fee

    task, owner = _task(entries, p, day)
    source = task['data']
    data = dict(fee_task_id=task['id'], processor_id=owner, source_no=p.source_no)
    if p.free or (p.action != 'DEDUCTION' and p.deduction_disposition):
        raise HTTPException(422, '损坏登记不能混入计价、收款或扣款状态')
    if p.action == 'DAMAGE_REPORT':
        if p.amount or p.target_id or p.damage_outcome:
            raise HTTPException(422, '登记只留事实和协商依据，不能同时定责或扣款')
        _check_paper(entries, p.source_no, owner, '')
        if p.repair_id:
            repair = next(
                (
                    r
                    for r in fee.projected(entries)
                    if r['id'] == p.repair_id
                    and r['task_id'] == task['id']
                    and r['processor_id'] == owner
                    and r['kind'] == 'REWORK'
                    and not r['reversed']
                    and r['business_date'] <= day
                ),
                None,
            )
            if not repair:
                raise HTTPException(422, '请核对本委外单下有效的原返修回仓凭证及日期')
            data.update(repair_id=repair['id'], repair_no=repair['source_no'])
        return {
            **data,
            'task_no': source.get('source_no', ''),
            'processor': source.get('counterparty', ''),
            'item_code': source.get('item_code', ''),
            'item_name': source.get('item_name', ''),
        }

    cases = [item for item in incidents(entries) if item['task_id'] == task['id']]
    if p.target_id or p.action == 'DAMAGE_REVIEW':
        incident = next((item for item in cases if item['id'] == p.target_id), None)
        if not incident or incident['processor_id'] != owner:
            raise HTTPException(422, '损坏记录与委外单不符，请回原单核对')
        if incident['status'] != 'PENDING':
            raise HTTPException(409, '该损坏记录已有处理结果，不得再次扣款或改为其他赔偿')
        if incident['updated'] > day:
            raise HTTPException(422, '处理日期不得早于原登记或上次作废日期')
        original = db.get(WarehouseOperation, incident['id'])
        if not original or not original.actor_id or original.actor_id == actor.id:
            raise HTTPException(403, '须由其他有权主管核实，不能自行审批')
        data.update(damage_id=incident['id'], damage_no=incident['source_no'])
    elif any(item['status'] != 'CANCELLED' for item in cases):
        # Standalone evidence from earlier clients is valid only for a task
        # with no incident chain. Once one exists, refer to the exact case.
        raise HTTPException(409, '该委外单已有损坏记录，请沿原记录核实，不能另扣')
    _check_paper(entries, p.source_no, owner, p.target_id)
    if p.action == 'DEDUCTION':
        if p.deduction_disposition != 'AGREED_UNCOLLECTED' or p.damage_outcome:
            raise HTTPException(409, '仅已约定抵扣且尚未收款的赔偿可冲减应付')
        return dict(data, amount=fee.cash(p.amount), deduction_disposition=p.deduction_disposition)
    if not p.damage_outcome:
        raise HTTPException(422, '请选择本次核实的去向')
    if p.damage_outcome == 'DIRECT_PAYMENT':
        data['amount'] = fee.cash(p.amount)
    elif p.amount:
        raise HTTPException(422, '赔料、不索赔或作废登记不能含收款或扣款金额')
    return dict(data, damage_outcome=p.damage_outcome)


def export_sheet(workbook, rows):
    if not rows:
        return
    sheet = workbook.create_sheet('损坏与赔偿')
    sheet.append(
        [
            '登记日',
            '委外单',
            '加工厂',
            '损坏凭证',
            '关联返修',
            '损坏事实与约定',
            '登记人',
            '核实去向',
            '处理日',
            '处理依据号',
            '约定金额（元，非收款）',
            '核实说明',
            '核实人',
        ]
    )
    for row in rows:
        decision = row.get('decision', {})
        sheet.append(
            [
                row['business_date'],
                row['task_no'],
                row['processor'],
                row['source_no'],
                row['repair_no'],
                row['reason'],
                row['actor_name'],
                LABELS[row['status']],
                decision.get('business_date'),
                decision.get('source_no'),
                Decimal(decision['amount']) if decision.get('amount') else None,
                decision.get('reason'),
                decision.get('actor_name'),
            ]
        )
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = 's'
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
