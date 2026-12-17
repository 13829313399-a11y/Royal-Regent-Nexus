"""SEASONS reservation/formal lanes in the user's three-sheet workbook.

Only explicit QF + product links consume an existing reservation. Reimporting
the same PO is a no-op; manual history, prices and inactive areas are retained.
"""
from copy import copy, deepcopy
from datetime import datetime
import re

from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.formula.translate import Translator
from openpyxl.styles import PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.formula import ArrayFormula

SHEETS = ('ITEM表', '接单表', '正单评审表')
INACTIVE = {'取消单', '取消订单', '已走货订单', '已走货'}
WORLD_MARKET_BASE_SKU = 'W81626'
WORLD_MARKET_RESERVATION_SKU = 'W81626-02'


def text(value):
    return str(value or '').strip()


def columns(sheet):
    return (5, 6, 8, 11) if sheet.title == 'ITEM表' else (4, 5, 7, 10)


def markers(sheet):
    result = {}
    ref, po, product, _ = columns(sheet)
    for r in range(4, sheet.max_row + 1):
        if any(sheet.cell(r, c).data_type != 'f' and text(sheet.cell(r, c).value) for c in (ref, product)):
            continue
        label = text(sheet.cell(r, 1).value)
        if label in INACTIVE | {'预备单'}:
            result.setdefault(label, r)
    return result


def boundary(sheet):
    positions = markers(sheet)
    return min((r for key, r in positions.items() if key in INACTIVE), default=sheet.max_row + 1)


def entries(sheet, *, active=True):
    ref, po, product, qty = columns(sheet)
    end = boundary(sheet) if active else sheet.max_row + 1
    result = []
    for r in range(4, end):
        sku = text(sheet.cell(r, product).value).upper()
        po_value = text(sheet.cell(r, po).value).upper()
        reference = text(sheet.cell(r, ref).value).upper()
        if not sku or sheet.cell(r, product).data_type == 'f' or sku == '产品编号':
            continue
        qf = po_value if re.fullmatch(r'QF\d+(?:-\d+)?', po_value) else ''
        if not qf and re.fullmatch(r'QF\d+(?:-\d+)?', reference) and not po_value:
            qf = reference
        result.append(dict(cell=sheet.cell(r, product), po=po_value, ref=reference,
                           product=sku, qf=qf, quantity=sheet.cell(r, qty),
                           customer=sheet.cell(r, product - 1).value))
    return result


def note(row, message):
    from .customer_order_unified import _issue
    issues = row.setdefault('issues', [])
    if not any(issue.get('code') == 'seasons_reservation' and issue.get('message') == message for issue in issues):
        issues.append(_issue('warning', 'seasons_reservation', 'row', message))


def _customer_key(value):
    name = ' '.join(re.sub(r'[.,]', ' ', text(value).upper()).split())
    if name == 'ROSS PROCUREMENT INC':
        return 'ROSS'
    if name == 'WORLD MARKET MANAGEMENT SERVICES LLC':
        return 'WORLD MARKET'
    if name.startswith('WORLD MARKET '):
        return name
    return re.sub(r' (?:INC|LLC)$', '', name)


def _world_market_variant(workbook, qf, existing):
    """Match the documented SKU alias within one explicit QF and customer."""
    base, variant = WORLD_MARKET_BASE_SKU, WORLD_MARKET_RESERVATION_SKU
    paired = {}
    for name in SHEETS:
        sheet = workbook[name]
        records = existing if name == 'ITEM表' else entries(sheet, active=False)
        same_qf = [entry for entry in records if entry['qf'] == qf]
        candidates = [entry for entry in same_qf if entry['product'].startswith(base + '-')]
        if not candidates:
            continue
        if len(candidates) != 1:
            return {}, '对应多条预备单或排期货号版本'
        match = candidates[0]
        if match['cell'].row >= boundary(sheet) or any(entry['product'] == base for entry in same_qf):
            return {}, '排期货号存在历史或跨表冲突'
        if match['product'] != variant or _customer_key(match['customer']) != 'WORLD MARKET':
            return {}, '预备单货号或客名与已确认对应关系不一致'
        paired[name] = match
    if paired and len(paired) != len(SHEETS):
        return {}, '预备单在三张表中未对应'
    return paired, ''


def _reservation_quantities(entry, active_items, qf):
    """Read the original quantity and balance from known sheet formulas only."""
    from .customer_order_unified import _number
    from .huaxing_order_legacy.edu_grouped_export import reservation_balance
    value = entry['quantity'].value
    balance = reservation_balance(value)
    if balance is not None or not isinstance(value, str) or not value.startswith('='):
        return balance, balance
    expression = re.sub(r'\s+', '', value[1:])
    match = re.fullmatch(r'(\(*)([+\-\d.]+)((?:-K[1-9][0-9]*)*(?:\)-K[1-9][0-9]*)*)', expression, re.I)
    if not match:
        return None, None
    base = reservation_balance('=' + match[2])
    references = re.findall(r'K([1-9][0-9]*)', match[3], re.I)
    if base is None or expression.count(')') != len(match[1]) or len(set(references)) != len(references):
        return None, None
    sheet = entry['cell'].parent
    sku = entry['product']
    customer = _customer_key(entry['customer'])
    deductions = {
        str(item['cell'].row): _number(item['quantity'].value)
        for item in active_items
        if item['po'] and not item['qf'] and _sku_matches(sku, item['product'])
        and _customer_key(item['customer']) == customer
        and text(sheet.cell(item['cell'].row, 3).value).upper() == qf
    }
    if any(deductions.get(ref) is None or deductions[ref] <= 0 for ref in references):
        return None, None
    return base, base - sum(deductions[ref] for ref in references)


