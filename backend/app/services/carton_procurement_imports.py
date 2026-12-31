from __future__ import annotations

import json
import hashlib
from contextvars import ContextVar
from contextlib import contextmanager
from copy import deepcopy
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from statistics import median
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.carton_procurement import CartonOrder, CartonOrderLine
from app.services.carton_dimensions import specification_unit
from app.services.carton_header_aliases import DELIVERY_IDENTITY_ALIASES
from app.services.carton_material_identity import material_conflicts
from app.services.carton_schedule_tracking import TRACKED_TYPES, identity as schedule_identity, tracked, effective_po
from app.services.order_workbook_bounds import worksheet_value_width


MAX_IMPORT_ROWS = 5_000
B_SCHEDULE_SCAN_ROWS = 8_000
B_SCHEDULE_VERSION = "schedule-huakang-b-item-v1"
B_TRACE_SHEETS = {"原始_华康B", "原始_取消单", "原始_问单", "原始_华康B已验货"}
B_HEADER_FIELDS = {"子货号", "包装版本（原表）", "验货状态", "走货状态", "取消单余数", "来源工作表", "原表行号"}
B_SECTIONS = {"在排订单": "PENDING", "问单": "PENDING", "取消单": "CANCELLED",
              "已验货(走货另行确认)": "INSPECTED", "已走货订单(待另行确认)": "HISTORY"}


def _b_item_header(name, rows):
    def label(text):
        return unicodedata.normalize("NFKC", str(text or "")).strip()
    return (label(name).casefold() == "item表" and len(rows) > 3 and
            {label(field) for field in B_HEADER_FIELDS} <= {label(cell) for cell in rows[2]} and
            label(rows[3][0]) == "在排订单")
MAX_PREVIEW_ROWS = 500
_prepared_sheets = ContextVar("carton_prepared_sheets", default=None)


@contextmanager
def prepared_sheets(filename, content, sheets):
    token = _prepared_sheets.set((filename, hashlib.sha256(content).digest(), sheets))
    try:
        yield
    finally:
        _prepared_sheets.reset(token)

# This value is also part of the delivery-import deduplication identity. Bump it
# whenever an OCR/parser change must reprocess files imported by an older build.
DELIVERY_IMPORT_PARSER_VERSION = "delivery-note-local-v11-unordered"
SCHEDULE_IMPORT_PARSER_VERSION = "schedule-item-source-customer-po-v9"
SCHEDULE_360_FALLBACK_VERSION = "schedule-item-360-shipping-fallback-v10"
INSPECTION_IMPORT_PARSER_VERSION = "schedule-item-sections-v4-amendment"
PACKAGING_TYPES = (
    "普通箱",
    "压线卡",
    "半亦箱",
    "全亦箱",
    "滑板纸",
    "展示盒",
    "内箱",
    "外箱",
    "平卡",
    "压卡",
    "啤卡",
    "刀卡",
    "卡纸",
    "天盖",
    "地盖",
    "纸箱",
)


WEEKLY_ALIASES = {
    "customer_po": {"客户po", "客户采购单号", "客户订单号", "customerpo"},
    "contract_no": {"reference", "合同号", "合同", "sc", "参考号"},
    "po_numbers": {"pono", "po", "po号", "客户po", "订单号"},
    "customer_name": {"客名国家", "客名", "客户", "国家", "customer"},
    "item_no": {"产品编号", "货号", "客货号", "itemno", "item"},
    "shipping_item_no": {"出货货号"},
    "split_source": {"拆单来源"},
    "product_name": {"产品名称", "品名", "description", "productname"},
    "quantity": {"数量", "订单数量", "qty", "quantity"},
    "carton_rule": {"装箱", "包装", "装箱方式", "pack", "packing"},
    "inspection_window": {"验货期请提前准备好货物", "验货期", "查货期", "inspectiondate"},
}

DELIVERY_ALIASES = {
    **DELIVERY_IDENTITY_ALIASES,
    "delivery_date": {"日期", "送货日期", "送货时间", "入库日期", "date"},
    "delivery_note_no": {"入库单号", "送货单号", "送货单", "dnno", "dn"},
    "quantity": {"外箱", "送货数量", "数量", "入库数量", "qty", "quantity"},
    "paper_quality": {"纸质", "材质", "paperquality", "description"},
    "dimension_unit": {"尺寸单位", "dimensionunit"},
    "length": {"长", "l", "length"},
    "width": {"宽", "w", "width"},
    "height": {"高", "h", "height"},
    "unit_price": {"单价", "unitprice", "price"},
    "location": {"仓位", "库位", "location"},
    "destination": {"客户"},
    "packaging_type": {"名称"},
    "specification": {"规格", "尺寸", "specification", "size"},
}


@dataclass(frozen=True)
class DeliveryOcrWord:
    text: str
    left: int
    top: int
    right: int
    bottom: int
    confidence: float

    @property
    def center_x(self) -> float:
        return (self.left + self.right) / 2

    @property
    def center_y(self) -> float:
        return (self.top + self.bottom) / 2


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _header_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", _text(value).lower())


