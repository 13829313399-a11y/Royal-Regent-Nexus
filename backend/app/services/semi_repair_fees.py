"""Resolve a repair charge from the actual dispatch, independent of the receipt quantity."""

from fastapi import HTTPException


def capture_repairer(data, parties):
    """New dispatches freeze the selected party. Never infer a payee from the product."""
    from app.services.semi_master import norm

    ref = data.get('semi_processor_id')
    name = norm(data.get('counterparty', ''))
    eligible = [p for p in parties if p.get('partner_type') in ('INTERNAL_WORKSHOP', 'EXTERNAL_PROCESSOR')]
    if ref:
        matches = [p for p in eligible if p['id'] == ref and p['status'] == 'ACTIVE']
        if not matches or name and name != norm(matches[0]['name']):
            raise HTTPException(422, '承修方身份与当前资料不一致，请重新选择')
    else:
        matches = [p for p in eligible if name and name in {norm(p['name']), norm(p['code'])}]
        if matches and not any(p['status'] == 'ACTIVE' for p in matches):
            raise HTTPException(422, '承修方已停用，请核对往来单位')
        matches = [p for p in matches if p['status'] == 'ACTIVE']
        if len(matches) > 1:
            raise HTTPException(422, '存在同名承修方，请从资料选择明确的单位')
    if not matches:
        # A verified physical handoff may precede identification of a payee.
        data['repair_party_type'] = 'UNRESOLVED'
        return
    (party,) = matches
    data.update(
        counterparty=party['name'],
        repair_party_type=party['partner_type'],
        processor_snapshot={k: party[k] for k in ('id', 'code', 'name')},
    )


def repair_dispatch(row, entries):
    data = row['data']
    if row['kind'] == 'REWORK_RETURN':
        send_id = data.get('original_id')
    elif row['kind'] == 'RECEIPT' and data.get('receipt_class') == 'REWORK_LINKED':
        link = entries.get(data.get('rework_link_id'), {})
        send_id = link.get('data', {}).get('send_id')
    else:
        return None
    send = entries.get(send_id)
    return send if send and send['kind'] == 'REWORK_SEND' else None


def anchor(send, entries):
    """Group same-party fees under their task. Other external repairs have a dispatch of their own."""
    data = send['data']
    root = entries.get(data.get('rework_root_id'), {})
    task = None
    if root.get('kind') == 'PROCESS_RETURN' and root['data'].get('arrival_id'):
        first_send = entries.get(root['data'].get('original_id'), {})
        candidate = entries.get(root['data'].get('task_id') or first_send.get('data', {}).get('task_id'))
        if candidate and candidate['kind'] == 'TASK' and candidate['data'].get('task_origin') == 'EXTERNAL':
            task = candidate
    if 'repair_party_type' not in data:
        # An older dispatch has no separate contractor snapshot. Do not reinterpret
        # its posted history using today's editable partner names.
        return task
    if data['repair_party_type'] != 'EXTERNAL_PROCESSOR':
        return None
    party_id = (data.get('processor_snapshot') or {}).get('id')
    if not party_id:
        return None
    if task and (task['data'].get('processor_snapshot') or {}).get('id') == party_id:
        return task
    return send


def annotate(row, entries):
    send = repair_dispatch(row, entries)
    if not send:
        return
    source = anchor(send, entries)
    row['rework_send_id'] = send['id']
    if source:
        row['repair_fee_anchor'] = source['id']
    elif send['data'].get('repair_party_type') == 'INTERNAL_WORKSHOP':
        row['repair_party_internal'] = True
