from __future__ import annotations

from app.services.customer_order_ai import reviewed as ai_reviewed

from copy import copy
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import math
import unicodedata
from tempfile import TemporaryDirectory
from typing import Any, Callable

import openpyxl
from app.services.sparse_worksheet import insert_rows as insert_sparse_rows
from openpyxl.formula.translate import Translator
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties
from openpyxl.worksheet.formula import ArrayFormula
from app.services.huakang_a_order_legacy import unified_schedule as huakang_unified
from app.services import customer_order_regional as regional
from app.services import customer_order_huaxing_unified as huaxing

from app.services.customer_order_buzzbee import (
    CustomerOrderWorkbookError,
    MAX_BATCH_PO_BYTES,
    MAX_BATCH_PO_FILES,
    MAX_PO_BYTES,
    DEFAULT_SCHEDULE_MAX_MB,
    schedule_max_mb,
)
from app.services.customer_order_manual import (
    apply_overrides_to_preview,
    decorate_manual_resolution_policy,
    mark_pending_information,
    pending_field_has_value,
)


PREVIEW_SCHEMA_VERSION = "customer-order-heyuan-unified-preview-v6"
TARGET_TEMPLATE = "HEYUAN_BUSINESS_UNIFIED_SCHEDULE_V1"
ITEM_SHEET = "ITEM表"
ORDER_SHEET = "接单表"
REVIEW_SHEET = "正单评审表"
SHEETS = (ORDER_SHEET, REVIEW_SHEET, ITEM_SHEET)

ORDER_HEADERS = (
    "客出单日期", "订单类型", "Contract No.", "SO#/Reference", "P/O#:",
    "客名", "产品编号", "产品中文名称", "产品英文名称", "數量", "装箱",
    "箱数", "国家标准", "单价HK", "金额HK", "单价USD", "总金额USD",
    "验货日期", "客要求走货期", "备注",
)
ITEM_HEADERS = (
    "客出单日期", "订单类型", "生产单号", "Contract No.", "SO#/Reference",
    "P/O#:", "客名", "产品编号", "产品中文名称", "产品英文名称", "數量",
    "装箱", "箱数", "国家标准", "说明书", "贴纸", "外箱贴纸", "箱唛",
    "布标规格", "包装", "日期码", "是否上系统", "放产日期", "抽板日期",
    "验货日期", "客要求走货期", "第三方公证行验货", "验货结果", "日期码", "备注",
)


class CustomerOrderUnifiedError(CustomerOrderWorkbookError):
    """The uploaded workbook is not the approved Heyuan unified schedule."""


