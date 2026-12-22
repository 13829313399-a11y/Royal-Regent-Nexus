"""Preview and atomically register semi-finished production releases from a workbook."""
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from hmac import compare_digest
from io import BytesIO
import json
from pathlib import PurePosixPath
import re
import unicodedata
from uuid import uuid4, uuid5
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import ValidationError
from sqlalchemy import select
import xlrd

from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.schemas.warehouse_operations import WarehouseDocumentRequest
from app.services import semi_master, warehouse_operations as wh
from app.services.semi_inventory_ledger import prevent_locked, read_locked_months


EVENT = 'SEMI_RELEASE_IMPORT'
MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 1000
MAX_COLUMNS = 128
HEADERS = {
    'source_no': ('放产来源单号', '来源单号', '放产单号', '放产编号'),
    'source_line': ('来源明细编号', '放产明细编号', '稳定明细编号', '明细编号', '明细行号', '来源行号'),
    'production_no': ('生产单号', '生产单', '生产编号', '生产单编号', '制令单号', '制单号', '工单号'),
    'item_code': ('产品编码', '半成品编码', '物料编码', '产品编号'),
    'item_name': ('名称规格', '产品名称', '品名', '产品名称/规格', '款式名称', '款式名', '款名', '款式'),
    'part': ('部位', '裁片部位', '部件', '车衣部位', '产品部位'),
    'label_code': ('布标日期码', '布标', '布标日期', '日期码'),
    'process_state': ('计划实收状态', '加工状态', '计划加工状态'),
    'unit': ('原单位', '单位', '计量单位'),
    'quantity': ('计划数量', '放产数量', '放产数', '计划实收数量', '正单数量', '正单数', '下单数量', '下单数'),
    'business_date': ('放产日期', '放产时间', '业务日期', '下单日期'),
    'due_date': ('应收日期', '预计到货日', '交货期', '要求回期', '交期', '交货日期'),
    'source_department': ('来单部门', '来单单位', '下单部门'),
    'contract_no': ('合同号', '合同编号'),
    'style_no': ('货号/款号', '货号', '款号', '产品货号'),
    'processor_name': ('默认加工厂', '加工厂', '加工方', '外发加工厂'),
}
REFERENCE = {'入库数', '入库数量', '正单欠数', '结存', '结存数', '实收数量'}
CORE = ('production_no', 'item_code', 'item_name', 'part', 'label_code', 'process_state', 'unit',
        'quantity', 'business_date', 'due_date', 'source_department', 'contract_no', 'style_no', 'processor_name')
DATE_KEYS = {'business_date', 'due_date'}


@dataclass(frozen=True)
class Defaults:
    source_no: str = ''
    business_date: str = ''
    process_state: str = ''
    unit: str = ''
    sheet: str = ''
    header_row: str = ''
    start_col: str = ''


@dataclass(frozen=True)
class Cell:
    value: object
    number_format: str = ''
    formula: bool = False


def normalized(value):
    return ' '.join(unicodedata.normalize('NFKC', str(value)).strip().split()).casefold()


def title(value):
    return re.sub(r'\s+', '', normalized(value or '')).rstrip(':*')


ALIAS = {title(label): key for key, labels in HEADERS.items() for label in labels}


