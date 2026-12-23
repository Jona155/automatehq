"""add daily check-ins

Additive only: seven new tables for the daily WhatsApp check-ins (settings,
prompts, inbound messages, self-reported days, held-back card values).

Revision ID: f2b3c4d5e6f7
Revises: e1a2b3c4d5e6
Create Date: 2026-12-22 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = 'f2b3c4d5e6f7'
down_revision = 'e1a2b3c4d5e6'
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB()
TS = sa.DateTime(timezone=True)


def _id():
    return sa.Column('id', UUID, primary_key=True)


def _business():
    return sa.Column('business_id', UUID, sa.ForeignKey('businesses.id'), nullable=False)


def _fk(name, target, ondelete, nullable=True, **kw):
    return sa.Column(name, UUID, sa.ForeignKey(target, ondelete=ondelete), nullable=nullable, **kw)


def upgrade():
    op.create_table(
        'checkin_settings',
        _id(),
        sa.Column('business_id', UUID, sa.ForeignKey('businesses.id'), nullable=False, unique=True),
        sa.Column('mode', sa.Text(), nullable=False, server_default='OFF'),
        sa.Column('dry_run', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('ask_time', sa.Time(), nullable=False, server_default='18:00'),
        sa.Column('work_weekdays', JSONB, nullable=False, server_default='[6, 0, 1, 2, 3, 4]'),
        sa.Column('missing_days_threshold', sa.SmallInteger(), nullable=False, server_default='3'),
        sa.Column('daily_hours_threshold', sa.Numeric(4, 2), nullable=False, server_default='12'),
        sa.Column('monthly_hours_threshold', sa.Numeric(6, 2), nullable=False, server_default='236'),
        sa.Column('monthly_message_cap', sa.Integer(), nullable=False, server_default='6000'),
        sa.Column('channel', sa.Text(), nullable=False, server_default='LISTENER'),
        _fk('updated_by_user_id', 'users.id', 'SET NULL'),
        sa.Column('created_at', TS, nullable=True),
        sa.Column('updated_at', TS, nullable=True),
    )
    op.create_table(
        'checkin_site_settings',
        _id(),
        _business(),
        _fk('site_id', 'sites.id', 'CASCADE', nullable=False, unique=True),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('ask_time', sa.Time(), nullable=True),
        sa.Column('created_at', TS, nullable=True),
        sa.Column('updated_at', TS, nullable=True),
    )
    op.create_table(
        'checkin_employee_state',
        _id(),
        _business(),
        _fk('employee_id', 'employees.id', 'CASCADE', nullable=False, unique=True),
        sa.Column('paused_at', TS, nullable=True),
        sa.Column('paused_reason', sa.Text(), nullable=True),
        sa.Column('unanswered_streak', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('updated_at', TS, nullable=True),
    )
    op.create_table(
        'checkin_prompts',
        _id(),
        _business(),
        _fk('employee_id', 'employees.id', 'CASCADE', nullable=False),
        _fk('site_id', 'sites.id', 'SET NULL'),
        sa.Column('work_date', sa.Date(), nullable=False),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('dry_run', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('skip_reason', sa.Text(), nullable=True),
        sa.Column('planned_for', TS, nullable=True),
        sa.Column('sent_at', TS, nullable=True),
        sa.Column('answered_at', TS, nullable=True),
        sa.Column('channel', sa.Text(), nullable=True),
        sa.Column('provider_message_id', sa.Text(), nullable=True),
        sa.Column('clarifications_asked', sa.SmallInteger(), nullable=False, server_default='0'),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('created_at', TS, nullable=True),
        sa.Column('updated_at', TS, nullable=True),
        sa.UniqueConstraint('employee_id', 'work_date', name='uq_checkin_prompts_employee_date'),
    )
    op.create_index('ix_checkin_prompts_business_date', 'checkin_prompts', ['business_id', 'work_date'])
    op.create_table(
        'checkin_messages',
        _id(),
        _business(),
        _fk('employee_id', 'employees.id', 'SET NULL'),
        _fk('prompt_id', 'checkin_prompts.id', 'SET NULL'),
        sa.Column('provider_message_id', sa.Text(), nullable=False, unique=True),
        sa.Column('sender', sa.Text(), nullable=True),
        sa.Column('text', sa.Text(), nullable=True),
        sa.Column('received_at', TS, nullable=True),
        sa.Column('model_reading', JSONB, nullable=True),
        sa.Column('code_reading', JSONB, nullable=True),
        sa.Column('outcome', sa.Text(), nullable=True),
        sa.Column('model_name', sa.Text(), nullable=True),
        sa.Column('prompt_tokens', sa.Integer(), nullable=True),
        sa.Column('completion_tokens', sa.Integer(), nullable=True),
        sa.Column('created_at', TS, nullable=True),
    )
    op.create_index('ix_checkin_messages_business_received', 'checkin_messages', ['business_id', 'received_at'])
    op.create_table(
        'checkin_day_reports',
        _id(),
        _business(),
        _fk('employee_id', 'employees.id', 'CASCADE', nullable=False),
        _fk('site_id', 'sites.id', 'SET NULL'),
        sa.Column('processing_month', sa.Date(), nullable=False),
        sa.Column('day_of_month', sa.SmallInteger(), nullable=False),
        sa.Column('from_time', sa.Time(), nullable=True),
        sa.Column('to_time', sa.Time(), nullable=True),
        sa.Column('total_hours', sa.Numeric(5, 2), nullable=True),
        sa.Column('day_status', sa.Text(), nullable=True),
        sa.Column('comment', sa.Text(), nullable=True),
        sa.Column('state', sa.Text(), nullable=False),
        sa.Column('confidence', sa.Numeric(4, 3), nullable=True),
        _fk('source_message_id', 'checkin_messages.id', 'SET NULL'),
        _fk('pushed_entry_id', 'work_card_day_entries.id', 'SET NULL'),
        sa.Column('previous_value', JSONB, nullable=True),
        _fk('approved_by_user_id', 'users.id', 'SET NULL'),
        sa.Column('approved_at', TS, nullable=True),
        _fk('updated_by_user_id', 'users.id', 'SET NULL'),
        sa.Column('created_at', TS, nullable=True),
        sa.Column('updated_at', TS, nullable=True),
        sa.UniqueConstraint('employee_id', 'processing_month', 'day_of_month',
                            name='uq_checkin_day_reports_employee_day'),
    )
    op.create_index('ix_checkin_day_reports_business_month', 'checkin_day_reports',
                    ['business_id', 'processing_month'])
    op.create_table(
        'checkin_card_conflicts',
        _id(),
        _business(),
        _fk('employee_id', 'employees.id', 'CASCADE', nullable=False),
        _fk('work_card_id', 'work_cards.id', 'CASCADE', nullable=False),
        sa.Column('processing_month', sa.Date(), nullable=False),
        sa.Column('day_of_month', sa.SmallInteger(), nullable=False),
        sa.Column('from_time', sa.Time(), nullable=True),
        sa.Column('to_time', sa.Time(), nullable=True),
        sa.Column('total_hours', sa.Numeric(5, 2), nullable=True),
        sa.Column('day_status', sa.Text(), nullable=True),
        sa.Column('resolution', sa.Text(), nullable=True),
        _fk('resolved_by_user_id', 'users.id', 'SET NULL'),
        sa.Column('resolved_at', TS, nullable=True),
        sa.Column('created_at', TS, nullable=True),
        sa.UniqueConstraint('work_card_id', 'day_of_month', name='uq_checkin_card_conflicts_card_day'),
    )
    op.create_index('ix_checkin_card_conflicts_business_month', 'checkin_card_conflicts',
                    ['business_id', 'processing_month'])


def downgrade():
    op.drop_table('checkin_card_conflicts')
    op.drop_table('checkin_day_reports')
    op.drop_table('checkin_messages')
    op.drop_table('checkin_prompts')
    op.drop_table('checkin_employee_state')
    op.drop_table('checkin_site_settings')
    op.drop_table('checkin_settings')
