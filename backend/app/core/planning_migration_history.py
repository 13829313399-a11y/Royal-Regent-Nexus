"""Known independent Alembic branches joining the main and Huaxing planning schemas."""
from collections.abc import Collection

MERGED_REVISION = "20261202_planning_merge"
CARTON_REVISIONS = frozenset({"20261129_0204", "20261130_0205", "20261130_0206"})
PLANNING_REVISIONS = frozenset({
    "20261125_0204", "20261125_0205", "20261125_0206", "20261125_0207",
    "20261125_0208", "20261125_0209", "20261125_0210",
})


def is_split_planning_history(revisions: Collection[str]) -> bool:
    return (len(revisions) == 2 and not CARTON_REVISIONS.isdisjoint(revisions)
            and not PLANNING_REVISIONS.isdisjoint(revisions))
