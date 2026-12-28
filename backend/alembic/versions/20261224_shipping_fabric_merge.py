"""Join shipment management and fabric history without changing either branch."""
revision = "20261224_shipping_fabric_merge"
down_revision = ("20261217_fabric_reasons", "20261224_shipment_exclusions")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
