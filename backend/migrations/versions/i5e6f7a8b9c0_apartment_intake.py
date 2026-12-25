"""apartments: WhatsApp groups, the messages read from them, and apartment folders in the drive

New tables ``apartment_groups`` and ``apartment_items``. ``drive_files`` can
now belong to an apartment or a WhatsApp message instead of a site; existing
rows are untouched. Downgrading deletes the files that belong to no site.

Revision ID: i5e6f7a8b9c0
Revises: h4d5e6f7a8b9
Create Date: 2026-12-25 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = 'i5e6f7a8b9c0'
down_revision = 'h4d5e6f7a8b9'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'apartment_groups',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('business_id', UUID(as_uuid=True), sa.ForeignKey('businesses.id'), nullable=False),
        sa.Column('chat_id', sa.Text(), nullable=False, unique=True),
        sa.Column('chat_name', sa.Text(), nullable=True),
        sa.Column('cursor', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_apartment_groups_business', 'apartment_groups', ['business_id'])

    op.create_table(
        'apartment_items',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('business_id', UUID(as_uuid=True), sa.ForeignKey('businesses.id'), nullable=False),
        sa.Column('chat_id', sa.Text(), nullable=False),
        sa.Column('message_id', sa.Text(), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('sender_phone', sa.Text(), nullable=True),
        sa.Column('sender_name', sa.Text(), nullable=True),
        sa.Column('text', sa.Text(), nullable=True),
        sa.Column('media_type', sa.Text(), nullable=True),
        sa.Column('media_error', sa.Text(), nullable=True),
        sa.Column('quoted_message_id', sa.Text(), nullable=True),
        sa.Column('album_id', sa.Text(), nullable=True),
        sa.Column('state', sa.Text(), nullable=False),
        sa.Column('review_reason', sa.Text(), nullable=True),
        sa.Column('category', sa.Text(), nullable=True),
        sa.Column('apartment_id', UUID(as_uuid=True),
                  sa.ForeignKey('apartments.id', ondelete='SET NULL'), nullable=True),
        sa.Column('matched_by', sa.Text(), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('amount', sa.Numeric(10, 2), nullable=True),
        sa.Column('vendor', sa.Text(), nullable=True),
        sa.Column('document_date', sa.Date(), nullable=True),
        sa.Column('done_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('attempts', sa.SmallInteger(), nullable=False, server_default='0'),
        sa.Column('read_by_model', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('reviewed_by_user_id', UUID(as_uuid=True),
                  sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('uq_apartment_items_message', 'apartment_items',
                    ['business_id', 'chat_id', 'message_id'], unique=True)
    op.create_index('ix_apartment_items_business_state', 'apartment_items', ['business_id', 'state', 'sent_at'])
    op.create_index('ix_apartment_items_apartment', 'apartment_items', ['apartment_id', 'sent_at'])

    op.alter_column('drive_files', 'site_id', existing_type=UUID(as_uuid=True), nullable=True)
    op.add_column('drive_files', sa.Column('apartment_id', UUID(as_uuid=True), nullable=True))
    op.add_column('drive_files', sa.Column('item_id', UUID(as_uuid=True), nullable=True))
    op.create_foreign_key('drive_files_apartment_id_fkey', 'drive_files', 'apartments',
                          ['apartment_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('drive_files_item_id_fkey', 'drive_files', 'apartment_items',
                          ['item_id'], ['id'], ondelete='CASCADE')
    op.create_unique_constraint('drive_files_item_id_key', 'drive_files', ['item_id'])
    op.create_index('ix_drive_files_apartment_month', 'drive_files', ['apartment_id', 'processing_month'])
    op.create_check_constraint('ck_drive_files_owner', 'drive_files',
                               'num_nonnulls(site_id, apartment_id, item_id) > 0')


def downgrade():
    op.execute('DELETE FROM drive_files WHERE site_id IS NULL')
    op.drop_constraint('ck_drive_files_owner', 'drive_files')
    op.drop_index('ix_drive_files_apartment_month', table_name='drive_files')
    op.drop_column('drive_files', 'item_id')
    op.drop_column('drive_files', 'apartment_id')
    op.alter_column('drive_files', 'site_id', existing_type=UUID(as_uuid=True), nullable=False)
    op.drop_table('apartment_items')
    op.drop_table('apartment_groups')
