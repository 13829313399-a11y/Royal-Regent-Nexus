"""Stable import surface for carton procurement services.

Transactions and business rules live in their respective order, receipt, inventory,
import and closing modules.
"""
from uuid import uuid4

from app.core.time import business_now, business_today
from app.models.carton_supplier_settlement import CartonSupplierSettlement
from app.schemas.carton_procurement import derive_carton_plan_due_date
from app.services import carton_master as master_data
from app.services.auth import ALLOWED_FACTORY_IDS
from app.services.carton_customer_assignment import (
    customer_predicate, ensure_customer_operation, ensure_receipt_operation,
)
from app.services.carton_import_batches import (
    _create_import_exceptions, _project_item_schedule_rows, _project_weekly_import_summary,
    _visible_exception, create_import_batch, delete_unmatched_delivery_import, get_import_batch,
    get_latest_import_batch, import_batch_out, import_customer_options, list_import_batches,
    reject_schedule_batch, undo_schedule_import,
)
from app.services.carton_inventory_closing import (
    _closing_audit_snapshot, _closing_current_snapshot, _closing_unit_quantities, _period_bounds,
    closing_out, closing_outputs, confirm_inventory_price, generate_closings, list_closings,
    unlock_closing, update_closing_status,
)
from app.services.carton_inventory_movements import (
    _inventory_locations, _inventory_request, _movement_key, _movement_out,
    _prepare_inventory_movement, _record_inventory_request, create_inventory_movement,
    create_inventory_movements_bulk, inventory_balances, list_inventory_flow_summary,
    list_movements, preview_order_stock_return, relocate_inventory, reverse_inventory_movement,
    submit_order_stock_return,
)
from app.services.carton_order_amendments import (
    append_order, bulk_cancel_orders, cancel_order, reduce_order, return_order,
)
from app.services.carton_order_entry import (
    _apply_manual_targets, _input_required, _merge_paper_weights, _order_lines,
    _require_order_complete, _set_manual_quantity, _validate_customer_po_identity,
    authorize_import_result, create_imported_demand, create_order, create_order_response,
    ensure_draft_editor, ensure_order_resources, get_order_by_no, get_order_lines,
    get_regular_order_by_no, imported_demand_order_date, submitted_schedule_order,
)
from app.services.carton_order_ledger import (
    _pending_received_by_line, _posted_received_by_line, list_orders, order_out,
    readable_order_predicate, search_order_history_items,
)
from app.services.carton_order_maintenance import (
    _guard_no_supplier_transit, _order_has_business_activity, _order_has_supplier_evidence,
    bulk_delete_orders, delete_order, order_deletion_block_reason, set_order_rush,
    supplement_sent_order, update_order, update_order_dates,
)
from app.services.carton_procurement_customers import (
    configured_dongkang_supplier, create_customer, delete_customer, get_active_customer,
    get_active_customer_by_name, get_active_supplier, list_customers, order_supplier,
    seed_carton_supplier_defaults, update_customer,
)
from app.services.carton_procurement_imports import weekly_schedule_parser_version
from app.services.carton_procurement_shared import (
    ALLOWED_IMPORT_SUFFIXES, CARTON_DEFAULT_SUPPLIER_CODE, CARTON_DEFAULT_SUPPLIER_NAME,
    CARTON_DEPARTMENTS, CURRENCY_ALIASES, MAX_IMPORT_BYTES, MAX_SCHEDULE_IMPORT_BYTES,
    MONEY_QUANTUM, QUANTITY_QUANTUM, _audit, _ensure_period_open, _lock_receipt_factory,
    _new_number, import_byte_limit, normalize_currency, now_text, paper_item_no, quantity,
    require_carton_factory, required_carton_quantity,
)
from app.services.carton_purchase_documents import (
    _purchase_order_issue_out, _purchase_order_issues, _purchase_order_pending_change,
    _purchase_order_snapshot, bulk_submit_orders_to_supplier, create_purchase_order_issue,
    create_purchase_order_issues_batch, get_purchase_order_issue, purchase_order_context,
    register_placed_order_baseline, submit_order_to_supplier,
)
from app.services.carton_receipt_posting import (
    _create_receipt, _receipt_lines, _refresh_order_statuses, _unordered_specification,
    confirm_receipt, create_receipt, list_receipts, receipt_out, reverse_receipt,
)
from app.services.carton_replenishment import fulfilled_by_line, protected_by_line, replenished_by_line
from app.services.carton_schedule_order_actions import (
    _schedule_event_source, _schedule_mark_order_conflict, _schedule_order_link_evidence,
    _schedule_order_links, _schedule_source_for_order, schedule_order_marks, schedule_order_state,
    schedule_source_customer, set_effective_schedule_order_marks, set_schedule_order_mark,
    set_schedule_order_marks,
)
from app.services.carton_warehouse_audit import (
    audit_query_options, get_audit_event, list_audit_events, list_exceptions, update_exception,
)
from app.services.carton_warehouse_overview import (
    acknowledge_promise_notice, dashboard, promise_notice_acks, supplier_promise_changes,
    supplier_promise_notices,
)
from app.services.transaction_lock import lock_transaction