def _reservation_reimport(workbook, row, existing):
    from .customer_order_unified import _number
    qf, sku = _identity(row)
    customer = _customer_key(row.get('customer_name'))
    if not qf or not sku:
        return False, ''
    if customer == 'WORLD MARKET' and sku == WORLD_MARKET_BASE_SKU:
        paired, reason = _world_market_variant(workbook, qf, existing)
    else:
        paired, reason = _select(workbook, _inventory(workbook), qf, sku, customer)
    if reason:
        return True, f'{qf} / {sku} 的{reason}，本次 QF 另列待补资料，不新增预备单。'
    if not paired:
        return False, ''
    end = boundary(workbook['ITEM表'])
    active = [entry for entry in existing if entry['cell'].row < end]
    prior, _ = _reservation_quantities(paired['ITEM表'], active, qf)
    if prior is None or prior != _number(row.get('quantity')):
        return True, (f"{qf} / {paired['ITEM表']['product']} 的原预备数量不同或无法核实，"
                      '保留排期余量，本次 QF 另列待补资料，不重复新增。')
    return True, ''


def _identity(row):
    return text(row.get('po_no')).upper(), text(row.get('product_no')).upper()


def _quantity_link(entry):
    """Only a simple proportional reference is a component, never a budget."""
    value = text(entry['quantity'].value).replace('$', '').replace(' ', '').upper()
    return re.fullmatch(r'=K([1-9]\d*)/([1-9]\d*)(?:\*([1-9]\d*))?', value)


def _sku_matches(product, sku):
    return product == sku or bool(re.fullmatch(r'[A-Z]+\d+', sku)
                                  and re.fullmatch(re.escape(sku) + r'(?:-\d{1,2}|混装)', product))


def _inventory(workbook):
    return {name: entries(workbook[name], active=False) for name in SHEETS}


def _template_formula(cell, sheet, col):
    """Recognize generated links and the original two-key template lookup, not custom math."""
    if cell.data_type != 'f':
        return False
    value = getattr(cell.value, 'text', cell.value)
    if not isinstance(value, str):
        return False
    value = value.replace("'", '').replace('$', '')
    ref = rf'{sheet}!{col}[1-9]\d*'
    return (bool(re.fullmatch(rf'=(?:{ref}|IF\(LEN\(({ref})\)=0,"",\1\))', value, re.I))
            or (value.startswith(f'=IF(OR(LEN(D{cell.row})=0,LEN(G{cell.row})=0,COUNTIFS(')
                and f'INDEX({sheet}!{col}4:' in value and value.endswith(',""))')))


def _select(workbook, inventory, qf, sku, customer):
    """The order-number suffix belongs to ITEM C, not the SKU in H."""
    paired = {}
    for name, records in inventory.items():
        same = [e for e in records if e['qf'] == qf and _sku_matches(e['product'], sku)]
        exact = [e for e in same if e['product'] == sku]
        choices = exact or same
        if not choices:
            continue
        if len(choices) != 1:
            return {}, '有多条预备单或货号版本'
        entry = choices[0]
        if entry['cell'].row >= boundary(workbook[name]):
            return {}, '预备单已取消或已走货'
        if _customer_key(entry['customer']) != customer or (not exact and not customer):
            return {}, '预备单客名与正式单不一致或缺失'
        if entry['ref'] and entry['ref'] != qf:
            return {}, '预备单 SO 与 QF 不一致'
        paired[name] = entry
    if not paired:
        return {}, ''
    if len(paired) != 3 or len({e['product'] for e in paired.values()}) != 1:
        return {}, '预备单在三张表中未唯一对应'
    contracts = {text(workbook[name].cell(entry['cell'].row, 4 if name == 'ITEM表' else 3).value)
                 for name, entry in paired.items()}
    if len(contracts) != 1 or len({e['ref'] for e in paired.values()}) != 1:
        return {}, '三表的预备单合同或 SO 不一致'
    for name in SHEETS[1:]:
        quantity = paired[name]['quantity']
        if quantity.value not in (None, '') and not _template_formula(quantity, 'ITEM表', 'K'):
            return {}, '汇总表数量经人工填写或公式无法核实'
    i = paired['ITEM表']['cell'].row
    item = workbook['ITEM表']
    production = text(item.cell(i, 3).value).upper()
    if text(item.cell(i, 2).value) != 'QF预备单' or (
            production.startswith('QF') and not re.fullmatch(re.escape(qf) + r'(?:-\d+)?', production)):
        return {}, '订单类型或生产单号与 QF 不一致'
    return paired, ''


def _reservation_link(workbook, row, inventory):
    from .customer_order_unified import _number
    qf = text(row.get('_seasons_qf')).upper()
    po, sku = _identity(row)
    qty = _number(row.get('quantity'))
    if (not qf or not row.get('_seasons_explicit_qf') or row.get('_seasons_conflicting_qf')
            or not po or not sku or not qty or qty < 0):
        return {}, ''
    customer = _customer_key(row.get('customer_name'))
    items = inventory['ITEM表']
    paired, reason = _select(workbook, inventory, qf, sku, customer)
    if (not reason and customer == 'WORLD MARKET' and sku == WORLD_MARKET_BASE_SKU
            and not any(e['qf'] == qf and e['product'] == sku for e in items)):
        paired, reason = _world_market_variant(workbook, qf, items)
    if reason:
        return {}, f'{qf} / {sku} 的{reason}，本次只新增正式单，不扣数。'
    if not paired:
        other_qfs = sorted({e['qf'] for e in items if e['qf'] and e['qf'] != qf
                            and e['product'] == sku and customer and _customer_key(e['customer']) == customer
                            and e['cell'].row < boundary(workbook['ITEM表'])})
        if other_qfs:
            return {}, f'正式 PO 引用 {qf}，当前排期同货号 {sku} 的预备单为 {"、".join(other_qfs)}，单号不同，本次不扣数。'
    return paired, ''


def _batch_conflicts(rows):
    groups = {}
    for row in rows:
        signature = tuple(text(row.get(k)) for k in (
            'quantity', 'reference_no', 'contract_no', 'customer_name', '_seasons_qf', '_seasons_conflicting_qf',
            '_seasons_explicit_qf', 'requested_ship_date', 'unit_price_hkd'))
        groups.setdefault(_identity(row), set()).add(signature)
    return {key for key, values in groups.items() if len(values) > 1} | {
        _identity(row) for row in rows if row.get('_seasons_source_difference')}


