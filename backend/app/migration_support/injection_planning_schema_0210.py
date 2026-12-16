"""External solver queue metadata; session_id is the server-side row ID, never a cookie."""

import sqlalchemy as sa


def add_dispatch(metadata):
    table = sa.Table(
        "injection_planning_solver_dispatch",
        metadata,
        sa.Column("factory_id", sa.String(32), primary_key=True),
        sa.Column("id", sa.String(96), primary_key=True),
        sa.Column("session_id", sa.String(96), nullable=False),
        sa.Column("owner", sa.String(96)),
        sa.Column("lease_until", sa.String(40)),
        sa.ForeignKeyConstraint(
            ["factory_id", "id"],
            [
                "injection_planning_solver_jobs.factory_id",
                "injection_planning_solver_jobs.id",
            ],
            ondelete="CASCADE",
        ),
    )
    sa.Index("ix_inj_dispatch_claim", table.c.owner, table.c.lease_until)
    return table
