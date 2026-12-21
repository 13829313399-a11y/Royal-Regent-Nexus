"""Allocate explicitly confirmed, measured raw loss only within its posting period."""
from collections import defaultdict
from decimal import Decimal, localcontext, ROUND_HALF_UP

from fastapi import HTTPException
from app.services.fabric_subcontract_attribution import decimal, text

ZERO = Decimal(0)
PRECISION = Decimal('0.000000000000000001')


def fail(message):
    raise HTTPException(422, message)


def allocate(order, view, entries, month):
    if not order.get('fee_version') or order['process'] != '捆条':
        fail('本次仅支持同单位捆条的正常损耗均摊；贴合按已核实的各项投入分别登记')
    groups = defaultdict(list)
    for row in view['events']:
        if row['voided'] or row['kind'] != 'RECEIVE' or row.get('rework_id'):
            continue
        if entries[row['stock_id']]['accounting_month'] == month:
            groups[row['output_id']].append(row)
    result = {}
    measured = False
    with localcontext() as ctx:
        ctx.prec = 60
        for group in groups.values():
            receipts = []
            for row in group:
                input_rows = row.get('allocations') or []
                used = sum((decimal(part['quantity']) for part in input_rows), ZERO)
                good = decimal(row['quantity'])
                if used > good:
                    measured = True
                receipts.append((row, input_rows, used, good))
            if not any(used > good for _, _, used, good in receipts):
                continue
            if any(not parts or used < good or any(part['unit'] != row['unit'] for part in parts)
                   for row, parts, used, good in receipts):
                fail('请先核对每笔实际投入与产物单位，不能把跨单位或增产差额当作正常损耗')
            materials = {part['item_code'] for _, parts, _, _ in receipts for part in parts}
            shares = [s for row, _, _, _ in receipts for s in row['attribution']['shares']]
            owners = {(s['customer_name'], s.get('inventory_owner', s['customer_name'])) for s in shares}
            if len(materials) != 1 or len(owners) != 1 or any(s['unpriced'] or s.get('processing_units') for s in shares):
                fail('混料、多客户、待核价或再加工原料请先人工核对损耗，不自动均摊')
            goods = sum((good for _, _, _, good in receipts), ZERO)
            loss = defaultdict(Decimal)
            costs = []
            for row, _, used, good in receipts:
                own = defaultdict(Decimal)
                for s in row['attribution']['shares']:
                    for code, amount in s['amounts'].items():
                        own[code] += decimal(amount) * (used-good) / used
                costs.append(own)
                for code, amount in own.items():
                    loss[code] += amount
            remaining = loss.copy()
            for index, (row, _, _, good) in enumerate(receipts):
                for code, total in loss.items():
                    allocation = remaining[code] if index == len(receipts)-1 else (
                        total * good / goods).quantize(PRECISION, rounding=ROUND_HALF_UP)
                    remaining[code] -= allocation
                    delta = (allocation - costs[index][code]).quantize(PRECISION, rounding=ROUND_HALF_UP)
                    if delta:
                        result.setdefault(row['stock_id'], {})[code] = text(delta)
    if not measured:
        fail('本结案账期没有原凭证记录的实际投入超出合格品数量；不能把未退原料或短收直接当作正常损耗')
    return result
