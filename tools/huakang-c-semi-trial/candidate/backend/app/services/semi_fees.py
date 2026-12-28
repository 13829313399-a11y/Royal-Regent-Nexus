"""Semi-finished fee evidence in the existing append-only warehouse event store.
No quantity movement, payment or implicit minimum/loss/approval policy is created.
"""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import uuid4, uuid5, NAMESPACE_URL
from fastapi import HTTPException
from sqlalchemy import select
from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.services import warehouse_operations as wh
from app.services.semi_inventory_ledger import locked_months, prevent_locked
from app.services.semi_master import catalog

KINDS={'SEMI_FEE_QUOTE','SEMI_FEE_SNAPSHOT','SEMI_FEE_PRICE','SEMI_FEE_CONFIRM','SEMI_FEE_UNCONFIRM','SEMI_FEE_DEDUCTION','SEMI_FEE_VOID_DEDUCTION','SEMI_FEE_FREE_REWORK'}
FEE_ACTIONS={'QUOTE','PRICE','CONFIRM','UNCONFIRM','DEDUCTION','VOID_DEDUCTION','FREE_REWORK'}
ZERO=Decimal('0')
def cash(v, *, rate=False, free=False):
    try:
        d=Decimal(str(v))
        if not d.is_finite() or d<0 or d>Decimal('1000000000') or d.as_tuple().exponent < (-6 if rate else -2) or (d==ZERO and not free) or (d!=ZERO and free):
            raise ValueError
    except (ValueError,InvalidOperation):
        raise HTTPException(422,'请填写准确人民币金额或明确选择免费；空价与零价不同') from None
    return format(d,'f')

def result(e): return e['data']['result']
def active_fee_rows(entries):
    return [row for row in entries.values() if row['kind'] in KINDS]
def key(data):
    return tuple(data.get(field,'') for field in ('processor_id','item_code','process_state','unit','purpose'))

def append(db, actor, kind, day, request_id, signature, data, *, identifier=None):
    now=business_now().isoformat()
    row=WarehouseOperation(id=identifier or 'SF-'+uuid4().hex[:20],factory_id=wh.FACTORY,warehouse='semi',
        sequence=wh.ledger_sequence(db,'semi')+1,request_id=str(request_id),request_hash=signature,kind=kind,
        business_date=day,payload_json=wh.dump({'result':data}),actor_id=actor.id,actor_name=actor.display_name,occurred_at=now)
    db.add(row);db.flush()
    return wh.entry_data(row)

def freeze_task(db,actor,entry):
    """Called in the same transaction as a newly created external task."""
    data=entry['data']
    if entry['kind']!='TASK' or data.get('task_origin')!='EXTERNAL':return
    evidence={'processor_id':data['processor_snapshot']['id'],'item_code':data['item_code'],'process_state':data['process_state'],
        'unit':data['unit'],'purpose':data['purpose']}
    quotes=[wh.entry_data(row) for row in db.scalars(select(WarehouseOperation).where(
        WarehouseOperation.factory_id==wh.FACTORY,WarehouseOperation.warehouse=='semi',WarehouseOperation.kind=='SEMI_FEE_QUOTE',
        WarehouseOperation.business_date<=entry['business_date']).order_by(WarehouseOperation.business_date,WarehouseOperation.sequence))]
    quote=next((q for q in reversed(quotes) if key(result(q))==key(evidence)),None)
    frozen={**evidence,'fee_task_id':entry['id'],'quote_id':quote['id'] if quote else '',
        'pricing_basis':'ACTUAL_POINT_RECEIPT','rate':result(quote)['amount'] if quote else None,'free':result(quote)['free'] if quote else False,'reason':result(quote)['reason'] if quote else '开单时无适用报价：待核价'}
    append(db,actor,'SEMI_FEE_SNAPSHOT',entry['business_date'],uuid5(NAMESPACE_URL,'semi-fee-snapshot:'+entry['id']),wh.digest(frozen),frozen)

