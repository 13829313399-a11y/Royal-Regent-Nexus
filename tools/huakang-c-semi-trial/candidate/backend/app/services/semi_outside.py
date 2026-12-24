"""External processing uses the actual semi warehouse ledger, not a second stock system."""
from collections import defaultdict
from decimal import Decimal
from fastapi import HTTPException
from app.services import warehouse_operations as wh

ZERO=Decimal(0)


def is_external(task):
    return task.get('data',{}).get('task_origin')=='EXTERNAL'


def input_key(row):
    return (row.get('item_code',''),row.get('process_state',''),row.get('unit',''))


def task_for(entries,id):
    task=wh.original_for(entries,id,{'TASK'})
    if not is_external(task):raise HTTPException(422,'请选择有明确外发原单的加工任务')
    if task.get('closed'):raise HTTPException(409,'外发任务已结案，请先恢复追收')
    return task


def same_paper(row,data):
    source=row['data']
    return bool(data.get('source_no') and source.get('source_no')==data['source_no'] and
                (not data.get('source_line') or not source.get('source_line') or source['source_line']==data['source_line']))


def party_identity(value, rows, snapshot=None):
    norm=lambda raw:str(raw or '').strip().casefold()
    if snapshot and snapshot.get('id'):
        return {snapshot['id']}, {norm(snapshot.get('code')),norm(snapshot.get('name')),norm(value)}-{''}
    text=norm(value)
    by_code=[r for r in rows if norm(r['code'])==text]
    found=by_code or [r for r in rows if norm(r['name'])==text]
    return {r['id'] for r in found}, {text,*[norm(r['code']) for r in found],*[norm(r['name']) for r in found]}-{''}


def same_party(row,party,entries,party_rows,snapshot):
    source=row['data']
    parent=entries.get(source.get('task_id'),{}) if row['kind'] in {'PROCESS_ARRIVAL','PROCESS_RETURN'} else {}
    prior=(parent.get('data') or {}).get('processor_snapshot') or source.get('processor_snapshot')
    first,first_names=party_identity(source.get('counterparty'),party_rows,prior)
    second,second_names=party_identity(party,party_rows,snapshot)
    if first and second:return bool(first&second)
    return not (first_names and second_names and not first_names&second_names)


def paper_conflicts(entries,entry,*,kinds,party,party_rows,task_id=None,snapshot=None):
    from app.services.semi_handoffs import reversal_events
    result=[]
    for row in entries.values():
        if row['kind'] not in kinds or not same_paper(row,entry['data']) or not same_party(row,party,entries,party_rows,snapshot):
            continue
        if row['kind']=='PROCESS_RETURN' and not row['data'].get('arrival_id'):
            continue
        # Same processing task (even another arrival) or ordinary receiving path.
        revs=reversal_events(entries,row)
        if row.get('reversed') and row['business_date']<=entry['business_date'] and revs and all(r['business_date']<=entry['business_date'] for r in revs):
            continue
        result.extend([row,*[rev for rev in revs if rev['business_date']>entry['business_date']]])
    return result


