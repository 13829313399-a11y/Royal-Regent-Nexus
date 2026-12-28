"""Describe dependencies already enforced by the warehouse ledger. Never post or approve."""

TARGETS = {'ISSUE': '出库', 'TRANSFER': '调仓', 'RETURN': '退料',
           'SUPPLIER_RETURN': '退给供应商', 'SUPPLIER_REPLACEMENT': '供应商补回'}
NAMES = {**TARGETS, 'CUTTING_RECEIPT': '裁床签收', 'STOCKTAKE': '已确认盘点', 'QUALITY': '质检',
         'FABRIC_STOCK_POLICY': '库存状态或单价变更', 'LOCATION_BIND': '仓位核实', 'SUB_REWORK': '委外退厂返工'}


def name(row):
    if row['kind'] == 'FABRIC_STOCK_POLICY':
        if row['data'].get('shared_ownership'):
            return '转共用'
        if row['data'].get('impairment'):
            return '报减值'
        return '审定单价' if row['data'].get('action') == 'PRICE' else '库存状态变更'
    if row['kind'] == 'ISSUE' and row['data'].get('subcontract_order_id'):
        return '委外发料'
    return NAMES.get(row['kind'], '后续业务')


def guidance(row, fallback):
    if row.get('reversed'):
        return '此单已冲销，原单仍受历史关联限制，请核对记录，勿重复冲销。'
    if row['kind'] == 'RETURN':
        return '这笔退料仍有效。如要更正原出库，请先核对并冲销退料。'
    if row['kind'] == 'CUTTING_RECEIPT':
        return '裁床已签收，请先核对退料，再由裁床核对并撤销签收。'
    if row['kind'] == 'SUPPLIER_REPLACEMENT':
        return '已有补回，请先核对补回凭证。'
    if row['kind'] == 'FABRIC_STOCK_POLICY':
        return f'该批次已有{name(row)}记录，请先核对库存记录。'
    if row['kind'] == 'STOCKTAKE':
        return '该批次已确认盘点，不能直接冲销盘点前的原单，请核对盘点记录。'
    if row['kind'] in NAMES:
        return f'该批次已有{name(row)}记录，请先核对关联凭证。'
    return fallback


def conflict_message(row, fallback):
    # Direct submissions and approval decisions can race the read-only check.
    if row['kind'] not in NAMES:
        return fallback
    return f"{guidance(row, fallback)}（{name(row)}凭证 {row['id']}）"


def preview(identifier, target, documents, dependencies):
    visible = {row['id'] for row in documents}
    result = dict(original_id=identifier, reason='', blockers=[])
    if not target or identifier not in visible or target['kind'] not in TARGETS:
        result['reason'] = '找不到可在收发记录办理的原单，请重新核对。'
    elif target.get('reversed'):
        result['reason'] = '原单已冲销，请勿重复办理。'
    elif target['data'].get('cutover_carry'):
        result['reason'] = '切账承接凭证须保留原始依据，请按实际核对后续办理凭证。'
    elif target['data'].get('subcontract_order_id'):
        result['reason'] = '请从原布料仓委外单更正关联流水。'
    else:
        for row, message in dependencies:
            if row['id'] not in visible:
                result['reason'] = message
                continue
            result['blockers'].append(dict(movement_id=row['id'], name=name(row), hint=guidance(row, message)))
        if result['blockers'] and not result['reason']:
            result['reason'] = f"暂不能冲销{TARGETS[target['kind']]}，请先核对以下记录。"
    return result