def display(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return '是' if value else '否'
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def cell_text(cell):
    value = cell.value
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        fmt = cell.number_format.split(';', 1)[0]
        if re.fullmatch('0{2,}', fmt) and value >= 0 and int(value) == value:
            return str(int(value)).zfill(len(fmt))
        if isinstance(value, float):
            return format(Decimal(str(value)), 'f').removesuffix('.0')
    return display(value)


def date_text(raw):
    if not raw:
        return ''
    try:
        parts = re.fullmatch(r'(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})日?(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?', raw)
        if not parts:
            raise ValueError
        return date(*(int(v) for v in parts.groups())).isoformat()
    except ValueError as exc:
        raise ValueError('日期请填写为年-月-日') from exc


def template():
    book = Workbook()
    sheet = book.active
    sheet.title = '放产明细'
    sheet.append([names[0] for names in HEADERS.values()])
    sheet.freeze_panes = 'C2'
    for col, key in enumerate(HEADERS, 1):
        sheet.column_dimensions[get_column_letter(col)].width = 22 if key != 'item_name' else 30
        sheet.column_dimensions[get_column_letter(col)].number_format = '@'
        sheet.cell(1, col).font = Font(color='FFFFFF', bold=True)
        sheet.cell(1, col).fill = PatternFill('solid', fgColor='0F766E')
        if key in {'source_no', 'source_line', 'production_no', 'item_code', 'label_code', 'contract_no', 'style_no'}:
            for row in range(2, MAX_ROWS + 2):
                sheet.cell(row, col).number_format = '@'
    instructions = book.create_sheet('填写说明')
    for line in ('一行一条放产计划，表头保留原名。可在页面统一补充缺列的来源单号、放产日期、加工状态和单位。',
                 '编码和布标以文本录入，保留前导零。来源明细编号应来自稳定原编号，不能使用可变化的行序号。',
                 '数量应为正数，最多六位小数。参考实收、欠数和结存不会登记库存。'):
        instructions.append([line])
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def inspect_regions(name, source):
    # Detect all candidate plan blocks, not merely the first recognized header.
    # A second repeated identity header separates side-by-side plan regions.
    rows = list(source)
    headers = []
    boundaries = []
    for index, cells in enumerate(rows):
        keys = [ALIAS.get(title(cell.value), title(cell.value) if title(cell.value) in REFERENCE else '') for cell in cells]
        starts = [i for i,key in enumerate(keys) if key in HEADERS or key in REFERENCE]
        if not starts:continue
        # Blank separator columns define independent horizontal blocks.
        # A repeated plan field inside one contiguous block is an ambiguous
        # duplicate, never a second silently accepted region.
        splits=[];begin=starts[0];last=begin
        for i in starts[1:]:
            if i>last+1:
                splits.append((begin,last+1));begin=i
            last=i
        splits.append((begin,last+1))
        # Columns with unrecognized captions can lie inside a single block;
        # combine adjacent fragments until the next complete plan block.
        joined=[];pending=None
        for first,stop in splits:
            if pending is None:pending=(first,stop);continue
            prev=keys[pending[0]:pending[1]];current=keys[first:stop]
            if {'production_no','quantity'} <= set(prev) and {'production_no','quantity'} <= set(current):
                joined.append(pending);pending=(first,stop)
            else:pending=(pending[0],stop)
        if pending is not None:joined.append(pending)
        splits=joined
        for start, stop in splits:
            relevant = [i for i in range(start,stop) if keys[i]]
            if not relevant: continue
            stop = relevant[-1] + 1
            block = keys[start:stop]
            if 'production_no' in block and ('quantity' in block or any(key in REFERENCE for key in block)):
                boundaries.append((index,start,stop))
            if {'production_no','quantity'} <= set(block):
                duplicates = [HEADERS[key][0] for key,count in Counter(block).items() if key in HEADERS and count > 1]
                if duplicates: raise HTTPException(422,'同一放产区域有重复计划列：'+'、'.join(duplicates))
                headers.append((index,start,stop,block))
    result=[]
    for line,start,stop,keys in headers:
        end = next((other[0] for other in boundaries if other[0]>line and start<other[2] and other[1]<stop),len(rows))
        mapped=[]
        for index in range(line+1,end):
            values=rows[index][start:stop]
            field_cells={key:cell for key,cell in zip(keys,values) if key in HEADERS}
            if not any(cell_text(cell) for cell in field_cells.values()):
                continue
            if len(mapped)==MAX_ROWS: raise HTTPException(422,'一次最多导入 1,000 条数据，请拆为多个文件')
            refs={key:('原表公式' if cell.formula else cell_text(cell)) for key,cell in zip(keys,values) if key in REFERENCE and (cell.formula or cell_text(cell))}
            mapped.append((index+1,field_cells,refs))
        result.append((dict(sheet=name,header_row=line+1,start_col=start+1,end_col=stop,end_row=end,row_count=len(mapped)),mapped))
    return result


def parse_regions(filename, content):
    suffix = PurePosixPath(filename).suffix.lower()
    if not content or len(content) > MAX_BYTES or suffix not in {'.xls', '.xlsx'}:
        raise HTTPException(422, '请选择不超过 5 MiB 的 .xls 或 .xlsx 文件')
    candidates=[]
    try:
        if suffix == '.xlsx':
            with ZipFile(BytesIO(content)) as archive:
                if sum(info.file_size for info in archive.infolist()) > 64 * 1024 * 1024:
                    raise HTTPException(422, '工作簿展开后过大，请仅保留需要导入的放产明细')
            book=load_workbook(BytesIO(content),read_only=True,data_only=False,keep_links=False)
            try:
                for name in book.sheetnames:
                    sheet=book[name]
                    if (sheet.max_row or 0)>4000: raise HTTPException(422,'工作表超过4,000物理行，请拆出计划区域')
                    rows=(tuple(Cell(c.value,getattr(c,'number_format','') or '',c.data_type=='f') for c in row) for row in sheet.iter_rows(max_col=MAX_COLUMNS,max_row=min(sheet.max_row or 1,4000)))
                    candidates.extend(inspect_regions(name,rows))
            finally:book.close()
        else:
            book=xlrd.open_workbook(file_contents=content,formatting_info=True,on_demand=True)
            try:
                def xls_cell(sheet,row,column):
                    cell=sheet.cell(row,column);value=cell.value
                    if cell.ctype==xlrd.XL_CELL_DATE:value=xlrd.xldate_as_datetime(value,book.datemode)
                    elif cell.ctype in (xlrd.XL_CELL_BLANK,xlrd.XL_CELL_EMPTY):value=None
                    elif cell.ctype in (xlrd.XL_CELL_ERROR,xlrd.XL_CELL_BOOLEAN):value='无效单元格'
                    fmt=book.format_map.get(book.xf_list[sheet.cell_xf_index(row,column)].format_key)
                    return Cell(value,fmt.format_str if fmt else '')
                for name in book.sheet_names():
                    sheet=book.sheet_by_name(name)
                    if sheet.nrows>4000:raise HTTPException(422,'工作表超过4,000物理行，请拆出计划区域')
                    candidates.extend(inspect_regions(name,(tuple(xls_cell(sheet,r,c) for c in range(min(sheet.ncols,MAX_COLUMNS))) for r in range(sheet.nrows))))
            finally:book.release_resources()
    except HTTPException:raise
    except Exception as exc:raise HTTPException(422,'无法读取工作簿，请检查文件是否完整、未加密') from exc
    if not candidates:raise HTTPException(422,'找不到放产明细表头，请确认有生产单号和计划数量两列')
    return candidates


def selected_region(candidates,defaults):
    if not (defaults.sheet or defaults.header_row or defaults.start_col):
        return candidates[0] if len(candidates)==1 else None
    return next(((info,rows) for info,rows in candidates if info['sheet']==defaults.sheet and
                 str(info['header_row'])==defaults.header_row and str(info['start_col'])==defaults.start_col),None)


def key_for(data):
    return (normalized(data.get('source_system') or 'MANUAL'),
            normalized(data['source_no']), normalized(data['source_line']))


def core_for(data):
    result = []
    for key in CORE:
        value = data.get(key) or ''
        result.append(wh.decimal(value) if key == 'quantity' else normalized(value))
    return tuple(result)


def releases(db):
    current = wh.SemiProjectionEntries()
    statement = select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
        WarehouseOperation.warehouse == 'semi', WarehouseOperation.kind.in_({'SEMI_RELEASE', 'CORRECTION'}))
    for record in db.scalars(statement.order_by(WarehouseOperation.sequence)):
        row = wh.entry_data(record)
        if row['kind'] == 'SEMI_RELEASE':
            current[record.id] = row
        else:
            target = current.get(row['data'].get('original_id'))
            if target:
                target['reversed'] = True
                target['reversal_date'] = row['business_date']
    return current


