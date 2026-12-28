"""Read one page of semi ledger records with a consistent projected status."""

from unicodedata import normalize

from app.services import warehouse_operations as wh
from app.services.semi_handoffs import batch_references, reference_ids
from app.services.semi_paper import voucher_key
from app.services.semi_inventory_ledger import META, COUNT_META


MOVEMENTS = {
    'RECEIPT',
    'ISSUE',
    'RETURN',
    'TRANSFER',
    'CORRECTION',
    'PROCESS_SEND',
    'PROCESS_RETURN',
    'PROCESS_LATE_RETURN',
    'PACK_SEND',
    'PACK_RECEIVE',
    'DEFECT_RETURN',
    'REWORK_SEND',
    'REWORK_RETURN',
    'DEFECT_TO_NORMAL',
    'DEFECT_SCRAP',
    'OPENING',
    'STOCKTAKE',
}
SEARCH_FIELDS = (
    'source_no',
    'source_line',
    'production_no',
    'item_code',
    'item_name',
    'process_state',
    'part',
    'label_code',
    'source_department',
    'requesting_department',
    'contract_no',
    'style_no',
    'processor_name',
    'counterparty',
    'lot',
    'location',
    'reason',
    'responsible_person',
    'before_task_no',
    'target_task_no',
    'before_production_no',
    'after_production_no',
    'receipt_order_ref',
    'evidence',
)


ACTIVITY_META = META | {
    'MASTER_LOCATION',
    'MASTER_LOCATION_BATCH',
    'MASTER_PRODUCT',
    'MASTER_UNIT',
    'MASTER_PROCESS_STATE',
    'MASTER_PARTNER',
    'SEMI_RELEASE_IMPORT',
}


# One set of event types for the count and filtered rows. Filtering precedes pagination.
FOCUS_KINDS = frozenset(
    {
        'CORRECTION',
        'F2_ATTRIBUTION',
        'F2_ATTRIBUTION_DECISION',
        'F2_OUTSIDE_ATTRIBUTION',
        'F2_PLAN_CHANGE',
        'SEMI_RELEASE_CHANGE',
        'STOCK_HOLD',
        'STOCK_RELEASE',
        'STOCKTAKE_POST',
        'PERIOD_LOCK',
        'PERIOD_UNLOCK',
        'PERIOD_CUTOFF',
        'REQUEST_CLOSE',
        'F3_REVIEW_DECISION',
        'F3_LATE_REVIEW',
        'PROCESS_REALLOCATE',
        'PROCESS_LATE_RETURN',
        'DEFECT_SCRAP',
        'STOCKTAKE_DEFER',
        'F3_CARRY_DECISION',
        'F3_REVIEW_EXECUTION',
    }
)


