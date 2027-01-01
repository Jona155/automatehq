"""Daily WhatsApp check-ins: employees are asked once a working day when they
started and finished, and the answers build a live view of the month.

Self-reported hours live here, apart from work cards. ``CheckinDayReport``
mirrors ``WorkCardDayEntry`` field for field (month + day, from/to time, total
hours, day status, comment) so the two can be compared directly; a day reaches
the reports only when an admin approves it.
"""
import uuid
from datetime import time

from sqlalchemy import Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID

from ..extensions import db
from ..utils import utc_now

MODE_OFF = 'OFF'
MODE_SELECTED_SITES = 'SELECTED_SITES'
MODE_ALL_SITES = 'ALL_SITES'
MODES = (MODE_OFF, MODE_SELECTED_SITES, MODE_ALL_SITES)

CHANNEL_LISTENER = 'LISTENER'
CHANNEL_TWILIO = 'TWILIO'
CHANNELS = (CHANNEL_LISTENER, CHANNEL_TWILIO)

# date.weekday(): Monday=0 … Sunday=6. Sunday–Friday by default.
DEFAULT_WORK_WEEKDAYS = [6, 0, 1, 2, 3, 4]

# What a question asks for. ``DAY``: start and finish, once, after the shift.
# ``START`` / ``END``: the morning and the evening question of a two-question day.
KIND_DAY = 'DAY'
KIND_START = 'START'
KIND_END = 'END'
KINDS = (KIND_DAY, KIND_START, KIND_END)

LANGUAGE_ENGLISH = 'en'
LANGUAGE_SINHALA = 'si'
LANGUAGES = (LANGUAGE_ENGLISH, LANGUAGE_SINHALA)

PROMPT_PLANNED = 'PLANNED'
PROMPT_SENT = 'SENT'
PROMPT_ANSWERED = 'ANSWERED'
PROMPT_NO_REPLY = 'NO_REPLY'
PROMPT_FAILED = 'FAILED'
PROMPT_SKIPPED = 'SKIPPED'

REPORT_CONFIRMED = 'CONFIRMED'
REPORT_NEEDS_REVIEW = 'NEEDS_REVIEW'
REPORT_APPROVED = 'APPROVED'

_uuid = UUID(as_uuid=True)


def _pk():
    return db.Column(_uuid, primary_key=True, default=uuid.uuid4)


def _business():
    return db.Column(_uuid, db.ForeignKey('businesses.id'), nullable=False)


