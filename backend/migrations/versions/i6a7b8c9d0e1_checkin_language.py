"""check-ins: the language of the messages sent to employees, and the name
the account gives itself in them

Additive: every existing account keeps English and its own name.

Revision ID: i6a7b8c9d0e1
Revises: h4d5e6f7a8b9
Create Date: 2027-01-01 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'i6a7b8c9d0e1'
down_revision = 'h4d5e6f7a8b9'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('checkin_settings', sa.Column('language', sa.Text(), nullable=False, server_default='en'))
    op.add_column('checkin_settings', sa.Column('sender_name', sa.Text(), nullable=True))


def downgrade():
    op.drop_column('checkin_settings', 'sender_name')
    op.drop_column('checkin_settings', 'language')
