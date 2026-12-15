"""Read a single Dongkang statement. Only cached Excel values are evidence."""
from __future__ import annotations

import re
from contextlib import ExitStack
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import NoReturn
from unicodedata import normalize
from zipfile import ZipFile

import xlrd
from fastapi import HTTPException
from openpyxl import load_workbook
from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH, from_excel

from app.services.carton_mark_source import validate_carton_mark_document_file

_MAX_ROWS = 10000
_MAX_COLUMNS = 256
_MAX_CELLS = 250000
_FEES = {"扣宿舍房租", "扣房租", "扣电费", "扣水费", "电梯保养费和维修费"}
_CURRENCY = r"\((?:RMB|CNY|人民币)\)"


def _fail(message: str) -> NoReturn:
    raise HTTPException(status_code=422, detail=message)


def _key(value):
    return "".join(normalize("NFKC", str(value)).upper().split()).rstrip(":")


def _sheet(names):
    matches = [name for name in names if name.strip() in {"对帐单", "对账单"}]
    if len(matches) != 1:
        _fail("请提供仅含一张「对帐单」或「对账单」的工作簿")
    return matches[0]


def _xls(content, stack):
    book = xlrd.open_workbook(file_contents=content, on_demand=True, formatting_info=True,
                              ragged_rows=True)
    stack.callback(book.release_resources)
    name = _sheet(book.sheet_names())
    sheet = book.sheet_by_name(name)
    if sheet.nrows > _MAX_ROWS or sheet.ncols > _MAX_COLUMNS:
        _fail("对账单行列超出限制")

    def cells():
        for r in range(sheet.nrows):
            row = {}
            for col, cell in enumerate(sheet.row(r)):
                if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    continue
                # xlrd also exposes a formula without a numeric cache as empty text.
                if cell.ctype in (xlrd.XL_CELL_ERROR, xlrd.XL_CELL_BOOLEAN) or cell.value == "":
                    _fail(f"第{r+1}行存在无效值或公式缺少缓存，请用 Excel 重算保存")
                fmt = book.format_map[book.xf_list[cell.xf_index].format_key].format_str
                row[col] = (cell.value, fmt)
            yield row

    return name, MAC_EPOCH if book.datemode else WINDOWS_EPOCH, cells()


def _xlsx(content, stack):
    with ZipFile(BytesIO(content)) as archive:
        if len(archive.infolist()) > 1000 or sum(i.file_size for i in archive.infolist()) > 32 * 1024**2:
            _fail("对账单解压后内容过大")

    def open_book(data_only):
        book = load_workbook(BytesIO(content), read_only=True, data_only=data_only, keep_links=False)
        stack.callback(book.close)
        return book

    raw = open_book(False)
    name = _sheet(raw.sheetnames)
    formulas, values = raw[name], open_book(True)[name]
    # Do not trust the saved used range: it can truncate the totals.
    for sheet in (formulas, values):
        sheet.reset_dimensions()

    def cells():
        for r, (original, cached) in enumerate(zip(formulas.rows, values.rows, strict=True), 1):
            if len(original) > _MAX_COLUMNS:
                _fail(f"第{r}行列数超出限制")
            row = {}
            for col, (source, cell) in enumerate(zip(original, cached, strict=True)):
                if source.data_type == "f" and cell.value in (None, ""):
                    _fail(f"第{r}行公式缺少缓存，请用 Excel 重算保存")
                if cell.data_type in ("e", "b"):
                    _fail(f"第{r}行存在无效值，请检查原表")
                if cell.value is not None:
                    row[col] = (cell.value, cell.number_format)
            yield row

    return name, raw.epoch, cells()


def _number(value, r, *, weight=False):
    text = str(value).strip()
    if not re.fullmatch(r"-?(?:\d{1,15}|\d{1,3}(?:,\d{3}){1,4})(?:\.\d{1,15})?", text):
        _fail(f"第{r}行{'重量' if weight else '金额'}缺失或不是有效数字")
    result = Decimal(text.replace(",", ""))
    if not weight:
        rounded = result.quantize(Decimal("0.01"))
        if abs(result - rounded) > Decimal("0.0000001"):
            _fail(f"第{r}行金额应精确到分")
        return rounded
    return result.normalize()


def _day(value, epoch, period, r):
    try:
        if isinstance(value, (int, float)):
            value = from_excel(value, epoch)
        if isinstance(value, datetime):
            value = value.date()
        if not isinstance(value, date):
            text = re.sub(r"[年/月.]", "-", str(value).strip().rstrip("日"))
            value = datetime.strptime(text, "%Y-%m-%d").date()
    except (ValueError, OverflowError):
        _fail(f"第{r}行日期无效")
    if value.isoformat()[:7] != period:
        _fail(f"第{r}行日期与所选月份不符")
    return value.isoformat()


def _factory(recipient):
    match = re.fullmatch(r"华康(?:塑胶制品\(东源\)有限公司|玩具制品\(河源\)有限公司)?(?:\(([A-D])\)|([A-D]))", recipient)
    if match:
        return "huakang-" + (match[1] or match[2]).lower()
    for label, code in (("华兴", "huaxing"), ("华登", "huadeng")):
        if recipient in (label, label + "玩具制品(河源)有限公司"):
            return code
    _fail("对账单 TO 厂区不明")


