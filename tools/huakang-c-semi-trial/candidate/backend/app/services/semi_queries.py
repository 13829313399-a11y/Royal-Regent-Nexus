"""Read one page of semi ledger records with a consistent projected status."""
from app.services import warehouse_operations as wh
from app.services.semi_inventory_ledger import META, COUNT_META, PERIOD_META


MOVEMENTS = {'RECEIPT', 'ISSUE', 'RETURN', 'TRANSFER', 'CORRECTION', 'PROCESS_SEND', 'PROCESS_RETURN',
             'PACK_SEND', 'PACK_RECEIVE', 'DEFECT_RETURN', 'REWORK_SEND', 'REWORK_RETURN',
             'DEFECT_TO_NORMAL', 'DEFECT_SCRAP', 'OPENING', 'STOCKTAKE'}
SEARCH_FIELDS = ('source_no', 'source_line', 'production_no', 'item_code', 'item_name', 'process_state', 'part',
                 'label_code', 'source_department', 'contract_no', 'style_no', 'processor_name', 'counterparty',
                 'lot', 'location', 'reason', 'responsible_person')


ACTIVITY_META = META | {'MASTER_LOCATION','MASTER_LOCATION_BATCH','MASTER_PRODUCT','MASTER_UNIT','MASTER_PROCESS_STATE','MASTER_PARTNER','SEMI_RELEASE_IMPORT'}


def safe_meta(row):
    # Keep the business reference and audit facts, not the archive workbook,
    # raw imported rows, contact data, or hidden internal payload.
    raw=row['data'];result=raw.get('result') or {}
    records=raw.get('records') or ([raw['location_record']] if raw.get('location_record') else [])
    code=result.get('count_no') or result.get('month') or result.get('batch_no') or result.get('source_no') or result.get('evidence_id') or '、'.join(str(r.get('code','')) for r in records)
    status_labels={'ACTIVE':'启用','INACTIVE':'停用','DISABLED':'停用','HOLD':'暂停','REJECTED':'不合格'}
    summary='、'.join(f"{r.get('code','')} {r.get('name') or r.get('warehouse','')} {status_labels.get(r.get('status',''),r.get('status',''))}" for r in records)
    sources = sorted({str(line.get('source_no') or '') for line in result.get('rows',[]) if isinstance(line,dict) and line.get('source_no')})
    sources_text='、'.join(sources[:20]) + (' 等' if len(sources)>20 else '')
    reason=raw.get('reason') or result.get('note') or summary
    if result.get('source_no') or sources_text: reason=' · '.join(filter(None,(reason,result.get('source_no') or sources_text)))
    return {**row,'read_only':True,'data':{'source_no':code,'item_name':summary,'reason':reason,'quantity':'','unit':'','source_line':'',
                'original_id':'','task_id':'','business_date':row['business_date'],'source_meta':{'kind':row['kind'],'reference':code}}}


def matches(row, term, entries):
    if not term:return True
    visited=set()
    def text(source):
        if source['id'] in visited:return []
        visited.add(source['id']);data=source['data']
        values=[str(data.get(key) or '') for key in SEARCH_FIELDS]+[source['actor_name']]
        from app.services.semi_handoffs import reference_ids
        for key in reference_ids(source) | {data.get('release_id')}:
            related=entries.get(key)
            if related and related['kind'] not in ACTIVITY_META:values.extend(text(related))
        return values
    return term in ' '.join(text(row)).casefold()


def page(db, view, kind, actor, state, date_from, date_to, search, number, size):
    wh.ensure_schema(db, 'semi')
    _, entries = wh.projection(db, 'semi')
    eligible = [safe_meta(row) if row['kind'] in ACTIVITY_META else row for row in entries.values()
                if (view == 'activity' and row['kind'] in ACTIVITY_META)
                or (row['kind'] not in wh.INTERNAL_RECORDS | META and (view == 'activity' or row['kind'] in MOVEMENTS))]
    term = search.strip().casefold()
    candidates = sorted({row['actor_name'] for row in eligible if row['actor_name']})
    rows = [row for row in eligible
            if (not kind or row['kind'] == kind)
            and (not actor or row['actor_name'] == actor)
            and (not state or bool(row.get('reversed')) == (state == 'REVERSED'))
            and (not date_from or row['business_date'] >= date_from)
            and (not date_to or row['business_date'] <= date_to)
            and matches(row, term, entries)]
    rows.sort(key=lambda row: (row['business_date'], row['sequence']), reverse=True)
    start = (number - 1) * size if size is not None else 0
    visible = rows[start:start + size] if size is not None else rows
    from app.services.semi_handoffs import reference_ids
    linked_ids = {key for row in visible for key in reference_ids(row) | {row['data'].get('release_id')}}
    related = [entries[key] for key in sorted(k for k in linked_ids if k in entries)
               if entries[key]['kind'] not in wh.INTERNAL_RECORDS | META]
    from app.services.semi_handoffs import annotate_processing
    for row in visible + related:
        annotate_processing(row, entries)
    return {'rows': visible, 'related': related, 'total': len(rows), 'actors': candidates,
            'revision': wh.business_revision('semi', entries.values()), 'page': number, 'page_size': size}