class CheckinSettings(db.Model):
    """One row per business: whether check-ins run, when, and the limits."""
    __tablename__ = 'checkin_settings'

    id = _pk()
    business_id = db.Column(_uuid, db.ForeignKey('businesses.id'), unique=True, nullable=False)
    mode = db.Column(db.Text, nullable=False, default=MODE_OFF, server_default=MODE_OFF)
    # Dry run: record who would be asked, send nothing.
    dry_run = db.Column(db.Boolean, nullable=False, default=True, server_default='true')
    # Local (Israel) time of the daily question; with a morning question, of the evening one.
    ask_time = db.Column(db.Time, nullable=False, default=time(18, 0), server_default='18:00')
    # Two questions a day: the start of work in the morning, the finish at ``ask_time``.
    morning_enabled = db.Column(db.Boolean, nullable=False, default=False, server_default='false')
    morning_ask_time = db.Column(db.Time, nullable=False, default=time(7, 0), server_default='07:00')
    # A question nobody answered is asked once more after this many minutes; 0 = never.
    reminder_minutes = db.Column(db.SmallInteger, nullable=False, default=0, server_default='0')
    # Morning only: when the reminder goes unanswered too, ask whether to report a sick day.
    sick_question = db.Column(db.Boolean, nullable=False, default=False, server_default='false')
    # The language of everything sent to employees.
    language = db.Column(db.Text, nullable=False, default=LANGUAGE_ENGLISH, server_default=LANGUAGE_ENGLISH)
    work_weekdays = db.Column(JSONB, nullable=False, default=lambda: list(DEFAULT_WORK_WEEKDAYS),
                              server_default='[6, 0, 1, 2, 3, 4]')
    missing_days_threshold = db.Column(db.SmallInteger, nullable=False, default=3, server_default='3')
    daily_hours_threshold = db.Column(db.Numeric(4, 2), nullable=False, default=12, server_default='12')
    monthly_hours_threshold = db.Column(db.Numeric(6, 2), nullable=False, default=236, server_default='236')
    monthly_message_cap = db.Column(db.Integer, nullable=False, default=6000, server_default='6000')
    channel = db.Column(db.Text, nullable=False, default=CHANNEL_LISTENER, server_default=CHANNEL_LISTENER)
    updated_by_user_id = db.Column(_uuid, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class CheckinSiteSettings(db.Model):
    """A site's switch and optional overrides. In ``SELECTED_SITES`` mode a site
    is on only with ``enabled=True`` here; in ``ALL_SITES`` mode it is on unless
    a row says ``enabled=False``."""
    __tablename__ = 'checkin_site_settings'

    id = _pk()
    business_id = _business()
    site_id = db.Column(_uuid, db.ForeignKey('sites.id', ondelete='CASCADE'), unique=True, nullable=False)
    enabled = db.Column(db.Boolean, nullable=False, default=False, server_default='false')
    # No longer used: every site is asked at the account's ask time. Kept so no migration is needed.
    ask_time = db.Column(db.Time, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class CheckinEmployeeState(db.Model):
    """Per-employee pause (by an admin, or automatic after repeated silence)."""
    __tablename__ = 'checkin_employee_state'

    id = _pk()
    business_id = _business()
    employee_id = db.Column(_uuid, db.ForeignKey('employees.id', ondelete='CASCADE'), unique=True, nullable=False)
    paused_at = db.Column(db.DateTime(timezone=True), nullable=True)
    paused_reason = db.Column(db.Text, nullable=True)  # ADMIN, NO_REPLY
    unanswered_streak = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class CheckinPrompt(db.Model):
    """A question to one employee about one day, with its reminders. One per
    employee per date per kind, so planning and sending are safe to repeat."""
    __tablename__ = 'checkin_prompts'

    id = _pk()
    business_id = _business()
    employee_id = db.Column(_uuid, db.ForeignKey('employees.id', ondelete='CASCADE'), nullable=False)
    site_id = db.Column(_uuid, db.ForeignKey('sites.id', ondelete='SET NULL'), nullable=True)
    work_date = db.Column(db.Date, nullable=False)
    kind = db.Column(db.Text, nullable=False, default=KIND_DAY, server_default=KIND_DAY)
    status = db.Column(db.Text, nullable=False, default=PROMPT_PLANNED)
    dry_run = db.Column(db.Boolean, nullable=False, default=False, server_default='false')
    skip_reason = db.Column(db.Text, nullable=True)
    planned_for = db.Column(db.DateTime(timezone=True), nullable=True)
    sent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    answered_at = db.Column(db.DateTime(timezone=True), nullable=True)
    channel = db.Column(db.Text, nullable=True)
    provider_message_id = db.Column(db.Text, nullable=True)
    # The chat the question went to: a reply is matched to its prompt by this.
    chat_id = db.Column(db.Text, nullable=True)
    clarifications_asked = db.Column(db.SmallInteger, nullable=False, default=0, server_default='0')
    # Follow-ups to a question nobody answered: the reminder, then (morning only)
    # the sick-day question. Counted before they go out, so none goes twice.
    reminders_sent = db.Column(db.SmallInteger, nullable=False, default=0, server_default='0')
    reminded_at = db.Column(db.DateTime(timezone=True), nullable=True)
    sick_asked_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # WhatsApp ids of the follow-ups, so a reply quoting one finds its question.
    followup_message_ids = db.Column(JSONB, nullable=True)
    last_error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    __table_args__ = (
        UniqueConstraint('employee_id', 'work_date', 'kind', name='uq_checkin_prompts_employee_date_kind'),
        Index('ix_checkin_prompts_business_date', 'business_id', 'work_date'),
        Index('ix_checkin_prompts_chat', 'chat_id'),
    )


class CheckinMessage(db.Model):
    """Every inbound reply, with both readings (model and code) and the outcome."""
    __tablename__ = 'checkin_messages'

    id = _pk()
    business_id = _business()
    employee_id = db.Column(_uuid, db.ForeignKey('employees.id', ondelete='SET NULL'), nullable=True)
    prompt_id = db.Column(_uuid, db.ForeignKey('checkin_prompts.id', ondelete='SET NULL'), nullable=True)
    provider_message_id = db.Column(db.Text, unique=True, nullable=False)
    sender = db.Column(db.Text, nullable=True)
    text = db.Column(db.Text, nullable=True)
    # message / edit / delete / reaction, and the message an edit, deletion or reaction is about.
    event_type = db.Column(db.Text, nullable=False, default='message', server_default='message')
    target_message_id = db.Column(db.Text, nullable=True)
    quoted_message_id = db.Column(db.Text, nullable=True)
    media_type = db.Column(db.Text, nullable=True)
    received_at = db.Column(db.DateTime(timezone=True), nullable=True)
    model_reading = db.Column(JSONB, nullable=True)
    code_reading = db.Column(JSONB, nullable=True)
    outcome = db.Column(db.Text, nullable=True)
    model_name = db.Column(db.Text, nullable=True)
    prompt_tokens = db.Column(db.Integer, nullable=True)
    completion_tokens = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)

    __table_args__ = (
        Index('ix_checkin_messages_business_received', 'business_id', 'received_at'),
    )


class CheckinDayReport(db.Model):
    """What an employee reported for one day. Same shape as a work card day entry."""
    __tablename__ = 'checkin_day_reports'

    id = _pk()
    business_id = _business()
    employee_id = db.Column(_uuid, db.ForeignKey('employees.id', ondelete='CASCADE'), nullable=False)
    # The site the employee belonged to that day.
    site_id = db.Column(_uuid, db.ForeignKey('sites.id', ondelete='SET NULL'), nullable=True)
    processing_month = db.Column(db.Date, nullable=False)
    day_of_month = db.Column(db.SmallInteger, nullable=False)
    from_time = db.Column(db.Time, nullable=True)
    to_time = db.Column(db.Time, nullable=True)
    total_hours = db.Column(db.Numeric(5, 2), nullable=True)
    day_status = db.Column(db.Text, nullable=True)
    comment = db.Column(db.Text, nullable=True)
    state = db.Column(db.Text, nullable=False, default=REPORT_CONFIRMED)
    confidence = db.Column(db.Numeric(4, 3), nullable=True)
    source_message_id = db.Column(_uuid, db.ForeignKey('checkin_messages.id', ondelete='SET NULL'), nullable=True)
    # Set on approval: the day entry it was written into, and what was there before (for undo).
    pushed_entry_id = db.Column(_uuid, db.ForeignKey('work_card_day_entries.id', ondelete='SET NULL'), nullable=True)
    previous_value = db.Column(JSONB, nullable=True)
    approved_by_user_id = db.Column(_uuid, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    approved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    updated_by_user_id = db.Column(_uuid, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    __table_args__ = (
        UniqueConstraint('employee_id', 'processing_month', 'day_of_month', name='uq_checkin_day_reports_employee_day'),
        Index('ix_checkin_day_reports_business_month', 'business_id', 'processing_month'),
    )


class CheckinChannelState(db.Model):
    """How far the reply feed of a channel has been read (the listener's cursor)."""
    __tablename__ = 'checkin_channel_state'

    channel = db.Column(db.Text, primary_key=True)
    cursor = db.Column(db.BigInteger, nullable=True)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class CheckinCardConflict(db.Model):
    """A card's extracted value for a day an admin already approved from a
    check-in: held here until the admin picks one."""
    __tablename__ = 'checkin_card_conflicts'

    id = _pk()
    business_id = _business()
    employee_id = db.Column(_uuid, db.ForeignKey('employees.id', ondelete='CASCADE'), nullable=False)
    work_card_id = db.Column(_uuid, db.ForeignKey('work_cards.id', ondelete='CASCADE'), nullable=False)
    processing_month = db.Column(db.Date, nullable=False)
    day_of_month = db.Column(db.SmallInteger, nullable=False)
    from_time = db.Column(db.Time, nullable=True)
    to_time = db.Column(db.Time, nullable=True)
    total_hours = db.Column(db.Numeric(5, 2), nullable=True)
    day_status = db.Column(db.Text, nullable=True)
    resolution = db.Column(db.Text, nullable=True)  # CARD, SELF_REPORTED
    resolved_by_user_id = db.Column(_uuid, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)

    __table_args__ = (
        UniqueConstraint('work_card_id', 'day_of_month', name='uq_checkin_card_conflicts_card_day'),
        Index('ix_checkin_card_conflicts_business_month', 'business_id', 'processing_month'),
    )
