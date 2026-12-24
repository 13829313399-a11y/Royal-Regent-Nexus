"""Known independent Alembic branches joining the main and Huaxing planning schemas."""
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
    SHIPMENT_CONFIRM_REVISION, SHIPPING_FACTORIES_REVISION, SHIPMENT_EXCLUSIONS_REVISION,
})


def is_known_split_history(revisions: Collection[str]) -> bool:
    """Recognize only heads on independent branches after the shipping fork."""
    if len(revisions) < 2:
        return False
    independent = set(revisions) - {SHIPPING_DK_REVISION}
    if len(independent) == 1:
        return (SHIPPING_DK_REVISION in revisions
                and independent <= (CARTON_REVISIONS | PLANNING_REVISIONS | {MERGED_REVISION, CUSTOMER_SCHEDULE_REVISION}))
    if independent == {MERGED_REVISION, CUSTOMER_SCHEDULE_REVISION}:
        return True
    carton_branch = CARTON_REVISIONS | {CUSTOMER_SCHEDULE_REVISION}
    return (len(independent) == 2 and not carton_branch.isdisjoint(independent)
            and not PLANNING_REVISIONS.isdisjoint(independent))