def projected(entries):
    fee=active_fee_rows(entries)
    snaps={result(e)['fee_task_id']:result(e) for e in fee if e['kind']=='SEMI_FEE_SNAPSHOT'}
    prices={result(e)['target_id']:result(e) for e in fee if e['kind'] in ('SEMI_FEE_PRICE','SEMI_FEE_FREE_REWORK')}
    confirmed={}
    void={}
    for e in fee:
        if e['kind']=='SEMI_FEE_CONFIRM':confirmed[result(e)['target_id']]=e
        elif e['kind']=='SEMI_FEE_UNCONFIRM':confirmed.pop(result(e)['target_id'],None)
        elif e['kind']=='SEMI_FEE_VOID_DEDUCTION':void[result(e)['target_id']]=e
    corrections={e['data'].get('original_id'):e for e in entries.values() if e['kind']=='CORRECTION'}
    lines=[]
    for e in entries.values():
        d=e['data']
        original=entries.get(d.get('original_id'),{})
        is_rework=e['kind']=='REWORK_RETURN' and original['kind']=='REWORK_SEND' if original else False
        if is_rework:
            root=entries.get(original['data'].get('rework_root_id'),{})
            if root.get('kind')!='PROCESS_RETURN' or not root['data'].get('arrival_id'):continue
            original_point=entries.get(root['data'].get('original_id'),{})
            task=entries.get(root['data'].get('task_id') or original_point.get('data',{}).get('task_id'),{})
        elif e['kind']=='PROCESS_RETURN' and d.get('arrival_id'):
            task=entries.get(d.get('task_id') or original.get('data',{}).get('task_id'),{})
        else:continue
        if task.get('data',{}).get('task_origin')!='EXTERNAL':continue
        t=task['data']
        snap=snaps.get(task['id'],{})
        price=prices.get(e['id'],{})
        rate=price.get('amount') if is_rework else price.get('amount',snap.get('rate'))
        q=Decimal(d['quantity'])
        amount=None if rate is None else format((q*Decimal(rate)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP),'f')
        tiny_rounding=rate is not None and Decimal(rate)>0 and amount=='0.00'
        if tiny_rounding:amount=None
        row=dict(id=e['id'],task_id=task['id'],task_no=t.get('source_no',''),processor_id=t.get('processor_snapshot',{}).get('id',''),
          processor=t.get('counterparty',''),source_no=d.get('source_no',''),source_line=d.get('source_line',''),item_code=t.get('item_code',''),
          item_name=t.get('item_name',''),unit=t.get('unit',''),quantity=format(q,'f'),business_date=e['business_date'],kind='REWORK' if is_rework else 'NORMAL',
          pricing_basis='明示免费返修' if is_rework and price else '返修费用待核，不重复计原加工费' if is_rework else '按实际点收（待检不等于合格）',
          quality_status=d.get('quality_status','PENDING_INSPECTION'),
          rate=rate,amount=amount,free=price.get('free',False) if is_rework else price.get('free',snap.get('free',False)),quote_id='' if is_rework else snap.get('quote_id',''),price_basis=('正单价计算低于一分，金额口径待核，非免费' if tiny_rounding else price.get('reason','返修费用待核，须明确免费依据' if is_rework else snap.get('reason','历史原单无价格快照'))),
          price_date=price.get('business_date',e['business_date']),confirmed=e['id'] in confirmed,reversed=bool(e.get('reversed')))
        lines.append(row)
        # Keep both original and explicit reverse row. No "net zero" disappearance.
        if e['id'] in corrections:
            rev=corrections[e['id']]
            lines.append({**row,'id':rev['id'],'kind':'REVERSAL','business_date':rev['business_date'],'source_no':rev['data'].get('source_no') or row['source_no'],
               'quantity':format((-q) or ZERO,'f'),'amount':None if amount is None else format((-Decimal(amount)) or Decimal('0.00'),'f'),'confirmed':False,'reversed':False,'original_id':e['id']})
    for e in fee:
        if e['kind']!='SEMI_FEE_DEDUCTION':continue
        d=result(e);task=entries.get(d['fee_task_id'],{});t=task.get('data',{})
        lines.append(dict(id=e['id'],task_id=task.get('id',''),task_no=t.get('source_no',''),processor_id=t.get('processor_snapshot',{}).get('id',''),
          processor=t.get('counterparty',''),source_no=d['source_no'],source_line='',item_code=t.get('item_code',''),item_name=t.get('item_name',''),unit=t.get('unit',''),
          quantity='0',business_date=e['business_date'],kind='DEDUCTION',pricing_basis='独立赔偿凭证',quality_status='',rate=None,amount=format(-Decimal(d['amount']),'f'),free=False,quote_id='',
          price_basis=d['reason'],price_date=e['business_date'],confirmed=e['id'] in confirmed,reversed=e['id'] in void))
        if e['id'] in void:
            rev=void[e['id']]
            lines.append({**lines[-1],'id':rev['id'],'kind':'DEDUCTION_REVERSAL','business_date':rev['business_date'],
               'amount':d['amount'],'price_basis':result(rev)['reason'],'confirmed':False,'reversed':False,'original_id':e['id']})
    return lines