@dataclass
class UnifiedHistoryRow:
    row: int
    source_sheet: str = 'ITEM表'
    received_date: str = ""
    order_type: str = ""
    production_no: str = ""
    contract_no: str = ""
    reference_no: str = ""
    po_no: str = ""
    customer_name: str = ""
    product_no: str = ""
    product_name_zh: str = ""
    product_name_en: str = ""
    quantity: str = ""
    units_per_carton: str = ""
    standard: str = ""
    packaging: str = ""
    date_code: str = ""
    requested_ship_date: str = ""
    unit_price_hkd: str = ""
    extras: dict[str, str] = field(default_factory=dict)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _key(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", _text(value).upper())


def _number(value: Any) -> Decimal | None:
    text = _text(value).replace(",", "")
    if not text:
        return None
    try:
        result = Decimal(text)
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def _number_text(value: Decimal | None, places: int | None = None) -> str:
    if value is None:
        return ""
    if places is not None:
        value = value.quantize(Decimal(1).scaleb(-places))
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _excel_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def _date_value(value: Any) -> Any:
    text = _text(value)
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return text


def _combined_hash(file_names: list[str], hashes: list[str]) -> str:
    if len(hashes) == 1:
        return hashes[0]
    payload = "\n".join(
        f"{name}:{digest}" for name, digest in zip(file_names, hashes, strict=True)
    )
    return sha256(payload.encode("utf-8")).hexdigest()


def _load_workbook(content: bytes, *, read_only: bool = False, data_only: bool = False,
                   max_mb: int = DEFAULT_SCHEDULE_MAX_MB):
    try:
        if not content.startswith(b"PK"):
            from app.services.customer_order_buzzbee import _decrypt_schedule
            content, _ = _decrypt_schedule(content)
        if len(content) > max_mb * 1024**2:
            raise ValueError(f"解密后的排期超过 {max_mb}MB 限制")
        from .order_workbook_compat import normalize_table_ranges
        content, _ = normalize_table_ranges(content)
        return openpyxl.load_workbook(BytesIO(content), data_only=data_only, read_only=read_only)
    except Exception as exc:
        raise CustomerOrderUnifiedError(f"无法读取河源业务统一排期：{exc}") from exc


def _normalized_header(value: Any) -> str:
    return re.sub(r"\s+", "", _text(value)).replace("：", ":")


def ensure_unified_schedule(
    schedule_file_name: str, schedule_content: bytes, *, factory_id: str = "", customer_code: str = "",
) -> None:
    if Path(schedule_file_name).suffix.lower() != ".xlsx":
        raise CustomerOrderUnifiedError("客户排期必须使用 .xlsx 格式的《河源业务统一排期》")
    max_mb = schedule_max_mb(factory_id, customer_code)
    if len(schedule_content) > max_mb * 1024**2:
        raise CustomerOrderUnifiedError(f"客户排期超过 {max_mb}MB 限制")
    workbook = _load_workbook(schedule_content, max_mb=max_mb,
                              read_only=regional.uses_huadeng_layout(factory_id, customer_code))
    try:
        if factory_id == 'huaxing' and customer_code == 'yinhui':
            from .customer_order_yinhui_unified import validate
            validate(workbook)
            return
        item_names = huaxing.item_sheets(workbook, customer_code) if huaxing.enabled(factory_id, customer_code) else [ITEM_SHEET]
        missing = [name for name in (ORDER_SHEET, REVIEW_SHEET, *item_names) if name not in workbook.sheetnames]
        if missing:
            raise CustomerOrderUnifiedError(
                "排期结构不匹配《河源业务统一排期》，缺少工作表：" + "、".join(missing)
            )
        expected_by_sheet = {
            ORDER_SHEET: ORDER_HEADERS[:19],
            REVIEW_SHEET: ORDER_HEADERS[:19],
            **{name: ITEM_HEADERS[:28] for name in item_names},
        }
        for sheet_name, expected in expected_by_sheet.items():
            worksheet = workbook[sheet_name]
            from .customer_order_jakks_unified import header_row
            header = header_row(worksheet) if regional.is_jakks(factory_id, customer_code) else 3
            actual = tuple(_normalized_header(value) for value in next(worksheet.iter_rows(
                min_row=header, max_row=header, max_col=len(expected), values_only=True)))
            normalized_expected = tuple(_normalized_header(value) for value in expected)
            if (factory_id, customer_code, sheet_name) == ('huaxing', 'shushupapa', REVIEW_SHEET) and actual != normalized_expected:
                second_header = tuple(_normalized_header(value) for value in next(worksheet.iter_rows(
                    min_row=4, max_row=4, max_col=len(expected), values_only=True)))
                if second_header == normalized_expected:
                    continue
            if actual != normalized_expected:
                first = next(
                    (
                        index + 1
                        for index, (left, right) in enumerate(zip(actual, normalized_expected, strict=True))
                        if left != right
                    ),
                    1,
                )
                raise CustomerOrderUnifiedError(
                    f"{sheet_name} 第{header}行公共字段不匹配（第{first}列应为“{expected[first - 1]}”）"
                )
    finally:
        workbook.close()


def is_unified_schedule(schedule_content: bytes, *, factory_id: str = "", customer_code: str = "") -> bool:
    try:
        workbook = _load_workbook(schedule_content, read_only=True, max_mb=schedule_max_mb(factory_id, customer_code))
    except Exception:
        return False
    try:
        return set(SHEETS).issubset(workbook.sheetnames) or set((ORDER_SHEET, REVIEW_SHEET, *huaxing.BUZZBEE_SHEETS)).issubset(workbook.sheetnames)
    finally:
        workbook.close()


def _marker_row(worksheet, *, simba=False) -> int:
    from .customer_order_top_area import simba_cancellation
    candidates = [row for (row, _), cell in worksheet._cells.items()
                  if row >= 4 and cell.column == 1 and _text(cell.value) == "取消单"]
    if simba:
        candidates.extend(row for (row, col), cell in worksheet._cells.items()
                          if col == 1 and row >= 4 and simba_cancellation(worksheet, row, _text(cell.value)))
    if candidates:
        return min(candidates)
    raise CustomerOrderUnifiedError(f"{worksheet.title} 未找到“取消单”边界")


def _history_so(sheet, row, column, simba):
    """Simba copies the same row's contract into SO, including in archived orders."""
    value = _text(sheet.cell(row, column).value)
    if simba and re.fullmatch(rf'=\$?{get_column_letter(column - 1)}\$?{row}', value, re.I):
        contract = sheet.cell(row, column - 1)
        if contract.data_type not in {'f', 'e'}:
            return _text(contract.value)
    return value


def read_unified_history(
    schedule_content: bytes, *, factory_id: str = "", customer_code: str = "", _workbook=None,
) -> list[UnifiedHistoryRow]:
    workbook = _workbook if _workbook is not None else _load_workbook(
        schedule_content, max_mb=schedule_max_mb(factory_id, customer_code))
    try:
        if huaxing.enabled(factory_id, customer_code):
            return huaxing.read_history(workbook, customer_code)
        huakang = huakang_unified.enabled(factory_id, customer_code)
        regional_mapping = regional.enabled(factory_id, customer_code)
        item_sheet = workbook[ITEM_SHEET]
        order_sheet = workbook[ORDER_SHEET]
        from .customer_order_jakks_unified import header_row
        header = header_row(item_sheet) if regional.is_jakks(factory_id, customer_code) else 3
        simba = (factory_id, customer_code) == ('huadeng', 'simba')
        marker = _marker_row(item_sheet, simba=simba)
        price_by_key: dict[tuple[str, str], str] = {}
        for row in range(4, _marker_row(order_sheet, simba=simba)):
            reference = _key(order_sheet.cell(row, 4).value)
            if huakang:
                reference = _key(huakang_unified.history_reference(
                    customer_code, _text(order_sheet.cell(row, 3).value),
                    _text(order_sheet.cell(row, 4).value), _text(order_sheet.cell(row, 5).value),
                ))
            elif regional_mapping:
                reference = _key(regional.history_reference(
                    factory_id, customer_code, _text(order_sheet.cell(row, 3).value),
                    _history_so(order_sheet, row, 4, simba), _text(order_sheet.cell(row, 5).value),
                ))
            product = _key(order_sheet.cell(row, 7).value)
            price = _text(order_sheet.cell(row, 14).value)
            if reference and product and price:
                price_by_key[(reference, product)] = price

        history: list[UnifiedHistoryRow] = []
        from .customer_order_jakks_unified import shipped_evidence
        extra_columns = huakang_unified.extra_columns(item_sheet, customer_code) if huakang else {}
        if regional_mapping:
            extra_columns = regional.extra_columns(item_sheet, factory_id, customer_code)
        remark_column = next((c.column for c in item_sheet._cells.values() if c.row == header and _normalized_header(c.value) == "备注"), None)
        for row in range(header + 1, (item_sheet.max_row + 1) if huakang or regional_mapping else marker):
            remark = _text(item_sheet.cell(row, remark_column).value) if remark_column else ""
            if "模拟数据" in remark:
                continue
            reference = _history_so(item_sheet, row, 5, simba)
            if huakang:
                reference = huakang_unified.history_reference(
                    customer_code, _text(item_sheet.cell(row, 4).value), reference,
                    _text(item_sheet.cell(row, 6).value),
                )
            elif regional_mapping:
                reference = regional.history_reference(
                    factory_id, customer_code, _text(item_sheet.cell(row, 4).value),
                    reference, _text(item_sheet.cell(row, 6).value),
                )
            product = _text(item_sheet.cell(row, 8).value)
            if not reference or not product:
                continue
            history.append(UnifiedHistoryRow(
                row=row,
                received_date=_text(item_sheet.cell(row, 1).value),
                order_type=_text(item_sheet.cell(row, 2).value),
                production_no=_text(item_sheet.cell(row, 3).value),
                contract_no=_text(item_sheet.cell(row, 4).value),
                reference_no=reference,
                po_no=_text(item_sheet.cell(row, 6).value),
                customer_name=_text(item_sheet.cell(row, 7).value),
                product_no=product,
                product_name_zh=_text(item_sheet.cell(row, 9).value),
                product_name_en=_text(item_sheet.cell(row, 10).value),
                quantity=regional.history_number(item_sheet.cell(row, 11), workbook, customer_code) if regional_mapping else _text(item_sheet.cell(row, 11).value),
                units_per_carton=regional.history_number(item_sheet.cell(row, 12), workbook, customer_code, pack=True) if regional_mapping else _text(item_sheet.cell(row, 12).value),
                standard=_text(item_sheet.cell(row, 14).value),
                packaging=_text(item_sheet.cell(row, 20).value),
                date_code=_text(item_sheet.cell(row, 21).value) or (
                    _text(item_sheet.cell(row, 29).value)
                    if _normalized_header(item_sheet.cell(header, 29).value) == "日期码" else ""
                ),
                requested_ship_date=_text(item_sheet.cell(row, 26).value),
                unit_price_hkd=price_by_key.get((_key(reference), _key(product)), ""),
                extras={
                    **({'archived': '1'} if (factory_id, customer_code) in _PRESERVE_DELIVERY_LOTS and row >= marker else {}),
                    **({'shipped_evidence': shipped_evidence(item_sheet, row, header)} if regional.is_jakks(factory_id, customer_code) else {}),
                    **{field: _text(item_sheet.cell(row, column).value)
                    for field, column in {**extra_columns, **({"manual": 15} if huakang and customer_code == "360" else {})}.items()
                    if item_sheet.cell(row, column).data_type != "f"}
                },
            ))
        return history
    finally:
        if _workbook is None:
            workbook.close()


def _unique_history_value(
    history: list[UnifiedHistoryRow], product_no: str, field: str, customer_name: str = "",
) -> str:
    product_key = _key(product_no)
    candidates = [row for row in history if _key(row.product_no) == product_key]
    customer_key = _key(customer_name)
    customer_matches = [row for row in candidates if customer_key and _key(row.customer_name) == customer_key]
    if customer_matches:
        candidates = customer_matches
    values = {_text(getattr(row, field)) for row in candidates if _text(getattr(row, field))}
    return next(iter(values)) if len(values) == 1 else ""


def _issue(
    severity: str, code: str, field: str, message: str, *, can_skip: bool = False,
    skip_label: str = "",
) -> dict[str, Any]:
    return {
        "severity": severity,
        "code": code,
        "field": field,
        "message": message,
        "can_skip": can_skip,
        "skip_key": "",
        "skip_label": skip_label,
    }


def _refresh_status(row: dict[str, Any]) -> None:
    status = (
        "blocked" if any(issue.get("severity") == "blocked" for issue in row["issues"])
        else "warning" if row["issues"] else "valid"
    )
    row["status"] = status
    row["status_label"] = {"valid": "可导出", "warning": "需复核", "blocked": "已阻断"}[status]


def _attach_available_fields(row: dict[str, Any], *sources: dict[str, Any]) -> dict[str, Any]:
    aliases = {
        "order_type": ("order_type", "document_type"),
        "production_no": ("production_no", "huaxing_po"),
        "manual": ("manual", "instructions", "instruction"),
        "label": ("label", "sticker"),
        "customer_label": ("customer_label", "outer_carton_sticker"),
        "carton_mark": ("carton_mark", "shipping_mark"),
        "fabric_label": ("fabric_label",),
        "date_code": ("date_code", "expected_date_code", "calculated_date_code"),
        "system_status": ("system_status", "on_system"),
        "release_date": ("release_date", "production_release_date"),
        "sample_date": ("sample_date",),
        "third_party_inspection": ("third_party_inspection", "inspection_company"),
        "inspection_result": ("inspection_result",),
    }
    for target, candidates in aliases.items():
        if _text(row.get(target)):
            continue
        for source in sources:
            value = next((_text(source.get(name)) for name in candidates if _text(source.get(name))), "")
            if value:
                row[target] = value
                break
    return row


_PRESERVE_DELIVERY_LOTS = {('huakang-a', 'strottman'), ('huadeng', 'zuru')}
_LOT_TEMPLATES = {'HUAKANG_A_STROTTMAN_PO_V1': '建文', 'HUADENG_ZURU_PO_V2': 'ZURU'}


def _existing_delivery_lots(row, matches):
    """A single PO line may already be scheduled as several delivery lots."""
    qty = _number(row.get('quantity'))
    reference, product = (_text(row.get(k)).upper() for k in ('reference_no', 'product_no'))
    if not (qty and qty > 0 and reference and product and matches):
        return False
    total = Decimal(0)
    for old in matches:
        pieces = _number(old.quantity)
        if (old.extras.get('archived') or not pieces or pieces <= 0 or old.product_no.upper() != product
                or old.reference_no.upper() != reference
                or (old.contract_no and old.contract_no.upper() != _text(row.get('contract_no')).upper())
                or (old.po_no and old.po_no.upper() != _text(row.get('po_no')).upper())
                or (old.customer_name and old.customer_name.upper() != _text(row.get('customer_name')).upper())):
            return False
        total += pieces
    return total == qty


def _enrich_row(
    row: dict[str, Any], history: list[UnifiedHistoryRow], customer_name: str, *, allow_history_price: bool = True,
) -> dict[str, Any]:
    row.setdefault("row_role", "detail")
    row.setdefault("parent_product_no", "")
    row.setdefault("issues", [])
    row["target_template"] = huaxing.TARGET_TEMPLATE if row.get('_huaxing_customer') else TARGET_TEMPLATE
    row.setdefault("item_sheet_name", ITEM_SHEET)
    row["customer_name"] = _text(row.get("customer_name")) or customer_name
    row["customer_country"] = _text(row.get("customer_country")) or " / ".join(
        value for value in (row["customer_name"], _text(row.get("country"))) if value
    )
    product_no = _text(row.get("product_no"))
    inherited = {
        "product_name_zh": "product_name_zh",
        "product_name_en": "product_name_en",
        "units_per_carton": "units_per_carton",
        "standard": "standard",
        "packaging": "packaging",
        "unit_price_hkd": "unit_price_hkd",
    }
    lot_customer = _LOT_TEMPLATES.get(row.get('input_template'))
    for target, source in inherited.items():
        # A different reference sheet must not supply another order's pack,
        # price or manufacturing requirements when the PO leaves them blank.
        if lot_customer and target != 'product_name_zh':
            continue
        if target == "unit_price_hkd" and not allow_history_price:
            continue
        if target == 'units_per_carton' and row.get('_casdon_pack_unresolved'):
            continue
        if target == 'units_per_carton' and row.get('_barter_pack_conflict'):
            continue
        if row.get('_zuru_special_pack') and target == 'units_per_carton':
            continue  # Historical packaging cannot establish this mixed order's unit basis.
        if row.get('_huakang_customer') == '360' and target in {'standard', 'packaging'}:
            continue
        if (row.get('_regional_customer') == 'ubtech' or row.get('_zuru_customer') or row.get('_jakks_supplementary') or row.get('price_basis') == 'incomplete' or row.get('_huaxing_customer') == 'shushupapa') and target == 'unit_price_hkd':
            continue
        if not _text(row.get(target)):
            candidates = history
            if row.get('_zuru_customer'):
                from .zuru_original import key as zuru_key
                candidates = [item for item in candidates if zuru_key(item.product_no) == zuru_key(product_no)]
            if (row.get('_huaxing_customer') == 'shushupapa' or row.get('_zuru_customer')) and target in {'units_per_carton', 'standard', 'packaging'}:
                candidates = [item for item in candidates if _key(item.customer_name) == _key(row['customer_name'])]
            value = _unique_history_value(candidates, product_no, source, row["customer_name"])
            if value:
                row[target] = value
                if target == 'unit_price_hkd':
                    row['_po_price_history_fields'] = ['unit_price_hkd']
                row.setdefault("lineage", {})[target] = (
                    f"河源业务统一排期 · 货号 {product_no} 唯一历史值"
                )

    quantity = _number(row.get("quantity"))
    units = _number(row.get("units_per_carton"))
    price = _number(row.get("unit_price_hkd"))
    if quantity is not None and units is not None and units > 0:
        row["carton_count"] = _number_text(quantity / units)
    if quantity is not None and price is not None:
        if not (row.get('_po_price_history_fields') and _text(row.get('amount_hkd'))):
            row["amount_hkd"] = _number_text(quantity * price, 2)
            if row.get('_po_price_history_fields'):
                row['_po_price_history_fields'].append('amount_hkd')

    reference_no = _text(row.get("reference_no")) or _text(row.get("contract_no")) or _text(row.get("po_no"))
    row["reference_no"] = reference_no
    # Optional source gaps stay visible after supported history enrichment.
    # Classification and inconsistent source evidence retain their own blockers.
    row["issues"] = [issue for issue in row["issues"] if not (
        issue.get("code") == "product_not_in_schedule"
        or (str(issue.get("code") or "").startswith("missing_")
            and issue.get("field") in {"contract_no", "reference_no"} and reference_no
            and not issue.get("requires_source_correction")
            and row.get("_huaxing_customer") != "edu")
    )]
    if row.get('_huaxing_customer') == 'edu' and any(huaxing.edu_order_key(row.get('contract_no'), row.get('po_no'))):
        for issue in row['issues']:
            if (str(issue.get('code', '')).startswith('missing_') and issue.get('field') in {'contract_no', 'po_no', 'customer_po'}
                    and not issue.get('requires_source_correction')):
                field = 'po_no' if issue['field'] == 'customer_po' else issue['field']
                issue.update(severity='warning', pending_information=True, field=field, can_skip=True, can_edit=True,
                    edit_field=field, edit_label='客户合同号' if issue['field']=='contract_no' else '客户PO', edit_input_type='text',
                    message='已有客户合同或PO可确认订单身份；另一项资料暂缺，可先保存，后续补充。')
    mark_pending_information(row)

    required = (
        ("contract_no", reference_no, "缺少 Contract No. / SO#/Reference"),
        ("product_no", product_no, "缺少产品编号"),
    )
    existing_fields = {
        _text(issue.get("field")) for issue in row["issues"] if issue.get("severity") == "blocked"
    }
    for field, value, message in required:
        if not value and field not in existing_fields:
            row["issues"].append(dict(_issue("blocked", f"missing_{field}", field, message), required_for_intake=True))

    if quantity is None or quantity <= 0:
        if not any(issue.get("field") == "quantity" and issue.get("severity") == "blocked" for issue in row["issues"]):
            row["issues"].append(_issue("blocked", "missing_quantity", "quantity", "数量必须为有效正数，请核对原单或补录。"))
    for issue in row["issues"]:
        if str(issue.get("code") or "").startswith("missing_") and issue.get("field") in {"contract_no", "reference_no", "product_no", "quantity"}:
            issue.update(required_for_intake=True, can_skip=False)

    identity = _order_identity(row, reference_no, product_no)
    matches = [
        item for item in history
        if identity[0] and identity[1]
        and _order_identity(row, item.reference_no, item.product_no) == identity
    ]
    if row.get('_huaxing_customer') == 'caixing':
        matches = [h for h in matches if _key(h.po_no) == _key(row.get('po_no'))]
        if row.get('caixing_mix_no'):
            if any(not h.extras.get('caixing_mix_no') for h in matches):
                row['issues'].append(_issue('warning', 'caixing_legacy_mix_unknown', 'caixing_mix_no',
                    '历史有同SO、PO及子货号但未记录MIX编号；本次保留各组明细，请核对是否已录入，未自动合并历史。'))
            matches = [h for h in matches if _key(h.extras.get('caixing_mix_no')) == _key(row['caixing_mix_no'])]
    if row.get('_huaxing_customer') == 'edu':
        matches = huaxing.edu_history_matches(row, [item for item in history if _key(item.product_no) == _key(product_no)])
    if row.get('_huaxing_customer') == 'barter' and len(matches) == 1:
        prior = matches[0]
        if (prior.reference_no == reference_no and prior.product_no == product_no
                and quantity is not None and _number(prior.quantity) == quantity):
            for field, title, old in (
                    ('po_no', '客 PO', prior.po_no),
                    ('requested_ship_date', '交期', prior.requested_ship_date[:10]),
                    ('unit_price_hkd', '港币单价', prior.extras.get('barter_price'))):
                new = _text(row.get(field))
                if not old or old.startswith('=') or new == old:
                    continue
                if field == 'unit_price_hkd' and _number(new) == _number(old):
                    continue
                source = f"接单表第 {prior.extras['barter_row']} 行" if field == 'unit_price_hkd' else f'{prior.source_sheet}第 {prior.row} 行'
                row['issues'].append(_issue('warning', 'barter_history_difference', field,
                    f'{title}原单识别为 {new or "空白"}，排期{source}为 {old}，请核对本页合同。'))
    if matches and lot_customer:
        locations = '、'.join(str(item.row) for item in matches)
        if _existing_delivery_lots(row, matches):
            row['issues'].append(_issue('warning', 'delivery_lots_existing', 'quantity',
                f'{lot_customer} ITEM表第 {locations} 行已有相同订单及完整货号，合计 {row["quantity"]} 件，保留原排期，不重复追加。'))
        else:
            row['issues'].append(_issue('warning', 'delivery_lots_review', 'quantity',
                f'{lot_customer} ITEM表第 {locations} 行有相近订单，数量、身份或状态需核对。保留原排期，本批另列待核对。'))
    elif matches and not any(
        issue.get("code") in {"duplicate_reference", "existing_order_line", "duplicate_existing_order"}
        for issue in row["issues"]
    ):
        existing_quantities = {_number(item.quantity) for item in matches}
        same_quantity = quantity is not None and quantity in existing_quantities
        row["issues"].append(_issue(
            "blocked",
            "duplicate_existing_order" if same_quantity else "existing_quantity_conflict",
            "contract_no" if same_quantity else "quantity",
            (
                f"统一排期 {matches[0].source_sheet}第 {matches[0].row} 行已有相同 {'客户合同/PO' if row.get('_huaxing_customer') == 'edu' else 'SO#/Reference'} 与产品"
                if same_quantity
                else f"统一排期已有相同 SO#/Reference 与产品，但数量不同"
            ),
            can_skip=same_quantity,
            skip_label="确认重复导入统一排期已有订单" if same_quantity else "",
        ))
    for issue in row["issues"]:
        if issue.get("can_skip") and not issue.get("skip_key"):
            issue["skip_key"] = f"{row['id']}|{issue.get('code', 'issue')}|{issue.get('field', 'row')}"
    _refresh_status(row)
    return row


def _order_identity(row, reference, product):
    if row.get('_huaxing_customer') == 'caixing':
        return _key(reference), _key(row.get('po_no')), _key(row.get('caixing_mix_no')), _key(product)
    if row.get('_zuru_customer'):
        from .zuru_original import key
        return key(reference), key(product)
    return huakang_unified.identity(row.get('_huakang_customer', ''), reference, product)


def _free_sample(name):
    return bool(re.search(r'\bfree\s+samples?\b', _text(name), flags=re.I))


def _huadeng_additions(rows, history, customer, preview):
    """Partition by full SO/SKU, protecting every historical section and unresolved splits."""
    from collections import defaultdict
    from .customer_order_casdon import key

    def identity(reference, product, name):
        return key(reference), key(product), customer == 'casdon' and _free_sample(name)

    existing = defaultdict(list)
    unresolved = set()
    for old in history:
        product = old.product_no
        if customer == 'simba' and old.reference_no.startswith('=') and old.contract_no:
            unresolved.add((key(old.contract_no), key(product)))
        # Legacy Spin H repeated the entire E reference, including material
        # group and variants. Only alias it within the very same contract line.
        if (customer == 'spin' and key(product) == key(old.reference_no)
                and re.fullmatch(r'\d+/\d+/\d+(?:/[^/]+)?', key(product))):
            product = key(product).split('/')[0]
        existing[identity(old.reference_no, product, old.product_name_en)].append(old)
    groups = defaultdict(list)
    for row in rows:
        groups[identity(row.get('reference_no'), row.get('product_no'), row.get('product_name_en'))].append(row)
    excluded = set()
    for (ref, sku, sample), group in groups.items():
        matches = existing.get((ref, sku, sample), [])
        ambiguous_link = customer == 'simba' and any(
            (key(r.get('contract_no')), sku) in unresolved for r in group)
        if customer == 'spin':
            contracts = {key(r.get('contract_no')) for r in group}
            matches = [m for m in matches if not m.contract_no or key(m.contract_no) in contracts]
        if not matches and not ambiguous_link and customer == 'simba':
            # Independent source lines in the same new revision may have
            # different quantities. Only prior schedule identities are held.
            continue
        if not matches and len(group) == 1 and ref and sku and not ambiguous_link:
            continue
        for row in group:
            exact = not ambiguous_link and len(matches) == 1 and len(group) == 1 and (
                _number(matches[0].quantity) == _number(row.get('quantity')) is not None
                and all(not old or not new or key(old) == key(new) for old, new in (
                    (matches[0].contract_no, row.get('contract_no')),
                    (matches[0].po_no, row.get('po_no')),
                    (matches[0].requested_ship_date[:10], _text(row.get('requested_ship_date'))[:10]))))
            reason = ('原表已有同单同货号明细，保留原记录，未重复写入' if exact else
                      '订单标识或交付批次需核对，本行未自动写入，请核对原单和排期')
            row.setdefault('issues', []).append(_issue('warning', 'retained_schedule_line', 'row', reason))
            excluded.add(row['id'])
    if excluded:
        preview['warnings'].append(f'本批 {len(excluded)} 条已存在或需核对的明细未追加，见未追加明细。')
        preview['_retained_ids'] = sorted(excluded)
    return [r for r in rows if r['id'] not in excluded]


def _mark_batch_duplicates(rows: list[dict[str, Any]]) -> None:
    seen: dict[tuple[str, ...], dict[str, Any]] = {}
    for row in rows:
        if row.get("row_role") == "parent":
            continue
        identity = _order_identity(row, row.get("reference_no"), row.get("product_no"))
        if row.get('_regional_customer') == 'casdon' and _free_sample(row.get('product_name_en')):
            identity = ('sample', *identity)
        is_edu = row.get('_huaxing_customer') == 'edu'
        if is_edu:
            identity = huaxing.edu_identity(row.get('contract_no'), row.get('po_no'), row.get('product_no'))
        if not identity[-1] or not any(identity[:-1]):
            continue
        previous = seen.get(identity)
        if previous is None:
            seen[identity] = row
            continue
        conflict = _number(row.get('quantity')) != _number(previous.get('quantity'))
        code = 'existing_quantity_conflict' if conflict else 'duplicate_batch_order_line'
        field = 'quantity' if conflict else 'contract_no'
        label = '客户合同/PO 与产品' if is_edu else 'SO#/Reference 与产品'
        issue = _issue(
            "blocked", code, field,
            f"本批与 {previous.get('source_po_file_name') or '之前文件'} 存在相同 {label}" + ('，但数量不同，按修改/补单阻断' if conflict else ''),
            can_skip=not conflict, skip_label="确认本批重复订单行仍需分别写入" if not conflict else '',
        )
        if not conflict:
            issue["skip_key"] = f"{row['id']}|{code}|{field}"
        elif row.get('_zuru_customer'):
            issue['requires_source_correction'] = True
        row["issues"].append(issue)
        _refresh_status(row)


def _validate_po_batch(po_files: list[tuple[str, bytes]]) -> None:
    if not po_files:
        raise CustomerOrderUnifiedError("请至少上传一份 PO 文件")
    if len(po_files) > MAX_BATCH_PO_FILES:
        raise CustomerOrderUnifiedError(f"单批最多上传 {MAX_BATCH_PO_FILES} 份 PO 文件")
    if sum(len(content) for _, content in po_files) > MAX_BATCH_PO_BYTES:
        raise CustomerOrderUnifiedError("本批 PO 文件合计超过 80MB 限制")
    oversized = [name for name, content in po_files if len(content) > MAX_PO_BYTES]
    if oversized:
        raise CustomerOrderUnifiedError("PO 文件超过 12MB 限制：" + "、".join(oversized))


def _factory_allowed(customer_code: str, factory_id: str) -> bool:
    if customer_code == 'ubtech':
        return factory_id == 'huakang-d'
    if customer_code == 'zuru':
        return factory_id in {'huaxing', 'huadeng', 'huakang-a', 'huakang-c', 'huakang-d'}
    if customer_code == 'jakks':
        return regional.is_jakks(factory_id, customer_code)
    if customer_code in {'disney', 'seasons'}:
        return factory_id in {'huaxing', 'huakang-d'}
    if customer_code == 'spin-master' or (customer_code == 'jp' and factory_id == 'huakang-d'):
        return False
    if customer_code in {"buzzbee", "dickie", "caixing", "disney", "edu", "360", "yinhui", "seasons", "maxx", "shushupapa", "barter"}:
        return factory_id == "huaxing" or (customer_code == "360" and factory_id == "huakang-a") or (customer_code == "maxx" and factory_id in {"huakang-c", "huakang-d"})
    if customer_code in {"casdon", "simba", "spin", "spin-master", "goliath"}:
        return factory_id == "huadeng"
    if customer_code in {"green-toys", "headstart"}:
        return factory_id == "huakang-a"
    if (factory_id, customer_code) == ("huakang-a", "strottman"):
        return True
    if customer_code in {"index", "jazwares", "strottman", "jp"}:
        return factory_id in {"huakang-c", "huakang-d"}
    return False


def _customer_name(customer_code: str, factory_id: str) -> str:
    if customer_code == 'ubtech':
        return '优必选'
    if customer_code == 'zuru':
        return 'ZURU'
    if (factory_id, customer_code) == ('huakang-c', 'jakks'):
        return 'JAKKS'
    if customer_code == "360" and factory_id == "huakang-a":
        from app.services.customer_order_huakang_a import get_huakang_a_customer_mapping
        return get_huakang_a_customer_mapping(customer_code).name
    if customer_code == "maxx" and factory_id in {"huakang-c", "huakang-d"}:
        from app.services.customer_order_huakang_c import get_huakang_c_customer_mapping
        return get_huakang_c_customer_mapping(customer_code).name
    if customer_code in {"buzzbee", "dickie", "caixing"}:
        return {"buzzbee": "BuzzBee", "dickie": "Dickie", "caixing": "彩星"}[customer_code]
    if customer_code in {"disney", "edu", "360", "yinhui", "seasons", "maxx", "shushupapa", "barter"}:
        from app.services.customer_order_huaxing import get_huaxing_customer_mapping
        return get_huaxing_customer_mapping(customer_code).name
    if customer_code in {"casdon", "jakks", "simba", "spin", "spin-master", "goliath"}:
        from app.services.customer_order_huadeng import get_huadeng_customer_mapping
        return get_huadeng_customer_mapping(customer_code).name
    if customer_code in {"green-toys", "headstart"}:
        from app.services.customer_order_huakang_a import get_huakang_a_customer_mapping
        return get_huakang_a_customer_mapping(customer_code).name
    from app.services.customer_order_huakang_c import get_huakang_c_customer_mapping
    return get_huakang_c_customer_mapping(customer_code).name


def _parse_special_rows(
    customer_code: str,
    po_files: list[tuple[str, bytes]],
    received_date: str,
    history: list[UnifiedHistoryRow],
) -> tuple[list[dict[str, Any]], list[str], str]:
    if customer_code == "buzzbee":
        from app.services import customer_order_buzzbee as service

        schedule_index: dict[str, Any] = {}
        for item in history:
            product_key = service._clean_identifier(item.product_no)
            if not product_key:
                continue
            schedule_index[product_key] = service.ScheduleLookup(
                product_name_zh=_unique_history_value(history, item.product_no, "product_name_zh", item.customer_name),
                unit_price_hkd=_number(_unique_history_value(history, item.product_no, "unit_price_hkd", item.customer_name)),
                existing_rows=[],
            )
        parsed_lines = []
        for file_name, content in po_files:
            parsed = service.parse_po(file_name, content)
            for line in parsed:
                line.source_file_name = file_name
            parsed_lines.extend(parsed)
        return (
            service._build_preview_rows(parsed_lines, schedule_index, received_date),
            [],
            "BUZZBEE_PO_AUTO_DETECT_V1",
        )

    if customer_code == "dickie":
        from app.services import customer_order_dickie as service

        product_index: dict[str, Any] = {}
        for item in history:
            product_key = service._product_key(item.product_no)
            if not product_key:
                continue
            lookup = product_index.setdefault(product_key, service.DickieProductLookup())
            lookup.product_name_zh = _unique_history_value(history, item.product_no, "product_name_zh", item.customer_name)
            lookup.customer_name = _unique_history_value(history, item.product_no, "customer_name", item.customer_name)
            lookup.packaging = _unique_history_value(history, item.product_no, "packaging", item.customer_name)
        rows: list[dict[str, Any]] = []
        for file_name, content in po_files:
            parsed_orders = service.parse_dickie_pdf_orders(
                file_name, content, fallback_received_date=received_date,
            )
            for parsed in parsed_orders:
                row = service._preview_row(
                    parsed,
                    service._lookup_product(product_index, parsed.product_no),
                    product_index,
                    file_name=file_name,
                    row_index=len(rows) + 1,
                )
                row["received_date"] = received_date
                rows.append(row)
        return rows, ["Dickie 扫描 PDF 的 OCR 字段仍需在预览中人工核对。"], service.INPUT_TEMPLATE

    if customer_code == "caixing":
        from app.services import customer_order_caixing as service

        class UnifiedMatrix:
            unified = True
            @staticmethod
            def matrix_columns_for(_product_no: str) -> tuple[str, str]:
                return "", ""

        from .customer_order_caixing_unified import prepare
        rows = []
        for file_name, content in po_files:
            parsed_lines = service.parse_caixing_pdf(file_name, content)
            shown = set()
            for parsed in parsed_lines:
                if parsed.mix_no and parsed.group_id not in shown:
                    shown.add(parsed.group_id)
                    parent = service._parent_preview_row(parsed, file_name=file_name,
                        row_index=len(rows)+1, received_date=received_date)
                    parent.update(product_no=parsed.mix_no, caixing_mix_no=parsed.mix_no,
                        reference_no=parsed.contract_no, contract_no='', item_sheet_name=ITEM_SHEET,
                        _huaxing_customer='caixing', quantity='', units_per_carton='', carton_count='',
                        order_type='混装组头', issues=[])
                    rows.append(parent)
                row = service._preview_row(parsed, file_name=file_name, row_index=len(rows)+1,
                    received_date=received_date, schedule=UnifiedMatrix(), existing=set())
                rows.append(prepare(row, parsed))
        return rows, ['混装按原单MIX编号分组；蓝底组头不计数量及金额，小货号明细独立计入。'], service.INPUT_TEMPLATE

    raise CustomerOrderUnifiedError(f"不支持的客户映射：{customer_code}")


def _disney_schedule_stub(history: list[UnifiedHistoryRow]) -> dict[str, Any]:
    from app.services.huaxing_order_legacy import disney_schedule

    masters: dict[str, dict[str, Any]] = {}
    for item in history:
        key = disney_schedule._key(item.product_no)
        if not key:
            continue
        masters[key] = {
            "product_name_zh": _unique_history_value(history, item.product_no, "product_name_zh", item.customer_name),
            "product_name_en": _unique_history_value(history, item.product_no, "product_name_en", item.customer_name),
            "name_conflict": False,
        }
    return {"records": [], "item_master": masters, "sheet": ITEM_SHEET}


def _parse_huaxing_rows(
    customer_code: str,
    po_files: list[tuple[str, bytes]],
    received_date: str,
    history: list[UnifiedHistoryRow] | None,
) -> tuple[list[dict[str, Any]], list[str], str]:
    from app.services import customer_order_huaxing as service
    from app.services.huaxing_order_legacy import (
        disney_schedule,
        edu_po_parser,
        edu_schedule,
        multi_po_parser,
        multi_schedule,
        shixin_schedule,
        three_sixty_po_parser,
        three_sixty_schedule,
        yinhui_po_parser,
        yinhui_schedule,
    )

    spec = service.get_huaxing_customer_mapping(customer_code)
    warnings: list[str] = []
    records: list[dict[str, Any]] = []

    if customer_code == "edu":
        parsed_files: list[dict[str, Any]] = []
        for file_name, content in po_files:
            parsed = edu_po_parser.parse_edu_po_file(content, filename=file_name)
            if parsed.get("customer_type") != "EDU":
                raise CustomerOrderUnifiedError(
                    f"{file_name}：识别为 {parsed.get('customer_type') or '未知客户'}，当前入口只处理 EDU"
                )
            for record in parsed.get("rows", []):
                record["_source_po_file_name"] = file_name
                edu_schedule.add_derived_fields(record)
            warnings.extend(f"{file_name}：{message}" for message in parsed.get("warnings", []))
            parsed_files.append(parsed)
        records, dedupe_warnings = edu_po_parser.merge_edu_po_results(parsed_files)
        if history is not None:
            next_number = service._next_edu_number([
                {"huaxing_po": item.reference_no} for item in history
            ])
            huaxing.allocate_edu_references(records, next_number)
        warnings.extend(dedupe_warnings)

    elif customer_code == "360":
        parsed_files = []
        for file_name, content in po_files:
            parsed = three_sixty_po_parser.parse_po_file(content, filename=file_name)
            for record in parsed.get("rows", []):
                record["_source_po_file_name"] = file_name
            warnings.extend(f"{file_name}：{message}" for message in parsed.get("warnings", []))
            parsed_files.append(parsed)
        records = [
            three_sixty_schedule.add_derived_fields(record)
            for record in three_sixty_po_parser.merge_po_results(parsed_files)
        ]

    elif customer_code == "yinhui":
        seen: set[tuple[str, ...]] = set()
        for file_name, content in po_files:
            parsed = yinhui_po_parser.parse_po(content, file_name)
            if not parsed.get('rows'):
                raise CustomerOrderUnifiedError(f'{file_name}：未识别到银辉 PO 明细，请核对原单；本批不会仅导出其他文件')
            warnings.extend(f"{file_name}：{message}" for message in parsed.get("warnings", []))
            for record in parsed.get("rows", []):
                identity = tuple(_key(record.get(field)) for field in (
                    "contract_no", "item_no", "quantity", "po_ship_date", "unit_price_usd", "total_usd",
                ))
                if identity in seen:
                    continue
                seen.add(identity)
                record["_source_po_file_name"] = file_name
                yinhui_schedule.add_derived_fields(record)
                records.append(record)

    elif customer_code == "disney":
        documents = []
        for file_name, content in po_files:
            document = disney_schedule.parse_po(content, file_name)
            for record in document.get("rows", []):
                record["_source_po_file_name"] = file_name
                record['_disney_source_sha256'] = sha256(content).hexdigest()
            warnings.extend(f"{file_name}：{message}" for message in document.get("warnings", []))
            documents.append(document)
        records, revision_warnings = disney_schedule.merge_revisions(documents)
        warnings.extend(revision_warnings)
        schedule_stub = _disney_schedule_stub(history or [])
        records = [disney_schedule.add_schedule_fields(record, schedule_stub) for record in records]

    elif customer_code == "seasons":
        documents = []
        for file_name, content in po_files:
            document = shixin_schedule.parse_order_documents(content, file_name, [], allow_pending=True)
            for record in document.get("records", []):
                record["_source_po_file_name"] = file_name
            warnings.extend(document.get("warnings", []))
            documents.append(document)
        reconciled = shixin_schedule.reconcile_documents(documents, [], preserve_differences=True)
        records = reconciled.get("records", [])
        warnings.extend(reconciled.get("warnings", []))

    else:
        orders: list[dict[str, Any]] = []
        for file_name, content in po_files:
            order = multi_po_parser.parse_po(content, file_name)
            detected = _text(order.get("client")).lower()
            if detected != customer_code:
                raise CustomerOrderUnifiedError(
                    f"{file_name}：识别为 {order.get('client_name') or '未知客户'}，当前入口只处理 {spec.name}"
                )
            order["filename"] = file_name
            warnings.extend(f"{file_name}：{message}" for message in order.get("warnings", []))
            orders.append(order)
        orders, revision_warnings = service._dedupe_multi_orders(orders)
        warnings.extend(revision_warnings)
        today = date.fromisoformat(received_date)
        for order in orders:
            if customer_code == "barter":
                order["po_date"] = received_date
            for line in order.get("lines", []):
                if line.get("is_charge"):
                    continue
                record = multi_schedule._line_values(order, line)
                record["_source_po_file_name"] = _text(order.get("filename"))
                record["source_page"] = line.get("source_page")
                record["flags"] = multi_schedule._record_flags(record, customer_code, today)
                records.append(record)

    if not records:
        raise CustomerOrderUnifiedError(f"本批文件未识别到可生成的 {spec.name} 新单明细")
    rows = []
    for index, record in enumerate(records, start=1):
        row = service._preview_row(
            customer_code=customer_code,
            spec=spec,
            received_date=received_date,
            record=record,
            index=index,
            default_source_file=po_files[0][0],
            sheet_name=ITEM_SHEET,
        )
        huaxing.map_record(_attach_available_fields(row, record), record, customer_code)
        if customer_code == 'shushupapa':
            from app.services.customer_order_shushupapa import prepare_row
            prepare_row(row, record)
        rows.append(row)
    return rows, warnings, spec.input_template


def _parse_huadeng_rows(
    customer_code: str,
    po_files: list[tuple[str, bytes]],
    received_date: str,
    history: list[UnifiedHistoryRow],
) -> tuple[list[dict[str, Any]], list[str], str]:
    from app.services import customer_order_huadeng as service
    from app.services.huadeng_order_legacy import (
        casdon_po_parser,
        casdon_schedule,
        jakks_po_parser,
        simba_po_parser,
        simba_schedule,
        spin_master_new_order_writer,
        spin_master_parser,
        spin_po_parser,
        spin_schedule,
    )

    spec = service.get_huadeng_customer_mapping(customer_code)
    warnings: list[str] = []
    records: list[dict[str, Any]] = []

    if customer_code == 'goliath':
        from app.services.huadeng_order_legacy.goliath_po_parser import parse_po
        seen_files: set[str] = set()
        for file_name, content in po_files:
            digest = sha256(content).hexdigest()
            if digest in seen_files:
                warnings.append(f'{file_name}：完全相同的重复文件未再次读取。')
                continue
            seen_files.add(digest)
            records.extend(parse_po(content, file_name))
    elif customer_code in {"casdon", "spin"}:
        is_casdon = customer_code == "casdon"
        parser_class = casdon_po_parser.CasdonPOParser if is_casdon else spin_po_parser.SpinPOParser
        validator = casdon_po_parser.validate if is_casdon else spin_po_parser.validate
        schedule_module = casdon_schedule if is_casdon else spin_schedule
        index = schedule_module.MasterIndex()
        orders: list[dict[str, Any]] = []
        with TemporaryDirectory(prefix=f"huadeng-unified-{customer_code}-") as temp_dir:
            root = Path(temp_dir)
            for number, (file_name, content) in enumerate(po_files, start=1):
                safe_name = re.sub(r"[\\/:*?\"<>|]+", "_", Path(file_name).name) or "po"
                po_path = root / f"{number:03d}-{safe_name}"
                po_path.write_bytes(content)
                try:
                    order = parser_class().parse(str(po_path))
                except Exception as exc:
                    warnings.append(f"{file_name}：解析失败（{exc}），本文件未进入新单")
                    continue
                order["filename"] = file_name
                if is_casdon:
                    order["email_received_date"] = received_date
                warnings.extend(validator(order, file_name))
                orders.append(order)
        orders, dedupe_warnings = service._dedupe_revision_orders(
            orders,
            quality_fields=(
                "po_number", "po_date", "ship_date", "your_reference", "customer", "customer_po_header",
            ) if is_casdon else (),
        )
        warnings.extend(dedupe_warnings)
        for order in orders:
            for line in order.get("lines", []):
                values = schedule_module._compose_row(order, line, index)
                record = service._legacy_row_record(customer_code, order, line, values)
                if is_casdon:
                    # The legacy composed PO may have been copied from the item's catalog.
                    record['_casdon_source_customer_po'] = _text(order.get('customer_po_header'))
                if is_casdon and not line.get('is_charge'):
                    # AW/SS is a packaging season, not part of the PO's item code.
                    # Keep the original SKU (including actual customer suffixes).
                    record['product_no'] = _text(line.get('item_code'))
                    record['_casdon_original_sku'] = True
                    record['_casdon_pack_unresolved'] = (
                        casdon_po_parser.has_pack_note(line)
                        and casdon_po_parser.confirmed_outer_pack(line) is None
                    )
                    record['remarks'] = f"原单版本：{order['version']}" if order.get('version') else ''
                # Preserve source currency/precision before legacy conversion.
                record['_source_currency'] = str(line.get('currency') or 'USD').upper()
                record['_source_unit_price'] = line.get('unit_price') if line.get('price_identified', True) else None
                record['_source_amount'] = line.get('total_usd') if line.get('amount_identified', True) else None
                if not is_casdon and 'price_per' in line:
                    price, per = _number(line.get('price_per')), _number(line.get('price_per_qty'))
                    record['_source_unit_price'] = price / per if price is not None and per is not None and per > 0 and line.get('price_identified', True) and line.get('price_basis_identified', True) else None
                    record['_source_amount'] = line.get('net_value_pdf') if line.get('price_identified', True) else None
                if not is_casdon:
                    record['unified_reference'] = values.get(schedule_module.COL['item'])
                    record['material_group'] = line.get('material_group')
                for field_name in ('carton_mark', 'customer_label', 'date_code', 'container_type', 'brand', 'certificate'):
                    column = schedule_module.COL.get(field_name)
                    if column:
                        record[field_name] = values.get(column)
                records.append(record)

    elif customer_code == "jakks":
        dataset = {
            "records": [
                {
                    "sku": item.product_no,
                    "product": item.product_name_zh,
                    "date_code": item.date_code,
                    "contract_no": item.contract_no,
                    "customer_po": item.po_no,
                    "contact": "",
                    "quantity": item.quantity,
                }
                for item in history
            ]
        }
        parsed_orders: list[dict[str, Any]] = []
        with TemporaryDirectory(prefix="huadeng-unified-jakks-") as temp_dir:
            root = Path(temp_dir)
            for number, (file_name, content) in enumerate(po_files, start=1):
                po_path = root / f"{number:03d}_{Path(file_name).name}"
                po_path.write_bytes(content)
                try:
                    order = jakks_po_parser.parse_po(po_path, allow_cancellation=True)
                except Exception as exc:
                    warnings.append(f"{file_name}：{exc}")
                    continue
                order["filename"] = file_name
                service._apply_jakks_schedule_data(order, dataset)
                parsed_orders.append(order)
        seen_exact: set[tuple[str, ...]] = set()
        seen_business: set[tuple[str, ...]] = set()
        for order in sorted(parsed_orders, key=lambda o: o.get('document_kind') == 'supplementary_contract'):
            warnings.extend(f"{order.get('filename')}：{message}" for message in order.get("warnings", []))
            for raw_line in order.get("lines", []):
                line = dict(raw_line)
                for field_name in (
                    "order_date", "contact", "customer_po", "confirmation_no", "contract_no",
                    "customer", "country", "ship_date", "national_standard",
                ):
                    if not line.get(field_name):
                        line[field_name] = order.get(field_name)
                line["source_file"] = order.get("filename") or ""
                exact = service._jakks_line_identity(line)
                business = service._jakks_line_identity(line, business=True)
                if exact in seen_exact or business in seen_business:
                    warnings.append(f"{line['source_file']} / {line.get('item_no')}：批内重复明细未再次写入。")
                    continue
                seen_exact.add(exact)
                seen_business.add(business)
                records.append(line)

    elif customer_code == "simba":
        selected: list[tuple[str, bytes]] = []
        seen_hashes: set[str] = set()
        for file_name, content in po_files:
            digest = sha256(content).hexdigest()
            if digest in seen_hashes:
                warnings.append(f"{file_name}：完全相同的重复文件未再次处理。")
                continue
            seen_hashes.add(digest)
            selected.append((file_name, content))
        merged: dict[tuple[str, ...], list[dict[str, Any]]] = {}
        order_keys: list[tuple[str, ...]] = []
        for file_name, content in selected:
            try:
                parsed = simba_po_parser.parse_po_file(content, filename=file_name)
            except Exception as exc:
                warnings.append(f"{file_name}：{exc}")
                continue
            warnings.extend(f"{file_name}：{message}" for message in parsed.get("warnings", []))
            for source in parsed.get("rows", []):
                record = dict(source)
                currency = str(record.get('currency') or ('USD' if record.get('unit_price_usd') is not None or record.get('total_usd') is not None else 'HKD')).upper()
                record['_source_currency'] = currency
                record['_source_unit_price'] = record.get('unit_price_usd' if currency == 'USD' else 'unit_price_hkd')
                record['_source_amount'] = record.get('total_usd' if currency == 'USD' else 'total_hkd')
                if currency in {'USD','HKD'} and record.get('unit_price_usd') not in (None,'') and record.get('unit_price_hkd') not in (None,''):
                    record['_source_currency'] = 'BOTH'
                    record['_source_prices'] = {k:record.get(k) for k in ('unit_price_usd','total_usd','unit_price_hkd','total_hkd')}
                for field_name in ("outer_length_cm", "outer_width_cm", "outer_height_cm"):
                    record.pop(field_name, None)
                record["english_name"] = service._simba_first_english_sentence(record.get("english_name"))
                record["source_file"] = file_name
                record["_source_po_file_name"] = file_name
                record["order_date"] = received_date
                simba_schedule.add_derived_fields(record)
                key = service._simba_identity(record)
                current = merged.get(key)
                if current is None:
                    merged[key] = [record]
                    order_keys.append(key)
                    continue
                revision = service._revision(file_name)
                old_revision = service._revision(_text(current[0].get('source_file')))
                if revision > old_revision:
                    merged[key] = [record]
                    warnings.append(f'{file_name}：依据明确修订号替代旧版明细。')
                elif revision == old_revision and not any(service._simba_signature(old) == service._simba_signature(record) for old in current):
                    current.append(record)
                    warnings.append(f'{file_name}：同修订明细有差异，均保留供核对，不按文件格式或识别完整度挑选。')
                else:
                    warnings.append(f'{file_name}：相同明细或明确较旧修订版未重复写入。')
        records = [record for key in order_keys for record in merged[key]]

    else:
        seen: set[tuple[str, ...]] = set()
        with TemporaryDirectory(prefix="huadeng-unified-spin-master-") as temp_dir:
            root = Path(temp_dir)
            for number, (file_name, content) in enumerate(po_files, start=1):
                po_path = root / f"{number:03d}{Path(file_name).suffix.lower()}"
                po_path.write_bytes(content)
                try:
                    parsed = spin_master_parser.parse_po_file(po_path)
                except Exception as exc:
                    warnings.append(f"{file_name}：{exc}")
                    continue
                parsed["source"] = file_name
                for record, source_item in zip(spin_master_new_order_writer._records(parsed), parsed.get('items', []), strict=True):
                    record['material_group'] = source_item.get('material_group')
                    record['unified_reference'] = record.get('item_no')
                    record["_source_po_file_name"] = file_name
                    identity = tuple(_key(record.get(field)) for field in (
                        "contract_no", "customer_po", "item_no", "quantity", "ship_date", "unit_price_usd", "total_usd",
                    ))
                    if identity in seen:
                        continue
                    seen.add(identity)
                    records.append(record)

    if not records:
        detail = "；".join(dict.fromkeys(warnings))
        raise CustomerOrderUnifiedError(
            f"本批文件未识别到可生成的 {spec.name} 新单明细" + (f"：{detail}" if detail else "")
        )
    rows = []
    for index, record in enumerate(records, start=1):
        row = service._preview_row(
            customer_code=customer_code,
            spec=spec,
            received_date=received_date,
            record=record,
            index=index,
            default_source_file=po_files[0][0],
            sheet_name=ITEM_SHEET,
        )
        if record.get('_casdon_pack_unresolved'):
            row['_casdon_pack_unresolved'] = True
            row.setdefault('issues', []).append(_issue(
                'warning', 'casdon_pack_unresolved', 'units_per_carton',
                '原单装箱数、总箱数和数量未能核对，装箱数先留空，可更正后生成。', can_skip=True,
            ))
        if customer_code == 'goliath':
            for key in ('_goliath_legacy_po_no', '_goliath_source_po_no', '_goliath_source_sha256'):
                row[key] = record.get(key)
            row.setdefault('lineage', {})['order_type'] = record.get('order_type_source', '')
            if not record.get('order_type'):
                row.setdefault('issues', []).append(dict(_issue('blocked', 'order_type_unresolved', 'order_type',
                    '无法从原单可靠确定订单类型，请补齐原单的订单类型后重新导入；不能默认正单'),
                    requires_source_correction=True))
        rows.append(regional.map_huadeng(_attach_available_fields(row, record), record, customer_code))
    return rows, warnings, spec.input_template


def _parse_huakang_a_rows(
    customer_code: str,
    po_files: list[tuple[str, bytes]],
    received_date: str,
    history: list[UnifiedHistoryRow] | None,
) -> tuple[list[dict[str, Any]], list[str], str]:
    from app.services import customer_order_huakang_a as service
    from app.services.huakang_a_order_legacy import green_toys_headstart, schedule_parser

    spec = service.get_huakang_a_customer_mapping(customer_code)
    records: list[dict[str, Any]] = []
    warnings: list[str] = []
    if customer_code == "360":
        with TemporaryDirectory(prefix="huakang-a-unified-360-") as temp_dir:
            root = Path(temp_dir)
            for number, (file_name, content) in enumerate(po_files, start=1):
                po_path = root / f"{number:03d}_{Path(file_name).name}"
                po_path.write_bytes(content)
                try:
                    record = schedule_parser.parse_po_file(po_path, root)
                except Exception as exc:
                    raise CustomerOrderUnifiedError(f"{file_name}：无法读取华康A 360 PO：{exc}") from exc
                record["file_name"] = file_name
                record["relative_path"] = file_name
                record["_source_po_file_name"] = file_name
                record["outer_carton_sticker_sources"] = [
                    {**source, "file_name": file_name, "relative_path": file_name}
                    for source in record.get("outer_carton_sticker_sources", [])
                ]
                warnings.extend(f"{file_name}：{message}" for message in record.get("parse_warnings", []))
                records.append(record)
    else:
        parser: Callable[[str, bytes], list[dict[str, Any]]] = (
            green_toys_headstart.parse_green_toys_po
            if customer_code == "green-toys"
            else green_toys_headstart.parse_headstart_pdf
        )
        for file_name, content in po_files:
            try:
                parsed = parser(file_name, content)
            except Exception as exc:
                raise CustomerOrderUnifiedError(f"{file_name}：无法读取 {spec.name} PO：{exc}") from exc
            for record in parsed:
                record["_source_po_file_name"] = file_name
                records.append(record)
    if not records:
        raise CustomerOrderUnifiedError(f"本批文件未识别到可生成的 {spec.name} 新单明细")
    rows = []
    assigned_green_po: dict[tuple[str, str], str] = {}
    for index, record in enumerate(records, start=1):
        if customer_code == "green-toys" and history is not None:
            item_rows: dict[str, list[dict[str, Any]]] = {}
            for item in history:
                item_rows.setdefault(green_toys_headstart._item_key(item.product_no), []).append({
                    "item_no": item.product_no, "description": item.product_name_en,
                })
            record["item_no"] = green_toys_headstart._reconcile_green_item(record, item_rows)
            huakang_unified.reconcile_green_po(record, history, assigned_green_po)
        row = service._preview_row(
            spec=spec,
            received_date=received_date,
            record=record,
            index=index,
            sheet_name=ITEM_SHEET,
        )
        rows.append(huakang_unified.map_record(_attach_available_fields(row, record), record, customer_code))
    return rows, warnings, spec.input_template


def _parse_huakang_c_rows(
    customer_code: str,
    po_files: list[tuple[str, bytes]],
    received_date: str,
    factory_id: str = 'huakang-c',
) -> tuple[list[dict[str, Any]], list[str], str]:
    from app.services import customer_order_huakang_c as service
    from app.services.huakang_c_order_legacy import huakang_po_parser

    spec = (service.HUAKANG_A_STROTTMAN if (factory_id, customer_code) == ('huakang-a', 'strottman')
            else service.get_huakang_c_customer_mapping(customer_code))
    parser = huakang_po_parser.HuakangPOParser(strict_jianwen=spec is service.HUAKANG_A_STROTTMAN)
    orders: list[dict[str, Any]] = []
    errors: list[str] = []
    with TemporaryDirectory(prefix=f"huakang-unified-{customer_code}-") as temp_dir:
        root = Path(temp_dir)
        for number, (file_name, content) in enumerate(po_files, start=1):
            po_path = root / f"{number:03d}_{Path(file_name).name}"
            po_path.write_bytes(content)
            try:
                order = parser.parse(str(po_path))
            except Exception as exc:
                errors.append(f"{file_name}：无法读取PO：{exc}")
                continue
            detected = _text(order.get("customer_code")).lower()
            if detected != spec.legacy_code:
                raise CustomerOrderUnifiedError(
                    f"{file_name}：识别为 {detected or '未知客户'}，当前入口只处理 {spec.name}"
                )
            order["filename"] = file_name
            order["po_date"] = received_date
            orders.append(order)
    if not orders:
        raise CustomerOrderUnifiedError("所有文件均解析失败" + (f"：{'；'.join(errors)}" if errors else ""))
    orders, dedupe_warnings = service._deduplicate(orders)
    warnings = [*errors, *dedupe_warnings]
    entries = [(order, line) for order in orders for line in order.get("lines", [])]
    rows = []
    for index, (order, line) in enumerate(entries, start=1):
        row = service._preview_row(
            spec=spec,
            received_date=received_date,
            order=order,
            line=line,
            index=index,
            sheet_name=ITEM_SHEET,
        )
        _attach_available_fields(row, line, order)
        if (factory_id, customer_code) == ('huakang-a', 'strottman'):
            # Keep the PO currency alongside the existing STROTTMAN HKD fields.
            row['unit_price_usd'] = _number_text(_number(line.get('unit_price_usd')))
            row['amount_usd'] = _number_text(_number(line.get('amount_usd')))
            if not line.get('carton_qty'):
                row['carton_count'] = row['units_per_carton'] = ''
            row['_strottman_source_quantity'] = row['quantity']
            row['lineage']['unit_price_usd'] = '建文原单美元金额 ÷ 订单数量'
            row['lineage']['unit_price_hkd'] = f'建文美元单价 × {service.EXCHANGE_RATE}'
        if factory_id == 'huakang-d':
            regional.map_huakang_d(row, order, line, customer_code)
            if customer_code == 'maxx' and _number(line.get('unit_price_usd')) is not None:
                price = _number(line.get('unit_price_usd'))
                amount = _number(line.get('amount_usd'))
                row['unit_price_usd'] = _number_text(price)
                row['amount_usd'] = _number_text(amount)
                row.setdefault('lineage', {})['unit_price_usd'] = 'MAXX 原单明细 USD 单价'
        rows.append(row)
    if not rows:
        raise CustomerOrderUnifiedError(f"本批文件未识别到可生成的 {spec.name} 新单明细")
    return rows, warnings, spec.input_template


def _create_customer_rows(
    customer_code: str,
    factory_id: str,
    po_files: list[tuple[str, bytes]],
    received_date: str,
    history: list[UnifiedHistoryRow] | None,
) -> tuple[list[dict[str, Any]], list[str], str]:
    if customer_code == 'zuru':
        from app.services.customer_order_zuru import create_rows
        return create_rows(po_files, received_date, history, factory_id=factory_id)
    if customer_code == 'ubtech':
        from app.services.customer_order_ubtech import create_rows
        return create_rows(po_files, received_date, history or [])
    if customer_code in {"buzzbee", "dickie", "caixing"}:
        return _parse_special_rows(customer_code, po_files, received_date, history or [])
    if customer_code == "360" and factory_id == "huakang-a":
        return _parse_huakang_a_rows(customer_code, po_files, received_date, history)
    if customer_code == "maxx" and factory_id in {"huakang-c", "huakang-d"}:
        return _parse_huakang_c_rows(customer_code, po_files, received_date, factory_id)
    if customer_code in {"disney", "edu", "360", "yinhui", "seasons", "maxx", "shushupapa", "barter"}:
        return _parse_huaxing_rows(customer_code, po_files, received_date, history)
    if customer_code in {"casdon", "jakks", "simba", "spin", "spin-master", "goliath"}:
        rows, warnings, template = _parse_huadeng_rows(customer_code, po_files, received_date, history or [])
        if (factory_id, customer_code) == ('huakang-c', 'jakks'):
            template = 'HUAKANG_C_JAKKS_CONTRACT_V1'
            for row in rows:
                row['input_template'] = template
        return rows, warnings, template
    if customer_code in {"green-toys", "headstart"}:
        return _parse_huakang_a_rows(customer_code, po_files, received_date, history)
    return _parse_huakang_c_rows(customer_code, po_files, received_date, factory_id)


def _green_summary_recovery(workbook, rows, history):
    try:
        recovery = huakang_unified.green_summary_recovery(workbook, rows, history)
        # A recovered summary pair belongs to exactly one source row. Reusing
        # it for two differing lines would overwrite the first row's formulas.
        keys = [(_text(row.get('contract_no')), _key(row.get('product_no'))) for row in rows]
        ambiguous = {key for key in recovery if keys.count(key) > 1}
        for row, key in zip(rows, keys):
            if key in ambiguous and not any(i.get('code') == 'green_summary_difference' for i in row.get('issues', [])):
                row.setdefault('issues', []).append(_issue('warning', 'green_summary_difference', 'reference_no',
                    '同合同同产品有多行资料，旧摘要保留，各明细及摘要分别追加。'))
        return {key: value for key, value in recovery.items() if key not in ambiguous}
    except CustomerOrderUnifiedError as exc:
        for row in rows:
            if not any(i.get('code') == 'green_summary_difference' for i in row.get('issues', [])):
                row.setdefault('issues', []).append(_issue('warning', 'green_summary_difference', 'reference_no',
                    str(exc) + '；旧摘要保留，本次另行追加明细。'))
        return {}


def _check_cutting_scope(factory_id: str, customer_code: str, cutting_intake: bool) -> None:
    # The isolated file worker receives this flag only from the authorized API.
    if factory_id == 'huakang-c' and customer_code in {'zuru', 'jakks'} and not cutting_intake:
        raise CustomerOrderUnifiedError(f"客户 {customer_code} 不属于当前厂区 {factory_id}")


@ai_reviewed
def create_unified_customer_preview(
    *,
    customer_code: str,
    factory_id: str,
    received_date: str,
    po_files: list[tuple[str, bytes]],
    schedule_file_name: str,
    schedule_content: bytes,
    cutting_intake: bool = False,
) -> dict[str, Any]:
    _check_cutting_scope(factory_id, customer_code, cutting_intake)
    _validate_po_batch(po_files)
    if customer_code == 'zuru':
        from . import customer_order_zuru_native as native
        try:
            if factory_id == 'huakang-d' or native.uses_original(schedule_file_name, schedule_content):
                return native.preview(factory_id=factory_id, received_date=received_date, po_files=po_files,
                    schedule_file_name=schedule_file_name, schedule_content=schedule_content)
        except Exception as exc:
            raise CustomerOrderUnifiedError(str(exc)) from exc
    ensure_unified_schedule(schedule_file_name, schedule_content, factory_id=factory_id, customer_code=customer_code)
    if not _factory_allowed(customer_code, factory_id):
        raise CustomerOrderUnifiedError(
            f"客户 {customer_code} 不属于当前厂区 {factory_id}"
        )
    try:
        normalized_received_date = date.fromisoformat(received_date).isoformat()
    except ValueError as exc:
        raise CustomerOrderUnifiedError("来单日期必须是 YYYY-MM-DD") from exc

    history = read_unified_history(schedule_content, factory_id=factory_id, customer_code=customer_code)
    shipping_map = []
    if (factory_id, customer_code) == ('huakang-a', '360'):
        from .customer_order_360_shipping_mapping import read_mapping_from_content
        shipping_map = read_mapping_from_content(schedule_content)
    if customer_code == 'ubtech':
        history = [h for h in history if '优必选' in h.customer_name or 'UBTECH' in h.customer_name.upper()]
    customer_name = _customer_name(customer_code, factory_id)
    try:
        rows, parser_warnings, input_template = _create_customer_rows(
            customer_code,
            factory_id,
            po_files,
            normalized_received_date,
            history,
        )
        if customer_code == 'zuru' and any(r.get('document_kind') == 'sample' for r in rows):
            raise CustomerOrderUnifiedError('ZMPO 样板单请使用华康 ZURU 原排期查重并生成复制页，避免混入统一表正单。')
    except CustomerOrderUnifiedError:
        raise
    except CustomerOrderWorkbookError:
        raise
    except Exception as exc:
        raise CustomerOrderUnifiedError(str(exc)) from exc

    detail_rows = [row for row in rows if row.get("row_role") != "parent"]
    if factory_id == 'huakang-a' and customer_code == 'green-toys':
        workbook = _load_workbook(schedule_content)
        try:
            recovery = _green_summary_recovery(workbook, detail_rows, history)
        finally:
            workbook.close()
        assigned = {key: value['reference'] for key, value in recovery.items()}
        for row in detail_rows:
            record = {'contract_no': row['contract_no'], 'item_no': row['product_no']}
            huakang_unified.reconcile_green_po(record, history, assigned)
            row['reference_no'] = row['po_no'] = record['customer_po']
            key = (_text(row['contract_no']), _key(row['product_no']))
            if key in recovery:
                parser_warnings.append(f"{row['po_no']} / {row['product_no']}：两张摘要一致但缺少 ITEM 明细；导出时恢复明细和公式关联，保留原编号及人工价格。")
    huaxing_sheets = []
    max_mb = schedule_max_mb(factory_id, customer_code)
    if huaxing.enabled(factory_id, customer_code):
        workbook = _load_workbook(schedule_content, max_mb=max_mb)
        try:
            huaxing_sheets = huaxing.item_sheets(workbook, customer_code)
            if customer_code == 'edu':
                from app.services.customer_order_edu import allocate_references
                allocate_references(workbook, detail_rows)
        finally:
            workbook.close()
    from . import customer_order_schedule_prices as schedule_prices
    price_rule = schedule_prices.RULES.get((factory_id, customer_code))
    price_index = {}
    if price_rule and any(schedule_prices.missing_source_price(row) for row in detail_rows):
        workbook = _load_workbook(schedule_content, read_only=True, data_only=True, max_mb=max_mb)
        try:
            price_index = schedule_prices.read_schedule_prices(workbook, price_rule)
        finally:
            workbook.close()
    for row in detail_rows:
        row["received_date"] = normalized_received_date
        if factory_id == 'huaxing' and customer_code in huaxing.ADVISORY_CUSTOMERS:
            row['_huaxing_review_customer'] = customer_code
        if huaxing_sheets:
            huaxing.prepare_row(row, history, customer_code, huaxing_sheets, factory_id)
        if regional.enabled(factory_id, customer_code):
            regional.reconcile_product(row, history, factory_id, customer_code)
        if factory_id == 'huakang-a' and customer_code == '360':
            huakang_unified.enrich_360_requirements(row, history)
        source_pack = row.get('units_per_carton')
        source_customer = _text(row.get('customer_name'))
        _enrich_row(row, history, customer_name, allow_history_price=price_rule is None)
        if price_index and source_customer:
            schedule_prices.apply_schedule_price(
                row, price_index, price_rule, schedule_file_name, source_pack=source_pack)
            if customer_code == 'shushupapa' and row.get('_schedule_price_fields'):
                from .customer_order_shushupapa import finish_row
                finish_row(row)
        if row.get('_zuru_customer'):
            huakang_unified.round_cartons(row)
        if huaxing.enabled(factory_id, customer_code):
            row['target_template'] = huaxing.target_template(factory_id)
        if huakang_unified.enabled(factory_id, customer_code):
            row["target_template"] = huakang_unified.TARGET_TEMPLATE
            for field in ("barcode", "port", "printing_requirement", "country"):
                if customer_code in {'360', 'zuru', 'strottman'}:
                    continue
                if not _text(row.get(field)):
                    candidates = {item.extras[field] for item in history if _key(item.product_no) == _key(row.get("product_no")) and item.extras.get(field)}
                    if len(candidates) == 1:
                        row[field] = candidates.pop()
                        row.setdefault("lineage", {})[field] = f"ITEM表 · 货号 {row['product_no']} 唯一历史值"
            huakang_unified.round_cartons(row)
            if customer_code == '360':
                huakang_unified.prepare_360_version(row, history)
                from app.services.customer_order_360_shipping_item import prepare_shipping_item
                prepare_shipping_item(row, history, shipping_map)
        elif regional.enabled(factory_id, customer_code):
            regional.enrich(row, history, factory_id, customer_code)
        if customer_code == 'ubtech':
            from app.services.customer_order_ubtech import finish_row
            finish_row(row)
    from .customer_order_prices import apply_reference
    apply_reference(dict(factory_id=factory_id, customer_code=customer_code, rows=rows))
    jakks_history_review = False
    if regional.uses_huadeng_layout(factory_id, customer_code):
        from .customer_order_huadeng_usd import apply_preview
        book = _load_workbook(schedule_content, read_only=customer_code != 'jakks')
        try:
            apply_preview(book, detail_rows)
            if customer_code == 'jakks':
                from .customer_order_jakks_unified import describe_history
                jakks_history_review = describe_history(detail_rows, history, book)
                if factory_id == 'huadeng':
                    from .customer_order_jakks_unified import flag_material_review
                    flag_material_review(detail_rows, book)
        finally: book.close()
    if factory_id in {'huaxing', 'huakang-d'} and customer_code == 'seasons':
        from .customer_order_seasons_layout import annotate, old_filename_conflict
        book = _load_workbook(schedule_content)
        try:
            if factory_id == 'huaxing':
                annotate(book, detail_rows, parser_warnings)
            else:
                for row in detail_rows:
                    old_filename_conflict(book, row)
        finally:
            book.close()
    if (factory_id, customer_code) == ('huaxing', 'barter') and any(
        row.get('product_no') == '87292' for row in detail_rows
    ):
        book = _load_workbook(schedule_content, read_only=True)
        try:
            huaxing.mark_barter_old_sku_replay(book, detail_rows, history, po_files)
        finally:
            book.close()
    for row in rows:
        mark_pending_information(row)
        _refresh_status(row)
    # Summary-only findings must remain visible even though only detail rows export.
    parser_warnings.extend(issue['message'] for row in rows if row.get('row_role') == 'parent'
                           for issue in row.get('issues', []))
    _mark_batch_duplicates(detail_rows)
    if customer_code == 'zuru':
        from .customer_order_zuru import finish_row
        for row in detail_rows:
            finish_row(row)
            for issue in row['issues']:
                if issue.get('code') in huaxing.DUPLICATE_CODES:
                    issue.update(severity='warning', can_skip=False, skip_key='', skip_label='')
                elif issue.get('code') == 'existing_quantity_conflict':
                    issue.update(requires_source_correction=True, can_skip=False)
            _refresh_status(row)
    if factory_id == 'huaxing' and customer_code == 'edu':
        from app.services.customer_order_edu import prepare_controls
        workbook = _load_workbook(schedule_content)
        try:
            prepare_controls(workbook, detail_rows)
        finally:
            workbook.close()
    if factory_id == 'huaxing' and customer_code in huaxing.ADVISORY_CUSTOMERS:
        huaxing.apply_advisory_policy(detail_rows)
    file_names = [name for name, _ in po_files]
    hashes = [sha256(content).hexdigest() for _, content in po_files]
    safe_stem = re.sub(r'[\\/:*?"<>|]+', "_", Path(schedule_file_name).stem).strip(" ._")
    cancel_only = (regional.is_jakks(factory_id, customer_code) and detail_rows
        and all(row.get('document_kind') == 'cancellation' for row in detail_rows))
    output_file_name = f"{safe_stem or '河源业务统一排期'}_{customer_name}{'取消更新' if cancel_only else '新单'}.xlsx"
    warnings = list(dict.fromkeys([
        "所有客户统一写入《河源业务统一排期》的 ITEM表、接单表和正单评审表。",
        "ITEM表 A:AB 为可自动写入范围；PO及可靠映射没有的可选字段保持空白。",
        "历史查重使用 SO#/Reference + 产品编号；源排期不会被覆盖。",
        *parser_warnings,
    ]))
    if huakang_unified.enabled(factory_id, customer_code):
        warnings[:3] = [
            "华康A三张表分别在各自取消单边界上方追加，同步 ITEM表 D:H 到接单表、正单评审表 C:G。",
            "通用字段及已明确映射的客户专属字段可自动写入；生产、出货、发票等人工字段保留。",
            "历史查重兼容未填SO的客户PO/Release编号；源排期不会被覆盖。",
        ]
        if customer_code == "360":
            warnings.append("导出时按已有验货日期自动归类：早于上海当天的订单移至已完成区；当天、未来及日期不明的保留未完成，走货记录不变。")
    elif regional.enabled(factory_id, customer_code) or huaxing.enabled(factory_id, customer_code):
        warnings[:3] = [
            '各 ITEM 分类页独立追加，接单表和正单评审表关联实际明细页及行。',
            '只校验公共区域，客户专属字段按已确认的实际表头映射；人工生产和出货内容保留。',
            '历史查重兼容未填SO的客户PO编号，并读取取消单和已走货区中的历史订单。',
        ]
        if factory_id == 'huaxing' and customer_code == 'shushupapa':
            warnings[0] = '新单只追加在各表顶部正单区，空间不足时在首个合计或分区标题前自动增行；各表关联实际 ITEM 行。'
        if (factory_id, customer_code) == ('huadeng', 'casdon'):
            warnings[0] = 'Casdon 新单按完整货号归入未走货区，接单表和正单评审表关联实际 ITEM 行；不同后缀不混组。'
            warnings.append('ITEM金额关联唯一的接单表记录；美金按各摘要表P1现有汇率换算，单价不提前取两位。走货归档由业务手动确认，不按日期推断。')
        if factory_id == 'huaxing' and customer_code == 'yinhui':
            warnings[0] = '银辉三表按实际表头写入，兼容接单表没有订单类型、ITEM增加放版及抽版日期的排期；两项手填日期保留。'
            warnings[1] = '新单在各表首个合计、取消或已走货边界前追加；数量、价格和日期关联实际列，源排期不会被覆盖。'
        if customer_code == 'edu':
            warnings[0] = 'EDU ITEM新单插在对应绿色备料行上方；接单表和正单评审表按导入顺序连续追加到活动区末尾，新单统一蓝字，货号完整显示。'
            warnings[2] = 'EDU 按客户完整合同/PO＋完整货号查重；同货号可手填相同生产单号，不合并不同订单，源排期不会被覆盖。'
            warnings.extend([
                '已有同PO备料时沿用原EDUHX编号并续编子号，未匹配时续编新编号；重复单不再次写入或扣料。货期遇周末提前到周五，验货期提前一周，空白日期保持空白。',
                '绿色行是备料：按纯PO号和货号匹配有余额的原备料；匹配不唯一或余额无法读取时提示核对，不扣最后一行。同 PO 下仅 MK050-C301 和已确认的 TH001、BL201 货号组合可跨尾码扣原 MO。本批余量不足时不扣、不另建备料。',
            ])
    if cancel_only:
        warnings[:3] = [
            '取消 PO 只修改唯一匹配的未走货原订单，不新增订单或数量。',
            '原单编号、货号、数量、价格、货期与人工资料保留；匹配不唯一时只提示。',
            '下载的是更新后的排期副本，上传的原文件保持不变。',
        ]
    preview = {
        "preview_schema_version": PREVIEW_SCHEMA_VERSION + ('-huadeng-source-price-v1' if factory_id == 'huadeng' else '') + ('-goliath-compact-table-v1' if (factory_id, customer_code) == ('huadeng', 'goliath') else '') + ('-casdon-original-sku-v1' if (factory_id, customer_code) == ('huadeng', 'casdon') else '') + ('-yinhui-layout-v1' if factory_id == 'huaxing' and customer_code == 'yinhui' else '-edu-existing-po-reservation-v5' if factory_id == 'huaxing' and customer_code == 'edu' else '-caixing-mix-price-v1' if factory_id == 'huaxing' and customer_code == 'caixing' else '-jakks-cancel-original-v3' if regional.is_jakks(factory_id, customer_code) else ''),
        "customer_code": customer_code,
        "factory_id": factory_id,
        "po_file_name": file_names[0] if len(file_names) == 1 else f"{len(file_names)}个文件",
        "po_file_names": file_names,
        "po_file_count": len(file_names),
        "schedule_file_name": schedule_file_name,
        "source_po_sha256": _combined_hash(file_names, hashes),
        "source_po_sha256s": hashes,
        "source_schedule_sha256": sha256(schedule_content).hexdigest(),
        "input_template": input_template,
        "target_template": detail_rows[0]['target_template'] if customer_code == 'ubtech' else huakang_unified.TARGET_TEMPLATE if huakang_unified.enabled(factory_id, customer_code) else regional.TARGET_TEMPLATE if regional.enabled(factory_id, customer_code) else huaxing.target_template(factory_id) if huaxing.enabled(factory_id, customer_code) else TARGET_TEMPLATE,
        "output_file_name": output_file_name,
        "summary": {
            "total": len(detail_rows),
            "valid": sum(row["status"] == "valid" for row in detail_rows),
            "warning": sum(row["status"] == "warning" for row in detail_rows),
            "blocked": sum(row["status"] == "blocked" for row in detail_rows),
        },
        "rows": rows if customer_code == "caixing" else detail_rows,
        "warnings": warnings,
    }
    if jakks_history_review:
        preview['_generation_fallback'] = True
    return decorate_manual_resolution_policy(preview)


def _copy_template_row(worksheet, source_row: int, target_row: int) -> None:
    from app.services.customer_order_360_manual_column import manual_value_columns
    manual_columns = manual_value_columns(worksheet)
    worksheet.row_dimensions[target_row].height = worksheet.row_dimensions[source_row].height
    for source in list(worksheet._cells.values()):
        if source.row != source_row:
            continue
        column = source.column
        target = worksheet.cell(target_row, column)
        if source.has_style:
            target._style = copy(source._style)
        if source.number_format:
            target.number_format = source.number_format
        target.protection = copy(source.protection)
        target.alignment = copy(source.alignment)
        if column in manual_columns:
            target.value = None
        elif isinstance(source.value, ArrayFormula):
            target.value = huakang_unified.copy_array_formula(source.value, source.coordinate, target.coordinate)
        elif isinstance(source.value, str) and source.value.startswith("="):
            try:
                target.value = Translator(
                    source.value,
                    origin=f"{get_column_letter(column)}{source_row}",
                ).translate_formula(f"{get_column_letter(column)}{target_row}")
            except Exception:
                target.value = source.value
        else:
            target.value = None
        coordinate = f"{get_column_letter(column)}{source_row}"
        for validation in worksheet.data_validations.dataValidation:
            if coordinate in validation.cells:
                validation.add(target.coordinate)


def _row_is_available(workbook, row: int) -> bool:
    item = workbook[ITEM_SHEET]
    order = workbook[ORDER_SHEET]
    review = workbook[REVIEW_SHEET]
    return (
        not _text(item.cell(row, 5).value)
        and not _text(item.cell(row, 8).value)
        and not _text(order.cell(row, 4).value)
        and not _text(order.cell(row, 7).value)
        and not _text(review.cell(row, 4).value)
        and not _text(review.cell(row, 7).value)
    )


def _ensure_output_slots(workbook, count: int) -> list[int]:
    markers = {name: _marker_row(workbook[name]) for name in SHEETS}
    if len(set(markers.values())) != 1:
        raise CustomerOrderUnifiedError("统一排期三张表的“取消单”边界行不一致")
    marker = next(iter(markers.values()))
    keyed_rows = [
        row for row in range(4, marker)
        if any((
            _text(workbook[ITEM_SHEET].cell(row, 5).value),
            _text(workbook[ITEM_SHEET].cell(row, 8).value),
            _text(workbook[ORDER_SHEET].cell(row, 4).value),
            _text(workbook[ORDER_SHEET].cell(row, 7).value),
            _text(workbook[REVIEW_SHEET].cell(row, 4).value),
            _text(workbook[REVIEW_SHEET].cell(row, 7).value),
        ))
    ]
    append_row = max(keyed_rows, default=3) + 1
    slots = [
        row for row in range(append_row, marker)
        if _row_is_available(workbook, row)
    ]
    missing = count - len(slots)
    for _ in range(max(0, missing)):
        for sheet_name in SHEETS:
            worksheet = workbook[sheet_name]
            current_marker = _marker_row(worksheet)
            insert_sparse_rows(worksheet, current_marker, 1)
            _copy_template_row(worksheet, current_marker - 1, current_marker)
        slots.append(_marker_row(workbook[ITEM_SHEET]) - 1)
    return slots[:count]


def _fit_generated_text(worksheet, row_number: int, linked_values: dict[int, Any] | None = None) -> None:
    """Expand only new rows when wrapped customer/product text needs more room."""
    height = worksheet.row_dimensions[row_number].height or 15
    for cell in tuple(worksheet._cells.values()):
        if cell.row != row_number:
            continue
        value = (linked_values or {}).get(cell.column, cell.value)
        if not isinstance(value, str) or value.startswith('=') or not cell.alignment.wrap_text:
            continue
        dimension = worksheet.column_dimensions.get(get_column_letter(cell.column))
        if dimension is None:
            dimension = next((d for d in worksheet.column_dimensions.values() if d.min and d.max and d.min <= cell.column <= d.max), None)
        width = (dimension.width if dimension is not None else worksheet.sheet_format.defaultColWidth) or 13
        lines = sum(max(1, math.ceil(sum(2 if unicodedata.east_asian_width(ch) in {'W', 'F'} else 1 for ch in line) / max(width - 2, 1))) for line in value.split('\n'))
        height = max(height, lines * (cell.font.sz or 11) * 1.35 + 4)
    worksheet.row_dimensions[row_number].height = min(height, 409)


def _write_item_row(worksheet, row_number: int, row: dict[str, Any]) -> None:
    values: dict[int, Any] = {
        1: _date_value(row.get("received_date")),
        2: _text(row.get("order_type")),
        3: _text(row.get("production_no")),
        4: _text(row.get("contract_no")),
        5: _text(row.get("reference_no")),
        6: _text(row.get("po_no")),
        7: _text(row.get("customer_name")) or _text(row.get("customer_country")),
        8: _text(row.get("product_no")),
        9: _text(row.get("product_name_zh")),
        10: _text(row.get("product_name_en")),
        11: _number(row.get("quantity")),
        12: _number(row.get("units_per_carton")),
        14: _text(row.get("standard")),
        15: _text(row.get("manual")),
        16: _text(row.get("label")),
        17: _text(row.get("customer_label")),
        18: _text(row.get("carton_mark")),
        19: _text(row.get("fabric_label")),
        20: _text(row.get("packaging")),
        21: _text(row.get("date_code")),
        22: _text(row.get("system_status")),
        23: _date_value(row.get("release_date")),
        24: _date_value(row.get("sample_date")),
        25: _date_value(row.get("customer_q") or row.get("line_q")),
        26: _date_value(row.get("requested_ship_date")),
        27: _text(row.get("third_party_inspection")),
        28: _text(row.get("inspection_result")),
    }
    for column, value in values.items():
        worksheet.cell(row_number, column).value = _excel_value(value) if value not in ("", None) else None
        if row.get('_zuru_customer') and isinstance(value, str):
            worksheet.cell(row_number, column).data_type = 's'
    quantity_cell = worksheet.cell(row_number, 11)
    units_cell = worksheet.cell(row_number, 12)
    if row.get('_zuru_special_pack'):
        worksheet.cell(row_number, 13).value = _excel_value(_number(row.get('carton_count')))
    elif quantity_cell.value is not None and units_cell.value not in (None, 0):
        worksheet.cell(row_number, 13).value = (
            f"=CEILING(K{row_number}/L{row_number},1)" if row.get("_huakang_customer") or row.get("_zuru_customer") or row.get('_regional_customer') == 'ubtech'
            else f"=K{row_number}/L{row_number}"
        )
    else:
        worksheet.cell(row_number, 13).value = None
    if row.get('_regional_customer') or row.get('_huaxing_customer'):
        for column in (11, 12, 13):
            worksheet.cell(row_number, column).number_format = 'General'
    if row.get('_huaxing_customer'):
        for column in (7, 9, 10, 14, 20):
            cell = worksheet.cell(row_number, column)
            alignment = copy(cell.alignment)
            alignment.wrapText = True
            cell.alignment = alignment
    if row.get('_regional_customer') or row.get('_huakang_customer') or row.get('_huaxing_customer'):
        _fit_generated_text(worksheet, row_number)


def _write_summary_row(worksheet, row_number: int, row: dict[str, Any], *, item_row: int | None = None, item_sheet=None) -> None:
    worksheet.cell(row_number, 3).value = _text(row.get("contract_no")) or None
    worksheet.cell(row_number, 4).value = _text(row.get("reference_no")) or None
    worksheet.cell(row_number, 5).value = _text(row.get("po_no")) or None
    worksheet.cell(row_number, 6).value = _text(row.get("customer_name")) or _text(row.get("customer_country")) or None
    worksheet.cell(row_number, 7).value = _text(row.get("product_no")) or None
    if item_row is not None:
        if row.get('_huaxing_customer'):
            for column in (6, 8, 9, 13):
                cell = worksheet.cell(row_number, column)
                alignment = copy(cell.alignment)
                alignment.wrapText = True
                cell.alignment = alignment
        # Generated rows have an exact ITEM counterpart. Key-based template
        # lookups intentionally go blank for duplicates and some supplied
        # reserved rows already contain #REF!, so bind only new summary rows.
        linked = {1: 1, 2: 2, 8: 9, 9: 10, 10: 11, 11: 12, 12: 13, 13: 14, 18: 25, 19: 26}
        if item_sheet is not None and _normalized_header(worksheet.cell(3, 20).value) == '备注':
            from .customer_order_jakks_unified import header_row
            remarks = [c.column for c in item_sheet._cells.values() if c.row == header_row(item_sheet) and _normalized_header(c.value) == '备注']
            if len(remarks) == 1:
                linked[20] = remarks[0]
        for summary_column, item_column in linked.items():
            item_name = (item_sheet.title if item_sheet is not None else ITEM_SHEET).replace("'", "''")
            ref = f"'{item_name}'!{get_column_letter(item_column)}{item_row}"
            worksheet.cell(row_number, summary_column).value = f'=IF(LEN({ref})=0,"",{ref})'
        _fit_generated_text(worksheet, row_number, {c: item_sheet.cell(item_row, ic).value for c, ic in linked.items()} if item_sheet is not None else None)


def _recalculate_preview_row(row: dict[str, Any]) -> None:
    from .customer_order_caixing_unified import recalculate
    recalculate(row)
    regional.recalculate_dates(row, row.get('_regional_manual_fields', []))
    if not _text(row.get("reference_no")):
        row["reference_no"] = _text(row.get("contract_no")) or _text(row.get("po_no"))
    quantity = _number(row.get("quantity"))
    units = _number(row.get("units_per_carton"))
    price = _number(row.get("unit_price_hkd"))
    if quantity is not None and units is not None and units > 0:
        row["carton_count"] = _number_text(quantity / units)
    if quantity is not None and price is not None:
        amount = quantity * price
        if "amount_hkd" in row.get("_schedule_price_fields", ()):
            amount = amount.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
        row["amount_hkd"] = _number_text(amount, 2)
    if row.get('input_template') == 'HUAKANG_A_STROTTMAN_PO_V1':
        usd = _number(row.get('unit_price_usd'))
        if quantity is not None and usd is not None and _number(row.get('_strottman_source_quantity')) != quantity:
            row['amount_usd'] = _number_text(quantity * usd, 2)
    if row.get('_huaxing_customer') == 'disney':
        usd = _number(row.get('unit_price_usd'))
        row['amount_usd'] = _number_text(quantity * usd) if quantity is not None and usd is not None else ''
        factory_price = _number(row.get('factory_unit_price_hkd'))
        if quantity is not None and factory_price is not None:
            row['factory_amount_hkd'] = _number_text(
                (quantity * factory_price).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))
        else:
            row.pop('factory_amount_hkd', None)
    for issue in row.get("issues", []):
        if issue.get("required_for_intake") and not issue.get("requires_source_correction"):
            field = issue.get("field")
            value = row.get(field)
            if field in {"reference_no", "contract_no"}:
                value = row.get("reference_no") or row.get("contract_no") or row.get("po_no")
            valid = (_number(value) is not None and _number(value) > 0) if field == "quantity" else bool(_text(value))
            if valid:
                issue.update(severity="warning", can_skip=True, message="核心字段已补录，请核对补录内容。")
        if issue.get("requires_manual_correction") and issue.get("_manual_correction_applied"):
            issue.update(severity="warning", requires_manual_correction=False, can_skip=True,
                         message="识别疑点已人工补录，请核对补录内容。")
        if issue.get("pending_information") and pending_field_has_value(row, issue.get("field")):
            issue.update(pending_information=False, message="资料已补录，请核对补录内容。")
    _refresh_status(row)
    if row.get("_huakang_customer") or row.get('_zuru_customer'):
        huakang_unified.round_cartons(row)
    if row.get('_regional_customer') == 'ubtech':
        from app.services.customer_order_ubtech import finish_row
        finish_row(row)
    if row.get('_huaxing_customer') == 'shushupapa':
        from app.services.customer_order_shushupapa import finish_row
        finish_row(row)
    if row.get('_zuru_customer'):
        from app.services.customer_order_zuru import finish_row
        finish_row(row)
    from .customer_order_prices import restore_source_amounts
    restore_source_amounts(row)