def _identity(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", _text(value).lower())


def _dongkang_identity(value: Any) -> str:
    # Customer item numbers can be Chinese product names in the supplier file.
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", _text(value).casefold())


def _dimension_identity(value: Any) -> tuple[str, ...]:
    dimensions = re.findall(r"\d+(?:[.,]\d+)?", _text(value))
    if len(dimensions) < 2:
        return ()
    result: list[str] = []
    for dimension in dimensions[:3]:
        try:
            result.append(str(Decimal(dimension.replace(",", ".")).normalize()))
        except InvalidOperation:
            return ()
    return tuple(result)


def _number(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        result = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def _json_number(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _date_text(value: Any, datemode: int = 0) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)) and 20_000 <= float(value) <= 80_000:
        if datemode:
            try:
                import xlrd  # type: ignore

                return xlrd.xldate_as_datetime(float(value), datemode).date().isoformat()
            except Exception:
                pass
        return (datetime(1899, 12, 30) + timedelta(days=float(value))).date().isoformat()
    text = _text(value)
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    match = re.search(r"(20\d{2})[年/.-](\d{1,2})[月/.-](\d{1,2})", text)
    if match:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
    return ""


def _inspection_start_date(value: Any, reference_date: date) -> date | None:
    parsed = _date_text(value)
    if parsed:
        try:
            return date.fromisoformat(parsed)
        except ValueError:
            return None
    text = _text(value)
    match = re.search(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日?", text)
    if match is None:
        match = re.search(r"(?<!\d)(\d{1,2})[/.](\d{1,2})(?!\d)", text)
    if match is None:
        return None
    try:
        result = date(reference_date.year, int(match.group(1)), int(match.group(2)))
    except ValueError:
        return None
    if result < reference_date - timedelta(days=180):
        try:
            result = result.replace(year=result.year + 1)
        except ValueError:
            return None
    return result


_ORDER_TYPE_OPTIONS_SHEET = "_360订单类型选项"


def _is_order_type_options_sheet(sheet, definitions):
    from openpyxl.utils.cell import get_column_letter, quote_sheetname, range_to_tuple
    from app.services.customer_order_360_order_types import ORDER_TYPES

    if sheet.sheet_state != "veryHidden":
        return False
    if (sheet.max_row or 0) > MAX_IMPORT_ROWS or (sheet.max_column or 0) > 256:
        return False
    # Some exporters leave dimensions out of date. Read the actual cells
    # through the bounds below, including formulas without cached values.
    sheet.reset_dimensions()
    rows = sheet.iter_rows(values_only=True)
    header = next(rows, ())
    if not header or len(header) > 256 or header[0] != "华康A360订单类型选项引用_V1":
        return False
    # The exporter reserves A1 for its marker and writes lists only in
    # columns with a literal/range key. A pasted business row stays visible as
    # an unknown sheet even if the title and marker were copied.
    prefix = "_HX360_OrderTypes_"
    labels = {}
    values = {}
    for column, key in enumerate(header[1:], start=1):
        if key is None:
            continue
        if not isinstance(key, str):
            return False
        if key.startswith('literal:"') and key.endswith('"'):
            values[column] = set(key[9:-1].replace('""', '"').split(","))
        elif key.startswith("range:"):
            try:
                source, (left, top, right, bottom) = range_to_tuple(key[6:])
            except (TypeError, ValueError):
                return False
            if not all((left, top, right, bottom)) or (right - left + 1) * (bottom - top + 1) not in range(1, 1025):
                return False
            references = (
                f"{quote_sheetname(source)}!${get_column_letter(col)}${row}"
                for row in range(top, bottom + 1) for col in range(left, right + 1)
            )
            values[column] = set(ORDER_TYPES) | {f'=IF({ref}="","",{ref})' for ref in references}
        else:
            return False
        labels[prefix + hashlib.sha256(key.encode()).hexdigest()[:12]] = column
    limits = {}
    for definition in definitions.values():
        label = definition.name[:len(prefix) + 12]
        column = labels.get(label)
        if column is None:
            continue
        suffix = definition.name[len(label):]
        if suffix and not re.fullmatch(r"_\d+", suffix):
            continue
        try:
            title, (first_col, first_row, last_col, last_row) = range_to_tuple(definition.attr_text)
        except (TypeError, ValueError):
            continue
        if title == sheet.title and first_col == last_col == column + 1 and first_row == 2 and last_row:
            limits[column] = max(last_row, limits.get(column, 0))
    if not limits or set(limits) != set(values):
        return False
    return all(index <= MAX_IMPORT_ROWS and len(row) <= 256
               and all(value is None or (index <= limits.get(column, 0) and value in values[column])
                       for column, value in enumerate(row))
               for index, row in enumerate(rows, start=2))


def _sheet_rows(filename: str, content: bytes, *, strict_item_limit: bool = False,
                strict_row_limit: int | None = None, include_ignored_sheets: bool = False,
                recognize_b: bool = False) -> list[tuple[str, list[list[Any]], int]]:
    prepared = _prepared_sheets.get()
    if prepared is not None and not strict_item_limit and strict_row_limit is None \
            and prepared[:2] == (filename, hashlib.sha256(content).digest()):
        return list(prepared[2])
    suffix = Path(filename).suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        try:
            from openpyxl import load_workbook  # type: ignore
            from zipfile import ZipFile

            if strict_item_limit:
                with ZipFile(BytesIO(content)) as archive:
                    if sum(info.file_size for info in archive.infolist()) > 200 * 1024**2:
                        raise HTTPException(422, "排期解压后超过 200MB 限制")
            workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"无法读取 Excel 文件：{exc}") from exc
        result: list[tuple[str, list[list[Any]], int]] = []
        try:
            sheets = workbook.worksheets
            if strict_item_limit:
                from app.services import huakang_b_justplay as justplay
                for sheet in sheets:
                    if justplay.label(sheet.title) != justplay.MAIN:
                        continue
                    if recognize_b:
                        if any(justplay.label(sh.title).casefold() == "item表" for sh in sheets):
                            raise HTTPException(422, "原表与 ITEM 表不能混在同一文件，请分开上传")
                        return justplay.native_sheets(workbook, include_history=True)
                    headers = next(sheet.iter_rows(min_row=3, max_row=3, max_col=64, values_only=True), ())
                    if {"订单编号", "接单类型", "子货号", "截数期"} <= set(map(justplay.label, headers)):
                        raise HTTPException(422, "请在华康 B 多客户排期入口上传 Justplay 原表")
                # The ITEM contract excludes duplicate summary sheets. Select
                # before materializing cells, not after reading the whole book.
                selected = [sheet for sheet in sheets if "item" in sheet.title.casefold()] or sheets
                b_sheet = next((sheet for sheet in selected
                                if sheet.title.casefold() == "item表"
                                and _b_item_header(sheet.title, list(sheet.iter_rows(
                                    min_row=1, max_row=4, max_col=64, values_only=True)))), None)
                if b_sheet:
                    if not recognize_b:
                        raise HTTPException(422, "此模板仅可用于华康 B 多客周排期")
                    if len(sheets) > 24:
                        raise HTTPException(422, "华康 B 排期工作表过多，请核对原文件")
                    selected = [b_sheet]
                    first = next(b_sheet.iter_rows(max_row=1, max_col=1, values_only=True), (None,))
                    if justplay.jp_item_title(first[0]) and "接单表" in workbook.sheetnames:
                        if workbook["接单表"].sheet_state != "visible" or b_sheet.sheet_state != "visible":
                            raise HTTPException(422, "请核对 JP 接单表和 ITEM 表是否都可见")
                        selected.append(workbook["接单表"])
                        if "原始_华康B" in workbook.sheetnames:
                            selected.append(workbook["原始_华康B"])
                if include_ignored_sheets:
                    official_options = False
                    if (_ORDER_TYPE_OPTIONS_SHEET in workbook.sheetnames
                            and workbook[_ORDER_TYPE_OPTIONS_SHEET] not in selected
                            and workbook[_ORDER_TYPE_OPTIONS_SHEET].sheet_state == "veryHidden"):
                        formula_book = load_workbook(BytesIO(content), read_only=True, data_only=False)
                        try:
                            official_options = _is_order_type_options_sheet(
                                formula_book[_ORDER_TYPE_OPTIONS_SHEET], formula_book.defined_names)
                        finally:
                            formula_book.close()
                    result.extend((sheet.title, [], 0) for sheet in sheets
                                  if sheet not in selected
                                  and (sheet.title != _ORDER_TYPE_OPTIONS_SHEET or not official_options))
                sheets = selected
            for sheet in sheets:
                if strict_item_limit:
                    row_limit = (B_SCHEDULE_SCAN_ROWS if b_sheet is not None else MAX_IMPORT_ROWS
                                 if 'item' in sheet.title.casefold() else MAX_IMPORT_ROWS + 1)
                    if strict_row_limit is not None:
                        row_limit = min(row_limit, strict_row_limit)
                    height, width = worksheet_value_width(
                        workbook, sheet, row_limit, 256,
                        f'工作表“{sheet.title}”超过 {row_limit} 行或 256 列有效内容，请拆分后导入；本次未导入任何行',
                    )
                    # Skip distant formatting without moving or dropping stored values.
                    rows = [list(row) for row in sheet.iter_rows(
                        min_row=1, max_row=height, min_col=1, max_col=width, values_only=True,
                    )] if height and width else []
                    result.append((sheet.title, rows, 1 if workbook.epoch.year == 1904 else 0))
                    continue
                if strict_row_limit and (sheet.max_row or 0) > strict_row_limit:
                    raise HTTPException(422, f"送货工作表“{sheet.title}”超过 {strict_row_limit} 行，请拆分文件后导入")
                if (sheet.max_row or 0) > MAX_IMPORT_ROWS + 1 or (sheet.max_column or 0) > 256:
                    raise HTTPException(422, f"工作表“{sheet.title}”超过 5000 条明细或 256 列，请拆分或清理空白格式后导入；本次未导入任何行")
                # Valid OOXML may omit dimensions (including our published templates).
                # Enforce the same limits while reading instead of trusting metadata.
                rows = []
                for index, row in enumerate(sheet.iter_rows(values_only=True), 1):
                    if strict_row_limit and index > strict_row_limit:
                        raise HTTPException(422, f"送货工作表“{sheet.title}”超过 {strict_row_limit} 行，请拆分文件后导入")
                    if index > MAX_IMPORT_ROWS + 1 or len(row) > 256:
                        raise HTTPException(422, f"工作表“{sheet.title}”超过 5000 条明细或 256 列，请拆分或清理空白格式后导入；本次未导入任何行")
                    rows.append(list(row))
                result.append((sheet.title, rows, 1 if workbook.epoch.year == 1904 else 0))
        finally:
            workbook.close()
        return result
    if suffix == ".xls":
        try:
            import xlrd  # type: ignore

            workbook = xlrd.open_workbook(file_contents=content, formatting_info=False)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"无法读取旧版 XLS 文件：{exc}") from exc
        sheets = workbook.sheets()
        ignored = []
        if strict_item_limit:
            selected = [sheet for sheet in sheets if "item" in sheet.name.casefold()] or sheets
            if include_ignored_sheets:
                ignored = [(sheet.name, [], workbook.datemode) for sheet in sheets if sheet not in selected]
            sheets = selected
        if any(sheet.nrows > MAX_IMPORT_ROWS + 1 or sheet.ncols > 256 for sheet in sheets):
            raise HTTPException(422, "工作表超过 5000 条明细或 256 列，请拆分后导入；本次未导入任何行")
        if strict_row_limit and any(sheet.nrows > strict_row_limit for sheet in sheets):
            raise HTTPException(422, f"送货工作表超过 {strict_row_limit} 行，请拆分文件后导入")
        if strict_item_limit and any("item" in sheet.name.casefold() and sheet.nrows > MAX_IMPORT_ROWS for sheet in workbook.sheets()):
            raise HTTPException(422, f"ITEM 工作表超过 {MAX_IMPORT_ROWS} 行，请拆分后导入")
        return ignored + [
            (
                sheet.name,
                [sheet.row_values(index) for index in range(sheet.nrows)],
                workbook.datemode,
            )
            for sheet in sheets
        ]
    raise HTTPException(status_code=422, detail="该导入类型需要 Excel 文件")


def _header_mapping(rows: list[list[Any]], aliases: dict[str, set[str]]) -> tuple[int, dict[str, int]] | None:
    normalized_aliases = {
        field: {_header_key(alias) for alias in names}
        for field, names in aliases.items()
    }
    best: tuple[int, dict[str, int]] | None = None
    for row_index, row in enumerate(rows[:20]):
        mapping: dict[str, int] = {}
        for column_index, value in enumerate(row):
            key = _header_key(value)
            if not key:
                continue
            for field, names in normalized_aliases.items():
                if field not in mapping and key in names:
                    mapping[field] = column_index
        if best is None or len(mapping) > len(best[1]):
            best = row_index, mapping
    return best


def _cell(row: list[Any], mapping: dict[str, int], field: str) -> Any:
    index = mapping.get(field)
    return row[index] if index is not None and index < len(row) else None


def _split_paper(value: Any) -> tuple[str, str]:
    text = _text(value)
    for packaging_type in PACKAGING_TYPES:
        if text.lower().endswith(packaging_type.lower()):
            quality = text[: -len(packaging_type)].strip(" /-")
            return quality or "待复核", packaging_type
    return text or "待复核", "待复核"


def _specification(row: list[Any], mapping: dict[str, int]) -> str:
    explicit = _text(_cell(row, mapping, "specification"))
    dimension_unit = _text(_cell(row, mapping, "dimension_unit")).lower()
    if explicit:
        if dimension_unit and not specification_unit(explicit)[0]:
            return f"{explicit} {dimension_unit}"
        return explicit
    dimensions = [_number(_cell(row, mapping, field)) for field in ("length", "width", "height")]
    present = [str(value.normalize()) for value in dimensions if value is not None]
    suffix = f" {dimension_unit}" if dimension_unit else ""
    return " × ".join(present) + (suffix if present else "")


def _dongkang_destination_factory(value: Any) -> str:
    destination = _header_key(value)
    for suffix in "abcd":
        if destination.startswith(f"华康{suffix}"):
            return f"huakang-{suffix}"
    if destination.startswith("华兴"):
        return "huaxing"
    if destination.startswith("华登"):
        return "huadeng"
    return ""


def _ocr_key(value: Any) -> str:
    return re.sub(r"[^A-Z0-9\u4e00-\u9fff]", "", _text(value).upper())


