"""Goliath Far East purchase orders with column-aware decimal extraction."""
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
import re

import pdfplumber


def _date(text):
    text=re.sub(r'[-/]', ' ', text.strip())
    text=re.sub(r'\bSEPT\b', 'SEP', text, flags=re.I)
    for fmt in ('%d %B %Y','%d %b %Y'):
        try:return datetime.strptime(text,fmt).date().isoformat()
        except ValueError:pass
    raise ValueError(f'Goliath 日期无法识别：{text}')


def _decimal(text, field):
    try:return Decimal(re.sub(r'[,\s]', '', text))
    except InvalidOperation as exc:raise ValueError(f'Goliath {field}无法识别：{text}') from exc


def _compact_quantity_left(words, items, headers, page_number, *, allow_missing=False):
    """Use the evidenced right-aligned quantity cells, never numbers in a name."""
    starts=[]
    for item in items:
        candidates=[w for w in words if abs(w['top']-item['top'])<3
            and headers['Qty']['x0']-12 <= w['x1'] <= headers['Qty']['x1']+4
            and w['x0'] > headers['Description']['x1']
            and re.fullmatch(r'\d[\d,]*',w['text'])]
        if len(candidates)!=1:
            if allow_missing and not candidates:
                continue
            raise ValueError(f'Goliath 第{page_number}页商品 {item["text"]} 数量列无法明确定位')
        starts.append(candidates[0]['x0']-3)
    if not starts:
        raise ValueError(f'Goliath 第{page_number}页数量列无法明确定位')
    return min(starts)


def _compact_description(text, page_number, product):
    label=r'(?im)^[ \t]*OUTER[ \t]+BARCODE[ \t]*:[ \t]*([^\n]*)'
    barcodes=re.findall(label,text)
    if barcodes and (len(set(barcodes))!=1 or not re.fullmatch(r'\d{14}[ \t]*',barcodes[0])):
        raise ValueError(f'Goliath 第{page_number}页商品 {product} 外箱条码不明确')
    return ' '.join(re.sub(label,'',text).split()), barcodes[0].strip() if barcodes else ''


def _order_type(text):
    explicit = re.findall(r'(?:\bOrder[ \t]+Type|\bDocument[ \t]+Type|订单类型|訂單類型)[ \t]*[:：]?[ \t]*([^\n]*)', text, re.I)
    kinds = {value.strip() for value in explicit}
    headings = {
        '样板单': r'(?:SAMPLE\s+(?:PURCHASE\s+)?(?:ORDER|CONTRACT)|样板单|樣板單|样品单)',
        '备料单': r'(?:(?:STOCK|MATERIAL)\s+(?:PURCHASE\s+)?(?:ORDER|CONTRACT)|备料单|備料單)',
        '杂单': r'(?:杂单|雜單)',
        'UNKNOWN': r'PRO\s*FORMA\s+(?:PURCHASE\s+)?(?:ORDER|CONTRACT)',
    }
    suffix = r'(?:\s*\((?:REV(?:ISION)?\.?|NO\.?|#)\s*[A-Z0-9][A-Z0-9 ._/-]*\)|\s+(?:REV(?:ISION)?\.?|NO\.?|#)\s*[A-Z0-9][A-Z0-9 ._/-]*)?'
    lines = [line.strip() for line in text.splitlines()]
    heading_kinds = {kind for kind, pattern in headings.items()
        if any(re.fullmatch(pattern + suffix, line, re.I) for line in lines)}
    regular_title = r'PURCHASE\s+ORDER' + suffix
    if any(re.fullmatch(r'(?:[A-Z]+\s+){0,3}PURCHASE\s+ORDER(?:\s*\([^\n()]*\)|\s+(?:REV(?:ISION)?\.?|NO\.?|#)\s*[^\n]*)?', line, re.I)
            and not re.fullmatch(regular_title, line, re.I)
            and not any(re.fullmatch(pattern + suffix, line, re.I) for pattern in headings.values())
            for line in lines):
        heading_kinds.add('UNKNOWN')
    if explicit:
        if (len(kinds) == 1 and next(iter(kinds)) in {'正单', '改单', '样板单', '备料单', '杂单'}
                and (not heading_kinds or heading_kinds == kinds)):
            return next(iter(kinds)), 'PDF正文 · 明确订单类型字段'
        return '', ''
    if heading_kinds or not any(re.fullmatch(regular_title, line, re.I) for line in lines):
        return '', ''
    return '正单', 'PDF正文 · Goliath正式Purchase Order、唯一订单号及明细总额校验'