def _validate_manually_changed_identities(preview, original, history) -> None:
    """A core correction must not create a new batch/history identity collision."""
    details = [row for row in preview['rows'] if row.get('row_role') != 'parent']
    for row in details:
        state = tuple(_text(row.get(k)) for k in ('product_no', 'reference_no', 'contract_no', 'po_no', 'quantity'))
        if state == original[row['id']]:
            continue
        identity = _order_identity(row, row.get('reference_no'), row.get('product_no'))
        if not all(identity):
            continue  # The final required-field guard gives the precise missing-field error.
        peers = [other for other in details if other is not row
                 and _order_identity(other, other.get('reference_no'), other.get('product_no')) == identity]
        existing = [item for item in history
                    if _order_identity(row, item.reference_no, item.product_no) == identity]
        if row.get('_huaxing_customer') == 'edu':
            identity = huaxing.edu_identity(row.get('contract_no'), row.get('po_no'), row.get('product_no'))
            peers = [other for other in details if other is not row and huaxing.edu_identity(
                other.get('contract_no'), other.get('po_no'), other.get('product_no')) == identity]
            existing = huaxing.edu_history_matches(row, [item for item in history if _key(item.product_no) == _key(row.get('product_no'))])
        quantities = [_number(other.get('quantity')) for other in peers] + [_number(item.quantity) for item in existing]
        if quantities:
            row.setdefault('issues', []).append(_issue('warning', 'edited_identity_overlap', 'reference_no',
                '补录后与本批或现有排期的订单身份相同，请留意数量及改单差异；本次明细独立保留。'))


