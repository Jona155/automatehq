"""check-ins: a morning question, reminders, the sick-day question, language

Additive: every existing account keeps one question a day in English with no
reminder, and every existing prompt becomes a ``DAY`` prompt.

Revision ID: i5e6f7a8b9c0
Revises: h4d5e6f7a8b9
Create Date: 2026-12-31 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = 'i5e6f7a8b9c0'
down_revision = 'h4d5e6f7a8b9'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('checkin_settings', sa.Column('morning_enabled', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('checkin_settings', sa.Column('morning_ask_time', sa.Time(), nullable=False, server_default='07:00'))
    op.add_column('checkin_settings', sa.Column('reminder_minutes', sa.SmallInteger(), nullable=False, server_default='0'))
    op.add_column('checkin_settings', sa.Column('sick_question', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('checkin_settings', sa.Column('language', sa.Text(), nullable=False, server_default='en'))

    op.add_column('checkin_prompts', sa.Column('kind', sa.Text(), nullable=False, server_default='DAY'))
    op.add_column('checkin_prompts', sa.Column('reminders_sent', sa.SmallInteger(), nullable=False, server_default='0'))
    op.add_column('checkin_prompts', sa.Column('reminded_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('checkin_prompts', sa.Column('sick_asked_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('checkin_prompts', sa.Column('followup_message_ids', postgresql.JSONB(), nullable=True))
    op.drop_constraint('uq_checkin_prompts_employee_date', 'checkin_prompts', type_='unique')
    op.create_unique_constraint('uq_checkin_prompts_employee_date_kind', 'checkin_prompts',
                                ['employee_id', 'work_date', 'kind'])


def downgrade():
    # Two questions on one day cannot live under the old one-per-day rule.
    op.execute("DELETE FROM checkin_prompts WHERE kind <> 'DAY'")
    op.drop_constraint('uq_checkin_prompts_employee_date_kind', 'checkin_prompts', type_='unique')
    op.create_unique_constraint('uq_checkin_prompts_employee_date', 'checkin_prompts', ['employee_id', 'work_date'])
    for column in ('followup_message_ids', 'sick_asked_at', 'reminded_at', 'reminders_sent', 'kind'):
        op.drop_column('checkin_prompts', column)
    for column in ('language', 'sick_question', 'reminder_minutes', 'morning_ask_time', 'morning_enabled'):
        op.drop_column('checkin_settings', column)