def safe_meta(row, *, opening_records=None, clue_kinds=None, viewer_id=None, permissions=None):
    # Keep the business reference and audit facts, not the archive workbook,
    # raw imported rows, contact data, or hidden internal payload.
    raw = row['data']
    result = raw.get('result') or {}
    records = raw.get('records') or ([raw['location_record']] if raw.get('location_record') else [])
    code = (
        result.get('count_no')
        or result.get('month')
        or result.get('effective_month')
        or result.get('origin_month')
        or result.get('batch_no')
        or result.get('source_no')
        or raw.get('source_no')
        or result.get('evidence_id')
        or '、'.join(str(r.get('code', '')) for r in records)
    )
    status_labels = {
        'ACTIVE': '启用',
        'INACTIVE': '停用',
        'DISABLED': '停用',
        'HOLD': '暂停',
        'REJECTED': '不合格',
    }
    summary = '、'.join(
        f'{r.get("code", "")} {r.get("name") or r.get("warehouse", "")} {status_labels.get(r.get("status", ""), r.get("status", ""))}'
        for r in records
    )
    sources = sorted(
        {
            str(line.get('source_no') or '')
            for line in result.get('rows', [])
            if isinstance(line, dict) and line.get('source_no')
        }
    )
    sources_text = '、'.join(sources[:20]) + (' 等' if len(sources) > 20 else '')
    event = (result.get('events') or [{}])[-1] if row['kind'] in COUNT_META else {}
    reason = event.get('reason') or raw.get('reason') or result.get('note') or ''
    if event:
        labels = {'DRAFT': '待盘点', 'PENDING': '待主管确认', 'POSTED': '已过账', 'CANCELLED': '已取消'}
        before = labels.get(event.get('before_status'), '')
        after = labels.get(event.get('after_status', result.get('status')), '')
        if row['kind'] == 'STOCKTAKE_POST' and result.get('review_pending'):
            after += '（待复核）'
        if row['kind'] == 'STOCKTAKE_REVIEW':
            after += '（已复核）'
        if row['kind'] == 'STOCKTAKE_DEFER' and result.get('deferrals'):
            d = result['deferrals'][-1]
            after += '（延期 ' + d['from_month'] + ' → ' + d['to_month'] + '）'
        reason = ' · '.join(
            filter(
                None,
                [
                    reason,
                    ' → '.join(filter(None, [before, after])),
                    ' → '.join(filter(None, [event.get('before_owner'), event.get('after_owner')]))
                    if event.get('before_owner_id', event.get('before_owner'))
                    != event.get('after_owner_id', event.get('after_owner'))
                    else '',
                ],
            )
        )
    if row['kind'] == 'MASTER_UNIT' and raw.get('before') and records:
        old = raw['before']
        new = records[0]
        reason = ' · '.join(
            filter(
                None,
                [
                    f'{old["name"]} → {new["name"]}',
                    raw.get('rename_reason'),
                    f'原单 {raw.get("impact_before", {}).get("document_count", 0)} 笔；库存 {raw.get("impact_before", {}).get("stock_batches", 0)} 批',
                ],
            )
        )
    if row['kind'] == 'PERIOD_CHECK_ASSIGN':
        reason = f'{result["origin_month"]} 原期交办至 {result["assignee"]} · {result["reason"]}'
    if row['kind'].startswith('F3_'):
        code = raw.get('source_no') or code
        reason = raw.get('reason') or reason
    if row['kind'] == 'PERIOD_CUTOFF':
        reason = f'收货截账 {result["receipt_day"] or "自然月"} / 发货截账 {result["issue_day"] or "自然月"}；{result["reason"]}'
    original = result.get('source_no') or sources_text
    if original and original != code and original not in reason:
        reason = ' · '.join(filter(None, (reason, original)))
    if row['kind'].startswith('MASTER_'):
        old = raw.get('before') or {}
        if row['kind'] == 'MASTER_LOCATION_BATCH':
            summary = (
                f'{records[0].get("warehouse", "")} · 新增 {len(records)} 个仓位'
                if records
                else '已有仓位，未新增'
            )
        elif old and records and row['kind'] != 'MASTER_UNIT':
            new = records[0]
            changes = []
            for key, label in [('name', '名称'), ('status', '状态'), ('position', '顺序')]:
                if old.get(key) != new.get(key):
                    changes.append(
                        f'{label} {status_labels.get(old.get(key), old.get(key, ""))} → {status_labels.get(new.get(key), new.get(key, ""))}'
                    )
            if any(old.get(k) != new.get(k) for k in ('contact', 'phone')):
                changes.append('更新联系方式')
            reason = ' · '.join(changes) or '更新资料'
    source_meta = {'kind': row['kind'], 'reference': code}
    if row['kind'].startswith('MASTER_'):
        # IDs are existing semi master/location record identities, not guesses
        # from display names. Keep only identity, never contact or raw payload.
        source_meta['master_targets'] = [
            {'id': str(r['id']), 'code': str(r.get('code', ''))} for r in records if r.get('id')
        ]
    if row['kind'] in {'F3_CARRY_DRAFT', 'F3_CARRY_DECISION', 'F3_OPEN_FEE'}:
        source_meta['opening_record_id'] = result.get('id') or raw.get('opening_record_id', '')
        source_meta['opening_source_line'] = result.get('source_line') or raw.get('source_line', '')
        status = {'DRAFT': '待复核', 'POSTED': '已复核承接', 'REJECTED': '已驳回'}.get(
            result.get('status'), '原费用承接'
        )
        note = raw.get('reason')
        if row['kind'] == 'F3_OPEN_FEE' or result.get('kind') == 'FEE':
            from app.services.semi_opening_carry import can_view_fee_evidence, FEE_EVIDENCE_RESTRICTED

            # F3_OPEN_FEE is posted by the reviewer. Its author is the owner
            # of the draft, not the actor on the posting event.
            owner = result or (opening_records or {}).get(source_meta['opening_record_id'], {})
            if not can_view_fee_evidence(owner, viewer_id, permissions):
                note = FEE_EVIDENCE_RESTRICTED
        reason = ' · '.join(filter(None, [status, result.get('cutoff') or row['business_date'], note]))
    if row['kind'] in {'UNFINISHED_OPENING', 'UNFINISHED_VOID'}:
        source_meta['clue_id'] = result.get('evidence_id', '')
        summary = '已作废线索' if row['kind'] == 'UNFINISHED_VOID' else '缺单待核'
        # Voids in historic ledgers have only an evidence reference, not the original kind.
        from app.services.semi_unfinished import can_view_fee, FEE_RESTRICTED

        clue_kind = result.get('kind') or (clue_kinds or {}).get(source_meta['clue_id'])
        if (not clue_kind or clue_kind == 'UNSETTLED_FEE') and not can_view_fee(permissions):
            reason = FEE_RESTRICTED
    if row['kind'] == 'OPENING_IMPORT':
        source_meta['opening_batch_no'] = result.get('batch_no', '')
    if row['kind'].startswith('F3_REVIEW_'):
        review_names = {
            'TASK': '加工方案',
            'TASK_CLOSE': '加工结差',
            'REQUEST_CLOSE': '关闭申请余量',
            'CORRECTION': '冲销',
            'BORROW': '借料',
            'SUPPLEMENT': '补料',
            'REALLOCATE': '投入分摊',
            'REWORK_CLOSE': '返修结案',
            'REWORK_DISPOSAL': '不良报废',
        }
        summary = ' · '.join(
            filter(
                None,
                [
                    review_names.get(raw.get('review_kind')),
                    raw.get('item_name'),
                    {
                        'PENDING': '待审批',
                        'APPROVED': '已批准',
                        'EXECUTED': '已实发',
                        'REJECTED': '已驳回',
                    }.get(raw.get('status')),
                ],
            )
        )
        source_meta['review_id'] = (
            row['id'] if row['kind'] == 'F3_REVIEW_REQUEST' else raw.get('original_id', '')
        )
    if row['kind'] == 'F3_LATE_REVIEW':
        source_meta['late_receipt_id'] = raw['original_id']
        reason = ' · '.join(
            [
                ('待财务' if raw['outcome'] == 'FINANCE_PENDING' else '主管复核完成'),
                raw['evidence'],
                raw['reason'],
            ]
        )
    if row['kind'] == 'F3_PROCESS_GROUP':
        source_meta['group_point_ids'] = [r.get('point_id') for r in raw.get('rows', []) if r.get('point_id')]
    if row['kind'] == 'PERIOD_CHECK_ASSIGN':
        source_meta.update(
            origin_month=result['origin_month'],
            check_id=result['check_id'],
            destination=result.get('destination', ''),
            search=result.get('search', ''),
            refs=result.get('refs', []),
        )
    return {
        **row,
        'read_only': True,
        'data': {
            'source_no': code,
            'item_name': summary,
            'reason': reason,
            'quantity': '',
            'unit': '',
            'source_line': source_meta.get('opening_source_line', ''),
            'original_id': '',
            'task_id': '',
            'business_date': row['business_date'],
            'source_meta': source_meta,
        },
    }


