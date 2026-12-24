"""Join fabric inventory and customer PO pricing without replaying either branch."""
revision = "20261215_fabric_merge"
down_revision = ("20261208_po_prices", "20261213_fabric_spool_flow")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