def _components(workbook, inventory, parent, pair, formal):
    """Resolve the entire assortment before changing any cells, regardless of PDF order."""
    from .customer_order_unified import _number
    head = pair['ITEM表']
    qf = head['qf']
    customer = _customer_key(head['customer'])
    po, _ = _identity(parent)
    oc = text(parent.get('reference_no'))
    if not oc or not customer:
        return {}
    parts = {}
    total = 0
    for e in inventory['ITEM表']:
        ratio = _quantity_link(e)
        if not ratio or int(ratio[1]) != head['cell'].row:
            continue
        candidates = [r for (p, sku), r in formal.items() if p == po and _sku_matches(e['product'], sku)]
        if len(candidates) != 1:
            return {}
        r = candidates[0]
        key = _identity(r)
        if (key in parts or key == _identity(parent) or text(r.get('reference_no')) != oc
                or text(r.get('contract_no')) != text(parent.get('contract_no'))
                or r.get('_seasons_source_sha256') != parent.get('_seasons_source_sha256')
                or _customer_key(r.get('customer_name')) != customer
                or text(r.get('_seasons_qf')).upper() not in ('', qf)
                or r.get('_seasons_conflicting_qf')):
            return {}
        selected, _ = _select(workbook, inventory, qf, key[1], customer)
        quantity = _number(r.get('quantity'))
        if (not selected or selected['ITEM表'] is not e or not quantity or quantity < 0
                or quantity * int(ratio[2]) != _number(parent['quantity']) * int(ratio[3] or 1)):
            return {}
        total += quantity
        parts[key] = selected
    return parts if total == _number(parent['quantity']) else {}


def _missed_sources(workbook):
    """Only an original generation receipt AND that batch's explicit no-debit notice count."""
    result = set()
    names = workbook.sheetnames
    starts = [i for i, name in enumerate(names) if re.fullmatch(r'生成说明\d*', name)]
    for start, end in zip(starts, starts[1:] + [len(names)]):
        name = names[start]
        # Tabs are independently numbered. A generation may have no issues sheet.
        sheets = [t for t in names[start + 1:end] if re.fullmatch(r'待核对资料\d*', t)]
        if len(sheets) != 1 or workbook[name]['B2'].value != '已按客户格式生成，问题另列供核对':
            continue
        pending = sheets[0]
        hashes = {}
        for label, source, algorithm, digest in workbook[name].iter_rows(max_col=4, values_only=True):
            if label == '原文件' and algorithm == 'SHA256' and re.fullmatch('[0-9a-f]{64}', text(digest)):
                hashes.setdefault(source, set()).add(digest)
        for source, sku, field, msg in workbook[pending].iter_rows(max_col=4, values_only=True):
            if (field == 'row' and msg == 'QF 关系或余量未能唯一确认，本次只新增正式单，不扣其他预备单。'
                    and len(hashes.get(source, ())) == 1):
                result.add((source, next(iter(hashes[source])), sku))
    return result


def _unlinked_orders(workbook, inventory, formal, diagnostics):
    """Never infer an unused budget from a matching PO alone or rewrite the formal row."""
    from .customer_order_unified import _number
    receipts = _missed_sources(workbook)
    found = {}
    if not receipts:
        return found
    limits = {s: markers(workbook[s]).get('预备单', 0) for s in SHEETS}
    for key, row in formal.items():
        if (row.get('source_po_file_name'), row.get('_seasons_source_sha256'), key[1]) not in receipts:
            continue
        selected = {}
        for name, records in inventory.items():
            hits = [e for e in records if (e['po'], e['product']) == key]
            if len(hits) != 1 or hits[0]['cell'].row >= limits[name]:
                break
            e = hits[0]
            contract = workbook[name].cell(e['cell'].row, 4 if name == 'ITEM表' else 3).value
            if (not e['ref'] or e['ref'] != text(row.get('reference_no')).upper()
                    or text(contract) != text(row.get('contract_no'))
                    or _customer_key(e['customer']) != _customer_key(row.get('customer_name'))):
                break
            selected[name] = e
        if len(selected) != len(SHEETS):
            continue
        item = selected['ITEM表']
        i = item['cell'].row
        if (workbook['ITEM表'].cell(i, 2).value != '正式PO' or not _formal_same(workbook, row, item)
                or _number(workbook['接单表'].cell(selected['接单表']['cell'].row, 14).value) != _number(row.get('unit_price_hkd'))
                or bool(workbook['ITEM表'].cell(i, 26).value) != bool(row.get('requested_ship_date'))
                or any(re.search(rf'\bK{i}\b', text(e['quantity'].value).replace('$', ''), re.I)
                       for e in inventory['ITEM表'] if e['qf'])):
            continue
        for name in SHEETS[1:]:
            cell = selected[name]['quantity']
            if not _template_formula(cell, 'ITEM表', 'K') and _number(cell.value) != _number(row['quantity']):
                diagnostics[key] = f'{name} {cell.coordinate} 的正式单数量与原单不符或无法核实，保留现有记录，不补扣预备单。'
                break
        else:
            found[key] = selected
    return found


def _untouched(workbook, pair, qty):
    from .customer_order_unified import _number
    return (_number(pair['ITEM表']['quantity'].value) == qty and all(
        pair[s]['cell'].row > markers(workbook[s]).get('预备单', workbook[s].max_row) for s in SHEETS))