def _delivery_date_from_text(value: Any) -> str:
    parsed = _date_text(value)
    if parsed:
        return parsed
    text = _text(value)
    match = re.search(r"(?<!\d)(\d{2})[/.\-](\d{1,2})[/.\-](\d{1,2})(?!\d)", text)
    if match is None:
        return ""
    try:
        return date(2000 + int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
    except ValueError:
        return ""


def _delivery_ocr_words(result: Any) -> list[DeliveryOcrWord]:
    if result is None:
        return []
    try:
        texts = list(getattr(result, "txts", ()))
        boxes = list(getattr(result, "boxes", ()))
        scores = list(getattr(result, "scores", ()))
    except Exception:
        return []

    words: list[DeliveryOcrWord] = []
    for index, value in enumerate(texts):
        text = _text(value)
        if not text or index >= len(boxes):
            continue
        try:
            points = boxes[index]
            xs = [float(point[0]) for point in points]
            ys = [float(point[1]) for point in points]
            score = float(scores[index]) if index < len(scores) else 0.8
        except (TypeError, ValueError, IndexError):
            continue
        if not xs or not ys:
            continue
        words.append(
            DeliveryOcrWord(
                text=text,
                left=int(min(xs)),
                top=int(min(ys)),
                right=max(int(min(xs)) + 1, int(max(xs))),
                bottom=max(int(min(ys)) + 1, int(max(ys))),
                confidence=score,
            )
        )
    return words


def _closest_header_word(
    words: list[DeliveryOcrWord],
    predicate,
    header_y: float | None = None,
) -> DeliveryOcrWord | None:
    candidates = [word for word in words if predicate(_ocr_key(word.text))]
    if not candidates:
        return None
    if header_y is None:
        return min(candidates, key=lambda word: word.center_y)
    return min(candidates, key=lambda word: abs(word.center_y - header_y))


def _delivery_table_geometry(words: list[DeliveryOcrWord]) -> dict[str, float] | None:
    order_header = _closest_header_word(
        words,
        lambda key: "订单编号" in key or key in {"PONO", "PON0"},
    )
    description_header = _closest_header_word(words, lambda key: "DESCRIPTION" in key)
    specification_header = _closest_header_word(words, lambda key: "SPECIFICATION" in key)
    if order_header is None or description_header is None or specification_header is None:
        return None

    header_y = median(
        [order_header.center_y, description_header.center_y, specification_header.center_y]
    )
    order_header = _closest_header_word(
        words,
        lambda key: "订单编号" in key or key in {"PONO", "PON0"},
        header_y,
    )
    description_header = _closest_header_word(words, lambda key: "DESCRIPTION" in key, header_y)
    specification_header = _closest_header_word(words, lambda key: "SPECIFICATION" in key, header_y)
    if order_header is None or description_header is None or specification_header is None:
        return None

    quantity_characters = [
        word
        for word in words
        if _ocr_key(word.text) in {"数", "量"} and abs(word.center_y - header_y) <= 90
    ]
    if len(quantity_characters) >= 2:
        quantity_center = sum(word.center_x for word in quantity_characters) / len(quantity_characters)
    else:
        quantity_header = _closest_header_word(words, lambda key: key.startswith("QUANTITY"), header_y)
        if quantity_header is not None:
            quantity_center = quantity_header.left + (quantity_header.right - quantity_header.left) * 0.16
        else:
            quantity_center = specification_header.center_x + (
                specification_header.center_x - description_header.center_x
            ) * 0.78

    unit_price_header = _closest_header_word(words, lambda key: key in {"单价", "UNITPRICE"}, header_y)
    unit_price_center = (
        unit_price_header.center_x
        if unit_price_header is not None
        else quantity_center + (quantity_center - specification_header.center_x) * 0.65
    )
    centers = [
        order_header.center_x,
        description_header.center_x,
        specification_header.center_x,
        quantity_center,
        unit_price_center,
    ]
    if any(right <= left for left, right in zip(centers, centers[1:])):
        return None

    relevant_headers = [
        word
        for word in words
        if abs(word.center_y - header_y) <= 90
        and any(
            marker in _ocr_key(word.text)
            for marker in ("订单编号", "PONO", "DESCRIPTION", "SPECIFICATION", "QUANTITY", "数", "量", "单价")
        )
    ]
    return {
        "header_bottom": float(max(word.bottom for word in relevant_headers)),
        "order_description": (centers[0] + centers[1]) / 2,
        "description_specification": (centers[1] + centers[2]) / 2,
        "specification_quantity": (centers[2] + centers[3]) / 2,
        "quantity_unit_price": (centers[3] + centers[4]) / 2,
    }


def _normalize_order_reference(value: Any) -> str:
    reference = re.sub(r"[^A-Z0-9/\-]", "", _text(value).upper())
    marker = reference.find("700")
    if 0 < marker <= 3 and all(character in "SCOS0528BQD" for character in reference[:marker]):
        reference = "SC" + reference[marker:]
    return reference


def _delivery_order_parts(words: list[DeliveryOcrWord]) -> tuple[str, str, str]:
    candidates = [
        word
        for word in words
        if "/" in word.text and "-" in word.text and re.search(r"\d", word.text)
    ]
    if not candidates:
        return "", "", ""
    primary = max(candidates, key=lambda word: len(_normalize_order_reference(word.text)))
    reference = _normalize_order_reference(primary.text)
    trailing = [
        re.sub(r"\D", "", word.text)
        for word in words
        if word.center_y > primary.center_y
        and word.top <= primary.bottom + max(55, primary.bottom - primary.top)
        and re.fullmatch(r"\s*\d{1,2}\s*", word.text)
    ]
    if trailing:
        reference += trailing[0]
    if "-" not in reference:
        return reference, "", ""
    contract_no, item_no = reference.split("-", 1)
    return reference, contract_no, item_no


def _delivery_description_parts(words: list[DeliveryOcrWord]) -> tuple[str, str]:
    text = " ".join(word.text for word in sorted(words, key=lambda word: word.left)).strip()
    packaging_type = ""
    for candidate in PACKAGING_TYPES:
        if candidate in text:
            packaging_type = candidate
            break
    quality_match = re.search(r"(?<![A-Z0-9])([A-Z]\d{1,3}(?:\+[A-Z0-9]+)?|[A-Z]\d+[A-Z])(?![A-Z0-9])", text.upper())
    paper_quality = quality_match.group(1) if quality_match else ""
    return packaging_type or "待复核", paper_quality or "待复核"


def _delivery_specification(words: list[DeliveryOcrWord], row_words: list[DeliveryOcrWord]) -> str:
    text = " ".join(word.text for word in sorted(words, key=lambda word: word.left))
    match = re.search(
        r"(\d+(?:[.,]\d+)?)\s*[X×*]\s*(\d+(?:[.,]\d+)?)\s*[X×*]\s*(\d+(?:[.,]\d+)?)",
        text,
        re.IGNORECASE,
    )
    if match is None:
        return text.strip()
    dimensions = [part.replace(",", ".") for part in match.groups()]
    units = {"IN": "in", "INCH": "in", "INCHES": "in", "英寸": "in", "英吋": "in",
             "CM": "cm", "厘米": "cm", "公分": "cm", "MM": "mm", "毫米": "mm"}
    stated = list(dict.fromkeys(units[key] for word in row_words if (key := _ocr_key(word.text)) in units))
    suffix = " " + " / ".join(stated) if stated else ""
    return " × ".join(dimensions) + suffix


def _delivery_document_metadata(words: list[DeliveryOcrWord]) -> tuple[str, str]:
    delivery_note_no = ""
    delivery_date = ""
    for word in words:
        if not delivery_note_no:
            match = re.search(r"\bDN\s*[-.:]?\s*([A-Z0-9/-]{5,})", word.text, re.IGNORECASE)
            if match:
                delivery_note_no = f"DN{match.group(1).upper()}"
        if not delivery_date:
            delivery_date = _delivery_date_from_text(word.text)
    return delivery_note_no, delivery_date


def _delivery_rows_from_ocr_words(words: list[DeliveryOcrWord]) -> dict[str, Any] | None:
    geometry = _delivery_table_geometry(words)
    if geometry is None:
        return None

    header_bottom = geometry["header_bottom"]
    total_words = [
        word
        for word in words
        if word.center_y > header_bottom and _ocr_key(word.text) in {"合计", "TOTAL"}
    ]
    table_bottom = min((word.top for word in total_words), default=max(word.bottom for word in words))
    quantity_words = [
        word
        for word in words
        if geometry["specification_quantity"] <= word.center_x < geometry["quantity_unit_price"]
        and header_bottom < word.center_y < table_bottom
        and re.fullmatch(r"\s*\d+(?:[.,]\d+)?\s*", word.text)
        and (_number(word.text) or Decimal(0)) > 0
    ]
    quantity_words.sort(key=lambda word: word.center_y)
    if not quantity_words:
        return None

    grouped_quantities: list[list[DeliveryOcrWord]] = []
    for word in quantity_words:
        if not grouped_quantities:
            grouped_quantities.append([word])
            continue
        current_center = sum(item.center_y for item in grouped_quantities[-1]) / len(grouped_quantities[-1])
        height = max(12, word.bottom - word.top)
        if abs(word.center_y - current_center) <= height * 0.7:
            grouped_quantities[-1].append(word)
        else:
            grouped_quantities.append([word])

    anchors: list[tuple[float, Decimal]] = []
    for group in grouped_quantities:
        raw_amount = "".join(word.text.strip() for word in sorted(group, key=lambda word: word.left))
        amount = _number(raw_amount)
        if amount is not None and amount > 0:
            anchors.append((sum(word.center_y for word in group) / len(group), amount))
    if not anchors:
        return None

    delivery_note_no, delivery_date = _delivery_document_metadata(words)
    rows: list[dict[str, Any]] = []
    for index, (anchor_y, amount) in enumerate(anchors):
        previous_y = anchors[index - 1][0] if index else header_bottom
        next_y = anchors[index + 1][0] if index + 1 < len(anchors) else table_bottom
        top = (previous_y + anchor_y) / 2 if index else header_bottom
        bottom = (anchor_y + next_y) / 2 if index + 1 < len(anchors) else table_bottom
        row_words = [word for word in words if top < word.center_y <= bottom]
        order_words = [word for word in row_words if word.center_x < geometry["order_description"]]
        description_words = [
            word
            for word in row_words
            if geometry["order_description"] <= word.center_x < geometry["description_specification"]
        ]
        specification_words = [
            word
            for word in row_words
            if geometry["description_specification"] <= word.center_x < geometry["specification_quantity"]
        ]
        order_reference, contract_no, item_no = _delivery_order_parts(order_words)
        packaging_type, paper_quality = _delivery_description_parts(description_words)
        rows.append(
            {
                "source_sheet": "OCR四列表格",
                "source_row": index + 1,
                "delivery_note_no": delivery_note_no,
                "delivery_date": delivery_date,
                "order_reference": order_reference,
                "contract_no": contract_no,
                "item_no": item_no,
                "packaging_type": packaging_type,
                "paper_quality": paper_quality,
                "specification": _delivery_specification(specification_words, row_words),
                "delivered_quantity": _json_number(amount),
                "unit_price": 0,
                "location": "",
            }
        )

    complete_orders = sum(1 for row in rows if row["contract_no"] and row["item_no"])
    complete_descriptions = sum(1 for row in rows if row["paper_quality"] != "待复核")
    complete_specifications = sum(1 for row in rows if row["specification"])
    return {
        "rows": rows,
        "delivery_note_no": delivery_note_no,
        "delivery_date": delivery_date,
        "score": len(rows) * 20 + complete_orders * 50 + complete_descriptions * 10 + complete_specifications * 10,
    }


def _parse_delivery_image_table(content: bytes) -> dict[str, Any] | None:
    try:
        from PIL import Image, ImageOps  # type: ignore
        from app.services.carton_mark import get_rapidocr_engine, resize_for_ocr
    except Exception:
        return None

    engine = get_rapidocr_engine()
    if engine is None:
        return None
    try:
        source_image = ImageOps.exif_transpose(Image.open(BytesIO(content))).convert("RGB")
    except Exception:
        return None

    best: dict[str, Any] | None = None
    best_words: list[DeliveryOcrWord] = []
    for angle in (0, 90, 270, 180):
        image = source_image if angle == 0 else source_image.rotate(angle, expand=True, fillcolor="white")
        try:
            result = engine(resize_for_ocr(image))
        except Exception:
            continue
        words = _delivery_ocr_words(result)
        parsed = _delivery_rows_from_ocr_words(words)
        if parsed is not None and (best is None or parsed["score"] > best["score"]):
            best = parsed
            best_words = words
        if best is not None and best["score"] >= 500:
            break

    if best is None or not best["rows"]:
        return None
    missing_orders = sum(1 for row in best["rows"] if not row["contract_no"] or not row["item_no"])
    warnings = [
        "已按送货单四列表格识别：订单编号=合同号+货号、品名=纸品类型+纸质、规格=订单规格、数量=纸箱数量；DN 号仅作为送货单元数据，不参与订单匹配。"
    ]
    if missing_orders:
        warnings.append(f"有 {missing_orders} 行订单编号未完整识别，需要人工复核原图")
    raw_text = "\n".join(word.text for word in sorted(best_words, key=lambda word: (word.center_y, word.left)))
    return {
        "rows": best["rows"],
        "warnings": warnings,
        "engine": "rapidocr-delivery-table-v1",
        "document": {
            "delivery_note_no": best["delivery_note_no"],
            "delivery_date": best["delivery_date"],
            "raw_text_excerpt": raw_text[:3000],
        },
    }


def _item_date_text(value: Any, datemode: int, *, iso_timestamp: bool = False) -> str:
    if iso_timestamp and isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?", text):
            try:
                return datetime.fromisoformat(text).date().isoformat()
            except ValueError:
                return ""
    # ITEM dates must be one complete date; staged/yearless text is human evidence.
    if isinstance(value, str) and not re.fullmatch(
        r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4}|\d{4}年\d{1,2}月\d{1,2}日?)",
        value.strip(),
    ):
        return ""
    try:
        return _date_text(value, datemode)
    except (ValueError, OverflowError):
        return ""