def business_references(row):
    # Search only the actual sources of a posting. Do not follow later links
    # back into unrelated applications against the same physical receipt.
    data = row['data']
    refs = reference_ids(row) | {data.get('release_id'), data.get('before_release_id')}
    if row['kind'] == 'F2_ATTRIBUTION_REQUEST':
        refs.update(item.get('release_id') for item in data.get('allocations', []))
    return refs


def matches(row, terms, entries, document_parts):
    if not terms:
        return True
    remaining = set(terms)
    visited = set()
    pending = [row]
    while pending:
        source = pending.pop()
        if source['id'] in visited:
            continue
        visited.add(source['id'])
        data = source['data']
        # Only the projected fields above are searchable. Do not index raw
        # metadata, private prices, identifiers or the hidden fee evidence.
        values = [data.get(key) for key in SEARCH_FIELDS]
        values.append(source['actor_name'])
        if source['kind'] not in ACTIVITY_META:
            values.append(document_parts.get(source['id']))
        text = ' '.join(voucher_key(value) for value in values if value)
        remaining = {term for term in remaining if term not in text}
        if not remaining:
            return True
        for key in business_references(source):
            related = entries.get(key)
            if (
                related
                and related['kind'] not in ACTIVITY_META
                and related['kind'] not in wh.INTERNAL_RECORDS
            ):
                pending.append(related)
    return False