def _header(lines, factory, period, epoch):
    first = None
    recipients = []
    for r, row in lines:
        labels = {i: _key(v) for i, (v, _) in row.items()}
        first = first or next(iter(labels.values()))
        if first != "河源东康纸品有限公司":
            _fail("无法确认对账单供应商为河源东康纸品有限公司")
        text = "".join(labels.values())
        if text.startswith("TO"):
            last = next(reversed(row.values()))[0]
            if isinstance(last, (date, int, float)):
                text = "".join(list(labels.values())[:-1]) + _day(last, epoch, period, r)
            match = re.fullmatch(r"TO:?(.+?)日期:?(.+)", text)
            if not match or _factory(match[1]) != factory:
                _fail(f"第{r}行 TO 厂区与所选厂区不符")
            _day(match[2], epoch, period, r)
            recipients.append(r)
        if "送货日期" not in labels.values():
            continue
        if len(recipients) != 1:
            _fail("请核对唯一的 TO 厂区及对账日期")
        if sum(value.startswith("金额") for value in labels.values()) != 1:
            _fail(f"第{r}行应只有一个金额列，请核对币种")

        def column(pattern, label, optional=False):
            found = [i for i, value in labels.items() if re.fullmatch(pattern, value)]
            if optional and not found:
                return None
            if len(found) != 1:
                _fail(f"第{r}行表头缺少或重复「{label}」，请核对币种及单位")
            return found[0]

        return (column("送货日期", "送货日期"), column("送货单编?号", "送货单编号"),
                column("金额" + _CURRENCY, "金额（RMB）"), column(r"重量\(KG\)", "重量（KG）", True))
    _fail("未找到东康对账单送货明细表头")


def _document(value, fmt, r):
    if isinstance(value, (int, float)):
        if not 0 <= value < 10**15 or int(value) != value:
            _fail(f"第{r}行送货单号请按原单改为文本")
        mask = fmt.split(";")[0]
        if re.fullmatch("0{1,100}", mask):
            return str(int(value)).zfill(len(mask))
        if mask not in ("General", "@"):
            _fail(f"第{r}行送货单号格式不明，请按原单改为文本")
        return str(int(value))
    if not isinstance(value, str) or not value.strip():
        _fail(f"第{r}行缺少有效送货单号")
    return value.strip()


def _lines(cells):
    count = 0
    for r, row in enumerate(cells, 1):
        count += len(row)
        if r > _MAX_ROWS or count > _MAX_CELLS:
            _fail("对账单内容超出限制")
        if any(len(str(v)) > 4000 for v, _ in row.values()):
            _fail(f"第{r}行文字过长")
        clean = {i: pair for i, pair in row.items() if str(pair[0]).strip()}
        if clean:
            yield r, clean


def _parse(name, epoch, cells, factory, period):
    lines = _lines(cells)
    day, number, money, kg = _header(lines, factory, period, epoch)
    rows, deductions = [], []
    gross = weights = fees = Decimal(0)
    total_seen = net_seen = False
    for r, row in lines:
        values = {i: v for i, (v, _) in row.items()}
        label_col = next(iter(values))
        label = _key(values[label_col])
        title = re.sub(_CURRENCY + "$", "", label)
        amount = values.get(money)
        weight = values.get(kg)
        if not total_seen and title != "合计总金额":
            doc, fmt = row.get(number, (None, ""))
            delivery_date = _day(values.get(day), epoch, period, r)
            value = _number(amount, r)
            mass = _number(weight, r, weight=True) if weight is not None else None
            rows.append(dict(row=r, date=delivery_date, document_no=_document(doc, fmt, r),
                             amount=str(value), weight=None if mass is None else format(mass, "f")))
            gross += value
            if mass is not None:
                weights += mass
            continue
        if total_seen and label.startswith("请确认无误") and len(values) == 1:
            continue
        is_total = title == "合计总金额"
        if set(values) - {label_col, money, kg if is_total else None} or label_col == money:
            _fail(f"第{r}行合计或扣费列位置异常")
        if is_total:
            if total_seen or not rows or _number(amount, r) != gross:
                _fail(f"第{r}行货款合计与送货明细不符或重复")
            if weight is not None and abs(weights - _number(weight, r, weight=True)) > Decimal("0.0000001"):
                _fail(f"第{r}行重量合计与明细不符")
            total_seen = True
        elif net_seen:
            _fail(f"第{r}行净额之后仍有未识别内容")
        elif title == "本月合计总金额":
            if _number(amount, r) != gross - fees:
                _fail(f"第{r}行净额与货款减扣费不符")
            net_seen = True
        elif title in _FEES:
            if amount is None:
                continue
            fee = _number(amount, r)
            if fee < 0:
                _fail(f"第{r}行扣减费用应填写正数")
            fees += fee
            deductions.append(dict(row=r, label=title, amount=str(fee)))
        else:
            _fail(f"第{r}行无法识别费用、合计或币种")
    if not total_seen or (deductions and not net_seen):
        _fail("对账单缺少货款合计或扣费后净额")
    return dict(sheet=name, rows=rows, deductions=deductions, gross=str(gross), net=str(gross - fees))


def parse_statement(content: bytes, filename: str, factory: str, period: str, currency: str) -> dict:
    if currency != "CNY":
        _fail("该对账单仅支持人民币币种")
    suffix = Path(filename).suffix.lower()
    if suffix not in (".xls", ".xlsx") or not content or len(content) > 5 * 1024**2:
        _fail("请上传不超过 5 MB 的 .xls 或 .xlsx 对账单")
    try:
        validate_carton_mark_document_file(filename, content, kind="excel")
        with ExitStack() as stack:
            read = _xls if suffix == ".xls" else _xlsx
            return _parse(*read(content, stack), factory, period)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail="无法读取东康对账单，请核对 Excel 格式或重算后另存") from exc