def _item_review_reason(row, item_no, quantity):
    if row.get("schedule_section") == "CANCELLED":
        return "来源表取消单区：核对是否已经下过纸箱采购单；不会自动取消正式订单"
    if row.get("schedule_section") == "SHIPPED":
        return "来源表已走货区：保留记录，不作为当前待下单需求"
    if row.get("order_type") not in TRACKED_TYPES:
        return f"{row.get('order_type') or '未标订单类型'}：待人工确认，不计入正单下单核对"
    if not row.get("contract_no") or not item_no:
        return "正单缺少合同号或产品编号，不能按相邻行或单独货号推断订单"
    if quantity is None or quantity <= 0:
        return "正单数量为空、无效或非正数，请确认需求；不会自动取消采购单"
    return ""


def _item_duplicate_reviews(rows, item_numbers, review_reasons):
    identities: dict[tuple[str, ...], list[int]] = {}
    for index, (row, item_no) in enumerate(zip(rows, item_numbers)):
        if review_reasons[index]:
            continue
        key = tuple(unicodedata.normalize("NFKC", value).strip().casefold()
                    for value in (row.get("contract_no") or "", item_no)) + (effective_po(row),)
        identities.setdefault(key, []).append(index)
    for duplicates in identities.values():
        if len(duplicates) > 1:
            for index in duplicates:
                review_reasons[index] = "合同、货号和 SO#/Reference 相同，待人工确认是否重复或分批；核实前暂停标记和下单"


def _parse_item_schedule(sheets: list[tuple[str, list[list[Any]], int]], *, huakang_b=False) -> dict[str, Any]:
    """Read the unified ITEM source without including its duplicate order-summary tab."""
    aliases = {
        "contract_no": {"Contract No.", "合同号"},
        "source_reference": {"SO#/Reference", "SO/Reference"},
        "customer_po": {"P/O#:", "客户PO"},
        "order_type": {"订单类型"},
        "production_no": {"生产单号"},
        "customer_name": {"客名"},
        "item_no": {"产品编号"},
        "shipping_item_no": {"出货货号"},
        "split_source": {"拆单来源"},
        "product_name": {"产品中文名称"},
        "quantity": {"數量", "数量"},
        "carton_rule": {"装箱"},
        "carton_count": {"箱数"},
        "inspection_window": {"验货日期"},
        "customer_due_date": {"客要求走货期"},
        "note": {"备注"},
    }
    if huakang_b:
        from app.services.huakang_b_justplay import SECTIONS
        aliases.update(inspection_status={"验货状态"}, sub_item_no={"子货号"}, customs_item_no={"报关货号"}, packaging_version={"包装版本（原表）"},
                       production_note={"生产备注"}, sampling_date={"抽板日期"},
                       cancel_balance={"取消单余数"}, original_sheet={"来源工作表"}, original_row={"原表行号"})
    history: list[dict[str, Any]] = []
    result: list[dict[str, Any]] = []
    review_reasons: list[str] = []
    mappings: list[dict[str, Any]] = []
    for name, rows, datemode in sheets:
        header = _header_mapping(rows, aliases)
        identity_headers = {"contract_no", "item_no", "source_reference", "customer_po"}
        if header is None or "quantity" not in header[1] or not identity_headers.intersection(header[1]):
            raise HTTPException(422, f"ITEM 工作表“{name}”缺少数量或可识别的订单字段，请检查统一模板")
        index, mapping = header
        header_keys = [_header_key(value) for value in rows[index]]
        for field, names in aliases.items():
            if sum(key in {_header_key(name) for name in names} for key in header_keys) > 1:
                raise HTTPException(422, f"ITEM 工作表“{name}”有重复的 {field} 列，请保留一个明确来源")
        mappings.append({"sheet": name, "header_row": index + 1,
                         "fields": {field: _text(rows[index][column]) for field, column in mapping.items()}})
        section = "PENDING"
        b_partition = "在排订单"
        for source_row, cells in enumerate(rows[index + 1:], index + 2):
            values = {field: _text(_cell(cells, mapping, field)) for field in mapping}
            section_label = _text(cells[0]) if cells else ""
            if huakang_b and not any(values.get(field) for field in ("contract_no", "source_reference", "customer_po", "item_no", "quantity", "order_type")):
                section_label = unicodedata.normalize("NFKC", section_label)
                if section_label in B_SECTIONS:
                    section = B_SECTIONS[section_label]
                    b_partition = section_label
                elif section_label or any(values.values()):
                    raise HTTPException(422, f"ITEM 表第 {source_row} 行分区无法识别，请核对原表")
                continue
            if section_label in {"取消单", "退单", "退货单", "已走货订单", "已送货订单", "已送货", "已走货", "待下单", "待下订单", "未下单订单"} and not any(
                values.get(field) for field in ("contract_no", "source_reference", "customer_po", "item_no", "quantity")
            ):
                if section_label in {"取消单", "退单", "退货单"}:
                    section = "CANCELLED"
                elif section_label in {"已走货订单", "已送货订单", "已送货", "已走货"}:
                    section = "SHIPPED"
                else:
                    section = "PENDING"
                continue
            if not any(values.get(field) for field in ("contract_no", "source_reference", "customer_po", "item_no", "quantity", "order_type")):
                continue
            quantity = _number(_cell(cells, mapping, "quantity"))
            row: dict[str, Any] = {
                **values, "source_customer_name": values.get("customer_name", ""), "source_sheet": name, "source_row": source_row,
                "template": "unified-item", "quantity": _json_number(quantity), "schedule_section": section,
                "reference": values.get("contract_no", ""),
                "po_numbers": values.get("customer_po", ""),
                "source_inspection_window": values.get("inspection_window", ""),
                "source_customer_due_date": values.get("customer_due_date", ""),
                "inspection_window": _item_date_text(_cell(cells, mapping, "inspection_window"), datemode, iso_timestamp=huakang_b),
                "customer_due_date": _item_date_text(_cell(cells, mapping, "customer_due_date"), datemode, iso_timestamp=huakang_b),
            }
            row["date_review_required"] = any(values.get(field) and not row[field]
                                              for field in ("inspection_window", "customer_due_date"))
            if huakang_b:
                # Sorting across section rows must never turn an inspected/cancelled line into live demand.
                expected = SECTIONS.get(values.get("original_sheet"))
                if section != "HISTORY" and ((expected and unicodedata.normalize("NFKC", expected) != b_partition)
                        or (section == "PENDING" and values.get("inspection_status") == "已验货")):
                    raise HTTPException(422, f"ITEM 第 {source_row} 行来源或验货状态与分区不符，请检查是否跨区排序")
                row.update(huakang_b=True, source_item_no=values.get("item_no", ""), item_no=values.get("sub_item_no", ""))
                row["sampling_date"] = _item_date_text(_cell(cells, mapping, "sampling_date"), datemode, iso_timestamp=True)
                if section in {"INSPECTED", "HISTORY"}:
                    history.append({key: row.get(key) for key in (
                        "source_sheet", "source_row", "original_sheet", "original_row", "source_customer_name",
                        "source_reference", "customer_po", "contract_no", "item_no", "order_type", "schedule_section",
                    )})
                    continue
            review_reasons.append(_item_review_reason(row, row.get("item_no"), quantity))
            result.append(row)
            if len(result) > MAX_IMPORT_ROWS:
                raise HTTPException(422, f"ITEM 数据超过 {MAX_IMPORT_ROWS} 行，请拆分文件后导入")
    if not result and not history:
        raise HTTPException(422, "排期表缺少订单明细，请填写订单数据后重新导入。")
    if not huakang_b:
        _item_duplicate_reviews(result, [row.get("item_no") or "" for row in result], review_reasons)
    for row, reason in zip(result, review_reasons):
        if reason:
            row.update(match_status="REVIEW_REQUIRED", suggestion=reason)
    return {"rows": result, "engine": "unified-item-header-mapping", "field_mappings": mappings,
            "warnings": ["读取 ITEM 表的待下单、取消单和已走货分区；待下单区正单、正式PO、加单和改单参与下单核对，其他记录保留待确认。接单表不重复导入。",
                         "Contract No.、SO#/Reference、P/O#: 分别保留；SO 用于排期身份，下单客户 PO 只取原表 P/O#:，空白不以 SO 或相邻行补齐。",
                         "无年份、多阶段或无效日期保留原文并标记待确认，不猜测日期。"],
            "review_count": sum(row.get("match_status") == "REVIEW_REQUIRED" or row.get("date_review_required", False) for row in result),
            **({"huakang_b_history": history, "huakang_b_format": True} if huakang_b else {})}