def _plan(workbook, rows):
    """Map each PO line once. Component formulas follow their parent without another subtraction."""
    from .customer_order_unified import _number
    inventory = _inventory(workbook)
    active_end = boundary(workbook['ITEM表'])
    items = inventory['ITEM表']
    active = [e for e in items if e['cell'].row < active_end]
    conflicts = _batch_conflicts(rows)
    formal = {_identity(r): r for r in rows if r.get('order_type') == '正式PO'}
    existing = {(e['po'], e['product']) for entries_by_sheet in inventory.values() for e in entries_by_sheet}
    summary_only = existing - {(e['po'], e['product']) for e in items}
    plan, diagnostics, balances = {}, {}, {}
    repair = _unlinked_orders(workbook, inventory, formal, diagnostics)
    for key, row in formal.items():
        if key in conflicts or (key in existing and key not in repair):
            continue
        pair, reason = _reservation_link(workbook, row, inventory)
        if not pair:
            if reason:
                diagnostics[key] = reason
            continue
        head = pair['ITEM表']
        if key in repair and (head['product'] == key[1] or not _untouched(workbook, pair, _number(row['quantity']))):
            continue
        if _quantity_link(head):
            diagnostics[key] = '预备数量由混装总行计算，未单独扣数。请核对同一 PO 的混装明细。'
            continue
        parts = {}
        if head['product'].endswith('混装'):
            parts = _components(workbook, inventory, row, pair, formal)
            complete = (parts.keys() <= repair.keys() if key in repair
                        else not parts.keys() & existing)
            if not parts or not complete or parts.keys() & (conflicts | plan.keys()):
                diagnostics[key] = '混装总行与子件的单号、货号或数量比例未能完整对应，整组不扣数。'
                continue
        i = head['cell'].row
        if i not in balances:
            _, balances[i] = _reservation_quantities(head, active, head['qf'])
        quantity = _number(row['quantity'])
        if balances[i] is None or balances[i] < quantity:
            diagnostics[key] = f"{head['qf']} / {head['product']} 的预备余量不足或无法核实，本次只新增正式单，不扣数。"
            continue
        balances[i] -= quantity
        plan[key] = (pair, True)
        for part, matched in parts.items():
            plan[part] = (matched, False)
    return plan, diagnostics, {key: repair[key] for key in plan if key in repair}, summary_only

def _old_filename_entries(existing, row):
    legacy = row.get('_seasons_legacy_fields') or {}
    current = row.get('_seasons_source_fields') or {}
    old_po, po = text(legacy.get('po_no')).upper(), text(row.get('po_no')).upper()
    if (row.get('order_type') != 'QF预备单' or not old_po or old_po == po
            or row.get('po_no') != current.get('po_no')):
        return []
    return [e for e in existing if e['po'] == old_po and e['product'] == text(row.get('product_no')).upper()]


_OLD_FILENAME_NOTICE = ('原排期已有文件名旧 QF 号的同货号明细，正文单号已更正；'
                        '本次另列待补资料，不重复增加业务数量。请核对旧排期编号后重新生成。')


def old_filename_conflict(workbook, row):
    existing = entries(workbook['ITEM表'], active=False)
    if any(e['po'] == text(row.get('po_no')).upper() and e['product'] == text(row.get('product_no')).upper()
           for e in existing):
        return False
    if _old_filename_entries(existing, row):
        note(row, _OLD_FILENAME_NOTICE)
        return True
    return False


def hold_old_filename_rows(workbook, rows):
    pending = [row for row in rows if old_filename_conflict(workbook, row)]
    write_pending_rows(workbook, pending)
    return [row for row in rows if row not in pending]


def _already_linked(workbook, existing, row, match):
    """On replay only suppress missing-budget notices proven false by the current formula."""
    i = match['cell'].row
    sheet = workbook['ITEM表']
    end = boundary(sheet)
    if i >= end or not _formal_same(workbook, row, match):
        return False
    for entry in existing:
        if (not entry['qf'] or entry['cell'].row >= end
                or not _sku_matches(entry['product'], match['product'])
                or _customer_key(entry['customer']) != _customer_key(row.get('customer_name'))
                or text(row.get('_seasons_qf')).upper() not in ('', entry['qf'])):
            continue
        value = text(entry['quantity'].value).replace(' ', '').replace('$', '')
        if re.search(rf'-K{i}\b', value, re.I):
            return True
        ratio = _quantity_link(entry)
        if ratio and entry['cell'].row == i - 1:
            parent = int(ratio[1])
            if parent >= end or not text(sheet.cell(parent, 8).value).endswith('混装'):
                continue
            for ref in re.findall(r'-K(\d+)', text(sheet.cell(parent, 11).value)):
                if int(ref) < end and text(sheet.cell(int(ref), 6).value) == match['po']:
                    return True
    return False


_SUMMARY_ONLY = '汇总表或历史区已有此单及货号，但 ITEM 未能对应。另列待补资料，不重复新增或扣数。'


def _preview_plan(workbook, rows):
    # Match the exporter's QF-first order when reservations and POs arrive together.
    reservations = [row for row in rows if row.get('order_type') == 'QF预备单']
    if reservations and any(row.get('order_type') == '正式PO' for row in rows):
        from io import BytesIO
        from openpyxl import load_workbook
        buf = BytesIO()
        workbook.save(buf)
        preview = load_workbook(buf)
        try:
            export_rows(preview, deepcopy(reservations))
            return _plan(preview, rows)
        finally:
            preview.close()
    return _plan(workbook, rows)


