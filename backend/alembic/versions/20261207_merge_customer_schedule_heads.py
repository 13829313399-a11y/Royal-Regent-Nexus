"""Join the planning, shipping and customer schedule migration histories."""
revision = "20261207_schedule_merge"
down_revision = ("20261202_planning_merge", "20261206_0204", "20261206_0207")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