def _parse_weekly(filename: str, content: bytes, *, recognize_b=False) -> dict[str, Any]:
    sheets = _sheet_rows(filename, content, strict_item_limit=True, include_ignored_sheets=True, recognize_b=recognize_b)
    if recognize_b and sheets and sheets[0][0] == "华康B" and sheets[0][1]:
        from app.services.huakang_b_justplay import parse_native
        return parse_native(sheets)
    b_sheet = next((sheet for sheet in sheets if recognize_b and _b_item_header(sheet[0], sheet[1])), None)
    if b_sheet:
        permitted = B_TRACE_SHEETS | {"接单表", "正单评审表", "映射说明", b_sheet[0]}
        unknown = [name for name, _, _ in sheets if name not in permitted]
        if unknown:
            raise HTTPException(422, "华康 B 排期有未识别工作表，请先核对是否有业务明细：" + "、".join(unknown))
        parsed = _parse_item_schedule([b_sheet], huakang_b=True)
        from app.services.huakang_b_justplay import read_jp_item
        read_jp_item(parsed, b_sheet, sheets)
        parsed["warnings"] = ["只读取 ITEM 表；其余已识别工作表保留追溯。已验货与待确认走货分区仅留历史。"]
        return parsed
    item_sheets = [sheet for sheet in sheets if "item" in sheet[0].casefold()]
    if item_sheets:
        parsed = _parse_item_schedule(item_sheets)
        from app.services.carton_schedule_recovery import inspection_dates
        dates = inspection_dates(content, parsed)
        for row in parsed["rows"]:
            day = dates.get((row["source_sheet"], row["source_row"]))
            if day:
                row.update(inspection_window=day, source_inspection_window=day)
        # FULL claims completeness only for the documented ITEM layout. Keep
        # ignored, unfamiliar sheets explicit rather than guessing.
        unknown = [name for name, rows, _ in sheets if "item" not in name.casefold()
            and name.strip() not in {"接单表", "正单评审表"}
            and not any(marker in _header_key(name) for marker in ("说明", "示例", "instruction", "example"))]
        parsed["coverage_parse"] = {"version": 1, "unrecognized_sheets": unknown}
        if unknown:
            parsed["warnings"].append("以下工作表未按 ITEM 识别：" + "、".join(unknown)
                + "；本次只导入 ITEM 表，请核对这些表是否还有业务明细。")
        return parsed
    parsed: list[dict[str, Any]] = []
    warnings: list[str] = []
    for sheet_name, rows, _ in sheets:
        header = _header_mapping(rows, WEEKLY_ALIASES)
        if header is None or not {"contract_no", "quantity"}.issubset(header[1]):
            sheet_key = _header_key(sheet_name)
            if any(marker in sheet_key for marker in ("说明", "示例", "instruction", "example")):
                continue
            if any(any(_text(cell) for cell in row) for row in rows[:20]):
                warnings.append(f"工作表“{sheet_name}”未找到可识别的排期表头")
            continue
        header_index, mapping = header
        for source_row, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
            contract_no = _text(_cell(row, mapping, "contract_no"))
            item_no = _text(_cell(row, mapping, "item_no"))
            amount = _number(_cell(row, mapping, "quantity"))
            if not contract_no and not item_no:
                continue
            if amount is None or amount <= 0:
                warnings.append(f"{sheet_name} 第 {source_row} 行数量无效，已跳过")
                continue
            parsed.append(
                {
                    "source_sheet": sheet_name,
                    "source_row": source_row,
                    "reference": contract_no,
                    "contract_no": contract_no,
                    "customer_po": _text(_cell(row, mapping, "customer_po")),
                    "po_numbers": _text(_cell(row, mapping, "po_numbers")),
                    "customer_name": _text(_cell(row, mapping, "customer_name")),
                    "item_no": item_no,
                    "shipping_item_no": _text(_cell(row, mapping, "shipping_item_no")),
                    "split_source": _text(_cell(row, mapping, "split_source")),
                    "product_name": _text(_cell(row, mapping, "product_name")),
                    "quantity": _json_number(amount),
                    "carton_rule": _text(_cell(row, mapping, "carton_rule")),
                    "inspection_window": _text(_cell(row, mapping, "inspection_window")),
                }
            )
            if len(parsed) > MAX_IMPORT_ROWS:
                raise HTTPException(422, f"排期超过 {MAX_IMPORT_ROWS} 条明细，请拆分文件；本次未导入任何行")
    if not parsed:
        raise HTTPException(status_code=422, detail="未在文件中找到可识别的每周查货排期明细")
    return {"rows": parsed, "warnings": warnings, "engine": "excel-header-mapping"}


