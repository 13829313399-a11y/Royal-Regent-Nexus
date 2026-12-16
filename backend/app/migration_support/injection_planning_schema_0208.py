"""Private optimizer jobs. The nullable unique slot serializes resource-intensive runs."""

import sqlalchemy as sa


def add_optimizer(metadata):
    return sa.Table(
        "injection_planning_solver_jobs",
        metadata,
        sa.Column(
            "factory_id",
            sa.String(32),
            sa.ForeignKey("injection_planning_factories.id"),
            primary_key=True,
        ),
        sa.Column("id", sa.String(96), primary_key=True),
        sa.Column("actor", sa.String(96), nullable=False),
        sa.Column("epoch", sa.Integer, nullable=False),
        sa.Column("operation_id", sa.String(96), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("request", sa.JSON, nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("stage", sa.String(80), nullable=False),
        sa.Column("progress", sa.Integer, nullable=False),
        sa.Column("slot", sa.String(16), unique=True),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("expires_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.Column("result", sa.JSON),
        sa.UniqueConstraint("factory_id", "actor", "epoch", "operation_id"),
        sa.Index(
            "ix_inj_solver_actor_created", "factory_id", "actor", "epoch", "created_at"
        ),
    )
