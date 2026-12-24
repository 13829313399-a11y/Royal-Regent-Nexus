'''Versioned fabric reasons and immutable links to new source lines.'''
import sqlalchemy as sa
from alembic import op

revision = '20261217_fabric_reasons'
down_revision = '20261216_fabric_archive'
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        'fabric_reason_versions',
        sa.Column('revision', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('factory_id', sa.String(64), nullable=False),
        sa.Column('request_id', sa.String(64), nullable=False, unique=True),
        sa.Column('request_hash', sa.String(64), nullable=False),
        sa.Column('catalog_json', sa.Text(), nullable=False),
        sa.Column('actor_id', sa.String(64), nullable=False),
        sa.Column('actor_name', sa.String(128), nullable=False),
        sa.Column('occurred_at', sa.String(40), nullable=False),
        sa.CheckConstraint("factory_id = 'huakang-c'", name='ck_reason_version_factory'),
    )
    op.create_table(
        'fabric_reason_uses',
        sa.Column('document_id', sa.String(64), primary_key=True),
        sa.Column('factory_id', sa.String(64), nullable=False),
        sa.Column('business_date', sa.String(10), nullable=False),
        sa.Column('reason_id', sa.Integer(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('evidence_json', sa.Text(), nullable=False),
        sa.CheckConstraint("factory_id = 'huakang-c'", name='ck_reason_use_factory'),
    )
    op.create_index('ix_fabric_reason_uses_business_date', 'fabric_reason_uses', ['business_date'])


def downgrade():
    for table in ('fabric_reason_uses', 'fabric_reason_versions'):
        if op.get_bind().execute(sa.text('SELECT 1 FROM ' + table + ' LIMIT 1')).first():
            raise RuntimeError('已有原因配置或使用记录，请先备份并制定保留历史的迁移方案')
    op.drop_table('fabric_reason_uses')
    op.drop_table('fabric_reason_versions')