def annotate(workbook, rows, warnings=None):
    """Expose existing-row and explicit-link behavior before generation."""
    existing = entries(workbook['ITEM表'], active=False)
    plan, diagnostics, repair, summary_only = _preview_plan(workbook, rows)
    resolved, unresolved = set(), set()
    conflicts = _batch_conflicts(rows)
    batch_reservations = {(text(row.get('po_no')).upper(), text(row.get('product_no')).upper())
                          for row in rows if row.get('order_type') == 'QF预备单'}
    for row in rows:
        sku, po = text(row.get('product_no')).upper(), text(row.get('po_no')).upper()
        matches = [e for e in existing if e['product'] == sku and e['po'] == po and po]
        if not matches and _old_filename_entries(existing, row):
            note(row, _OLD_FILENAME_NOTICE)
        if not matches and row.get('order_type') == 'QF预备单':
            _, diagnostic = _reservation_reimport(workbook, row, existing)
            if diagnostic:
                note(row, diagnostic)
        if (po, sku) in repair:
            note(row, '原排期记录本行未扣数，已核对同一原件。本次沿用已有正式单，补齐对应预备单关联，混装仅扣总行。')
        elif matches:
            note(row, '当前排期已有此单及货号；相同单据不重复新增、不重复扣预备数量。差异保留提醒。')
        if row.get('order_type') == '正式PO':
            key = (po, sku)
            qf = text(row.get('_seasons_qf')).upper()
            if key in summary_only:
                unresolved.add((qf, sku))
                note(row, _SUMMARY_ONLY)
            elif key in plan or (key not in conflicts and len(matches) == 1
                               and _already_linked(workbook, existing, row, matches[0])):
                resolved.add((qf, sku))
            else:
                unresolved.add((qf, sku))
                if key in diagnostics:
                    note(row, diagnostics[key])
                elif not row.get('_seasons_explicit_qf'):
                    note(row, '未从本产品原单识别到唯一 QF 号；可生成正式单，不猜测或扣减其他预备单。')
                elif not matches and (qf, sku) not in batch_reservations and key not in conflicts:
                    note(row, 'QF 关系或余量未能唯一确认，本次只新增正式单，不扣其他预备单。')
        if any(e['qf'] and e['ref'] != e['qf'] for e in matches):
            note(row, '排期 SO 与客户 QF 不一致；按本次原单及排期 P/O 号校正对应 SO，保留人工价格和其他资料。')

    if warnings is not None:
        # The parser only saw PO documents. Retract a missing-QF message
        # only when every occurrence is now backed by the uploaded workbook.
        obsolete = {f'{qf} / {sku} 未提供对应QF预备数量，剩余数量未知，请另行核对预备单扣减'
                    for qf, sku in resolved - unresolved}
        warnings[:] = [warning for warning in warnings if warning not in obsolete]


def _reserve_section(workbook, sheet):
    found = markers(sheet).get('预备单')
    if found:
        return found
    from .huaxing_order_legacy.edu_grouped_export import _insert
    start = boundary(sheet)
    _insert(workbook, sheet, start, 2)
    for c in range(1, sheet.max_column + 1):
        cell = sheet.cell(start, c)
        cell._style = copy(sheet.cell(start + 2, c)._style)
        cell.fill = PatternFill('solid', fgColor='FDE9E9')
    sheet.cell(start, 1, '预备单')
    return start


def _append(workbook, sheet, reservation=False, after=None, clone=True):
    from .customer_order_unified import _copy_template_row
    from .huaxing_order_legacy.edu_grouped_export import _insert
    reserve = _reserve_section(workbook, sheet)
    lo, hi = (reserve + 1, boundary(sheet)) if reservation else (4, reserve)
    candidates = [e['cell'] for e in entries(sheet) if lo <= e['cell'].row < hi]
    # Do not put a new row below the subtotal or consume a user's note-only row.
    totals = [r for r in range(lo, hi) if any(
        c.data_type != 'f' and re.fullmatch(r'(?:订单\+预备单总计|订单总计|合计|总计)[:：]?', text(c.value))
        for c in sheet[r])]
    end = min(totals, default=hi)
    occupied = [r for r in range(lo, end) if any(c.value not in (None, '') and c.data_type != 'f' for c in sheet[r])]
    start = after + 1 if after is not None else max(occupied, default=lo - 1) + 1
    source = candidates[-1] if candidates else next((e['cell'] for e in entries(sheet)), sheet.cell(4, 1))
    _insert(workbook, sheet, start, 1)
    if clone:
        _copy_template_row(sheet, source.row, start)
    return start


def _replace_single_reference(formula, formula_sheet, target, old, new):
    """Move explicit references; section SUM ranges intentionally stay in lane."""
    if str(old) not in formula or (formula_sheet != target and target not in formula):
        return formula
    tokens = Tokenizer(formula).items
    for token in tokens:
        if token.type != 'OPERAND' or token.subtype != 'RANGE':
            continue
        match = re.fullmatch(r"(?:(?P<sheet>'(?:[^']|'')+'|[^!]+)!)?(?P<col>\$?[A-Z]{1,3})(?P<abs>\$?)(?P<row>\d+)(?::(?P<col2>\$?[A-Z]{1,3})(?P<abs2>\$?)(?P<row2>\d+))?", token.value)
        if not match:
            continue
        name = (match['sheet'] or formula_sheet).strip("'").replace("''", "'")
        if name == target and int(match['row']) == old and (not match['row2'] or int(match['row2']) == old):
            prefix = match['sheet'] + '!' if match['sheet'] else ''
            token.value = f"{prefix}{match['col']}{match['abs']}{new}"
            if match['row2']:
                token.value += f":{match['col2']}{match['abs2']}{new}"
    return '=' + ''.join(t.value for t in tokens)


