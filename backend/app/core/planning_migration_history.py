"""Recognized planning, shipping, customer schedule and fabric migration histories."""
from collections.abc import Collection

MERGED_REVISION = "20261202_planning_merge"
CARTON_REVISIONS = frozenset({"20261129_0204", "20261130_0205", "20261130_0206"})
PLANNING_REVISIONS = frozenset({
    "20261125_0204", "20261125_0205", "20261125_0206", "20261125_0207",
    "20261125_0208", "20261125_0209", "20261125_0210",
})


SHIPPING_DK_REVISION = "20261206_0204"
CUSTOMER_SCHEDULE_REVISION = "20261206_0207"
SCHEDULE_MERGE = "20261207_schedule_merge"
CUSTOMER_PO_PRICES_REVISION = "20261208_po_prices"
SHIPMENT_CONFIRM_REVISION = "20261215_shipment_confirm"
SHIPPING_FACTORIES_REVISION = "20261216_shipping_factories"
SHIPMENT_EXCLUSIONS_REVISION = "20261224_shipment_exclusions"
SCHEDULE_REVISIONS = frozenset({
    SHIPPING_DK_REVISION, CUSTOMER_SCHEDULE_REVISION, SCHEDULE_MERGE, CUSTOMER_PO_PRICES_REVISION,
})
SHIPMENT_REVISIONS = frozenset({
    SHIPMENT_CONFIRM_REVISION, SHIPPING_FACTORIES_REVISION, SHIPMENT_EXCLUSIONS_REVISION,
})

# Fabric joins PO pricing before shipment management and fabric are merged.
FABRIC_REVISIONS = frozenset({
    "20261206_fabric_budget", "20261207_fabric_spools",
    "20261207_fabric_periods", "20261213_fabric_spool_flow",
})
FABRIC_MERGE = "20261215_fabric_merge"
FABRIC_ARCHIVE = "20261216_fabric_archive"
FABRIC_REASONS = "20261217_fabric_reasons"
SHIPPING_FABRIC_MERGE = "20261224_shipping_fabric_merge"
INJECTION_CENTER_REVISION = "20261229_injection_center"
FABRIC_SUCCESSORS = frozenset({FABRIC_MERGE, FABRIC_ARCHIVE, FABRIC_REASONS})
WAREHOUSE_REVISIONS = SHIPMENT_REVISIONS | FABRIC_REVISIONS | FABRIC_SUCCESSORS | {SHIPPING_FABRIC_MERGE}


def is_known_split_history(revisions: Collection[str]) -> bool:
    """Recognize only heads on independent branches after the shipping fork."""
    heads = set(revisions)
    if len(heads) < 2 or len(heads) != len(revisions):
        return False
    # Only shipment revisions forked from PO pricing can coexist with its fabric successors.
    if heads & SHIPMENT_REVISIONS:
        return (len(heads) == 2 and len(heads & SHIPMENT_REVISIONS) == 1
                and len(heads & (FABRIC_REVISIONS | FABRIC_SUCCESSORS)) == 1)
    fabric = heads & FABRIC_REVISIONS
    if fabric:
        other = heads - fabric
        return len(fabric) == 1 and (
            (len(other) == 1 and other <= SCHEDULE_REVISIONS)
            or other == {SHIPPING_DK_REVISION, CUSTOMER_SCHEDULE_REVISION}
        )
    independent = heads - {SHIPPING_DK_REVISION}
    if len(independent) == 1:
        return (SHIPPING_DK_REVISION in revisions
                and independent <= (CARTON_REVISIONS | PLANNING_REVISIONS | {MERGED_REVISION, CUSTOMER_SCHEDULE_REVISION}))
    if independent == {MERGED_REVISION, CUSTOMER_SCHEDULE_REVISION}:
        return True
    carton_branch = CARTON_REVISIONS | {CUSTOMER_SCHEDULE_REVISION}
    return (len(independent) == 2 and not carton_branch.isdisjoint(independent)
            and not PLANNING_REVISIONS.isdisjoint(independent))