def _validate_resolutions(preview: dict[str, Any], requested: set[str], reconciliation_target=None) -> None:
    decorate_manual_resolution_policy(preview)
    available = {
        issue.get("skip_key")
        for row in preview["rows"]
        for issue in row["issues"]
        if issue.get("skip_key") and (issue.get('can_skip') or issue.get('can_edit'))
    }
    if requested - available:
        raise CustomerOrderUnifiedError("所选确认项已失效，请重新预览后再生成")


def apply_manual_order_fields(preview, manual_overrides):
    """Apply customer-specific corrections that do not require workbook history."""
    factory_id, customer_code = preview['factory_id'], preview['customer_code']
    apply_overrides_to_preview(preview, manual_overrides)
    if customer_code == 'disney' and factory_id in {'huaxing', 'huakang-d'}:
        for override in manual_overrides:
            if override['field'] in {'unit_price_usd', 'factory_unit_price_hkd'}:
                row = next((r for r in preview['rows'] if r['id'] == override['row_id']), None)
                if row is not None:
                    row[override['field']] = override['value']
                    if override['field'] == 'unit_price_usd':
                        from .huaxing_order_legacy.disney_schedule import EXCHANGE_RATE
                        usd = _number(override['value'])
                        row['unit_price_hkd'] = _number_text(usd * EXCHANGE_RATE) if usd is not None else ''
                        if usd is None:
                            row['amount_hkd'] = ''
    if customer_code == 'caixing':
        for row in preview['rows']:
            row['_caixing_manual_price'] = any(o['row_id'] == row['id'] and o['field'] == 'unit_price_hkd' for o in manual_overrides)
    if factory_id == 'huadeng':
        for row in preview['rows']:
            row['_regional_manual_fields'] = [o['field'] for o in manual_overrides if o['row_id'] == row['id']]
    if customer_code == 'zuru' or (regional.uses_huadeng_layout(factory_id, customer_code)):
        for override in manual_overrides:
            if override['field'] == 'unit_price_usd':
                row = next((r for r in preview['rows'] if r['id'] == override['row_id']), None)
                if row is not None:
                    row['unit_price_usd'] = override['value']
    if factory_id == 'huaxing' and customer_code == 'shushupapa':
        for row in preview['rows']:
            row['_shushupapa_inspection_manual'] = any(
                item['row_id'] == row['id'] and item['field'] == 'customer_q'
                for item in manual_overrides
            )
            if row['_shushupapa_inspection_manual']:
                row.setdefault('lineage', {})['customer_q'] = '业务人工补录计划验货日期'
    if customer_code == 'dickie':
        from app.services.customer_order_dickie import apply_po_price_overrides
        for override in manual_overrides:
            if override['field'] == 'po_unit_prices':
                row = next((r for r in preview['rows'] if r['id'] == override['row_id']), None)
                if row is not None:
                    apply_po_price_overrides(row, override['value'])