def normalize_row(raw, defaults, catalog, today):
    data = {key: cell_text(raw.get(key, Cell(None))) for key in HEADERS}
    errors = [f'{HEADERS[key][0]}请填实值' for key, cell in raw.items() if cell.formula]
    for field, value in asdict(defaults).items():
        if field in data and not data[field]:
            data[field] = value.strip()
    products = [r for r in catalog if r['kind'] == 'PRODUCT' and r['status'] == 'ACTIVE']
    if data['item_code']:
        matches = [r for r in products if normalized(r['code']) == normalized(data['item_code'])]
    else:
        matches = [r for r in products if
                   (data['style_no'] and normalized(r.get('style_no', '')) == normalized(data['style_no']))
                   or (data['item_name'] and normalized(r['name']) == normalized(data['item_name']))]
        if len(matches) > 1 and data['part']:
            matches = [r for r in matches if normalized(r.get('part', '')) == normalized(data['part'])]
    if len(matches) == 1:
        product = matches[0]
        for key, value in [('item_code', product['code']), ('item_name', product['name']),
                           ('style_no', product.get('style_no', '')), ('part', product.get('part', ''))]:
            if not data[key]:
                data[key] = value
    elif not data['item_code'] and (data['style_no'] or data['item_name']):
        errors.append('货号或款式未匹配到唯一产品，请补填产品编码和名称规格')
    for field, kind in [('process_state', 'PROCESS_STATE'), ('unit', 'UNIT')]:
        choices = {normalized(r['code']): r['name'] for r in catalog if r['kind'] == kind and r['status'] == 'ACTIVE'}
        if kind == 'PROCESS_STATE':
            choices = {**{normalized(c): n for c, n in semi_master.PRESETS}, **choices}
        data[field] = choices.get(normalized(data[field]), data[field])
    if data['process_state'] == '冲棉完成':
        data['process_state'] = '充棉完成'
    for field, family in [('item_code','PRODUCT'),('process_state','PROCESS_STATE'),('unit','UNIT')]:
        value=normalized(data[field])
        matched=[r for r in catalog if r['kind']==family and value in
                 {normalized(r.get(k,'')) for k in (('code',) if family=='PRODUCT' else ('code','name'))}]
        if value and matched and all(r['status']=='INACTIVE' for r in matched):
            errors.append(f'{HEADERS[field][0]}已停用，请核对基础资料')
    for key in ('source_no', 'production_no', 'item_code', 'item_name', 'part', 'process_state', 'unit', 'business_date'):
        if not data[key]:
            errors.append(f'请填写{HEADERS[key][0]}')
    if data['production_no'] and data['part'] and data['item_code'] and not data['source_line']:
        key = [normalized(data[k]) for k in ('production_no', 'part', 'label_code', 'item_code', 'process_state', 'unit')]
        readable = ' / '.join(value or '无布标' for value in key)
        data['source_line'] = readable if len(readable) <= 128 else readable[:95] + ' ' + wh.digest(key)[:16]
    for key in DATE_KEYS:
        try:
            data[key] = date_text(data[key])
        except ValueError as exc:
            errors.append(f'{HEADERS[key][0]}{exc}')
            data[key] = ''
    if data['business_date'] and data['business_date'] > today:
        errors.append('放产日期不能晚于今天')
    if data['due_date'] and data['business_date'] and data['due_date'] < data['business_date']:
        errors.append('应收日期不能早于放产日期')
    try:
        if not re.fullmatch(r'\+?\d+(?:\.\d{1,6})?', data['quantity']):
            raise ValueError
        data['quantity'] = wh.text(wh.quantity(data['quantity'], '计划数量').normalize())
    except (HTTPException, ValueError):
        errors.append('计划数量须为正数、最多六位小数且小于一万亿')
        data['quantity'] = ''
    for key in HEADERS:
        limit = WarehouseDocumentRequest.model_fields[key]
        max_length = next((item.max_length for item in limit.metadata if hasattr(item, 'max_length')), None)
        if max_length and len(data[key]) > max_length:
            errors.append(f'{HEADERS[key][0]}太长，最多 {max_length} 字')
            data[key] = data[key][:max_length]
    return data, errors


