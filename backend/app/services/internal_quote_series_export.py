"""Export one selected version per product as a single series workbook."""
from copy import copy, deepcopy
from io import BytesIO

from fastapi import HTTPException
from sqlalchemy import select
from openpyxl import Workbook, load_workbook
from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.utils import quote_sheetname

from app.models.internal_quote import InternalQuoteAlternative, InternalQuoteExportFile, InternalQuoteSection
from app.services.internal_quote import (_get_quote, _check_revision, _add_audit, ensure_quote_read,
    _pricing_completeness, ensure_quote_formula_current, ensure_molding_projection_current)
from app.services.internal_quote_alternatives import issue_alternative
from app.services.internal_quote_artifacts import (
    _ensure_export_permission, create_controlled_export, safe_file_name, digest,
)
from app.services.internal_quote_calculator import canonical_json
from app.services.internal_quote_document import document_products, product_root, ensure_document_regions
from app.services.internal_quote_edu_bom import is_edu
from app.services.internal_quote_edu_comparison import TITLE as EDU_COMPARISON, append_comparison
from app.services.internal_quote_excel import _copy_attachment_worksheet, _unique_sheet_title
from app.services.edu_bom_originals import SHEET as EDU_ORIGINALS_SHEET, embed_original_pages, read_originals
from app.services.transaction_lock import lock_transaction
from app.services.internal_quote_document import lock_documents, ensure_not_archived


def _formula(value, names):
    if not isinstance(value, str) or not value.startswith("="):
        return value
    tokens = Tokenizer(value).items
    for token in tokens:
        if token.subtype != "RANGE" or "!" not in token.value:
            continue
        prefix, address = token.value.rsplit("!", 1)
        sheet = prefix[1:-1].replace("''", "'") if prefix.startswith("'") and prefix.endswith("'") else prefix
        if sheet in names:
            token.value = f"{quote_sheetname(names[sheet])}!{address}"
    return "=" + "".join(token.value for token in tokens)


def combine_series_workbooks(products, *, summary_builder=None, edu=False):
    """Retain each product's visible detail/source sheets and private dependencies."""
    target = Workbook()
    target.remove(target.active)
    used = {"方案汇总"} if summary_builder else set()
    if edu:
        used.add(EDU_COMPARISON.casefold())
    visible = []
    sources = []
    original_pages = []
    try:
        for index, (name, content, *captions) in enumerate(products, 1):
            source = load_workbook(BytesIO(content), data_only=False, keep_links=False)
            sources.append(source)
            names = {sheet.title: _unique_sheet_title(
                name if offset == 0 else f"{index}-{sheet.title}", used,
            ) for offset, sheet in enumerate(source.worksheets)}
            if EDU_ORIGINALS_SHEET in names:
                files = read_originals(content, source)
                if files:
                    original_pages.append((names[EDU_ORIGINALS_SHEET], files))
            for offset, sheet in enumerate(source.worksheets):
                copied = target.create_sheet(names[sheet.title])
                _copy_attachment_worksheet(sheet, copied, {})
                for row in copied:
                    for cell in row:
                        if cell.data_type == "f":
                            cell.value = _formula(cell.value, names)
                copied.print_area = _formula("=" + str(sheet.print_area), names)[1:] if sheet.print_area else None
                copied.print_title_rows = sheet.print_title_rows
                copied.print_title_cols = sheet.print_title_cols
                copied.row_breaks = deepcopy(sheet.row_breaks)
                copied.col_breaks = deepcopy(sheet.col_breaks)
                copied.sheet_state = "visible" if offset == 0 else sheet.sheet_state
                if offset == 0:
                    # Label the combined copy only. Never insert rows or change
                    # formula addresses, standalone downloads or stored bytes.
                    if captions:
                        title = copied["A7"]
                        if title.data_type == "s" and str(title.value).endswith("报价"):
                            title.value = f"{title.value}\n{captions[0]}"
                            style = copy(title.alignment)
                            style.wrap_text = True
                            title.alignment = style
                            copied.row_dimensions[7].height = max(48, copied.row_dimensions[7].height or 0)
                        else:
                            copied.oddHeader.center.text = captions[0].replace("&", "&&")
                    visible.append(copied)
            if summary_builder:
                summary_builder(target, source, names, index)
            if edu:
                caption = f"{name}\n{captions[0]}" if captions else name
                append_comparison(target, source, names, index, caption)
        leading = [target["方案汇总"]] if summary_builder else []
        if edu:
            leading.insert(0, target[EDU_COMPARISON])
        target._sheets = leading + visible + [sheet for sheet in target.worksheets if sheet not in visible + leading]
        target.active = 0
        target.calculation.fullCalcOnLoad = True
        target.calculation.forceFullCalc = True
        target.calculation.calcMode = "auto"
        buffer = BytesIO()
        target.save(buffer)
        return embed_original_pages(buffer.getvalue(), original_pages)
    finally:
        target.close()
        for source in sources:
            source.close()