def export_unified_customer_schedule(
    *,
    customer_code: str,
    factory_id: str,
    received_date: str,
    po_files: list[tuple[str, bytes]],
    schedule_file_name: str,
    schedule_content: bytes,
    skipped_issue_keys: set[str] | None = None,
    manual_overrides: list[dict[str, str]] | None = None,
    reconciliation_target: dict[str, str] | None = None,
    cutting_intake: bool = False,
) -> tuple[bytes, str, dict[str, Any]]:
    _check_cutting_scope(factory_id, customer_code, cutting_intake)
    if customer_code == 'zuru':
        from . import customer_order_zuru_native as native
        try:
            _validate_po_batch(po_files)
            if factory_id == 'huakang-d' or native.uses_original(schedule_file_name, schedule_content):
                return native.export(factory_id=factory_id, received_date=received_date, po_files=po_files,
                    schedule_file_name=schedule_file_name, schedule_content=schedule_content,
                    manual_overrides=manual_overrides, skipped_issue_keys=skipped_issue_keys)
        except Exception as exc:
            raise CustomerOrderUnifiedError(str(exc)) from exc
    preview = create_unified_customer_preview(
        cutting_intake=cutting_intake,
        customer_code=customer_code,
        factory_id=factory_id,
        received_date=received_date,
        po_files=po_files,
        schedule_file_name=schedule_file_name,
        schedule_content=schedule_content,
    )
    decorate_manual_resolution_policy(preview)
    original_identities = {row['id']: tuple(_text(row.get(k)) for k in ('product_no', 'reference_no', 'contract_no', 'po_no')) for row in preview['rows']}
    original_core = {row['id']: (*original_identities[row['id']], _text(row.get('quantity'))) for row in preview['rows']}
    original_zuru = {row['id']: (_text(row.get('product_no')), _text(row.get('customer_name'))) for row in preview['rows']}
    apply_manual_order_fields(preview, manual_overrides or [])
    if factory_id == 'huakang-a' and customer_code == '360':
        from app.services.customer_order_360_shipping_item import prepare_shipping_item
        from .customer_order_360_shipping_mapping import read_mapping_from_content
        shipping_map = read_mapping_from_content(schedule_content)
        shipping_overrides = {item['row_id'] for item in manual_overrides or [] if item['field'] == 'shipping_item'}
        corrected_requirements = {item['row_id'] for item in manual_overrides or []
                                  if item['field'] in {'product_no', 'customer_name'}}
        current_history = read_unified_history(schedule_content, factory_id=factory_id, customer_code=customer_code)
        for row in preview['rows']:
            if row['id'] in corrected_requirements:
                huakang_unified.enrich_360_requirements(row, current_history, protected_fields={
                    item['field'] for item in manual_overrides or [] if item['row_id'] == row['id']
                })
            if row['id'] in shipping_overrides:
                row.setdefault('lineage', {})['shipping_item'] = '业务人工补录出货货号；完整产品编号保持独立'
            elif _text(row.get('product_no')) != original_identities[row['id']][0]:
                prepare_shipping_item(row, current_history, shipping_map)
    if factory_id == 'huaxing' and customer_code == 'edu':
        from app.services.customer_order_edu import validate_controls
        workbook = _load_workbook(schedule_content)
        try:
            validate_controls(workbook, preview['rows'], manual_overrides or [])
        finally:
            workbook.close()
    for row in preview['rows']:
        _recalculate_preview_row(row)
    max_mb = schedule_max_mb(factory_id, customer_code)
    if huaxing.enabled(factory_id, customer_code) and manual_overrides:
        workbook = _load_workbook(schedule_content, max_mb=max_mb)
        try:
            huaxing.validate_edited_identities(preview, original_identities,
                huaxing.read_history(workbook, customer_code), huaxing.item_sheets(workbook, customer_code), manual_overrides or [])
        finally:
            workbook.close()
    if (factory_id, customer_code) == ('huaxing', 'buzzbee') and manual_overrides:
        from .customer_order_manual import coerce_manual_value
        for row in preview['rows']:
            for control in manual_overrides:
                if control['row_id'] == row['id'] and control['field'] == 'buzzbee_item_lane' and any(
                    issue.get('edit_field') == 'buzzbee_item_lane' and issue.get('skip_key') == control['issue_key']
                    for issue in row.get('issues', [])):
                    row['item_sheet_name'] = coerce_manual_value('buzzbee_item_lane', control['value'])
    if customer_code == 'zuru' and manual_overrides:
        from .customer_order_zuru import refresh_edited_history
        refresh_edited_history(preview, original_zuru,
            read_unified_history(schedule_content, factory_id=factory_id, customer_code=customer_code), manual_overrides)
    for row in preview["rows"]:
        _recalculate_preview_row(row)
    if manual_overrides and not huaxing.enabled(factory_id, customer_code):
        _validate_manually_changed_identities(preview, original_core,
            read_unified_history(schedule_content, factory_id=factory_id, customer_code=customer_code))
    requested = set(skipped_issue_keys or set())
    _validate_resolutions(preview, requested, reconciliation_target)

    if regional.is_jakks(factory_id, customer_code) and preview.get('_generation_fallback'):
        from .customer_order_jakks_unified import AMBIGUOUS_LEGACY_SO
        raise CustomerOrderUnifiedError(AMBIGUOUS_LEGACY_SO)

    if (factory_id, customer_code) == ('huaxing', 'barter') and any(
        issue.get('code') == 'barter_old_sku_replay' for row in preview['rows'] for issue in row.get('issues', [])
    ):
        raise CustomerOrderUnifiedError('排期已有同一百德原件的旧货号，保留原表，按原单识别的货号另列待核对。')

    if (factory_id, customer_code) == ('huadeng', 'casdon') and any(
        issue.get('code') in {'duplicate_existing_order', 'existing_quantity_conflict', 'edited_identity_overlap'}
        for row in preview['rows'] for issue in row.get('issues', [])
    ):
        # The readable export keeps the existing schedule and adds the recognized
        # batch on a separate sheet. Casdon's grouped writer only appends rows.
        raise CustomerOrderUnifiedError(
            '排期已有相同订单身份或存在数量差异，保留原排期，识别明细另列待核对页。',
        )

    preserve_lots = (factory_id, customer_code) in _PRESERVE_DELIVERY_LOTS
    if preserve_lots:
        held_codes = {'delivery_lots_review', 'edited_identity_overlap', 'duplicate_batch_order_line', 'existing_quantity_conflict'}
        if manual_overrides:
            held_codes.add('delivery_lots_existing')
        if any(issue.get('code') in held_codes for row in preview['rows'] for issue in row.get('issues', [])):
            raise CustomerOrderUnifiedError('排期存在同单同货号的差异或重复记录，保留原排期，本批另列待核对。')

    workbook = _load_workbook(schedule_content, max_mb=max_mb)
    try:
        from .customer_order_item_results import original_results, save_schedule
        formula_results = original_results(workbook, schedule_content)
        rows = [row for row in preview["rows"] if row.get("row_role") != "parent" or customer_code == "caixing"]
        if preserve_lots:
            rows = [row for row in rows if not any(i.get('code') == 'delivery_lots_existing' for i in row['issues'])]
            if not rows:
                return schedule_content, preview['output_file_name'], decorate_manual_resolution_policy(preview)
        from .customer_order_huadeng_headers import ensure_headers, link_new_prices, clear_new_manual_fields
        huadeng_columns = ensure_headers(workbook, factory_id, customer_code)
        if regional.uses_huadeng_layout(factory_id, customer_code):
            from .customer_order_huadeng_usd import apply_preview
            apply_preview(workbook, rows)
        if factory_id == 'huadeng' and customer_code in {'casdon', 'goliath', 'spin', 'simba'}:
            history = read_unified_history(schedule_content, factory_id=factory_id, customer_code=customer_code, _workbook=workbook)
            rows = _huadeng_additions(rows, history, customer_code, preview)
        if regional.is_jakks(factory_id, customer_code):
            from .customer_order_jakks_unified import AMBIGUOUS_LEGACY_SO, export_cancellations, resolve_order_history, upgrade_supplements
            history = read_unified_history(schedule_content, factory_id=factory_id, customer_code=customer_code, _workbook=workbook)
            cancellations = [row for row in rows if row.get('document_kind') == 'cancellation']
            export_cancellations(workbook, cancellations, history, preview['warnings'], price_columns=huadeng_columns)
            rows = [row for row in rows if row not in cancellations]
            repeats, ambiguous = resolve_order_history(rows, history)
            if ambiguous:
                raise CustomerOrderUnifiedError(AMBIGUOUS_LEGACY_SO)
            upgrade_supplements(workbook, rows, repeats, preview['warnings'])
            if repeats:
                preview['warnings'].append(f'Jakks 排期已有 {len(repeats)} 条相同批次、合同、PO、完整货号、数量及货期；本次未重复追加，原记录与走货资料保留。')
                rows = [row for row in rows if row['id'] not in repeats]
        if huaxing.enabled(factory_id, customer_code):
            huaxing.export_rows(workbook, rows)
        elif huakang_unified.enabled(factory_id, customer_code) or regional.enabled(factory_id, customer_code) or (customer_code == 'zuru' and factory_id in {'huakang-c', 'huadeng'}):
            if (factory_id, customer_code) == ('huakang-d', 'seasons'):
                from .customer_order_seasons_layout import hold_old_filename_rows
                rows = hold_old_filename_rows(workbook, rows)
            if factory_id == 'huakang-a' and customer_code == '360':
                from app.services.customer_order_360_shipping_item import backfill_shipping_items, ShippingItemError
                try:
                    shipping_report = backfill_shipping_items(workbook)
                    preview['warnings'].extend(shipping_report.get('warnings', []))
                except ShippingItemError as exc:
                    raise CustomerOrderUnifiedError(str(exc)) from exc
            version_columns = huakang_unified.ensure_360_version_columns(workbook) if factory_id == 'huakang-a' and customer_code == '360' else {}
            recovery = {}
            if factory_id == 'huakang-a' and customer_code == 'green-toys':
                recovery = _green_summary_recovery(workbook, rows,
                    read_unified_history(schedule_content, factory_id=factory_id, customer_code=customer_code))
            recovered_rows = [recovery.get((_text(row.get('contract_no')), _key(row.get('product_no')))) for row in rows]
            if any(recovered_rows):
                if any(value and (row['reference_no'] != value['reference'] or row['po_no'] != value['reference'])
                       for row, value in zip(rows, recovered_rows)):
                    raise CustomerOrderUnifiedError('恢复摘要时订单身份已改变，请重新核对原单')
                count = len(rows) - sum(bool(value) for value in recovered_rows)
                slots_by_sheet = huakang_unified.output_slots(workbook, len(rows), sheet_counts={
                    ITEM_SHEET: len(rows), ORDER_SHEET: count, REVIEW_SHEET: count,
                })
            else:
                if (factory_id, customer_code) == ('huadeng', 'casdon'):
                    from app.services import customer_order_casdon as casdon
                    money_report = casdon.prepare_money(workbook)
                    preview['warnings'].extend(money_report['warnings'])
                    slots_by_sheet = casdon.grouped_slots(workbook, rows)
                else:
                    slots_by_sheet = huakang_unified.output_slots(
                        workbook, len(rows), top_order_area=factory_id == 'huadeng',
                        simba=(factory_id, customer_code) == ('huadeng', 'simba'))
            summary_index = 0
            green_pairs = []
            for index, row in enumerate(rows):
                row_number = slots_by_sheet[ITEM_SHEET][index]
                schedule_row = row
                if (factory_id, customer_code) == ('huadeng', 'casdon'):
                    schedule_row = {**row, 'po_no': casdon.schedule_po_no(row)}
                _write_item_row(workbook[ITEM_SHEET], row_number, schedule_row)
                if huadeng_columns:
                    clear_new_manual_fields(workbook[ITEM_SHEET], row_number)
                if huakang_unified.enabled(factory_id, customer_code):
                    huakang_unified.write_extras(workbook[ITEM_SHEET], row_number, row, customer_code)
                    if version_columns:
                        huakang_unified.write_360_version(workbook[ITEM_SHEET], row_number, version_columns[ITEM_SHEET], row)
                else:
                    regional.write_extras(workbook[ITEM_SHEET], row_number, row, factory_id, customer_code)
                if customer_code == 'ubtech':
                    from app.services.customer_order_ubtech import write_extensions
                    write_extensions(workbook[ITEM_SHEET], row_number, row)
                for name in (ORDER_SHEET, REVIEW_SHEET):
                    summary_row = recovered_rows[index][name] if recovered_rows[index] else slots_by_sheet[name][summary_index]
                    _write_summary_row(workbook[name], summary_row, schedule_row, item_row=row_number, item_sheet=workbook[ITEM_SHEET])
                    if ((factory_id == 'huakang-d' and customer_code != 'ubtech')
                            or (factory_id, customer_code) == ('huakang-a', 'strottman')):
                        regional.write_summary_prices(workbook[name], summary_row, row)
                    if version_columns:
                        huakang_unified.write_360_version(workbook[name], summary_row, version_columns[name], row)
                    if factory_id == 'huakang-a' and customer_code == 'green-toys':
                        green_pairs.append((name, summary_row, row_number))
                    if factory_id in {'huakang-a', 'huakang-c', 'huadeng'} and customer_code == 'zuru':
                        from app.services.customer_order_zuru import write_summary as write_zuru_summary
                        write_zuru_summary(workbook[name], summary_row, row)
                    if customer_code == 'ubtech':
                        from app.services.customer_order_ubtech import write_summary
                        write_summary(workbook[name], slots_by_sheet[name][index], row, slots_by_sheet[ORDER_SHEET][index])
                if regional.uses_huadeng_layout(factory_id, customer_code) and row.get('_huadeng_source_currency'):
                    from .customer_order_huadeng_usd import write_prices
                    write_prices(workbook,row,slots_by_sheet[ORDER_SHEET][summary_index],slots_by_sheet[REVIEW_SHEET][summary_index])
                if (factory_id, customer_code) == ('huadeng', 'casdon') and row.get('_huadeng_source_currency'):
                    casdon.link_money(workbook, row_number, slots_by_sheet[ORDER_SHEET][summary_index])
                elif (factory_id, customer_code) == ('huadeng', 'casdon'):
                    casdon.write_prices(workbook, row, row_number,
                        slots_by_sheet[ORDER_SHEET][summary_index], slots_by_sheet[REVIEW_SHEET][summary_index])
                if huadeng_columns and customer_code != 'casdon':
                    link_new_prices(workbook, huadeng_columns, row_number, slots_by_sheet[ORDER_SHEET][summary_index])
                from .customer_order_prices import write_source_amounts
                for name in (ORDER_SHEET, REVIEW_SHEET):
                    written_row = recovered_rows[index][name] if recovered_rows[index] else slots_by_sheet[name][summary_index]
                    write_source_amounts(workbook[name], written_row, row)
                if not recovered_rows[index]:
                    summary_index += 1
            for name, summary_row, item_row in green_pairs:
                detail = workbook[ITEM_SHEET]
                summary = workbook[name]
                if ([_text(detail.cell(item_row, c).value) for c in range(4, 9)] !=
                           [_text(summary.cell(summary_row, c).value) for c in range(3, 8)]):
                    raise CustomerOrderUnifiedError('Green Toys 导出三表身份不一致，已停止生成，请重新核对')
                for c, ic in ((1,1),(2,2),(8,9),(9,10),(10,11),(11,12),(12,13),(13,14),(18,25),(19,26)):
                    ref = f"'ITEM表'!{get_column_letter(ic)}{item_row}"
                    if summary.cell(summary_row, c).value != f'=IF(LEN({ref})=0,"",{ref})':
                        raise CustomerOrderUnifiedError('Green Toys 导出三表公式关联不一致，已停止生成')
        else:
            slots = _ensure_output_slots(workbook, len(rows))
            for row_number, row in zip(slots, rows, strict=True):
                _write_item_row(workbook[ITEM_SHEET], row_number, row)
                _write_summary_row(workbook[ORDER_SHEET], row_number, row)
                _write_summary_row(workbook[REVIEW_SHEET], row_number, row)
                if factory_id == "huakang-c" and customer_code in {"index", "jazwares", "strottman"}:
                    for name in (ORDER_SHEET, REVIEW_SHEET):
                        regional.write_summary_prices(workbook[name], row_number, row)
                if factory_id == 'huaxing' and customer_code in huaxing.ADVISORY_CUSTOMERS:
                    duplicate = any(i.get('code') == 'duplicate_order_warning' for i in row.get('issues', []))
                    for name in SHEETS:
                        huaxing._mark_generated_row(workbook[name], row_number, duplicate=duplicate)
        if factory_id == "huakang-a" and customer_code == "360":
            huakang_unified.organize_360_schedule(workbook, source_content=schedule_content)
            from app.services.customer_order_360_order_types import ensure_360_order_type_dropdowns, OrderTypeValidationError
            try:
                ensure_360_order_type_dropdowns(workbook, factory_id=factory_id, customer_code=customer_code)
            except OrderTypeValidationError as exc:
                raise CustomerOrderUnifiedError(str(exc)) from exc
        from app.services.customer_order_360_carton import ensure_carton_columns
        ensure_carton_columns(workbook, factory_id=factory_id, customer_code=customer_code)
        from app.services.customer_order_360_split_source import ensure_split_source_columns
        ensure_split_source_columns(workbook, factory_id=factory_id, customer_code=customer_code)
        if workbook.calculation is None:
            workbook.calculation = CalcProperties()
        workbook.calculation.calcMode = "auto"
        workbook.calculation.fullCalcOnLoad = True
        workbook.calculation.forceFullCalc = True
        if customer_code == 'zuru':
            from .customer_order_zuru import write_cny_prices
            write_cny_prices(workbook, preview['rows'])
        output = save_schedule(workbook, formula_results, preview['warnings'])
    finally:
        workbook.close()
    return output, preview["output_file_name"], decorate_manual_resolution_policy(preview)