def make_preview(db, actor, filename, content_hash, parsed, defaults):
    region, source_rows = parsed
    sheet = region['sheet']
    existing = releases(db)
    active = {}
    for row in existing.values():
        if not row.get('reversed'):
            active.setdefault(key_for(row['data']), []).append(row['data'])
    catalog = semi_master.catalog(db)
    rows = []
    seen = {}
    for position, raw, refs in source_rows:
        data, errors = normalize_row(raw, defaults, catalog, business_now().date().isoformat())
        row = {'row_number': position, 'data': data, 'references': refs, 'action': 'NEW', 'errors': errors}
        rows.append(row)
        if errors:
            row['action'] = 'ERROR'
            continue
        key = key_for(data)
        same_file = seen.get(key)
        if same_file:
            if core_for(data) == core_for(same_file['data']):
                row['action'] = 'SKIP'
            else:
                row['action'] = same_file['action'] = 'CONFLICT'
                errors.append('同一来源在本表有不同内容，请核对')
                same_file['errors'].append('同一来源在本表有不同内容，请核对')
            continue
        seen[key] = row
        previous = list(active.get(key, []))
        future_reversed=[old for old in existing.values() if old.get('reversed') and old.get('reversal_date','')>data['business_date'] and key_for(old['data'])==key]
        if future_reversed:
            row['action']='CONFLICT';errors.append('同来源重办日期早于原放产冲销日期：'+ '、'.join(old['reversal_date'] for old in future_reversed));continue
        if not cell_text(raw.get('source_line',Cell(None))):
            legacy_parts=[normalized(data[k]) for k in ('production_no','part','label_code','item_code')]
            legacy=' / '.join(value or '无布标' for value in legacy_parts)
            if len(legacy)>128:legacy=legacy[:95]+' '+wh.digest(legacy_parts)[:16]
            previous += [old for old in active.get((key[0],key[1],normalized(legacy)),[]) if
                         normalized(old['process_state'])==normalized(data['process_state']) and normalized(old['unit'])==normalized(data['unit'])]
            former=[old for old in existing.values() if old.get('reversed') and old.get('reversal_date','')>data['business_date'] and
                    key_for(old['data'])==(key[0],key[1],normalized(legacy)) and normalized(old['data']['process_state'])==normalized(data['process_state']) and normalized(old['data']['unit'])==normalized(data['unit'])]
            if former:
                row['action']='CONFLICT';errors.append('同来源重办日期早于原放产冲销日期');continue
            # A legacy unchanged generated key compares core fields, not row position.

        if previous:
            if len(previous) == 1 and core_for(previous[0]) == core_for(data):
                row['action'] = 'SKIP'
            else:
                row['action'] = 'CONFLICT'
                errors.append('同一来源已登记不同内容，请核对数量、产品、单位及放产资料')
    counts = Counter(r['action'] for r in rows)
    token = wh.digest([EVENT, str(actor.id), filename, content_hash, wh.ledger_sequence(db, 'semi'), asdict(defaults), rows])
    result = dict(filename=filename, sheet=sheet, region=region, rows=rows, token=token, new_count=counts['NEW'],
                  skip_count=counts['SKIP'], error_count=counts['ERROR']+counts['CONFLICT'])
    return result, existing


