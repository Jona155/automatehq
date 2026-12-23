"""check-ins: reading replies

Additive only: where the reply feed was read up to, the chat a question went
to, and the kind of each inbound entry (message / edit / delete / reaction).

Revision ID: g3c4d5e6f7a8
Revises: f2b3c4d5e6f7
Create Date: 2026-12-23 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'g3c4d5e6f7a8'
down_revision = 'f2b3c4d5e6f7'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'checkin_channel_state',
        sa.Column('channel', sa.Text(), primary_key=True),
        sa.Column('cursor', sa.BigInteger(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column('checkin_prompts', sa.Column('chat_id', sa.Text(), nullable=True))
    op.create_index('ix_checkin_prompts_chat', 'checkin_prompts', ['chat_id'])
    op.add_column('checkin_messages', sa.Column('event_type', sa.Text(), nullable=False, server_default='message'))
    op.add_column('checkin_messages', sa.Column('target_message_id', sa.Text(), nullable=True))
    op.add_column('checkin_messages', sa.Column('quoted_message_id', sa.Text(), nullable=True))
    op.add_column('checkin_messages', sa.Column('media_type', sa.Text(), nullable=True))


def downgrade():
    for column in ('media_type', 'quoted_message_id', 'target_message_id', 'event_type'):
        op.drop_column('checkin_messages', column)
    op.drop_index('ix_checkin_prompts_chat', table_name='checkin_prompts')
    op.drop_column('checkin_prompts', 'chat_id')
    op.drop_table('checkin_channel_state')