def _move_to_formal(workbook, sheet, entry, *, before=None):
    old_cell = entry['cell']
    if old_cell.row < markers(sheet)['预备单']:
        return old_cell.row
    new = _append(workbook, sheet, after=before - 1 if before else None, clone=False)
    old = old_cell.row
    for source in list(sheet[old]):
        dest = sheet.cell(new, source.column)
        dest._style = copy(source._style)
        dest.comment = copy(source.comment)
        dest._hyperlink = copy(source.hyperlink)
        if dest._hyperlink is not None:
            dest._hyperlink.ref = dest.coordinate
        value = copy(source.value)
        if isinstance(value, ArrayFormula):
            value.ref = Translator('=' + value.ref, origin=source.coordinate).translate_formula(dest.coordinate)[1:]
        dest.value = value
        dest.data_type = source.data_type
        source.value = None
        source.comment = None
        source._hyperlink = None
    sheet.row_dimensions[new].height = sheet.row_dimensions[old].height
    for validation in sheet.data_validations.dataValidation:
        for area in list(validation.ranges.ranges):
            if area.min_row <= old <= area.max_row:
                validation.add(f'{get_column_letter(area.min_col)}{new}:{get_column_letter(area.max_col)}{new}')
    for conditional, rules in list(sheet.conditional_formatting._cf_rules.items()):
        for area in list(conditional.sqref.ranges):
            if area.min_row <= old <= area.max_row and not area.min_row <= new <= area.max_row:
                address = f'{get_column_letter(area.min_col)}{new}:{get_column_letter(area.max_col)}{new}'
                for rule in rules:
                    cloned = deepcopy(rule)
                    cloned.formula = [Translator('=' + value.lstrip('='), origin=f'{get_column_letter(area.min_col)}{area.min_row}').translate_formula(f'{get_column_letter(area.min_col)}{new}')[1:]
                                      if isinstance(value, str) and not value.isdigit() else value for value in (rule.formula or [])]
                    sheet.conditional_formatting.add(address, cloned)
    for ws in workbook:
        for cell in list(ws._cells.values()):
            if cell.data_type == 'f':
                if isinstance(cell.value, ArrayFormula):
                    cell.value.text = _replace_single_reference(cell.value.text, ws.title, sheet.title, old, new)
                else:
                    cell.value = _replace_single_reference(cell.value, ws.title, sheet.title, old, new)
        for validation in ws.data_validations.dataValidation:
            for attr in ('formula1', 'formula2'):
                formula = getattr(validation, attr)
                if isinstance(formula, str) and formula.startswith('='):
                    setattr(validation, attr, _replace_single_reference(formula, ws.title, sheet.title, old, new))
        for rules in ws.conditional_formatting._cf_rules.values():
            for rule in rules:
                rule.formula = [_replace_single_reference('=' + value.lstrip('='), ws.title, sheet.title, old, new)[1:]
                                if isinstance(value, str) else value for value in (rule.formula or [])]
        definitions = list(ws.defined_names.values()) + (list(workbook.defined_names.values()) if ws == sheet else [])
        for definition in definitions:
            formula = definition.attr_text
            if isinstance(formula, str):
                definition.attr_text = _replace_single_reference('=' + formula.lstrip('='), ws.title, sheet.title, old, new)[1:]
    entry['cell'] = sheet.cell(new, columns(sheet)[2])
    entry['quantity'] = sheet.cell(new, columns(sheet)[3])
    return new


def _fix_reference(workbook, row, match):
    qf = text(row.get('_seasons_qf')).upper()
    if not qf or match['qf'] != qf:
        return
    for name in SHEETS:
        sheet = workbook[name]
        matches = [e for e in entries(sheet) if e['qf'] == qf and e['product'] == match['product']]
        if len(matches) == 1:
            ref = columns(sheet)[0]
            sheet.cell(matches[0]['cell'].row, ref).value = qf
    match['ref'] = qf
    orders = [e for e in entries(workbook['接单表']) if e['qf'] == qf and e['product'] == match['product']]
    reviews = [e for e in entries(workbook['正单评审表']) if e['qf'] == qf and e['product'] == match['product']]
    if len(orders) == len(reviews) == 1:
        _link_template_price(workbook, orders[0]['cell'].row, reviews[0]['cell'].row)


def _link_template_price(workbook, order_row, review_row):
    cell = workbook['正单评审表'].cell(review_row, 14)
    if _template_formula(cell, '接单表', 'N'):
        ref = f"'接单表'!N{order_row}"
        formula = f'=IF(LEN({ref})=0,"",{ref})'
        if cell.value != formula:
            cell.value = formula


def _prices(workbook, row, numbers):
    from .customer_order_unified import _number
    order = workbook['接单表']
    r = numbers['接单表']
    order.cell(r, 14).value = _number(row.get('unit_price_hkd'))
    for name in ('接单表', '正单评审表'):
        sheet, n = workbook[name], numbers[name]
        if name != '接单表':
            ref = f"'接单表'!N{r}"
            sheet.cell(n, 14).value = f'=IF(LEN({ref})=0,"",{ref})'
        sheet.cell(n, 15).value = f'=IF(OR(LEN(J{n})=0,LEN(N{n})=0),"",ROUND(J{n}*N{n},2))'
        sheet.cell(n, 16).value = f'=IF(OR(LEN(N{n})=0,NOT(ISNUMBER($P$1)),$P$1<=0),"",N{n}/$P$1)'
        sheet.cell(n, 17).value = f'=IF(OR(LEN(J{n})=0,LEN(P{n})=0),"",ROUND(J{n}*P{n},2))'


def _formal_same(workbook, row, match):
    from .customer_order_unified import _number, _date_value
    sheet, r = workbook['ITEM表'], match['cell'].row
    if _number(row.get('quantity')) is None or _number(match['quantity'].value) != _number(row.get('quantity')):
        return False
    for value, column in ((row.get('reference_no'), 5), (row.get('contract_no'), 4),
                          (row.get('_seasons_qf') if row.get('_seasons_explicit_qf') else '', 3)):
        existing = text(sheet.cell(r, column).value).upper()
        if existing and text(value) and existing != text(value).upper():
            return False
    def normalized_date(value):
        return value.date() if isinstance(value, datetime) else _date_value(value)
    old_date, new_date = normalized_date(sheet.cell(r, 26).value), normalized_date(row.get('requested_ship_date'))
    if old_date and new_date and old_date != new_date:
        return False
    prices = [e for e in entries(workbook['接单表']) if e['po'] == match['po'] and e['product'] == match['product']]
    if len(prices) == 1:
        old = _number(workbook['接单表'].cell(prices[0]['cell'].row, 14).value)
        new = _number(row.get('unit_price_hkd'))
        if old is not None and new is not None and old != new:
            return False
    return True


