"""Carton-mark verification and original-reading entry points."""
from app.services.carton_mark_types import (
    CartonMarkDocumentConfigurationError as CartonMarkDocumentConfigurationError,
    CartonMarkDocumentError as CartonMarkDocumentError,
    DocumentExtraction as DocumentExtraction,
    MAX_DOCUMENT_FILE_BYTES as MAX_DOCUMENT_FILE_BYTES,
    OcrWord as OcrWord,
    PdfMarkRegion as PdfMarkRegion,
    PdfTextSpan as PdfTextSpan,
)
from app.services.carton_mark_source import (
    validate_carton_mark_document_file as validate_carton_mark_document_file,
)
from app.services.carton_mark_verification import (
    build_carton_mark_auto_check as build_carton_mark_auto_check,
    build_carton_mark_batch_auto_check as build_carton_mark_batch_auto_check,
    build_carton_mark_document_check as build_carton_mark_document_check,
)
from app.services.carton_mark_excel import extract_excel_document_items as extract_excel_document_items
from app.services.carton_mark_pdf_document import (
    _append_pdf_lines as _append_pdf_lines,
    _clean_pdf_document_line as _clean_pdf_document_line,
    _extract_pdf_document_items_with_ocr as _extract_pdf_document_items_with_ocr,
    _extract_pdf_page_vector_document_items as _extract_pdf_page_vector_document_items,
    _ocr_document_page as _ocr_document_page,
    build_pdf_vector_document_items as build_pdf_vector_document_items,
    extract_pdf_document_items as extract_pdf_document_items,
)
from app.services.carton_mark_document_text import (
    _document_field_key as _document_field_key,
    _pdf_vector_label_info as _pdf_vector_label_info,
)
from app.services.carton_mark_document_compare import (
    compare_document_text_items as compare_document_text_items,
    summarize_document_comparisons as summarize_document_comparisons,
)
from app.services.carton_mark_ocr_config import (
    configure_tesseract as configure_tesseract,
    find_tesseract_cmd as find_tesseract_cmd,
    get_rapidocr_engine as get_rapidocr_engine,
    missing_tesseract_message as missing_tesseract_message,
)
from app.services.carton_mark_pdf_photo import (
    build_pdf_vector_mark_regions as build_pdf_vector_mark_regions,
    classify_pdf_mark_regions as classify_pdf_mark_regions,
    extract_pdf_mark_regions as extract_pdf_mark_regions,
    extract_pdf_template_side_texts as extract_pdf_template_side_texts,
    extract_pdf_text as extract_pdf_text,
    normalize_pdf_layout_text as normalize_pdf_layout_text,
    select_pdf_mark_page as select_pdf_mark_page,
    select_primary_pdf_mark_regions as select_primary_pdf_mark_regions,
)
from app.services.carton_mark_ocr import (
    build_ocr_word_table_text as build_ocr_word_table_text,
    build_photo_ocr_variants as build_photo_ocr_variants,
    extract_image_text as extract_image_text,
    locate_photo_mark_boxes as locate_photo_mark_boxes,
    rapidocr_photo_panel_evidence_lines as rapidocr_photo_panel_evidence_lines,
    rapidocr_result_to_text as rapidocr_result_to_text,
    resize_for_ocr as resize_for_ocr,
)
from app.services.carton_mark_fields import (
    extract_carton_certification_values as extract_carton_certification_values,
    extract_field_labels as extract_field_labels,
    extract_fields as extract_fields,
    field_label_values_match as field_label_values_match,
)
from app.services.carton_mark_photo_compare import (
    compare_label_column as compare_label_column,
    compare_observed_photo_fields as compare_observed_photo_fields,
)