def _parse_delivery_spreadsheet(filename: str, content: bytes, *, strict_rows: bool = False) -> dict[str, Any]:
    parsed: list[dict[str, Any]] = []
    warnings: list[str] = []
    for sheet_name, rows, datemode in _sheet_rows(filename, content,
            strict_row_limit=MAX_PREVIEW_ROWS if strict_rows else None):
        header = _header_mapping(rows, DELIVERY_ALIASES)
        if header is None or "quantity" not in header[1] or not ({"item_no", "paper_quality", "specification", "length"} & set(header[1])):
            continue
        header_index, mapping = header
        dongkang_format = {_header_key(value) for value in rows[header_index]} >= {"客户单号", "客户料号", "送货单号"}
        for source_row, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
            delivery_note_no = _text(_cell(row, mapping, "delivery_note_no"))
            contract_no = _text(_cell(row, mapping, "contract_no"))
            item_no = _text(_cell(row, mapping, "item_no"))
            amount = _number(_cell(row, mapping, "quantity"))
            # Dongkang exports include a numeric totals footer. Strict preview
            # must keep malformed detail rows, but this is not a delivery line.
            if (dongkang_format and not any((delivery_note_no, contract_no, item_no))
                    and _header_key(_cell(row, mapping, "specification")) == "总数量"
                    and _header_key(_cell(row, mapping, "unit_price")) == "总金额"
                    and amount is not None
                    and all(not _text(_cell(row, mapping, field)) for field in
                            ("destination", "delivery_date", "packaging_type", "paper_quality", "customer_po", "location"))
                    and all(not _text(value) or _number(value) is not None for index, value in enumerate(row)
                            if index not in {mapping.get("specification"), mapping.get("unit_price")})):
                continue
            if not any((delivery_note_no, contract_no, item_no, _text(_cell(row, mapping, "paper_quality")), _specification(row, mapping))) and not (strict_rows and any(_text(value) for value in row)):
                continue
            if (amount is None or amount <= 0) and not strict_rows:
                continue
            quality_text = _text(_cell(row, mapping, "paper_quality"))
            paper_quality, packaging_type = _split_paper(quality_text)
            explicit_type = _text(_cell(row, mapping, "packaging_type")) if dongkang_format else ""
            if dongkang_format:
                packaging_type = explicit_type or packaging_type
            parsed_row = {
                    "source_sheet": sheet_name,
                    "source_row": source_row,
                    "delivery_note_no": delivery_note_no,
                    "delivery_date": _date_text(_cell(row, mapping, "delivery_date"), datemode),
                    "contract_no": contract_no,
                    "customer_po": _text(_cell(row, mapping, "customer_po")),
                    "item_no": item_no,
                    "packaging_type": packaging_type,
                    "packaging_type_explicit": bool(explicit_type) or any(quality_text.casefold().endswith(value.casefold()) for value in PACKAGING_TYPES),
                    "paper_quality": paper_quality,
                    "specification": _text(_cell(row, mapping, "specification")) if dongkang_format else _specification(row, mapping),
                    "delivered_quantity": _json_number(amount),
                    "unit_price": _json_number(_number(_cell(row, mapping, "unit_price"))) or 0,
                    "unit_price_provided": _number(_cell(row, mapping, "unit_price")) is not None,
                    "location": _text(_cell(row, mapping, "location")),
                }
            if dongkang_format:
                destination = _text(_cell(row, mapping, "destination"))
                parsed_row.update(template="dongkang-delivery", destination=destination,
                                  destination_factory_id=_dongkang_destination_factory(destination))
                if not item_no:
                    parsed_row.update(match_status="REVIEW_REQUIRED", suggestion="客户料号为空；请对照送货单补齐货号后人工匹配，不按合同号自动关联")
            parsed.append(parsed_row)
            if len(parsed) > (MAX_PREVIEW_ROWS if strict_rows else MAX_IMPORT_ROWS):
                raise HTTPException(422, "送货明细超过本批次上限，请拆分文件；本次未导入任何行")
    if not parsed:
        raise HTTPException(status_code=422, detail="未在文件中找到可识别的送货或入库明细")
    return {"rows": parsed, "warnings": warnings, "engine": "excel-header-mapping"}


def _document_text(suffix: str, content: bytes) -> tuple[str, str, str]:
    if suffix == ".pdf":
        from app.services.carton_mark import extract_pdf_text

        text, status = extract_pdf_text(content)
    else:
        from app.services.carton_mark import extract_image_text

        text, status = extract_image_text(content, source="delivery_note")
    return text, status.engine, status.message


def _register_heic_opener() -> None:
    try:
        from pillow_heif import register_heif_opener  # type: ignore

        register_heif_opener(thumbnails=False)
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail="当前后端无法解码 HEIC/HEIF 图片，请安装 pillow-heif 后重试",
        ) from exc


def _parse_delivery_document(filename: str, content: bytes) -> dict[str, Any]:
    suffix = Path(filename).suffix.lower()
    if suffix in {".heic", ".heif"}:
        _register_heic_opener()
    if suffix in {".png", ".jpg", ".jpeg", ".heic", ".heif"}:
        table = _parse_delivery_image_table(content)
        if table is not None:
            return table
    text, engine, message = _document_text(suffix, content)
    compact = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    if not compact:
        raise HTTPException(status_code=422, detail=message or "未能从送货单中识别文字")
    delivery_note_match = re.search(r"\bDN\s*[-.:]?\s*([A-Z0-9/-]{5,})", compact, re.IGNORECASE)
    delivery_note_no = f"DN{delivery_note_match.group(1)}" if delivery_note_match else ""
    date_match = re.search(r"\b(20\d{2})[年/.-](\d{1,2})[月/.-](\d{1,2})", compact)
    delivery_date = (
        date(int(date_match.group(1)), int(date_match.group(2)), int(date_match.group(3))).isoformat()
        if date_match
        else ""
    )
    contract_tokens = re.findall(r"\b(?:SC\d{6,}(?:[/.-]\d+)?|[A-Z]{1,4}\d{5,}(?:-\d+)?)\b", compact, re.IGNORECASE)
    item_tokens = re.findall(r"\b(?:W?[0-9]{4,}[A-Z0-9]*|[A-Z]\d{4,}[A-Z0-9-]*)\b", compact, re.IGNORECASE)
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for index, contract_no in enumerate(contract_tokens[:50]):
        nearby = item_tokens[index] if index < len(item_tokens) else ""
        key = (_identity(contract_no), _identity(nearby))
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "source_sheet": "OCR",
                "source_row": index + 1,
                "delivery_note_no": delivery_note_no,
                "delivery_date": delivery_date,
                "contract_no": contract_no,
                "item_no": nearby,
                "packaging_type": "待复核",
                "paper_quality": "待复核",
                "specification": "",
                "delivered_quantity": 0,
                "unit_price": 0,
                "location": "",
            }
        )
    if not rows:
        # Keep material-only PDF/OCR lines reviewable; matching identifiers must
        # never be invented from dimensions or the delivery-note number.
        dimension_pattern = r"\d+(?:\.\d+)?\s*[x×*]\s*\d+(?:\.\d+)?(?:\s*[x×*]\s*\d+(?:\.\d+)?)?(?:\s*(?:cm|inches|inch|in|mm|ft|m|英寸|厘米|毫米))?"
        for source_row, text_line in enumerate(compact.splitlines(), start=1):
            material = next((kind for kind in PACKAGING_TYPES if kind in text_line), None)
            dimensions = re.search(dimension_pattern, text_line, re.IGNORECASE)
            if not material or dimensions is None:
                continue
            tail = text_line[dimensions.end():].strip()
            qty = re.match(r"(?:数量[:：]?\s*)?(\d+(?:\.\d+)?)(?:\s*(?:个|件|PCS))?(?:\s|$)", tail, re.IGNORECASE)
            amount = _number(qty.group(1)) if qty else None
            rows.append({"source_sheet": "OCR", "source_row": source_row,
                         "delivery_note_no": delivery_note_no, "delivery_date": delivery_date,
                         "contract_no": "", "item_no": "", "packaging_type": material,
                         "paper_quality": text_line[:dimensions.start()].replace(material, "").strip() or "待复核",
                         "specification": dimensions.group(0), "delivered_quantity": _json_number(amount) if amount else 0,
                         "unit_price": 0, "location": ""})
    warnings = ["图片/PDF 仅作为 OCR 预览，数量和纸品字段必须逐行人工复核"]
    if message:
        warnings.append(message)
    return {
        "rows": rows,
        "warnings": warnings,
        "engine": engine,
        "document": {
            "delivery_note_no": delivery_note_no,
            "delivery_date": delivery_date,
            "raw_text_excerpt": compact[:3000],
        },
    }