def _enrich_product_fields(workbook, row, match):
    """Fill source gaps and recognizable parser artifacts, never manual values."""
    for name in SHEETS:
        sheet = workbook[name]
        matches = [e for e in entries(sheet) if e['po'] == match['po'] and e['product'] == match['product']]
        if len(matches) != 1:
            continue
        fields = [('product_name_en', 10 if name == 'ITEM表' else 9),
                  ('standard', 14 if name == 'ITEM表' else 13)]
        if name == 'ITEM表':
            fields.append(('packaging', 20))
        for field, col in fields:
            value = row.get(field)
            if not text(value):
                continue
            cell = sheet.cell(matches[0]['cell'].row, col)
            old = text(cell.value)
            artifact = (
                field == 'packaging' and bool(re.match(r'^Packing\s*(?:/ Cube)?\s*:', old, re.I))
                or field == 'product_name_en' and old.upper() in {
                    'SEASONS ORDER QUICK FORM', 'QUICK FORM', 'PURCHASE ORDER'}
            )
            if cell.value in (None, '') or artifact:
                cell.value = value


def _single_lookup(cell, source):
    """Recognize the single-cell lookup that silently blanks in engines without SINGLE."""
    value = cell.value
    if (not isinstance(value, ArrayFormula) or not isinstance(value.text, str)
            or value.ref not in (cell.coordinate, f'{cell.coordinate}:{cell.coordinate}')):
        return False
    # Excel can shift both ends of a lookup range when rows are inserted above it.
    row = cell.row
    return re.fullmatch(
        rf'=IF\(OR\(LEN\(D{row}\)=0,LEN\(G{row}\)=0,COUNTIFS\(ITEM表!E[0-9]+:E[0-9]+,D{row},'
        rf'ITEM表!H[0-9]+:H[0-9]+,G{row}\)<>1\),"",IFERROR\(_xlfn\.SINGLE\(IF\(LEN\(_xlfn\.SINGLE\('
        rf'(INDEX\(ITEM表!{source}[0-9]+:{source}[0-9]+,.+\))\)\)=0,"",\1\)\),""\)\)',
        value.text.replace("'", '').replace('$', ''), re.I) is not None


def _repair_summary_links(workbook):
    """Correct direct template links only, after the last move on all three sheets."""
    from collections import defaultdict
    indexed = {}
    for name in SHEETS:
        by_key = defaultdict(list)
        for e in entries(workbook[name]):
            cell = e['cell']
            contract = text(cell.parent.cell(cell.row, 4 if name == 'ITEM表' else 3).value)
            by_key[(contract, e['ref'], e['po'], _customer_key(e['customer']), e['product'])].append(cell.row)
        indexed[name] = by_key
    for key, positions in indexed['ITEM表'].items():
        if not key[2] or not all(len(indexed[s].get(key, [])) == 1 for s in SHEETS):
            continue
        target = positions[0]
        _link_template_price(workbook, indexed['接单表'][key][0], indexed['正单评审表'][key][0])
        for name in SHEETS[1:]:
            row = indexed[name][key][0]
            for col, source in zip('ABHIJKLMRS', 'ABIJKLMNYZ'):
                cell = workbook[name][f'{col}{row}']
                if _single_lookup(cell, source):
                    ref = f"'ITEM表'!{source}{target}"
                    cell.value = f'=IF(LEN({ref})=0,"",{ref})'
                    continue
                if cell.data_type != 'f' or not isinstance(cell.value, str):
                    continue
                ref_pattern = rf"('ITEM表'!|ITEM表!)(\$?{source}\$?)([1-9]\d*)"
                if not re.fullmatch(rf'=IF\(LEN\({ref_pattern}\)=0,"",\1\2\3\)', cell.value, re.I) and not re.fullmatch(
                        '=' + ref_pattern, cell.value, re.I):
                    continue
                cell.value = re.sub(ref_pattern, lambda m: m[1] + m[2] + str(target), cell.value, flags=re.I)


def _totals(workbook):
    for name in SHEETS[1:]:
        sheet = workbook[name]
        reserve, end = markers(sheet)['预备单'], boundary(sheet)
        for r in range(4, end):
            label = text(sheet.cell(r, 14).value)
            if re.fullmatch(r'(?:合计|总计)[:：]?', label):
                refs = [f'O{e["cell"].row}' for e in entries(sheet) if bool(e['qf']) == (r > reserve)]
                sheet.cell(r, 15).value = '=SUM(' + (','.join(refs) or '0') + ')'
            elif re.fullmatch(r'订单总计[:：]?', label):
                refs = [f'O{e["cell"].row}' for e in entries(sheet) if not e['qf']]
                sheet.cell(r, 15).value = '=SUM(' + (','.join(refs) or '0') + ')'
            elif re.fullmatch(r'订单\+预备单总计[:：]?', label):
                refs = [f'O{e["cell"].row}' for e in entries(sheet)]
                sheet.cell(r, 15).value = '=SUM(' + (','.join(refs) or '0') + ')'


def _apply_link(workbook, paired, deduct, formal_row):
    from .customer_order_unified import _number, _number_text
    cell = paired['ITEM表']['quantity']
    if deduct:
        value = cell.value
        expression = value[1:] if isinstance(value, str) and value.startswith('=') else _number_text(_number(value))
        cell.value = f'=({expression})-K{formal_row}'
    # Exact links avoid key-based lookups going blank on a source typo.
    for name in SHEETS[1:]:
        r = paired[name]['cell'].row
        for c, ic in ((10, 11), (12, 13)):
            ref = f"'ITEM表'!{get_column_letter(ic)}{cell.row}"
            summary = workbook[name].cell(r, c)
            if summary.value in (None, '') or _template_formula(summary, 'ITEM表', get_column_letter(ic)):
                summary.value = f'=IF(LEN({ref})=0,"",{ref})'


