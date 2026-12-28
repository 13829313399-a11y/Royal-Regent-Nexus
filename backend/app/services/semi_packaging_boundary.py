"""Internal handoff boundary, NOT an HTTP endpoint or live packaging connector.

Caller must provide a canonical verified packaging-subsystem principal. There
is no new IAM grant, role, account or packaging application in this release.
The isolated tests supply a fictional explicitly scoped principal. Public
warehouse documents can never cross this boundary using a payload field.
"""

from fastapi import HTTPException
from app.services.auth import can, time_window_is_active
from app.schemas.warehouse_operations import WarehouseDocumentRequest
from app.services.semi_paper import same_line, voucher_key

SOURCE = 'PACKAGING_HANDOFF'
PERMISSION = 'packaging_handoff:confirm'
_GATE = object()


def assert_source(actor, facility, department):
    # No generic administrator or warehouse capability substitutes for an actual
    # packaging scope. Require a current explicit same-factory grant as well as
    # the canonical check (including revocation, denies and expiry).
    if (
        facility != 'huakang-c'
        or department != 'packaging'
        or not any(
            g.factory_id == facility
            and g.department == department
            and PERMISSION in g.permissions
            and time_window_is_active(g.valid_from, g.valid_until)
            for g in actor.grants
        )
        or not can(actor, PERMISSION, facility, department)
    ):
        raise HTTPException(403, '只能由华康C包装岗位的已验证来源回执办理；接口未接时仓库只跟进纸单')


def receive(db, actor, payload: WarehouseDocumentRequest):
    """Only a future authenticated packaging integration can call this function."""
    assert_source(actor, payload.factory_id, 'packaging')
    if (
        payload.kind not in {'PACK_RECEIVE', 'PACK_RETURN_NOTICE', 'CORRECTION'}
        or payload.source_system != SOURCE
        or not payload.source_no
        or not payload.source_line
    ):
        raise HTTPException(422, '需包装实际来源凭证及行号；不得由仓库代签')
    from app.services import warehouse_operations as wh

    if payload.kind in {'PACK_RECEIVE', 'PACK_RETURN_NOTICE'}:
        if payload.responsible_person != actor.display_name:
            raise HTTPException(422, '包装签收人须为经过核验的实际岗位本人')
    return wh.post(db, actor, 'semi', payload, _packaging_gate=_GATE)


def check_entry(entries, entry, trusted):
    data = entry['data']
    kind = entry['kind']
    original = entries.get(data.get('original_id'), {})
    target = original.get('kind')
    if kind == 'PACK_CLOSE' or kind == 'CORRECTION' and target == 'PACK_CLOSE':
        raise HTTPException(403, '包装历史差异结案只读；未签差额继续追，不由仓库代结')
    if kind in {'PACK_RECEIVE', 'PACK_RETURN_NOTICE'} or kind == 'CORRECTION' and target == 'PACK_RECEIVE':
        if not trusted:
            raise HTTPException(403, '仓库不得代包装签收或撤签；请包装本人确认，接口未接时仅跟进原纸单')
        if kind == 'CORRECTION' and original['data'].get('source_system') != SOURCE:
            raise HTTPException(403, '历史代录只读，不从新包装回执入口更改')
        for row in entries.values():
            d = row['data']
            if d.get('source_system') == SOURCE and same_line(d, data):
                raise HTTPException(409, '该包装来源凭证行已有记录，请沿原回执核对，不重复办理')
    elif trusted:
        raise HTTPException(422, '包装来源不能办理仓库库存或其他更正')
    if target == 'PACK_SEND' and kind in {'RETURN', 'DEFECT_RETURN'} and voucher_key(data.get('source_no')):
        # Physical returns with a paper line are unique on the original dispatch.
        # Reversed lines may only be put back on or after their correction date.
        from app.services.semi_handoffs import dependency_conflict, reversal_events

        for row in entries.values():
            prior = row['data']
            if (
                row['kind'] not in {'RETURN', 'DEFECT_RETURN'}
                or prior.get('original_id') != original['id']
                or not same_line(prior, data)
            ):
                continue
            reversals = reversal_events(entries, row) if row.get('reversed') else []
            if reversals and all(r['business_date'] <= entry['business_date'] for r in reversals):
                continue
            dependency_conflict(
                '原包装发出的该退料凭证行已登记，请核对退回记录及冲销日期', [row, *reversals], entries
            )
    if data.get('pack_return_class') and kind != 'PACK_RETURN_NOTICE':
        raise HTTPException(422, '退料预告类型仅供包装来源')
    if data.get('pack_return_notice_id'):
        notice = entries.get(data['pack_return_notice_id'], {})
        if (
            kind not in {'RETURN', 'DEFECT_RETURN'}
            or target != 'PACK_SEND'
            or notice.get('kind') != 'PACK_RETURN_NOTICE'
            or notice['data'].get('original_id') != original['id']
            or notice['data'].get('pack_return_class')
            != ('DEFECT' if kind == 'DEFECT_RETURN' else 'UNSIGNED')
        ):
            raise HTTPException(409, '实际退回与原包装退料预告不符')
        from app.services import warehouse_operations as wh

        if wh.quantity(data['quantity'], '本次退回数量') > wh.decimal(
            notice['data']['quantity']
        ) - wh.decimal(notice.get('actual_returned', '0')):
            raise HTTPException(409, '本次实退超过预告剩余量；请先核实真实退回')
        if notice['business_date'] > entry['business_date']:
            raise HTTPException(422, '实退日不能早于所选预告日期')
    if data.get('pack_sign_id'):
        if kind != 'DEFECT_RETURN' or target != 'PACK_SEND':
            raise HTTPException(422, '签次只适用于沿包装发出实收不良退回')
        sign = entries.get(data['pack_sign_id'], {})
        if (
            sign.get('kind') != 'PACK_RECEIVE'
            or sign.get('reversed')
            or sign['data'].get('original_id') != original['id']
        ):
            raise HTTPException(409, '签次与本次包装发出不符')
        if sign['business_date'] > entry['business_date']:
            raise HTTPException(422, '退回日期不得早于原签次')
        from app.services import warehouse_operations as wh

        used = sum(
            (
                wh.decimal(r['data']['quantity'])
                for r in entries.values()
                if r['kind'] == 'DEFECT_RETURN'
                and not r.get('reversed')
                and r['data'].get('pack_sign_id') == sign['id']
            ),
            wh.decimal('0'),
        )
        if used + wh.quantity(data['quantity'], '本次退回数量') > wh.decimal(sign['data']['quantity']):
            raise HTTPException(409, '本次退回超过原签次可退数量')
