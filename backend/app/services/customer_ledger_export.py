"""Read-only, factory-scoped projection of current order versions."""
from io import BytesIO
from zipfile import ZipFile

from fastapi import HTTPException

from . import customer_order_queries as queries
from . import customer_order_history_export as excel
from .customer_order_ledger import decimal_text

FACTORIES = {'huakang-a': '华康A', 'huakang-c': '华康C', 'huakang-d': '华康D',
             'huadeng': '华登', 'huaxing': '华兴'}
TRAIL = ('台账客户编码', '台账客户', '已走货数量', '未走货数量', '台账版本')
LIMIT = excel.history.MAX_ROWS - 10


def snapshot(db, factory, customer_code, view, q):
    line = queries.Line
    query = queries.statement(factory, customer_code=customer_code, view=view, q=q)
    groups = {'unshipped': [], 'cancelled': [], 'shipped': []}
    size = 0
    for index, row in enumerate(db.scalars(query.order_by(line.created_at, line.id).limit(LIMIT + 1)).yield_per(250)):
        if index >= LIMIT:
            raise HTTPException(422, '台账行数超过统一表上限，请按客户或关键字分批导出')
        data = {k: str(v) for k in (*excel.ITEM_FIELDS, *excel.EXTRA_FIELDS, 'note', 'source_notes', 'end_customer_po')
                if isinstance((v := row.data.get(k)), (str, int, float))}
        data.update(reference_no=row.reference_no, product_no=row.product_no,
                    customer_name=data.get('customer_name') or row.customer_name,
                    quantity=decimal_text(row.quantity) if row.quantity is not None else '')
        if row.customer_code == 'casdon':
            contract, po = data.get('contract_no'), data.get('po_no')
            if not po or po == contract:
                data['po_no'] = data.get('end_customer_po') or contract
        sent = row.shipped_quantity
        remaining = 0 if row.status == 'cancelled' else row.quantity - sent if row.quantity is not None else None
        section = ('cancelled' if row.status == 'cancelled' else
                   'shipped' if row.quantity and sent >= row.quantity else 'unshipped')
        size += sum(len(str(v)) for v in data.values())
        if size > 20_000_000:
            raise HTTPException(422, '台账内容过多，请缩小筛选范围后分批导出')
        groups[section].append((data, (row.customer_code, row.customer_name, sent, remaining, row.version)))
    if not any(groups.values()):
        raise HTTPException(422, '当前筛选没有可导出的订单')
    return groups


def _value(field, value):
    try:
        return excel._excel_value(field, value)
    except ValueError:
        return value  # Keep incomplete original dates visible for review.


def export_factory_heyuan(factory, groups):
    from xlsxwriter import Workbook
    output = BytesIO()
    title = FACTORIES[factory] + '订单数据台账 · 河源统一排期'
    note = '按台账最新版本导出。数量为订单总量，部分走货的订单保留在未走货区，详见表尾已走货及未走货数量。'
    with Workbook(output, {'default_date_format': 'yyyy-mm-dd', 'strings_to_formulas': False,
                           'strings_to_urls': False}) as book:
        head = (*excel.ORDER_HEADERS, '订单单价RMB', *TRAIL)
        detail = (*excel.ITEM_HEADERS, *excel.ITEM_EXTRA[:len(excel.EXTRA_FIELDS)], *TRAIL)
        summaries = [excel._sheet(book, name, title, head, note) for name in ('接单表', '正单评审表')]
        item = excel._sheet(book, 'ITEM表', title, detail, note)
        customers = set()
        for section, rows in groups.items():
            for table in (*summaries, item):
                table.append([excel.SECTIONS[section]], excel.AMBER)
            for data, trail in rows:
                customers.add(trail[0])
                memo = data.get('note') or data.get('source_notes')
                v = {k: _value(k, data.get(k)) for k in (*excel.ITEM_FIELDS, *excel.EXTRA_FIELDS)}
                for table in summaries:
                    table.append([*(v[k] for k in excel.ORDER_FIELDS), memo, v['unit_price_cny'], *trail])
                item.append([*(v[k] for k in excel.ITEM_FIELDS), None, memo,
                             *(v[k] for k in excel.EXTRA_FIELDS), *trail])
        for table in (*summaries, item):
            table.sheet.autofilter(2, 0, table.row - 1, len(detail if table is item else head) - 1)
        origin = excel._Table(book, '台账来源')
        origin.sheet.set_column(0, 2, 35)
        origin.append(['河源统一排期 · 订单台账', factory, next(iter(customers)) if len(customers) == 1 else '*'], excel.NAVY)
        origin.append(['多客户排期请按客户分别筛选后再迁入。'])
    result = output.getvalue()
    with ZipFile(output) as package:
        if len(result) > 45 * 1024**2 or sum(f.file_size for f in package.infolist()) > 150 * 1024**2:
            raise HTTPException(422, '导出内容超过统一表回读上限，请缩小筛选范围')
    return result