def export_rows(workbook, rows):
    from .customer_order_unified import _number, _write_item_row, _write_summary_row
    from .customer_order_huaxing_unified import write_extras, _mark_generated_row
    # Excel accepts lowercase k. The insertion engine only shifts uppercase
    # coordinates. Normalize simple local quantity formulas before any moves.
    for e in entries(workbook['ITEM表']):
        cell = e['quantity']
        if e['qf'] and isinstance(cell.value, str) and re.fullmatch(r'=[() \d.kK$+*/-]+', cell.value):
            cell.value = cell.value.replace('k', 'K')
    for name in SHEETS:
        _reserve_section(workbook, workbook[name])
    pending = []
    # Inspect the whole batch before mutating any reservation. File order must
    # not choose which of two differing versions gets to consume its quantity.
    ambiguous = _batch_conflicts(rows)
    plan = None
    # QFs uploaded together with formal POs must exist before consuming them.
    ordered = sorted(rows, key=lambda row: row.get('order_type') != 'QF预备单')
    for row in ordered:
        po, sku = _identity(row)
        if (po, sku) in ambiguous:
            pending.append(row)
            note(row, '本批同单同货号存在不同版本；差异另列待补资料，不按文件顺序选择数量或扣减预备单。')
            continue
        is_qf = row.get('order_type') == 'QF预备单'
        if not is_qf and plan is None:
            plan, diagnostics, repair, summary_only = _plan(workbook, rows)
        if not is_qf and (po, sku) in summary_only:
            note(row, _SUMMARY_ONLY)
            pending.append(row)
            continue
        all_existing = entries(workbook['ITEM表'], active=False)
        matches = [e for e in all_existing if e['product'] == sku and e['po'] == po and po]
        if not matches and _old_filename_entries(all_existing, row):
            pending.append(row)
            note(row, _OLD_FILENAME_NOTICE)
            continue
        if is_qf and not matches:
            reuse, diagnostic = _reservation_reimport(workbook, row, all_existing)
            if reuse:
                if diagnostic:
                    row['_seasons_qf_hold'] = diagnostic
                    pending.append(row)
                    note(row, diagnostic)
                continue
        if matches:
            if len(matches) == 1 and matches[0]['cell'].row < boundary(workbook['ITEM表']):
                match = matches[0]
                if is_qf:
                    old, new = _number(match['quantity'].value), _number(row.get('quantity'))
                    if old is not None and new is not None and old != new:
                        pending.append(row)
                        note(row, '本次 QF 数量与排期中的现有数量不同；保留原余量，修订另列待补资料。')
                        continue
                    _fix_reference(workbook, row, match)
                    # Existing reservation quantities may already be consumed;
                    # never reset them from the original QF or replace prices.
                    _enrich_product_fields(workbook, row, match)
                    continue
                if _formal_same(workbook, row, match):
                    if (po, sku) in diagnostics and (po, sku) not in plan:
                        note(row, diagnostics[(po, sku)])
                        continue
                    prior = repair.pop((po, sku), None)
                    if prior:
                        paired, deduct = plan[(po, sku)]
                        for name in SHEETS:
                            _move_to_formal(workbook, workbook[name], paired[name], before=prior[name]['cell'].row)
                        _apply_link(workbook, paired, deduct, match['cell'].row)
                    _enrich_product_fields(workbook, row, match)
                    continue
            pending.append(row)
            note(row, '排期已有此单但数量/身份不同；原行和预备余量保留，差异另列待补资料。')
            continue
        paired, deduct = (plan or {}).get((po, sku), ({}, False))
        if paired:
            for name in SHEETS:
                _move_to_formal(workbook, workbook[name], paired[name])
        elif not is_qf:
            note(row, diagnostics.get((po, sku)) or 'QF 关系或余量未能唯一确认，本次只新增正式单，不扣其他预备单。')
        numbers = {}
        for name in SHEETS:
            sheet = workbook[name]
            after = paired[name]['cell'].row if paired else None
            n = _append(workbook, sheet, reservation=is_qf, after=after)
            numbers[name] = n
            if name == 'ITEM表':
                _write_item_row(sheet, n, row)
                write_extras(sheet, n, row)
            else:
                _write_summary_row(sheet, n, row, item_row=numbers['ITEM表'], item_sheet=workbook['ITEM表'])
            if is_qf:
                # Keep new reservations at the workbook's fixed height after text fitting.
                sheet.row_dimensions[n].height = 25
            _mark_generated_row(sheet, n)
        _prices(workbook, row, numbers)
        if paired:
            _apply_link(workbook, paired, deduct, numbers['ITEM表'])
    _repair_summary_links(workbook)
    _totals(workbook)
    write_pending_rows(workbook, pending)


def write_pending_rows(workbook, pending):
    from .customer_order_unified import _write_item_row, _number
    if pending:
        # Differences are visible without counting competing versions as two
        # business orders or changing formal/reservation subtotals.
        from .customer_order_unified import ITEM_HEADERS
        name = 'ITEM待补资料'
        sheet = workbook[name] if name in workbook.sheetnames else workbook.create_sheet(name)
        for c, header in enumerate(ITEM_HEADERS, 1):
            sheet.cell(3, c, header)
        sheet.cell(3, 29, '资料提醒')
        for c, header in ((30, '本次原单单价HKD'), (31, '本次原单金额HKD'), (32, '来源文件'), (33, '本次关联QF')):
            sheet.cell(3, c, header)
        for row in pending:
            source = text(row.get('source_file_name') or row.get('source_po_file_name'))
            reason = row.get('_seasons_qf_hold')
            if reason and source and any(
                sheet.cell(r, 2).value == 'QF预备单'
                and text(sheet.cell(r, 6).value).upper() == text(row.get('po_no')).upper()
                and text(sheet.cell(r, 8).value).upper() == text(row.get('product_no')).upper()
                and _number(sheet.cell(r, 11).value) == _number(row.get('quantity'))
                and text(sheet.cell(r, 32).value) == source
                and text(sheet.cell(r, 33).value).upper() == text(row.get('_seasons_qf')).upper()
                for r in range(4, sheet.max_row + 1)
            ):
                continue
            n = max(4, sheet.max_row + 1)
            _write_item_row(sheet, n, row)
            sheet.cell(n, 29, reason or '同单存在不同记录；未覆盖原订单、未重复扣预备数量，也未计入三表合计。')
            sheet.cell(n, 30, _number(row.get('unit_price_hkd')))
            sheet.cell(n, 31, _number(row.get('amount_hkd')))
            sheet.cell(n, 32, source).data_type = 's'
            sheet.cell(n, 33, text(row.get('_seasons_qf'))).data_type = 's'