def _match_rows(db: Session, factory_id: str, import_type: str, rows: list[dict[str, Any]],
                schedule_order_links: dict[str, list[str]] | None = None) -> None:
    from app.services.carton_order_split import live_plans, annotate_schedule, remaining_products
    from app.services.carton_schedule_quantity_matching import read_matches, candidates as quantity_candidates, scope as quantity_scope, BASIS
    split_plans = live_plans(db, factory_id) if import_type == "WEEKLY_SCHEDULE" else []
    joined = list(
        db.execute(
            select(CartonOrderLine, CartonOrder)
            .join(CartonOrder, CartonOrder.id == CartonOrderLine.order_id)
            .where(
                CartonOrder.order_kind == "REGULAR", CartonOrder.factory_id == factory_id,
                CartonOrder.status != "CANCELLED",
                CartonOrder.deleted_at.is_(None),
            )
        ).all()
    )
    # Build candidate buckets once. Normalization and scanning all order lines
    # for every source row made otherwise small SQL reads quadratic in Python.
    by_id = defaultdict(list)
    indexes = {}
    for mode, normalize in (("plain", _identity), ("item", lambda value: _text(value).casefold()),
                            ("delivery", _dongkang_identity)):
        exact_index, contract_index, item_index = defaultdict(list), defaultdict(list), defaultdict(list)
        for line, order in joined:
            contract, item = normalize(order.contract_no), normalize(order.item_no)
            exact_index[(contract, item)].append((line, order))
            contract_index[contract].append((line, order))
            item_index[item].append((line, order))
        indexes[mode] = (exact_index, contract_index, item_index)
    for line, order in joined:
        by_id[order.id].append((line, order))
    quantity_matches = read_matches(db, factory_id, incoming_rows=rows) if import_type == "WEEKLY_SCHEDULE" else {}
    quantity_by_scope = defaultdict(list)
    for identifier, proofs in quantity_matches.items():
        if not proofs or identifier not in by_id:
            continue
        order = by_id[identifier][0][1]
        candidate = dict(id=order.id, factory_id=order.factory_id, customer_code=order.customer_code,
            contract_no=order.contract_no, item_no=order.item_no, customer_po=order.customer_po, status=order.status,
            product_order_quantity=order.product_order_quantity, schedule_quantity_matches=proofs)
        quantity_by_scope[quantity_scope(candidate)].append(candidate)
    from app.services.carton_schedule_order_matching import read_matches as read_po_matches
    po_matches = read_po_matches(db, factory_id, incoming_rows=rows) if import_type == 'WEEKLY_SCHEDULE' else {'matches': {}, 'ambiguous': {}}
    counts = Counter(schedule_identity(row) for row in rows if tracked(row))
    for row in rows:
        bound_unified = import_type == 'WEEKLY_SCHEDULE' and row.get('template') == 'unified-item' and bool(row.get('schedule_customer_code'))
        key = row.get('schedule_identity') or schedule_identity(row)
        if bound_unified and po_matches['ambiguous'].get(key):
            row.update(match_status='AMBIGUOUS', procurement_state='REVIEW', suggestion='客户 PO 或来源订单存在多个候选或来源已变更，请核对原订单，勿重复下单')
            continue
        linked_ids = (schedule_order_links or {}).get(schedule_identity(row), []) if (
            import_type == "WEEKLY_SCHEDULE" and tracked(row) and counts[schedule_identity(row)] == 1
        ) else []
        if bound_unified:
            linked_ids = po_matches['matches'].get(key, [])
        linked_pairs = [(line, order) for identifier in linked_ids for line, order in by_id[identifier]
                        if (not row.get("schedule_customer_code") or order.customer_code == row["schedule_customer_code"])
                        and order.contract_no.strip().casefold() == str(row.get("contract_no") or "").strip().casefold()
                        and order.item_no.strip().casefold() == str(row.get("item_no") or "").strip().casefold()
                        and (bound_unified or not effective_po(row) or effective_po({"customer_po": order.customer_po}) == effective_po(row))]
        linked_ids = list({order.id for _, order in linked_pairs})
        linked_orders = {order.id: order for _, order in linked_pairs}
        if len(linked_orders) == 1:
            linked_order = next(iter(linked_orders.values()))
            row.update(order_id=linked_order.id, order_no=linked_order.order_no,
                       customer_code=linked_order.customer_code, customer_name=linked_order.customer_name,
                       order_status=linked_order.status)
        needs_review = row.get("match_status") == "REVIEW_REQUIRED"
        if import_type == "WEEKLY_SCHEDULE" and tracked(row) and counts[schedule_identity(row)] == 1 and (
                not needs_review or row.get("schedule_section") in {"CANCELLED", "SHIPPED"}):
            if annotate_schedule(db, factory_id, row, split_plans):
                if needs_review:
                    row["match_status"] = "REVIEW_REQUIRED"
                continue
        quantity_orders = quantity_by_scope.get(quantity_scope(row, source=True), ())
        fallback = quantity_candidates(row, quantity_orders)
        fallback_review = quantity_candidates(row, quantity_orders, ambiguous=True)
        if not linked_pairs and fallback_review:
            row.update(match_status="AMBIGUOUS", procurement_state="REVIEW", match_basis=BASIS,
                       suggestion="合同、货号、产品数量及装箱存在多个候选或来源待核实；请核对原订单，勿重复下单")
            continue
        if needs_review:
            continue
        if row.get("template") == "dongkang-delivery":
            destination_factory = row.get("destination_factory_id")
            if not destination_factory or destination_factory != factory_id:
                row.update(match_status="REVIEW_REQUIRED", suggestion=(
                    f"送货对象“{row.get('destination') or '空'}”与当前厂区不符或无法识别；请在正确厂区导入并人工核对"))
                continue
        po_key = effective_po(row) if row.get("template") == "unified-item" else effective_po({"customer_po": row.get("customer_po")})
        def scoped(pairs):
            return [(line, order) for line, order in pairs
                    if (not row.get("schedule_customer_code") or order.customer_code == row["schedule_customer_code"])
                    and (not bound_unified or order.id in linked_ids)
                    and (bound_unified or not po_key or effective_po({"customer_po": order.customer_po}) == po_key)
                    and (not linked_ids or order.id in linked_ids)]
        if row.get("template") == "unified-item":
            identity = lambda value: _text(value).casefold()
        elif row.get("template") == "dongkang-delivery":
            identity = _dongkang_identity
        else:
            identity = _identity
        contract_key = identity(row.get("contract_no"))
        item_key = identity(row.get("item_no"))
        mode = "item" if row.get("template") == "unified-item" else "delivery" if row.get("template") == "dongkang-delivery" else "plain"
        exact_index, contract_index, item_index = indexes[mode]
        exact = scoped(exact_index.get((contract_key, item_key), ())) if contract_key and item_key else []
        if not exact and fallback:
            exact = [pair for candidate in fallback for pair in by_id[candidate["id"]]]
        candidates = exact
        basis = BASIS if exact and fallback else "合同号 + 货号" if exact else ""
        if not candidates and contract_key and row.get("template") not in {"unified-item", "dongkang-delivery"}:
            by_contract = scoped(contract_index.get(contract_key, ()))
            if len({order.id for _, order in by_contract}) == 1:
                candidates = by_contract
                basis = "合同号"
        if not candidates and item_key and row.get("template") not in {"unified-item", "dongkang-delivery"}:
            by_item = scoped(item_index.get(item_key, ()))
            if len({order.id for _, order in by_item}) == 1:
                candidates = by_item
                basis = "唯一货号"

        # Missing PO must not be silently resolved by material differences across orders.
        ambiguous_po_orders = not po_key and len({order.id for _, order in exact}) > 1 and any(order.customer_po for _, order in exact)
        if ambiguous_po_orders:
            row["match_status"] = "AMBIGUOUS"
            row["suggestion"] = "同合同货号存在多个客户 PO，请填写客户 PO 或人工选择订单"
            continue
        if import_type == "DELIVERY_NOTE" and candidates:
            row["source_material"] = {key: row.get(key) or "" for key in (
                "packaging_type", "paper_quality", "specification", "dimension_unit")}
            if row.get("packaging_type_explicit") is False:
                row["source_material"]["packaging_type"] = ""
            checked = [(line, order, material_conflicts(row, {
                key: getattr(line, key) for key in ("packaging_type", "paper_quality", "specification", "dimension_unit")
            }, dongkang_delivery=row.get("template") == "dongkang-delivery")) for line, order in candidates]
            candidates = [(line, order) for line, order, conflicts in checked if not conflicts]
            if not candidates:
                row.update(match_status="REVIEW_REQUIRED", suggestion="送货文件与订单的纸品类型、纸质、规格或尺寸单位冲突，请对照原单人工核实",
                    material_candidates=[{"order_no": order.order_no, "order_line_id": line.id,
                        **{key: getattr(line, key) for key in ("packaging_type", "paper_quality", "specification", "dimension_unit")},
                        "conflicts": conflicts} for line, order, conflicts in checked])
                continue
            basis += " + 物料身份核实"

        unique_orders = {order.id: order for _, order in candidates}
        if import_type in {"WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"}:
            if len(unique_orders) == 1:
                order = next(iter(unique_orders.values()))
                row.update(
                    {
                        "order_id": order.id,
                        "order_no": order.order_no,
                        "customer_code": order.customer_code,
                        "customer_name": order.customer_name,
                        "order_status": order.status,
                        "match_basis": basis,
                    }
                )
                schedule_quantity = _number(row.get("quantity")) or Decimal(0)
                order_quantity = remaining_products(db, order, split_plans) if import_type == "WEEKLY_SCHEDULE" else order.product_order_quantity
                if import_type == "WEEKLY_SCHEDULE" and (order_quantity is None or schedule_quantity != Decimal(order_quantity)):
                    row["match_status"] = "QUANTITY_MISMATCH"
                    row["suggestion"] = f"排期数量 {schedule_quantity} 与订单剩余归属数量 {order_quantity} 不一致，请人工确认"
                else:
                    row["match_status"] = "MATCHED"
                    row["suggestion"] = "已匹配正式纸箱订单" if import_type == "WEEKLY_SCHEDULE" else "已关联正式纸箱订单，等待计算交货提醒"
                if row.get("template") == "unified-item":
                    row["procurement_state"] = (
                        "NEEDS_ORDER" if order.status in {"DRAFT", "CONFIRMED"}
                        else "REVIEW" if order.product_order_quantity is None
                        else "COMPLETED" if order.status == "COMPLETED" else "ORDERED"
                    )
                    if order_quantity is not None and schedule_quantity > Decimal(order_quantity):
                        row["procurement_state"] = "NEEDS_ORDER"
                    source_due = str(row.get("customer_due_date") or "")
                    if source_due and order.customer_due_date and source_due != order.customer_due_date:
                        row["date_difference"] = {"business_date": source_due, "order_date": order.customer_due_date}
                        row["suggestion"] += f"；业务走货期 {source_due} 与订单客户交期 {order.customer_due_date} 不一致，请确认"
                        if row["match_status"] == "MATCHED":
                            row["match_status"] = "DATE_MISMATCH"
            else:
                row["match_status"] = "AMBIGUOUS" if candidates else "MISSING_ORDER"
                if row.get("template") == "unified-item":
                    row["procurement_state"] = "REVIEW" if candidates else "NEEDS_ORDER"
                row["suggestion"] = "找到多个候选订单，请人工选择" if candidates else (
                    "查货合同未找到正式纸箱订单，请先核对是否漏单"
                    if import_type == "INSPECTION_SCHEDULE"
                    else "未找到正式纸箱订单，仅生成异常待办"
                )
            from app.services.carton_schedule_decisions import row_dates
            if row.get("date_review_required") and not any(row_dates(row, field) for field in ("inspection_window", "customer_due_date")):
                row["suggestion"] += "；日期原文需人工确认，不自动计算交期"
                if row["match_status"] == "MATCHED":
                    row["match_status"] = "REVIEW_REQUIRED"
            continue

        if len(candidates) == 1:
            line, order = candidates[0]
            row.update(
                {
                    "order_line_id": line.id,
                    "order_id": order.id,
                    "order_no": order.order_no,
                    "customer_code": order.customer_code,
                    "customer_name": order.customer_name,
                    "contract_no": order.contract_no,
                    "customer_po": order.customer_po,
                    "item_no": order.item_no,
                    "packaging_type": line.packaging_type,
                    "paper_quality": line.paper_quality,
                    "specification": line.specification,
                    "unit": line.unit,
                    "order_currency": line.currency,
                    "match_basis": basis,
                    "match_status": "MATCHED",
                }
            )
            if row.get("template") == "dongkang-delivery":
                row["order_unit_price"] = _json_number(_number(line.unit_price))
                supplier_price = _number(row.get("unit_price"))
                order_price = _number(line.unit_price)
                if supplier_price is not None and order_price is not None and supplier_price != order_price:
                    row["suggestion"] = (f"送货单单价 {supplier_price} 与采购订单价 {order_price} 不同；入库优先带入送货单价，请核对"
                        if supplier_price > 0 else f"送货单未填有效单价；入库带入采购订单价 {order_price}，请核对")
        else:
            row["match_status"] = "AMBIGUOUS" if candidates else "MISSING_ORDER"
            if candidates:
                row["suggestion"] = "找到多条纸品明细，请按纸质和规格人工选择"
            elif not contract_key or not item_key:
                row["suggestion"] = "订单编号（合同号+货号）未完整识别，请对照原送货单人工复核"
            else:
                row["suggestion"] = "未找到可关联的正式订单明细"