def guard_quantity_correction(entries, entry):
    if entry['kind']!='CORRECTION':return
    target=entry['data'].get('original_id')
    if not target:return
    # Posting after an unconfirmation must not backdate a quantity reversal before
    # any related price/confirm/unconfirm/void document. Keep prior business dates.
    rows=projected(entries)
    related={target} | {r['id'] for r in rows if r['task_id']==target}
    latest=max((e['business_date'] for e in active_fee_rows(entries)
                if result(e).get('target_id') in related or result(e).get('fee_task_id')==target), default='')
    if latest and entry['business_date']<latest:
        raise HTTPException(409,'数量冲销日期早于关联费用核价、确认、撤销或作废日期，请按实际顺序办理')
    for row in rows:
        if row['task_id']==target and row['kind']=='DEDUCTION' and not row['reversed']:
            raise HTTPException(409,'委外原单存在未作废的赔偿费用，请先核对原费用凭证')
        if row['id']==target and row['confirmed']:
            raise HTTPException(409,'该实际点收已确认加工应付，请先由有权人员撤销确认，再沿原单冲销')

def summarize(lines):
    pending=sum(1 for r in lines if r['amount'] is None and not r['reversed'] and r['kind'] in ('NORMAL','REWORK'))
    total=sum((Decimal(r['amount']) for r in lines if r['amount'] is not None),ZERO)
    payable=sum((Decimal(r['amount']) for r in lines if r['amount'] is not None and r['confirmed'] and not r['reversed']),ZERO)
    processing=sum((Decimal(r['amount']) for r in lines if r['amount'] is not None and r['kind'] not in ('DEDUCTION','DEDUCTION_REVERSAL')),ZERO)
    deductions=sum((Decimal(r['amount']) for r in lines if r['amount'] is not None and r['kind'] in ('DEDUCTION','DEDUCTION_REVERSAL')),ZERO)
    return dict(pending_count=pending,known_signed_amount=format(total,'f'),confirmed_payable=format(payable,'f'),
        processing_amount=format(processing,'f'),deduction_amount=format(deductions,'f'))

def select_rows(lines,processor_id='',date_from='',date_to='',task_id=''):
    try:
        if date_from:date.fromisoformat(date_from)
        if date_to:date.fromisoformat(date_to)
        if date_from and date_to and date_from>date_to:raise ValueError
    except ValueError:raise HTTPException(422,'请选择有效且顺序正确的费用日期范围') from None
    return [r for r in lines if (not task_id or r['task_id']==task_id) and (not processor_id or r['processor_id']==processor_id)
      and (not date_from or r['business_date']>=date_from) and (not date_to or r['business_date']<=date_to)]

def status_label(line):
    if line['kind'] in ('REVERSAL','DEDUCTION_REVERSAL'):
        return '已冲销反向（原未核价，不计费）' if line['amount'] is None else '已冲销反向' if line['kind']=='REVERSAL' else '已作废反向'
    if line['reversed']:return '原单已冲销（不计待核）' if line['amount'] is None else '原单已冲销 / 作废'
    if line['amount'] is None:return '待核价'
    if line['confirmed']:return '已确认应付（未付款）'
    return '待确认'