def parse_po(content: bytes, filename: str):
    records=[]
    source_sha256=sha256(content).hexdigest()
    from app.services.customer_order_generation import advisory_generation
    advisory = advisory_generation()
    document_flags=[]

    def finding(message, code='goliath_source_review', field='row', flags=None):
        if not advisory:
            raise ValueError(message)
        (document_flags if flags is None else flags).append(
            dict(level='warning', code=code, field=field, text=message))

    def source_date(value, field):
        if not value:
            return ''
        try:
            return _date(value)
        except ValueError as exc:
            finding(str(exc)+'；该日期留空待核对。', 'goliath_date_unrecognized', field)
            return ''

    with pdfplumber.open(BytesIO(content)) as pdf:
        texts=[p.extract_text(x_tolerance=2,y_tolerance=3) or '' for p in pdf.pages]
        text='\n'.join(texts)
        if not re.search(r'Goliath\s+(?:Far\s+East|B\.?V\.?)\b',text,re.I) or not re.search(r'Purchase\s+Order',text,re.I):
            raise ValueError('不是可识别的 Goliath Far East / BV 正式 PO（需 PDF 文字层）')
        orders=set(re.findall(r'Order\s*#\s*(T_\d+\s*-\s*P[A-Z]{2}\d+_\d+)',text,re.I))
        orders={re.sub(r'\s+','',v) for v in orders}
        if len(orders)!=1:
            finding('Goliath PO 订单号缺失或存在多个不同订单号；合同号留空待核对。', 'goliath_order_identity', 'contract_no')
        order=orders.pop() if len(orders)==1 else ''
        order_type, order_type_source = _order_type(text)
        order_date=re.search(r'Order date\s+(\d{1,2}\s+\w+\s+\d{4})',text,re.I)
        cargo=re.findall(r'\b(?:CARGO READY DATE|CRD)\s*:\s*(\d{1,2}[ -]+[A-Z]+[ -]+\d{4})',text,re.I)
        po_refs=set(re.findall(r'(?:US|UK|EU)\s+PO\s+NO\.?\s*:?\s*(P[A-Z]{2}\d+_\d+)',text,re.I))
        legacy_customer_po=next(iter(po_refs),'') if len(po_refs)<=1 else ''
        # CUSTOMER PO may be an alphanumeric buyer reference, not a Pxx code.
        # Require a complete, explicit same-line label so a blank field cannot
        # consume the following shipping instruction or SO number.
        customer_refs=re.findall(
            r'(?im)^[ \t]*CUSTOMER[ \t]+PO[ \t]*(?:NO\.?[ \t]*|#[ \t]*)?'
            r':[ \t]*([^\r\n]*)$', text)
        unclear_customer_po=False
        for value in customer_refs:
            value=value.strip()
            if not value:
                continue
            if re.fullmatch(r'[A-Z0-9][A-Z0-9._/-]*', value, re.I):
                po_refs.add(value)
            else:
                unclear_customer_po=True
        if unclear_customer_po:
            finding('Goliath CUSTOMER PO 字段内容无法明确识别；客户 PO 留空，请核对原单。',
                'goliath_customer_po_unrecognized', 'po_no')
        if len(set(cargo))>1 or len(po_refs)>1:
            finding('Goliath PO 含多个交期或客户 PO；无法唯一归属的字段留空，请按对应明细核对。', 'goliath_document_conflict')
        customer_po=next(iter(po_refs),'') if len(po_refs)<=1 and not unclear_customer_po else ''
        ship_date=source_date(cargo[0], 'requested_ship_date') if len(set(cargo))==1 else ''
        ship=re.search(r'(?<!BEFORE )SHIP DATE\s*:\s*(\d{1,2}[ -]+[A-Z]+[ -]+\d{4})',text,re.I)
        if ship:ship_date=source_date(ship[1], 'requested_ship_date')
        inspection=re.search(r'(?<!BV )INSPECTION DATE\s*:\s*(\d{1,2}[ -]+[A-Z]+[ -]+\d{4})',text,re.I)
        bv=re.search(r'BV INSPECTION DATE\s*:\s*(\d{1,2}[ -]+[A-Z]+[ -]+\d{4})',text,re.I)
        inspection_date=source_date(inspection[1], 'inspection_date') if inspection else ''
        ship_date_derived = not ship_date and bool(inspection_date)
        if not ship_date and inspection_date:
            derived=datetime.fromisoformat(inspection_date).date()+timedelta(days=3)
            while derived.weekday()>=5:derived-=timedelta(days=1)
            ship_date=derived.isoformat()
        first_words=pdf.pages[0].extract_words()
        deliver=next((w for w in first_words if w['text']=='Deliver'),None)
        customer='Goliath'
        if deliver:
            right=[w for w in first_words if w['x0']>=deliver['x0']-2 and w['top']>deliver['bottom'] and w['top']<deliver['bottom']+25]
            if right:
                y=min(w['top'] for w in right)
                customer=' '.join(w['text'] for w in sorted(right,key=lambda w:w['x0']) if abs(w['top']-y)<3)
        for page_number,page in enumerate(pdf.pages,1):
            words=page.extract_words(x_tolerance=2,y_tolerance=3)
            header=next((w for w in words if w['text'] in {'ITF14','Casepack','Casepacks'}),None)
            if header is None:
                header=next((w for w in words if w['text']=='Description'),None)
            if header is None:
                if re.search(r'(?m)^\s*\d{5,}\.[A-Z0-9]{3,}\s',texts[page_number-1]):
                    finding(f'Goliath 第{page_number}页存在未识别商品表格；该页明细待补，已识别页保留。', 'source_partial_recognition')
                continue  # legal-terms page is not an order line
            headers=[w for w in words if abs(w['top']-header['top'])<3]
            by_name={w['text']:w for w in headers}
            page_items=[w for w in words if w['top']>header['top']+8 and w['x0']<by_name.get('Description',{'x0':100})['x0']-5 and re.fullmatch(r'\d{5,}\.[A-Z0-9]{3,}',w['text'])]
            if not page_items:
                if re.search(r'(?m)^\s*\d{5,}\.[A-Z0-9]{3,}\s',texts[page_number-1]):
                    finding(f'Goliath 第{page_number}页存在未识别商品表格；该页明细待补，已识别页保留。', 'source_partial_recognition')
                continue  # Repeated empty table headers on the final page.
            european=header['text'] in {'Casepack','Casepacks'}
            compact=len(headers)==5 and set(by_name)=={'Item','Description','Qty','price','Amount'}
            required={'Description','delivery','date','Casepack','Qty','price','Amount'} if european else {'Description','Barcode','No.','Qty','price','Amount'}
            if not compact and not required <= by_name.keys():
                finding(f'Goliath 第{page_number}页存在未识别商品表格：明细列布局不匹配；该页明细待补，已识别页保留。', 'source_partial_recognition')
                continue
            if compact:
                labels=[by_name[name] for name in ('Item','Description','Qty','price','Amount')]
                if any(left['x1']>=right['x0'] for left,right in zip(labels,labels[1:])):
                    finding(f'Goliath 第{page_number}页简表列次序不明确；该页明细待补。', 'source_partial_recognition')
                    continue
                try:
                    quantity_left=_compact_quantity_left(words,page_items,by_name,page_number, allow_missing=advisory)
                except ValueError as exc:
                    finding(str(exc)+'；该页明细待补。', 'source_partial_recognition')
                    continue
                # Empty slots preserve the existing column indices; this layout
                # has neither a barcode column nor a casepack column.
                edges=[0,by_name['Description']['x0']-5,quantity_left,quantity_left,
                    quantity_left,by_name['Qty']['x1']+4,by_name['price']['x1']+5,page.width]
            else:
                edges=([0,by_name['Description']['x0']-5,by_name['delivery']['x0']-5,
                   by_name['Casepack']['x0']-5,by_name['Casepack']['x1']+4,
                   by_name['Qty']['x1']+4,by_name['price']['x1']+5,page.width] if european else
                   [0,by_name['Description']['x0']-5,header['x0']-16,
                   by_name['Barcode']['x1']+6,by_name['No.']['x1']+4,
                   by_name['Qty']['x1']+4,by_name['price']['x1']+5,page.width])
            items=[w for w in words if w['top']>header['top']+8 and w['x0']<edges[1] and re.fullmatch(r'\d{5,}\.[A-Z0-9]{3,}',w['text'])]
            for i,item in enumerate(items):
                top=item['top']-1
                end=items[i+1]['top']-1 if i+1<len(items) else page.height
                stops=[w['top']-1 for w in words if w['top']>top+3 and (
                    (w['x0']<edges[1] and re.match(r'(?:(?:US|UK|EU)DOMPO|EXPORTPO|POAMEND)',w['text'])) or
                    (edges[1]<=w['x0']<edges[2] and w['text'] in {'CARGO','CRD:'}) or
                    (w['text']=='Total' and w['x0']>edges[3]))]
                end=min([end,*stops])
                def column(n):
                    return (page.crop((edges[n],top,edges[n+1],end)).extract_text(x_tolerance=2,y_tolerance=3) or '').strip()
                description=' '.join(column(1).split())
                flags=[]
                barcode='' if european else (re.sub(r'\s+','',column(2)) if not compact else '')
                if compact:
                    try:
                        description,barcode=_compact_description(column(1),page_number,item['text'])
                    except ValueError as exc:
                        finding(str(exc)+'；条码留空待核对。原文：'+column(1), 'goliath_barcode_unrecognized', 'barcode', flags)
                        description=' '.join(re.sub(r'(?im)^[ \t]*OUTER[ \t]+BARCODE[ \t]*:[^\n]*', '', column(1)).split())
                        barcode=''
                def number(value, field):
                    try:
                        result=_decimal(value,field)
                        if not result.is_finite():
                            raise ValueError(f'Goliath {field}无法识别：{value}')
                        return result
                    except ValueError as exc:
                        finding(f'Goliath 第{page_number}页商品 {item["text"]}：{exc}；该字段留空待核对。', 'goliath_number_unrecognized', field, flags)
                        return None
                qty=number(column(4),'quantity')
                price_text=column(5)
                price=number(price_text,'unit_price_usd') if price_text else None
                amount=number(column(6),'amount_usd')
                if price is None and not price_text:
                    flags.append({'level':'warning','code':'missing_unit_price_usd','field':'unit_price_usd',
                        'text':'原单单价栏为空，USD单价待补；保留明确的行金额并核对整单总额，不反推单价。'})
                line_ship_date=ship_date
                delivery_date=source_date(column(2), 'requested_ship_date') if european and column(2) else ''
                outer=number(column(3),'units_per_carton') if european and column(3) else None
                outer_pack=str(outer) if outer is not None else ''
                if european and delivery_date:
                    # The EU product table owns the requested delivery field;
                    # document-level shipping notes may be stale after revision.
                    line_ship_date=delivery_date
                    if ship_date and not ship_date_derived and ship_date!=delivery_date:
                        flags.append({'level':'warning','code':'goliath_delivery_date_conflict','field':'requested_ship_date',
                            'text':f'Goliath 产品表 Requested delivery date 为 {delivery_date}，备注走货期为 {ship_date}；按产品表交期录入，备注日期不一致请复核。'})
                if ship_date_derived and not delivery_date:
                    flags.append({'level':'warning','code':'ship_holiday_review','field':'requested_ship_date','text':'走货期按验货期后3天并避开周末推算，节假日待复核。'})
                if qty is not None and (qty<=0 or qty!=qty.to_integral_value()):
                    flags.append({'level':'high','code':'invalid_quantity','field':'quantity','text':'Goliath 数量须为正整数件数'})
                if qty is not None and price is not None and amount is not None and abs(qty*price-amount)>Decimal('0.01'):
                    flags.append({'level':'high','code':'price_amount_conflict','field':'unit_price_usd','text':'Goliath 数量×单价与 PO 金额不一致，请核对单价末位及换行'})
                records.append({'contract_no':order,'customer_po':customer_po,
                    '_goliath_legacy_po_no':legacy_customer_po,
                    '_goliath_source_po_no':customer_po,
                    '_goliath_source_sha256':source_sha256,
                    'order_type':order_type,
                    'order_type_source':order_type_source,
                    'customer':customer,
                    'item_no':item['text'],'english_name':description,
                    'quantity':str(qty) if qty is not None else '', 'unit_price_usd':str(price) if price is not None else '', 'amount_usd':str(amount) if amount is not None else '',
                    'barcode':barcode,
                    'outer_pack':outer_pack,'requested_delivery_date':delivery_date,
                    'ship_date':line_ship_date,'inspection_date':inspection_date,'customer_inspection_date':source_date(bv[1], 'customer_inspection_date') if bv else '',
                    'remarks':'SAFETY NETTING IS REQUIRED FOR ALL CONTAINERS.' if re.search(r'SAFETY NETTING IS REQUIRED FOR\s+ALL\s+CONTAINERS',text,re.I) else '',
                    'customer_label':'LABEL REQUIRED' if re.search(r'REMARKS\s*[.:]+\s*LABEL REQUIRED',text,re.I) else '',
                    'po_order_date':source_date(order_date[1], 'source_order_date') if order_date else '',
                    'source_file':filename,'source_sheet':f'PDF 第{page_number}页','source_row':i+1,
                    'flags':flags})
        if not records:raise ValueError('Goliath PO 未识别到产品明细')
        totals=set(re.findall(r'Total USD Excl\. VAT\s+([\d,]+\.\d+)',text))
        if len(totals)!=1:
            finding('Goliath PO 缺少唯一可核对的 USD 总金额；已识别明细保留，请核对原单总额。', 'goliath_total_unverified')
        elif any(not r['amount_usd'] for r in records) or abs(sum(Decimal(r['amount_usd']) for r in records)-_decimal(totals.pop(),'总金额'))>Decimal('0.01'):
            finding('Goliath 已识别明细金额与 PO 总金额不一致，可能存在未识别的明细；原值保留待核对。', 'goliath_total_mismatch')
        for record in records:
            record['flags'].extend(dict(flag) for flag in document_flags)
            if document_flags and record['order_type_source']:
                record['order_type_source'] = 'PDF正文 · Goliath正式Purchase Order标题；资料提醒见本行'
    return records
