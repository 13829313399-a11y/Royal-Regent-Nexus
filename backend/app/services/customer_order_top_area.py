"""Bound opted-in imports to the first order section of each sheet."""
from copy import deepcopy
import re

from openpyxl.utils import get_column_letter


_TOTALS = {"合计", "总计", "總計", "小计", "小計"}
_AMOUNT_TOTALS = {"接单金额合计", "正单合计"}
_SECTIONS = {"备料", "备料单", "备料订单", "已走货", "已走货订单", "取消单", "已验货未走货", "已验货未走货订单",
             "已出货", "已出货订单", "已取消", "已完成订单"}
_SUM = re.compile(
    r"^=\s*SUM\s*\(\s*(?P<start>\$?[A-Z]{1,3}\$?)(?P<first>\d+)"
    r"\s*:\s*(?P<end>\$?[A-Z]{1,3}\$?)(?P<last>\d+)\s*\)\s*$",
    re.I,
)


def _label(cell):
    if cell.data_type == "f" or not isinstance(cell.value, str):
        return ""
    return re.sub(r"[\s:：]+", "", cell.value)


def _local_detail_sum(cell, first_detail=4):
    """Prove a subtotal of this column's active detail rows, not a lookup."""
    if cell.data_type != "f" or not isinstance(cell.value, str):
        return None
    match = _SUM.fullmatch(cell.value)
    if not match:
        return None
    column = get_column_letter(cell.column)
    if any(match.group(part).replace("$", "").upper() != column for part in ("start", "end")):
        return None
    return match if int(match.group("first")) <= first_detail <= int(match.group("last")) < cell.row else None


def year_cancellation(label):
    return bool(re.fullmatch(r'20\d{2}年取消单', label))


def simba_cancellation(sheet, row, label):
    if not year_cancellation(label):
        return False
    keys = (4, 5, 6, 8, 11) if sheet.title == 'ITEM表' else (3, 4, 5, 7, 10)
    return not any(cell.value not in ('', None) for col in keys
                   if (cell := sheet._cells.get((row, col))) is not None)


def _simba_group_total(sheet, number):
    # Simba's active ITEM section has many per-product K subtotals. Neither
    # insert unrelated products into the first group nor reuse its total row.
    value = sheet.cell(number, 11).value
    match = _SUM.fullmatch(value) if isinstance(value, str) else None
    return (match and all(match.group(k).replace('$', '').upper() == 'K' for k in ('start', 'end'))
            and 4 <= int(match['first']) <= int(match['last']) == number - 1)


def boundary(sheet, first_detail=4, identity_columns=None, *, simba=False):
    """Return the first structural footer, excluding order types and remarks."""
    item_sheet = re.match(r"^(?:ITEM|ITEAM)", sheet.title, re.I)
    if identity_columns is None:
        identity_columns = (4, 5, 6, 8) if item_sheet else (3, 4, 5, 7)
    candidates = {}
    for (number, column), cell in list(sheet._cells.items()):
        if number < first_detail:
            continue
        label = _label(cell)
        if column <= 10 and label in _TOTALS:
            candidates[number] = True
        elif label in _TOTALS | _AMOUNT_TOTALS and any(_local_detail_sum(c, first_detail) for c in sheet[number]):
            # BuzzBee places its amount subtotal label in P, beyond the order
            # keys. A label alone could be an ordinary user-owned remark.
            candidates[number] = True
        elif column <= 2 and (label in _SECTIONS or (simba and column == 1 and simba_cancellation(sheet, number, label))):
            candidates.setdefault(number, False)
    for number in list(candidates):
        # A real order may itself have type 备料单 or a product named 合计.
        if any(
            sheet.cell(number, column).value not in (None, "")
            and sheet.cell(number, column).data_type != "f"
            and _label(sheet.cell(number, column)) not in _TOTALS | _AMOUNT_TOTALS | _SECTIONS
            for column in identity_columns
        ):
            del candidates[number]
    if simba and item_sheet:
        end = min((n for n, total in candidates.items() if not total), default=0)
        groups = [n for n, total in candidates.items() if total and n < end and _simba_group_total(sheet, n)]
        if len(groups) > 1:
            for n in groups:
                del candidates[n]
    if candidates:
        number = min(candidates)
        return number, candidates[number]
    from app.services.customer_order_unified import CustomerOrderUnifiedError
    raise CustomerOrderUnifiedError(f"{sheet.title} 未找到顶部正单区的合计或分区边界，请核对模板")


def extend_total(sheet, total_row, last_order_row):
    """Include reused/inserted detail rows in the first proven local SUM only."""
    for cell in sheet[total_row]:
        if cell.data_type != "f" or not isinstance(cell.value, str):
            continue
        match = _SUM.fullmatch(cell.value)
        if not match:
            continue
        column = get_column_letter(cell.column)
        if any(match.group(part).replace("$", "").upper() != column for part in ("start", "end")):
            continue
        first, last = int(match.group("first")), int(match.group("last"))
        if first <= 4 <= last < last_order_row < total_row:
            cell.value = (
                cell.value[:match.start("last")] + str(last_order_row)
                + cell.value[match.end("last"):]
            )


def insert_rows(workbook, target, start, amount):
    """Move rule references as well as the shared inserter's cells/ranges."""
    from app.services.huakang_a_order_legacy.unified_schedule import _insert_rows
    from app.services.huaxing_order_legacy.new_order_excel import _rewrite_formula_for_insert

    # An in-memory template may reuse one rule on multiple worksheets. Its
    # unqualified references belong to each owner, so separate those objects.
    owners = {}
    for sheet in workbook:
        collections = [
            *sheet.conditional_formatting._cf_rules.values(),
            sheet.data_validations.dataValidation,
        ]
        for collection in collections:
            for index, rule in enumerate(collection):
                owner = owners.setdefault(id(rule), sheet.title)
                if owner != sheet.title:
                    collection[index] = deepcopy(rule)
    conditional = [
        (sheet, rule, list(rule.formula))
        for sheet in workbook
        for rules in sheet.conditional_formatting._cf_rules.values()
        for rule in rules if rule.formula
    ]
    validations = [
        (sheet, validation, field, getattr(validation, field))
        for sheet in workbook
        for validation in sheet.data_validations.dataValidation
        for field in ("formula1", "formula2")
        if isinstance(getattr(validation, field), str) and getattr(validation, field)
    ]
    _insert_rows(workbook, target, start, amount)

    def rewrite(sheet, formula):
        leading_equals = formula.startswith("=")
        result = _rewrite_formula_for_insert(
            formula if leading_equals else "=" + formula,
            formula_sheet=sheet.title, target_sheet=target.title,
            # Rules are not subtotal cells: an adjacent range must not expand
            # merely because its formatting/validation region moved.
            formula_row=0, insert_row=start, amount=amount,
        )
        return result if leading_equals else result[1:]

    for sheet, rule, formulas in conditional:
        rule.formula = [rewrite(sheet, formula) for formula in formulas]
    for sheet, validation, field, formula in validations:
        setattr(validation, field, rewrite(sheet, formula))