def _apply_inspection_reminders(
    rows: list[dict[str, Any]],
    *,
    advance_days: int,
    reference_date: date,
) -> None:
    for row in rows:
        if row.get("match_status") == "REVIEW_REQUIRED" or row.get("date_review_required"):
            row["reminder_status"] = "REVIEW_REQUIRED"
            continue
        inspection_date = _inspection_start_date(row.get("inspection_window"), reference_date)
        row["advance_days"] = advance_days
        if inspection_date is None:
            row.update(
                {
                    "inspection_start_date": "",
                    "required_delivery_date": "",
                    "days_until_delivery": None,
                    "reminder_status": "INVALID_DATE",
                    "suggestion": "无法识别验货开始日期，请人工补充后再计算最迟交货日",
                }
            )
            continue

        required_date = inspection_date - timedelta(days=advance_days)
        days_until = (required_date - reference_date).days
        row.update(
            {
                "inspection_start_date": inspection_date.isoformat(),
                "required_delivery_date": required_date.isoformat(),
                "days_until_delivery": days_until,
            }
        )
        if row.get("match_status") == "MISSING_ORDER":
            row["reminder_status"] = "MISSING_ORDER"
            row["suggestion"] = f"最迟应于 {required_date.isoformat()} 前到纸箱；当前未找到正式订单，请立即核对漏单"
        elif row.get("match_status") == "AMBIGUOUS":
            row["reminder_status"] = "AMBIGUOUS"
            row["suggestion"] = f"最迟应于 {required_date.isoformat()} 前到纸箱；存在多个候选订单，请人工关联"
        elif row.get("order_status") == "COMPLETED":
            row["reminder_status"] = "READY"
            row["suggestion"] = "纸箱订单已全部收齐，无需催交"
        elif days_until < 0:
            row["reminder_status"] = "OVERDUE"
            row["suggestion"] = f"最迟交货日 {required_date.isoformat()} 已逾期 {abs(days_until)} 天，请立即跟进纸箱到料"
        elif days_until <= 1:
            row["reminder_status"] = "DUE_SOON"
            row["suggestion"] = f"最迟交货日为 {required_date.isoformat()}，请优先确认纸箱到料安排"
        else:
            row["reminder_status"] = "UPCOMING"
            row["suggestion"] = f"请在 {required_date.isoformat()} 前完成纸箱交货，距最迟交货日 {days_until} 天"


def parse_carton_import(
    db: Session,
    factory_id: str,
    import_type: str,
    filename: str,
    content: bytes,
    options: dict[str, Any] | None = None,
    *, parsed_source: dict[str, Any] | None = None,
) -> dict[str, Any]:
    options = options or {}
    # Matching adds review messages and rewrites item numbers. Keep reusable
    # parse output intact so retries compute the same parser version and import key.
    parsed = deepcopy(parsed_source) if parsed_source is not None else parse_carton_file(import_type, filename, content)
    return match_carton_import(db, factory_id, import_type, parsed, options)


def parse_carton_file(import_type: str, filename: str, content: bytes, factory_id: str = "") -> dict[str, Any]:
    """Pure file computation; safe to run without a database in a child process."""
    suffix = Path(filename).suffix.lower()
    if import_type in {"WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"}:
        parsed = _parse_weekly(filename, content, recognize_b=factory_id == "huakang-b" and import_type == "WEEKLY_SCHEDULE")
    elif suffix in {".xlsx", ".xlsm", ".xls"}:
        parsed = _parse_delivery_spreadsheet(filename, content)
    else:
        parsed = _parse_delivery_document(filename, content)
    if len(parsed.get("rows", [])) > MAX_IMPORT_ROWS:
        raise HTTPException(422, f"文件超过 {MAX_IMPORT_ROWS} 条明细，请拆分文件；本次未导入任何行")
    return parsed


def _is_360_schedule_customer(options):
    # A canonical business link takes precedence over the warehouse display name.
    business_code = options.get("business_customer_code")
    return business_code == "360" if business_code else any(
        _text(options.get(key)) == "360" for key in ("customer_code", "customer_name"))


def _schedule_360_item_no(row):
    return _text(row.get("shipping_item_no")) or _text(row.get("source_item_no", row.get("item_no")))


def _schedule_360_reviews(rows):
    unified = [row for row in rows if row.get("template") == "unified-item"]
    item_numbers = [_schedule_360_item_no(row) for row in unified]
    review_reasons = [_item_review_reason(row, item_no, row.get("quantity"))
                      for row, item_no in zip(unified, item_numbers)]
    _item_duplicate_reviews(unified, item_numbers, review_reasons)
    return zip(unified, review_reasons)


def weekly_schedule_parser_version(parsed, options):
    if parsed.get("huakang_b_format"):
        return B_SCHEDULE_VERSION
    if _is_360_schedule_customer(options):
        rows = parsed.get("rows", [])
        if any(not _text(row.get("shipping_item_no")) for row in rows) or any(
            reason != row.get("suggestion", "") for row, reason in _schedule_360_reviews(rows)
        ):
            return SCHEDULE_360_FALLBACK_VERSION
    return SCHEDULE_IMPORT_PARSER_VERSION


def match_carton_import(db, factory_id, import_type, parsed, options):
    rows = parsed.get("rows", [])
    schedule_version = (options.get("parser_version") or weekly_schedule_parser_version(parsed, options)
                        if import_type == "WEEKLY_SCHEDULE" else None)
    if import_type == "WEEKLY_SCHEDULE" and options.get("customer_code"):
        parsed["schedule_customer"] = {"customer_code": options["customer_code"], "customer_name": options["customer_name"]}
        for row in rows:
            row.setdefault("source_customer_name", row.get("customer_name") or "")
            row.update(schedule_customer_code=options["customer_code"], schedule_customer_name=options["customer_name"],
                       customer_code=options["customer_code"], customer_name=options["customer_name"])
        # The selected master customer is authoritative; workbook buyer names
        # and filenames must never activate another customer's item convention.
        if not parsed.get("huakang_b_format") and _is_360_schedule_customer(options):
            for row, reason in _schedule_360_reviews(rows):
                if reason:
                    row.update(match_status="REVIEW_REQUIRED", suggestion=reason)
                else:
                    row.pop("match_status", None)
                    row.pop("suggestion", None)
            for row in rows:
                row.setdefault("source_item_no", _text(row.get("item_no")))
                row["item_no"] = _schedule_360_item_no(row)
                if not row["item_no"] and not row.get("match_status"):
                    row.update(match_status="REVIEW_REQUIRED", suggestion="360 的出货货号和原产品编号都为空，请补齐后重新导入")
            parsed.setdefault("warnings", []).append("360 优先使用出货货号核对和下单；出货货号为空时使用原产品编号，原产品编号仍保留为原表信息。")
        if any(row.get("split_source") for row in rows):
            parsed.setdefault("warnings", []).append("拆单来源仅保留原单来历；原单、新单分别按表内数量核对，不自动拆分或扣减采购单。订单类型仍填写正单。")
    _match_rows(db, factory_id, import_type, rows, options.get("schedule_order_links"))
    if import_type == "WEEKLY_SCHEDULE":
        parsed["review_count"] = sum(row.get("match_status") == "REVIEW_REQUIRED" or bool(row.get("date_review_required")) for row in rows)
    if import_type == "INSPECTION_SCHEDULE":
        advance_days = max(0, min(30, int(options.get("advance_days", 3))))
        try:
            reference_date = date.fromisoformat(str(options.get("reference_date") or ""))
        except ValueError:
            reference_date = date.today()
        _apply_inspection_reminders(
            rows,
            advance_days=advance_days,
            reference_date=reference_date,
        )
    matched = sum(1 for row in rows if row.get("match_status") == "MATCHED")
    issues = len(rows) - matched
    reminder_rows = [row for row in rows if row.get("reminder_status") not in {None, "READY"}]
    parsed.update(
        {
            "message": (
                "下周查货合同已解析并按最迟交货日生成提醒；不会自动创建订单或库存"
                if import_type == "INSPECTION_SCHEDULE"
                else "导入内容已解析并生成待复核预览；不会自动创建订单或库存"
            ),
            "creates_order": False,
            "creates_inventory": False,
            "row_count": len(rows),
            "matched_count": matched,
            "issue_count": issues,
            "reminder_count": len(reminder_rows),
            "overdue_count": sum(1 for row in rows if row.get("reminder_status") == "OVERDUE"),
            "due_soon_count": sum(1 for row in rows if row.get("reminder_status") == "DUE_SOON"),
            "ready_count": sum(1 for row in rows if row.get("reminder_status") == "READY"),
            "advance_days": int(options.get("advance_days", 3)) if import_type == "INSPECTION_SCHEDULE" else None,
            "parser_version": DELIVERY_IMPORT_PARSER_VERSION if import_type == "DELIVERY_NOTE" else (
                schedule_version if import_type == "WEEKLY_SCHEDULE" else INSPECTION_IMPORT_PARSER_VERSION),
        }
    )
    return parsed