def export_series(db, quote_id, payload, user, request=None):
    """Export current editable members atomically; preserve manually frozen bytes."""
    try:
        ids = [row.quote_id for row in payload.products]
        if len(ids) != len(set(ids)):
            raise HTTPException(400, "每款产品只能选择一个报价版本")
        source = _get_quote(db, quote_id)
        quotes = [_get_quote(db, identity) for identity in ids]
        for quote in [source, *quotes]:
            ensure_quote_read(db, user, quote.factory_id)
            _ensure_export_permission(db, quote, user)
        lock_documents(db, [source, *quotes])
        roots = [product_root(db, quote) for quote in [source, *quotes]]
        for identity in sorted({f"{q.factory_id}:{q.batch_id or q.id}" for q in [source, *quotes, *roots]}):
            lock_transaction(db, "internal-quote", identity)
        for identity in sorted({root.id for root in roots}):
            lock_transaction(db, "internal-quote-family", identity)
        db.expire_all()
        source = _get_quote(db, quote_id)
        quotes = [_get_quote(db, identity) for identity in ids]
        members = document_products(db, source)
        expected = {row.id for row in members}
        selected = [product_root(db, quote).id for quote in quotes]
        if len(selected) != len(expected) or set(selected) != expected or len(set(selected)) != len(selected):
            raise HTTPException(400, "请选择本系列的每款产品，且每款只选择一个版本")
        selections = {row.quote_id: row for row in payload.products}
        by_root = dict(zip(selected, quotes))
        ordered = [by_root[row.id] for row in members]
        ensure_document_regions(members, ordered)
        problems = []
        for quote in ordered:
            try:
                ensure_not_archived(db, quote)
                if quote.module_version != "v4":
                    if not (quote.status in {"fully_approved", "exported"}
                            and quote.final_release_status == "approved" and quote.final_release_revision > 0):
                        raise HTTPException(409, "历史报价须通过最终审核后才能系列输出")
                elif quote.final_release_status != "issued":
                    sections = list(db.scalars(select(InternalQuoteSection).where(InternalQuoteSection.quote_id == quote.id)))
                    for issue in _pricing_completeness(quote, sections, confirm_zero_freight=selections[quote.id].confirm_zero_freight):
                        problems.append({"quote_id": quote.id, "product_name": quote.product_name, **issue})
                    ensure_molding_projection_current(db, quote, sections)
                    ensure_quote_formula_current(quote, sections)
            except HTTPException as error:
                message = error.detail.get("message", "请核对报价状态") if isinstance(error.detail, dict) else str(error.detail)
                problems.append({"quote_id": quote.id, "product_name": quote.product_name,
                                 "section_code": "", "section_name": "报价", "reason": message})
        if problems:
            raise HTTPException(409, {"message": "以下产品尚不能输出：\n" + "\n".join(
                f"{item['product_name']} · {item['section_name']}：{item['reason']}" for item in problems),
                "products": problems})
        records = []
        for quote in ordered:
            if quote.factory_id != source.factory_id or quote.customer != source.customer:
                raise HTTPException(400, "系列报价必须属于同一客户和厂区")
            if quote.module_version != "v4":
                _check_revision(quote.header_revision, selections[quote.id].revision, quote.product_name)
            try:
                if quote.module_version == "v4":
                    out = issue_alternative(db, quote.id, selections[quote.id], user, request, commit=False)
                else:
                    out = create_controlled_export(db, quote.id, user, request, commit=False)
            except HTTPException as error:
                message = error.detail.get("message", "请核对报价状态") if isinstance(error.detail, dict) else str(error.detail)
                raise HTTPException(error.status_code, f"{quote.product_name}：{message}") from error
            records.append(db.get(InternalQuoteExportFile, out.id))
        def product_title(quote):
            suffix = {"mainland": "-国内", "indonesia": "-印尼"}.get(quote.region_code, "")
            return quote.product_name[:31 - len(suffix)] + suffix

        def caption(quote, record):
            entry = db.get(InternalQuoteAlternative, quote.id)
            scenario = entry.scenario_name if entry else "原方案"
            region = {"mainland": "国内价", "indonesia": "印尼价"}.get(quote.region_code, "未分地区")
            return f"{scenario} · {quote.version_label} · {region} · 输出日期 {record.exported_at[:10]}"

        content = combine_series_workbooks([
            (product_title(quote), record.content, caption(quote, record))
            for quote, record in zip(ordered, records, strict=True)
        ], edu=is_edu(source.factory_id, source.customer))
        sha256 = digest(content)
        _add_audit(db, source, user, "export_series", detail=canonical_json({
            "sha256": sha256,
            "products": [{"quote_id": quote.id, "export_id": record.id, "sha256": record.sha256}
                         for quote, record in zip(ordered, records)],
        }), request=request)
        db.commit()
        return content, safe_file_name(f"{members[0].batch_quote_no or members[0].quote_no}-系列报价.xlsx"), sha256
    except Exception:
        db.rollback()
        raise