def validate_new(db,warehouse,entries,stock,entry):
    """New writes only; old tasks remain unclassified and old postings replay."""
    kind,data=entry['kind'],entry['data']
    flags=any(data.get(k) for k in ('task_origin','semi_processor_id','planned_inputs','arrival_id','processing_allocations'))
    if warehouse!='semi':
        if flags or kind=='PROCESS_ARRIVAL':raise HTTPException(422,'外发原单只适用于半成品仓')
        return
    allowed={'TASK':{'task_origin','semi_processor_id','planned_inputs'},'PROCESS_RETURN':{'arrival_id','processing_allocations'}}
    if any(data.get(k) for k in {'task_origin','semi_processor_id','planned_inputs','arrival_id','processing_allocations'}-allowed.get(kind,set())):
        raise HTTPException(422,'本业务不接受该外发原单字段')
    from app.services.semi_master import catalog
    party_rows=[r for r in catalog(db) if r['kind']=='PARTNER'] if kind in {'TASK','RECEIPT','PROCESS_ARRIVAL','PROCESS_RETURN'} else []
    if kind=='TASK':
        if data.get('task_origin')=='EXTERNAL':
            wh.required(data,'source_no','source_line','source_version','semi_processor_id','release_id','purpose')
            if not data.get('due_date'):raise HTTPException(422,'外发原单须填预计回期')
            if data['due_date'] < entry['business_date']:raise HTTPException(422,'交期不能早于原单日期')
            party=next((r for r in party_rows if r['id']==data['semi_processor_id'] and r['kind']=='PARTNER' and r['status']=='ACTIVE' and r.get('partner_type')=='EXTERNAL_PROCESSOR'),None)
            if not party:raise HTTPException(422,'请选择已启用的外发加工方资料')
            if data.get('counterparty') and data['counterparty']!=party['name']:raise HTTPException(422,'加工方与原单身份不符')
            data['counterparty']=party['name']
            if not data.get('planned_inputs'):raise HTTPException(422,'外发原单须列明计划投入')
            keys=set()
            for line in data['planned_inputs']:
                k=input_key(line)
                if k in keys:raise HTTPException(422,'相同料号、状态和单位的原料明细请合为一行')
                keys.add(k);line['quantity']=wh.text(wh.quantity(line['quantity'],'计划投入'))
            data['processor_snapshot']={'id':party['id'],'code':party['code'],'name':party['name']}
        else:
            if data.get('planned_inputs'):raise HTTPException(422,'内部任务无外发计划投入资料')
            parties=[r for r in party_rows if r['status']=='ACTIVE']
            if data.get('semi_processor_id'):
                party=next((r for r in parties if r['id']==data['semi_processor_id'] and r.get('partner_type')=='INTERNAL_WORKSHOP'),None)
                if not party or data.get('counterparty') not in ('',party['name']):raise HTTPException(422,'内部任务须选择有效内部加工方身份')
                data['counterparty']=party['name'];data['processor_snapshot']={'id':party['id'],'code':party['code'],'name':party['name']}
            else:
                known_ids,_=party_identity(data.get('counterparty'),party_rows)
                known=[r for r in party_rows if r['id'] in known_ids]
                if any(r.get('partner_type')=='EXTERNAL_PROCESSOR' for r in known):
                    raise HTTPException(422,'同名加工方含外发身份，须选择明确身份，外发须办理外发原单')
                if data.get('task_origin')=='INTERNAL':
                    raise HTTPException(422,'内部任务须选择有效内部加工方身份')
    elif kind=='PROCESS_SEND':
        task=entries.get(data.get('task_id'),{})
        if is_external(task):
            batch=wh.batch_for(stock,data['batch_id'])
            key=input_key(batch)
            limit=next((wh.decimal(l['quantity']) for l in task['data']['planned_inputs'] if input_key(l)==key),None)
            if limit is None:raise HTTPException(422,'该批原料、工序或单位不在外发原单计划中')
            from app.services.semi_handoffs import reversal_events,active_at,dependency_conflict
            sends=[row for row in entries.values() if row['kind']=='PROCESS_SEND' and row['data'].get('task_id')==task['id'] and input_key(row['data'])==key]
            days={entry['business_date'],*(r['business_date'] for r in sends if r['business_date']>=entry['business_date']),
                  *(rev['business_date'] for r in sends for rev in reversal_events(entries,r) if rev['business_date']>=entry['business_date'])}
            amount=wh.quantity(data['quantity'],'本次发出')
            for day in sorted(days):
                active=[r for r in sends if active_at(entries,r,day)]
                if sum((wh.decimal(r['data']['quantity']) for r in active),ZERO)+amount>limit:
                    if active:dependency_conflict(f'{day}累计实际发出将超过原单计划投入，请核对',active,entries)
                    raise HTTPException(409,'累计实际发出超过原单计划投入，请核对')
    elif kind=='PROCESS_ARRIVAL':
        task=task_for(entries,data['task_id']);wh.required(data,'source_no','source_line')
        from app.services.semi_handoffs import require_no_future_related,dependent_history,dependency_conflict
        require_no_future_related(dependent_history(entries,task),entry['business_date'],'到厂登记日期早于已办交接或冲销',entries)
        sends=[r for r in entries.values() if r['kind']=='PROCESS_SEND' and not r.get('reversed') and r['data'].get('task_id')==task['id']]
        if not sends:raise HTTPException(409,'原单尚未实际发料，不得登记送达')
        arrivals=[r for r in entries.values() if r['kind']=='PROCESS_ARRIVAL' and not r.get('reversed') and r['data'].get('task_id')==task['id']]
        duplicate=paper_conflicts(entries,entry,kinds={'PROCESS_ARRIVAL','RECEIPT'},party=task['data']['counterparty'],party_rows=party_rows,task_id=task['id'],snapshot=task['data'].get('processor_snapshot'))
        if duplicate:dependency_conflict('该到厂送达凭证已登记，请查原单',duplicate,entries)
        total=sum((wh.decimal(r['data']['quantity']) for r in arrivals),ZERO)
        if total+wh.quantity(data['quantity'],'到厂数量')>wh.decimal(task['data']['quantity']):raise HTTPException(409,'到厂累计数量超过外发计划产出，请核对原单')
    elif kind=='PROCESS_RETURN':
        send=entries.get(data.get('original_id'),{})
        task=entries.get(send.get('data',{}).get('task_id') or data.get('task_id'),{})
        if is_external(task):
            if str(data.get('consumed_quantity') or '').strip():
                raise HTTPException(422,'外发点收只接受各原发分摊核销量，不接受单头核销量')
            if not data.get('arrival_id') or not data.get('processing_allocations'):
                raise HTTPException(422,'外发须沿原到厂凭证点收并填写各原发核销量，不能另作普通回货')
            arrival=wh.original_for(entries,data['arrival_id'],{'PROCESS_ARRIVAL'})
            if arrival['data']['task_id']!=task['id']:raise HTTPException(422,'到厂凭证与外发任务不符')
            wh.required(data,'source_no','source_line')
            from app.services.semi_handoffs import require_no_future_related,dependent_history,dependency_conflict
            require_no_future_related(dependent_history(entries,task),entry['business_date'],'点收日期早于后续业务或冲销',entries)
            used=paper_conflicts(entries,entry,kinds={'PROCESS_RETURN','RECEIPT'},party=task['data']['counterparty'],party_rows=party_rows,task_id=task['id'],snapshot=task['data'].get('processor_snapshot'))
            if used:dependency_conflict('该到厂点收凭证行已办理',used,entries)
        elif data.get('arrival_id') or data.get('processing_allocations'):
            raise HTTPException(422,'只有外发原单可使用到厂点收及多发分摊')
    elif kind=='RECEIPT':
        # A known external delivery/point voucher must never be registered
        # again through ordinary first receiving.
        from app.services.semi_handoffs import dependency_conflict
        duplicates=paper_conflicts(entries,entry,kinds={'PROCESS_ARRIVAL','PROCESS_RETURN'},party=data.get('counterparty',''),party_rows=party_rows)
        if duplicates:dependency_conflict('该外发凭证已在委外点收路径登记，不得重复首收入库',duplicates,entries)
    elif kind=='CORRECTION':
        from app.services.semi_handoffs import dependency_conflict,reversal_events
        target=entries.get(data.get('original_id'),{})
        if target.get('kind')=='PROCESS_ARRIVAL' or (target.get('kind')=='PROCESS_RETURN' and target['data'].get('arrival_id')):
            from app.services.semi_handoffs import related_on_or_before
            wh.required(data,'reason')
            related_on_or_before(entry,target)
        if target.get('kind')=='PROCESS_SEND':
            task=entries.get(target['data'].get('task_id'),{})
            if is_external(task):
                other_sends=[r for r in entries.values() if r['kind']=='PROCESS_SEND' and r['id']!=target['id'] and not r.get('reversed') and r['data'].get('task_id')==task['id'] and r['business_date']<=entry['business_date']]
                if not other_sends:
                    pending=[r for r in entries.values() if r['kind']=='PROCESS_ARRIVAL' and r['data'].get('task_id')==task['id'] and (not r.get('reversed') or any(v['business_date']>entry['business_date'] for v in reversal_events(entries,r)))]
                    if pending:dependency_conflict('原发出支撑到厂凭证，请先处理到厂及点收',pending,entries)
        if target.get('kind')=='PROCESS_RETURN' and target['data'].get('arrival_id'):
            send_ids={l['send_id'] for l in target['data']['processing_allocations'] if wh.decimal(l['consumed_quantity'])>0}
            conflicts=[]
            for r in entries.values():
                if r['kind']!='PROCESS_RETURN' or r['sequence']<=target['sequence']:continue
                reversals=[v for v in reversal_events(entries,r) if v['business_date']>entry['business_date']]
                if r.get('reversed') and not reversals:continue
                if any(line['send_id'] in send_ids and wh.decimal(line['consumed_quantity'])==0 and wh.decimal(line['output_quantity'])>0 for line in r['data'].get('processing_allocations',[])):
                    conflicts.extend([r,*reversals])
            if conflicts:dependency_conflict('原核销量有后续零耗点收依赖，请先处理原补回凭证',conflicts,entries)
    elif flags:raise HTTPException(422,'本业务不接受外发原单字段')