def page(
    db,
    view,
    kind,
    actor,
    state,
    date_from,
    date_to,
    search,
    number,
    size,
    *,
    focus=False,
    viewer_id=None,
    permissions=None,
):
    wh.ensure_schema(db, 'semi')
    stock, entries = wh.projection(db, 'semi')
    # Use the same historical catalog and receipt lineage as the stock desk.
    # Do not write derived fields into original data or backfill older papers.
    document_parts = {}
    batch_references(stock, entries, document_parts=document_parts)
    from app.services.semi_opening_carry import rows as carry_records

    opening_records = carry_records(entries) if view == 'activity' else {}
    clue_kinds = (
        {
            r['data']['result']['evidence_id']: r['data']['result']['kind']
            for r in entries.values()
            if r['kind'] == 'UNFINISHED_OPENING'
        }
        if view == 'activity'
        else {}
    )
    # Search, focused counts and pagination all operate on the same visible evidence.
    eligible = [
        safe_meta(
            row,
            opening_records=opening_records,
            clue_kinds=clue_kinds,
            viewer_id=viewer_id,
            permissions=permissions,
        )
        if row['kind'] in ACTIVITY_META
        else row
        for row in entries.values()
        if (view == 'activity' and row['kind'] in ACTIVITY_META)
        or (
            row['kind'] not in wh.INTERNAL_RECORDS | META
            and (
                view == 'activity'
                or row['kind'] in MOVEMENTS
                and (row['kind'] == 'OPENING' or not row['data'].get('opening_carry'))
            )
        )
    ]
    terms = normalize('NFKC', search).casefold().split()
    candidates = sorted({row['actor_name'] for row in eligible if row['actor_name']})
    rows = [
        row
        for row in eligible
        if (not kind or row['kind'] == kind)
        and (not actor or row['actor_name'] == actor)
        and (not state or bool(row.get('reversed')) == (state == 'REVERSED'))
        and (not date_from or row['business_date'] >= date_from)
        and (not date_to or row['business_date'] <= date_to)
        and matches(row, terms, entries, document_parts)
    ]
    focus_total = sum(row['kind'] in FOCUS_KINDS for row in rows) if view == 'activity' else 0
    if focus and view == 'activity':
        rows = [row for row in rows if row['kind'] in FOCUS_KINDS]
    rows.sort(key=lambda row: (row['business_date'], row['sequence']), reverse=True)
    start = (number - 1) * size if size is not None else 0
    visible = rows[start : start + size] if size is not None else rows
    # The link can be outside the current page, or a non-movement. Without
    # it the same receipt incorrectly offers a reversal from the month report.
    linked_ids = {
        key for row in visible for key in business_references(row) | {row['data'].get('release_link_id')}
    }
    for row in visible:
        if row['kind'] == 'F2_ATTRIBUTION_DECISION':
            request = entries.get(row['data'].get('original_id'))
            if request:
                linked_ids.update(business_references(request))
    # Include the original application's exact reference for a return on an
    # issued line. This is bounded to the current page, using the same ledger
    # and authorization; no per-row query or guessed paper association.
    for row in visible:
        if row['kind'] == 'RETURN':
            issue = entries.get(row['data'].get('original_id'))
            if issue and issue['kind'] == 'ISSUE' and issue['data'].get('original_id'):
                linked_ids.add(issue['data']['original_id'])
    related = [
        entries[key]
        for key in sorted(k for k in linked_ids if k in entries)
        if entries[key]['kind'] not in wh.INTERNAL_RECORDS | META
    ]
    from app.services.semi_handoffs import annotate_processing, processing_input_followups

    selected = visible + related
    followups = (
        processing_input_followups(entries)
        if any(row['kind'] == 'TASK' and row.get('output_only_closed') for row in selected)
        else set()
    )
    for row in selected:
        if row['id'] in document_parts and row['kind'] not in ACTIVITY_META:
            row['semi_part'] = document_parts[row['id']]
        annotate_processing(row, entries, followups)
    from app.services.semi_period_policy import posting_window

    return {
        'posting_window': posting_window(entries),
        'rows': visible,
        'related': related,
        'focus_total': focus_total,
        'has_historical_quality': view == 'activity' and any(row['kind'] == 'QUALITY' for row in eligible),
        'total': len(rows),
        'actors': candidates,
        'revision': wh.business_revision('semi', entries.values()),
        'page': number,
        'page_size': size,
    }