FEE_KIND_LABELS={'NORMAL':'实际点收加工费','REWORK':'返修费用','REVERSAL':'原点收/返修冲销','DEDUCTION':'赔偿扣款','DEDUCTION_REVERSAL':'赔偿作废反向'}
def workbook(report):
    from io import BytesIO
    from openpyxl import Workbook
    wb=Workbook();ws=wb.active;ws.title='加工费用明细'
    ws.append(['业务日','委外单','加工方','原凭证','行号','费用项目','产出编码','原单位','实际量','人民币单价','人民币金额','状态','价格依据','核价日期','计费依据','点收时质检状态'])
    for line in report['rows']:
        values=[line['business_date'],line['task_no'],line['processor'],line['source_no'],line['source_line'],FEE_KIND_LABELS.get(line['kind'],line['kind']),line['item_code'],line['unit'],
            Decimal(line['quantity']),None if line['rate'] is None else Decimal(line['rate']),None if line['amount'] is None else Decimal(line['amount']),
            status_label(line),line['price_basis'],line['price_date'],line.get('pricing_basis','历史依据未记录'),{'PENDING_INSPECTION':'待检（非合格）','QUALIFIED':'合格','HOLD':'暂停','REJECTED':'不合格'}.get(line.get('quality_status'),line.get('quality_status',''))]
        ws.append(values)
        for cell in ws[ws.max_row]:
            if isinstance(cell.value,str):cell.data_type='s'
    ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
    meta=wb.create_sheet('核对依据')
    meta.append(['版本',report.get('archive_version') or '实时核对'])
    meta.append(['月份',report.get('month') or '自选范围'])
    meta.append(['已计价净额',Decimal(report['known_signed_amount'])])
    meta.append(['待核价笔数',report['pending_count']])
    meta.append(['已确认应付',Decimal(report['confirmed_payable'])])
    meta.append(['加工费净额',Decimal(report.get('processing_amount','0'))])
    meta.append(['赔偿扣款净额',Decimal(report.get('deduction_amount','0'))])
    meta.append(['说明','金额独立于数量账，未核价不按零计，不是付款凭证'])
    f=BytesIO();wb.save(f);return f.getvalue()

def freeze_archive(entries,month,archive_id,revision):
    from base64 import b64encode
    lines=[r for r in projected(entries) if r['business_date'].startswith(month)]
    report={'revision':revision,'archive_version':archive_id,'month':month,'archive_status':'ARCHIVED','rows':lines,**summarize(lines)}
    return {'report':report,'xlsx':b64encode(workbook(report)).decode('ascii')}

def signed_view(db,month,archive_version=None,processor_id=''):
    from base64 import b64decode
    from app.services import semi_closing
    semi_closing.bounds(month)
    view=semi_closing.archive_snapshot(db);active=semi_closing.latest_lock(view,month)
    if archive_version:
        event=next((e for e in view.entries.values() if e['kind']=='PERIOD_LOCK' and result(e).get('month')==month and (e['data'].get('archive') or {}).get('archive_version')==archive_version),None)
        if not event:raise HTTPException(404,'找不到指定月份的费用签版')
    else:event=active
    if not event:return None,None
    frozen=(event['data'].get('archive') or {}).get('semi_fees')
    if not frozen:
        return {'archive_status':'LEGACY_NO_SNAPSHOT','archive_version':archive_version or result(event).get('archive_version',''),'month':month,
             'revision':event['sequence'],'rows':[],'quotes':[],'tasks':[],'events':[],**summarize([])},None
    report={**frozen['report'],'archive_current':bool(active and active['id']==event['id']),'quotes':[],'tasks':[],'events':[]}
    if processor_id:
        lines=select_rows(report['rows'],processor_id)
        return {**report,'rows':lines,**summarize(lines)},None
    return report,b64decode(frozen['xlsx'])

def view(db, *, processor_id='', date_from='', date_to='',task_id=''):
    _,entries=wh.projection(db,'semi')
    lines=select_rows(projected(entries),processor_id,date_from,date_to,task_id)
    events=active_fee_rows(entries)
    return {'revision':wh.ledger_sequence(db,'semi'),'rows':lines,**summarize(lines),
      'quotes':[{**result(e),'id':e['id'],'effective_date':e['business_date']} for e in events if e['kind']=='SEMI_FEE_QUOTE'],
      'tasks':[{'id':e['id'],'source_no':e['data'].get('source_no',''),'processor':e['data'].get('counterparty',''),'item_code':e['data'].get('item_code',''),
          'unit':e['data'].get('unit',''),'reversed':bool(e.get('reversed'))} for e in entries.values() if e['kind']=='TASK' and e['data'].get('task_origin')=='EXTERNAL'],
      'events':[{'kind':e['kind'],'id':e['id'],'business_date':e['business_date'],'actor_name':e['actor_name'],'occurred_at':e['occurred_at'],
                 'evidence':result(e)} for e in events if e['kind']!='SEMI_FEE_SNAPSHOT']}