def clean_filename(name):
    return PurePosixPath((name or '').replace('\\', '/')).name[:255]


def preview(db, actor, name, content, defaults):
    filename = clean_filename(name)
    candidates=parse_regions(filename,content)
    parsed=selected_region(candidates,defaults)
    regions=[info for info,_ in candidates]
    if parsed is None:
        return dict(filename=filename,sheet='',rows=[],regions=regions,requires_selection=True,token='',new_count=0,skip_count=0,error_count=0)
    with wh.read_snapshot(db) as reader:
        result=make_preview(reader, actor, filename, sha256(content).hexdigest(), parsed, defaults)[0]
        return {**result,'regions':regions,'requires_selection':False}


def apply_import(db, actor, name, content, defaults, request_id, token, confirmed):
    filename = clean_filename(name)
    parsed = selected_region(parse_regions(filename, content), defaults)
    if parsed is None:raise HTTPException(422,'请选择具体工作表及放产计划区域后重新预览')
    file_hash = sha256(content).hexdigest()
    signature = wh.digest([EVENT, str(actor.id), filename, file_hash, asdict(defaults), token, confirmed])
    try:
        wh.ensure_schema(db, 'semi')
        wh.lock_warehouse(db, 'semi')
        existing_request = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
            WarehouseOperation.warehouse == 'semi', WarehouseOperation.request_id == str(request_id)))
        if existing_request:
            if existing_request.kind != EVENT or existing_request.request_hash != signature:
                raise HTTPException(409, '该导入请求已用于其他内容，请核对原批次')
            return json.loads(existing_request.payload_json)['result']
        if not confirmed:
            raise HTTPException(422, '请核对预览后确认导入')
        result, entries = make_preview(db, actor, filename, file_hash, parsed, defaults)
        if not result['error_count']:
            prevent_locked(read_locked_months(db), *(row['data']['business_date'] for row in result['rows']))
        if not compare_digest(result['token'], token):
            raise HTTPException(409, '文件、默认资料或仓库记录已有变化，请重新预览')
        if result['error_count'] or not result['rows']:
            raise HTTPException(422, '请先修正所有报错和冲突，再确认整批导入')
        sequence = wh.ledger_sequence(db, 'semi')
        now = business_now()
        for row in result['rows']:
            if row['action'] != 'NEW':
                continue
            sequence += 1
            child_request = uuid5(request_id, f"release-{row['row_number']}")
            body = row['data']
            payload = WarehouseDocumentRequest(factory_id=wh.FACTORY, request_id=child_request,
                expected_revision=sequence-1, kind='SEMI_RELEASE', **{**body, 'due_date': body['due_date'] or None})
            data = wh.request_body(payload)
            child_hash = wh.digest(['semi', actor.id, data])
            data['import_source'] = {'filename': filename, 'sheet': result['sheet'],
                                     'row_number': row['row_number'], 'region': result['region'], 'file_sha256': file_hash}
            identifier = 'SF-' + uuid4().hex[:20]
            entry = dict(id=identifier, kind='SEMI_RELEASE', data=data, sequence=sequence, business_date=data['business_date'])
            wh.apply_entry({}, entries, entry, 'semi')
            db.add(WarehouseOperation(id=identifier, factory_id=wh.FACTORY, warehouse='semi', sequence=sequence,
                request_id=str(child_request), request_hash=child_hash, kind='SEMI_RELEASE', business_date=data['business_date'],
                payload_json=wh.dump(data), actor_id=actor.id, actor_name=actor.display_name, occurred_at=now.isoformat()))
        batch = {k: result[k] for k in ('filename', 'sheet', 'region', 'new_count', 'skip_count')}
        batch.update(batch_no=f"导入-{now:%Y%m%d}-{sequence+1}", imported_at=now.isoformat(), actor_name=actor.display_name,
                     file_sha256=file_hash, rows=[dict(row_number=r['row_number'], action=r['action'],
                         source_no=r['data']['source_no'], source_line=r['data']['source_line']) for r in result['rows']])
        db.add(WarehouseOperation(id='SI-' + uuid4().hex, factory_id=wh.FACTORY, warehouse='semi', sequence=sequence+1,
            request_id=str(request_id), request_hash=signature, kind=EVENT, business_date=now.date().isoformat(),
            payload_json=wh.dump({'result': batch}), actor_id=actor.id, actor_name=actor.display_name, occurred_at=now.isoformat()))
        db.commit()
        return batch
    except ValidationError as exc:
        db.rollback()
        raise HTTPException(422, '放产资料校验失败，请修正后重新预览') from exc
    except Exception:
        db.rollback()
        raise


def history(db):
    wh.ensure_schema(db, 'semi')
    statement = select(WarehouseOperation.payload_json).where(WarehouseOperation.factory_id == wh.FACTORY,
        WarehouseOperation.warehouse == 'semi', WarehouseOperation.kind == EVENT).order_by(WarehouseOperation.sequence.desc())
    return [json.loads(value)['result'] for value in db.scalars(statement)]