def arrive(stock,entries,entry):
    data=entry['data'];task=task_for(entries,data['task_id'])
    wh.describe_item(data,task['data']);data['counterparty']=task['data']['counterparty']
    data['quantity']=wh.text(wh.quantity(data['quantity'],'到厂数量'))
    entry['received_quantity']='0'
    if task['data'].get('release_id'):data['release_id']=task['data']['release_id']


def point(stock,entries,entry,amount):
    from app.services import semi_handoffs as h
    data=entry['data'];arrival=wh.original_for(entries,data['arrival_id'],{'PROCESS_ARRIVAL'})
    task=task_for(entries,arrival['data']['task_id'])
    h.related_on_or_before(entry,arrival)
    if amount>h.balance(arrival,'received_quantity'):raise HTTPException(409,'本次点收超过到厂待点量')
    if amount>h.balance(task,'received_quantity'):raise HTTPException(409,'本次点收超过外发计划尚欠产出')
    allocations=data['processing_allocations'];seen=set();sum_output=ZERO
    for line in allocations:
        send=wh.original_for(entries,line['send_id'],{'PROCESS_SEND'})
        if line['send_id'] in seen or send['data']['task_id']!=task['id']:raise HTTPException(422,'原发重复或与外发任务不符')
        seen.add(send['id']);h.related_on_or_before(entry,send)
        consumed=wh.quantity(line['consumed_quantity'],'本发核销量',allow_zero=True)
        output=wh.quantity(line['output_quantity'],'产出分配量',allow_zero=True)
        if not consumed and not output:raise HTTPException(422,'空分配行请移除')
        if consumed>h.balance(send,'consumed_quantity','raw_returned_quantity'):raise HTTPException(409,'本次核销量超过该笔发出未核销数量')
        if not consumed and output and (h.balance(send,'consumed_quantity','raw_returned_quantity')>0 or wh.decimal(send.get('consumed_quantity','0'))<=0):raise HTTPException(409,'该笔原发无有效耗用核清依据，不能零耗补回')
        line.update(consumed_quantity=wh.text(consumed),output_quantity=wh.text(output),unit=send['data']['unit'],item_code=send['data']['item_code'],source_no=send['data'].get('source_no',''),source_line=send['data'].get('source_line',''))
        sum_output+=output
    if sum_output!=amount:raise HTTPException(422,'各原发分配产出量合计必须等于本次实际点收量')
    for line in allocations:
        send=entries[line['send_id']]
        h.adjust(send,'consumed_quantity',wh.decimal(line['consumed_quantity']))
        h.adjust(send,'returned_quantity',wh.decimal(line['output_quantity']))
    h.adjust(arrival,'received_quantity',amount);h.adjust(task,'received_quantity',amount)
    output={**task['data'],**{k:data.get(k,'') for k in ('location','lot','roll_no','source_no','location_id','location_snapshot')}}
    wh.new_batch(stock,entry,output,amount)
    wh.describe_item(data,stock[entry['id']]);data['counterparty']=task['data']['counterparty'];data['task_id']=task['id']
    # Keep first original link for compatibility, with complete allocations alongside it.
    data['original_id']=allocations[0]['send_id'];data['arrival_source_no']=arrival['data']['source_no'];data['arrival_source_line']=arrival['data']['source_line']


def reverse_point(stock,entries,entry,target):
    from app.services import semi_handoffs as h
    source=target['data'];data=entry['data'];arrival=entries[source['arrival_id']];task=task_for(entries,arrival['data']['task_id'])
    h.related_on_or_before(entry,target);h.validate_correction(entries,entry,target)
    amount=wh.decimal(source['quantity']);batch=stock[target['id']]
    if wh.decimal(batch['quantity'])!=amount:raise HTTPException(409,'原点收批量已变化，须先处理下游单据')
    for line in source['processing_allocations']:
        send=entries[line['send_id']];h.adjust(send,'consumed_quantity',-wh.decimal(line['consumed_quantity']));h.adjust(send,'returned_quantity',-wh.decimal(line['output_quantity']))
    h.adjust(arrival,'received_quantity',-amount);h.adjust(task,'received_quantity',-amount)
    batch.update(quantity='0',inbound_quantity='0');wh.describe_item(data,source);data.update(quantity=source['quantity'],counterparty=source['counterparty'],reversed_kind='PROCESS_RETURN');target['reversed']=True
