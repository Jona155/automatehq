"""add payroll hub: releases, notes, messages, files

Additive only: four new tables, no change to existing tables.

Revision ID: e1a2b3c4d5e6
Revises: d0z1a2b3c4d5
Create Date: 2026-12-01 00:00:00.000000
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
        'payroll_releases',
        sa.Column('id', UUID, nullable=False),
        sa.Column('business_id', UUID, nullable=False),
        sa.Column('site_id', UUID, nullable=False),
        sa.Column('processing_month', sa.Date(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('employee_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('has_unapproved_cards', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('fingerprint', sa.Text(), nullable=False),
        sa.Column('summary_xlsx', postgresql.BYTEA(), nullable=True),
        sa.Column('summary_filename', sa.Text(), nullable=True),
        sa.Column('summary_model', postgresql.JSONB(), nullable=True),
        sa.Column('salary_xlsx', postgresql.BYTEA(), nullable=True),
        sa.Column('salary_filename', sa.Text(), nullable=True),
        sa.Column('salary_model', postgresql.JSONB(), nullable=True),
        sa.Column('salary_error', sa.Text(), nullable=True),
        sa.Column('released_by_user_id', UUID, nullable=True),
        sa.Column('released_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('withdrawn_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('withdrawn_by_user_id', UUID, nullable=True),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id']),
        sa.ForeignKeyConstraint(['site_id'], ['sites.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['released_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['withdrawn_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('site_id', 'processing_month', 'version', name='uq_payroll_releases_site_month_version'),
    )
    op.create_index('ix_payroll_releases_business_month', 'payroll_releases', ['business_id', 'processing_month'])

    op.create_table(
        'payroll_notes',
        sa.Column('id', UUID, nullable=False),
        sa.Column('business_id', UUID, nullable=False),
        sa.Column('site_id', UUID, nullable=False),
        sa.Column('processing_month', sa.Date(), nullable=False),
        sa.Column('employee_id', UUID, nullable=True),
        sa.Column('author_user_id', UUID, nullable=True),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id']),
        sa.ForeignKeyConstraint(['site_id'], ['sites.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['author_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_payroll_notes_business_month', 'payroll_notes', ['business_id', 'processing_month'])
    op.create_index('ix_payroll_notes_site_month', 'payroll_notes', ['site_id', 'processing_month'])

    op.create_table(
        'payroll_messages',
        sa.Column('id', UUID, nullable=False),
        sa.Column('business_id', UUID, nullable=False),
        sa.Column('site_id', UUID, nullable=False),
        sa.Column('processing_month', sa.Date(), nullable=False),
        sa.Column('release_id', UUID, nullable=True),
        sa.Column('contractor_id', UUID, nullable=True),
        sa.Column('direction', sa.Text(), nullable=False, server_default='OUT'),
        sa.Column('channel', sa.Text(), nullable=False),
        sa.Column('counterpart', sa.Text(), nullable=False),
        sa.Column('body', sa.Text(), nullable=True),
        sa.Column('attachments', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('sent_by_user_id', UUID, nullable=True),
        sa.Column('external_id', sa.Text(), nullable=True),
        sa.Column('reply_to_id', UUID, nullable=True),
        sa.Column('sender_name', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id']),
        sa.ForeignKeyConstraint(['site_id'], ['sites.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['release_id'], ['payroll_releases.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['contractor_id'], ['contractors.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['sent_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reply_to_id'], ['payroll_messages.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_payroll_messages_business_month', 'payroll_messages', ['business_id', 'processing_month'])
    op.create_index('ix_payroll_messages_counterpart', 'payroll_messages', ['business_id', 'counterpart'])
    op.create_index(
        'uq_payroll_messages_business_external', 'payroll_messages', ['business_id', 'external_id'],
        unique=True, postgresql_where=sa.text('external_id IS NOT NULL'),
    )

    op.create_table(
        'payroll_files',
        sa.Column('id', UUID, nullable=False),
        sa.Column('business_id', UUID, nullable=False),
        sa.Column('processing_month', sa.Date(), nullable=False),
        sa.Column('site_id', UUID, nullable=True),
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
    op.create_index('ix_payroll_files_business_month', 'payroll_files', ['business_id', 'processing_month'])


def downgrade():
    op.drop_index('ix_payroll_files_business_month', table_name='payroll_files')
    op.drop_table('payroll_files')
    op.drop_index('uq_payroll_messages_business_external', table_name='payroll_messages')
    op.drop_index('ix_payroll_messages_counterpart', table_name='payroll_messages')
    op.drop_index('ix_payroll_messages_business_month', table_name='payroll_messages')
    op.drop_table('payroll_messages')
    op.drop_index('ix_payroll_notes_site_month', table_name='payroll_notes')
    op.drop_index('ix_payroll_notes_business_month', table_name='payroll_notes')
    op.drop_table('payroll_notes')
    op.drop_index('ix_payroll_releases_business_month', table_name='payroll_releases')
    op.drop_table('payroll_releases')