def command(db,actor,p):
    kind='SEMI_FEE_'+p.action
    sig=wh.digest([kind,actor.id,p.model_dump(mode='json')])
    try:
        wh.ensure_schema(db,'semi');wh.lock_warehouse(db,'semi')
        prior=db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id==wh.FACTORY,
            WarehouseOperation.warehouse=='semi',WarehouseOperation.request_id==str(p.request_id)))
        if prior:
            if prior.kind!=kind or prior.request_hash!=sig:raise HTTPException(409,'原费用请求内容或操作者已变化')
            response=wh.entry_data(prior);db.rollback();return response
        if p.expected_revision!=wh.ledger_sequence(db,'semi'):raise HTTPException(409,'费用核对版本已变化，请刷新')
        day=p.business_date.isoformat()
        if p.action!='QUOTE' and p.business_date>business_now().date():raise HTTPException(422,'实际业务日期不能晚于今天')
        _,entries=wh.projection(db,'semi')
        data={'reason':p.reason,'business_date':day}
        if p.action=='QUOTE':
            if not p.item_code or not p.process_state or not p.unit or not p.purpose:raise HTTPException(422,'报价必须明确产品、状态、原单位及工序')
            party=next((r for r in catalog(db) if r['id']==p.processor_id and r['status']=='ACTIVE' and r.get('partner_type')=='EXTERNAL_PROCESSOR'),None)
            if not party:raise HTTPException(422,'请选择已启用的外发加工方')
            data.update(processor_id=party['id'],processor=party['name'],item_code=p.item_code,process_state=p.process_state,unit=p.unit,purpose=p.purpose,
                amount=cash(p.amount,rate=True,free=p.free),free=p.free,pricing_basis='ACTUAL_POINT_RECEIPT')
            if any(e['kind']=='SEMI_FEE_QUOTE' and e['business_date']==day and key(result(e))==key(data) for e in active_fee_rows(entries)):
                raise HTTPException(409,'同加工方、产品工序、单位和生效日已有报价，请勿重复登记')
        else:
            locks=locked_months(entries.values())
            prevent_locked(locks,day)
            if p.action=='DEDUCTION':
                task=entries.get(p.task_id)
                if not task or task.get('reversed') or task['kind']!='TASK' or task['data'].get('task_origin')!='EXTERNAL' or day<task['business_date']:
                    raise HTTPException(422,'请选择有效委外原单及合法日期')
                if not p.source_no:raise HTTPException(422,'赔偿扣款必须填独立凭证号')
                if any(e['kind']=='SEMI_FEE_DEDUCTION' and result(e)['fee_task_id']==p.task_id and result(e)['source_no']==p.source_no for e in active_fee_rows(entries)):
                    raise HTTPException(409,'该独立赔偿凭证已登记')
                data.update(fee_task_id=p.task_id,source_no=p.source_no,amount=cash(p.amount))
            else:
                line=next((r for r in projected(entries) if r['id']==p.target_id),None)
                if not line or line['reversed'] or line['kind'] in ('REVERSAL','DEDUCTION_REVERSAL'):raise HTTPException(422,'原费用行不存在或已失效')
                prevent_locked(locks,line['business_date'])
                if day<line['business_date']:raise HTTPException(422,'费用业务日不能早于原凭证')
                latest=max([line['business_date'],line['price_date'],*(e['business_date'] for e in active_fee_rows(entries) if result(e).get('target_id')==p.target_id)])
                if day<latest:raise HTTPException(409,'费用更正日期早于原核价/确认/撤销凭证，请按实际顺序办理')
                data.update(target_id=p.target_id)
                if p.action=='PRICE':
                    if line['kind']!='NORMAL' or line['rate'] is not None or line['confirmed']:raise HTTPException(409,'只允许对未核价有效点收补价，已计价更正口径待确认')
                    # No cross-period reposting policy assumed: supplement is explicitly booked against original in an unlocked period.
                    data.update(amount=cash(p.amount,rate=True,free=p.free),free=p.free)
                elif p.action=='FREE_REWORK':
                    if line['kind']!='REWORK' or line['rate'] is not None or not p.free or p.amount!='0':
                        raise HTTPException(422,'仅有效未核价返修回仓可凭依据明确免费，不能默认零价')
                    data.update(amount='0',free=True)
                elif p.action=='CONFIRM':
                    if line['confirmed'] or line['amount'] is None:raise HTTPException(409,'原费用已确认或仍待核价')
                elif p.action=='UNCONFIRM':
                    if not line['confirmed']:raise HTTPException(409,'该费用未确认')
                elif p.action=='VOID_DEDUCTION':
                    if line['kind']!='DEDUCTION' or line['confirmed']:raise HTTPException(409,'仅未确认赔偿凭证可作废')
        event=append(db,actor,kind,day,p.request_id,sig,data);db.commit();return event
    except Exception:
        db.rollback();raise
