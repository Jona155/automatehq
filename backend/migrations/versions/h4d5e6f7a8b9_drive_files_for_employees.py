"""drive files: attach to an employee, mark stored work cards

Additive only: existing files stay files of their site's month folder.

Revision ID: h4d5e6f7a8b9
Revises: g3c4d5e6f7a8
Create Date: 2026-12-30 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = 'h4d5e6f7a8b9'
down_revision = 'g3c4d5e6f7a8'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('drive_files', sa.Column('employee_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('drive_files', sa.Column('kind', sa.Text(), nullable=False, server_default='DOCUMENT'))
    op.create_foreign_key(
        'fk_drive_files_employee_id', 'drive_files', 'employees', ['employee_id'], ['id'], ondelete='SET NULL',
    )
    op.create_index('ix_drive_files_employee_month', 'drive_files', ['employee_id', 'processing_month'])


def downgrade():
    op.drop_index('ix_drive_files_employee_month', table_name='drive_files')
    op.drop_constraint('fk_drive_files_employee_id', 'drive_files', type_='foreignkey')
    op.drop_column('drive_files', 'kind')
    op.drop_column('drive_files', 'employee_id')
