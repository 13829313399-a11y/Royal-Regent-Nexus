"""Content-addressed immutable optimizer snapshots, isolated by factory."""

import sqlalchemy as sa


def add_solver_images(metadata):
    return sa.Table(
        "injection_planning_solver_images",
        metadata,
        sa.Column(
            "factory_id",
            sa.String(32),
            sa.ForeignKey("injection_planning_factories.id"),
            primary_key=True,
        ),
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("encoding", sa.String(24), nullable=False),
        sa.Column("raw_bytes", sa.Integer, nullable=False),
        sa.Column("payload", sa.LargeBinary, nullable=False),
    )
