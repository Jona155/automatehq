"""add vault files

Additive only: one new table for files added to the vault's folders.

Revision ID: e1a2b3c4d5e6
Revises: d0z1a2b3c4d5
Create Date: 2026-12-02 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = 'e1a2b3c4d5e6'
down_revision = 'd0z1a2b3c4d5'
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade():
    op.create_table(
        'vault_files',
        sa.Column('id', UUID, nullable=False),
        sa.Column('business_id', UUID, nullable=False),
        sa.Column('site_id', UUID, nullable=False),
        sa.Column('processing_month', sa.Date(), nullable=False),
        sa.Column('file_name', sa.Text(), nullable=False),
        sa.Column('content_type', sa.Text(), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('data', postgresql.BYTEA(), nullable=False),
        sa.Column('uploaded_by_user_id', UUID, nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id']),
        sa.ForeignKeyConstraint(['site_id'], ['sites.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['uploaded_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_vault_files_business_site_month', 'vault_files', ['business_id', 'site_id', 'processing_month'],
    )


def downgrade():
    op.drop_index('ix_vault_files_business_site_month', table_name='vault_files')
    op.drop_table('vault_files')
