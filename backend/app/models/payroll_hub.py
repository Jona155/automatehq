"""Payroll hub: the hand-off from operations to the payroll accountant.

* ``PayrollRelease`` — a site-month released to payroll. Its Summary and Salary
  reports are frozen at release time (workbook bytes plus the preview model),
  so the accountant reads exactly what was released even if the data changes
  afterwards. Releasing again adds a new version; the newest version that was
  not withdrawn is the one the accountant sees.
* ``PayrollNote`` — a note on a site-month, optionally about one employee,
  written by whoever prepared the reports (or by the accountant in reply).
* ``PayrollMessage`` — a message sent from the hub (a report to a contractor,
  by WhatsApp or email), or a contractor's WhatsApp reply (``direction='IN'``).
* ``PayrollFile`` — a file added to a month's or a site's folder.
"""
import uuid

from sqlalchemy import Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import BYTEA, JSONB, UUID

from ..extensions import db
from ..utils import utc_now


class PayrollRelease(db.Model):
    __tablename__ = 'payroll_releases'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    site_id = db.Column(UUID(as_uuid=True), db.ForeignKey('sites.id', ondelete='CASCADE'), nullable=False)
    processing_month = db.Column(db.Date, nullable=False)
    version = db.Column(db.Integer, nullable=False)
    note = db.Column(db.Text, nullable=True)
    employee_count = db.Column(db.Integer, nullable=False, default=0)
    has_unapproved_cards = db.Column(db.Boolean, nullable=False, default=False)
    # sha256 of the values both reports showed; tells whether the data moved on since.
    fingerprint = db.Column(db.Text, nullable=False)

    summary_xlsx = db.Column(BYTEA, nullable=True)
    summary_filename = db.Column(db.Text, nullable=True)
    summary_model = db.Column(JSONB, nullable=True)
    salary_xlsx = db.Column(BYTEA, nullable=True)
    salary_filename = db.Column(db.Text, nullable=True)
    salary_model = db.Column(JSONB, nullable=True)
    # Why a report is missing from the release (e.g. no salary template for the month).
    salary_error = db.Column(db.Text, nullable=True)

    released_by_user_id = db.Column(UUID(as_uuid=True), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    released_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    withdrawn_at = db.Column(db.DateTime(timezone=True), nullable=True)
    withdrawn_by_user_id = db.Column(UUID(as_uuid=True), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)

    __table_args__ = (
        UniqueConstraint('site_id', 'processing_month', 'version', name='uq_payroll_releases_site_month_version'),
        Index('ix_payroll_releases_business_month', 'business_id', 'processing_month'),
    )


class PayrollNote(db.Model):
    __tablename__ = 'payroll_notes'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    site_id = db.Column(UUID(as_uuid=True), db.ForeignKey('sites.id', ondelete='CASCADE'), nullable=False)
    processing_month = db.Column(db.Date, nullable=False)
    employee_id = db.Column(UUID(as_uuid=True), db.ForeignKey('employees.id', ondelete='SET NULL'), nullable=True)
    author_user_id = db.Column(UUID(as_uuid=True), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    __table_args__ = (
        Index('ix_payroll_notes_business_month', 'business_id', 'processing_month'),
        Index('ix_payroll_notes_site_month', 'site_id', 'processing_month'),
    )


class PayrollMessage(db.Model):
    __tablename__ = 'payroll_messages'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    site_id = db.Column(UUID(as_uuid=True), db.ForeignKey('sites.id', ondelete='CASCADE'), nullable=False)
    processing_month = db.Column(db.Date, nullable=False)
    release_id = db.Column(UUID(as_uuid=True), db.ForeignKey('payroll_releases.id', ondelete='SET NULL'), nullable=True)
    contractor_id = db.Column(UUID(as_uuid=True), db.ForeignKey('contractors.id', ondelete='SET NULL'), nullable=True)
    direction = db.Column(db.Text, nullable=False, default='OUT')  # OUT | IN
    channel = db.Column(db.Text, nullable=False)  # WHATSAPP | EMAIL
    # Phone number or comma-separated emails, as sent (or as received from).
    counterpart = db.Column(db.Text, nullable=False)
    body = db.Column(db.Text, nullable=True)
    attachments = db.Column(JSONB, nullable=False, default=list, server_default='[]')
    status = db.Column(db.Text, nullable=False)  # SENT | FAILED | RECEIVED
    error = db.Column(db.Text, nullable=True)
    sent_by_user_id = db.Column(UUID(as_uuid=True), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    # A reply: the listener's message id (dedup) and the sent message it answers.
    external_id = db.Column(db.Text, nullable=True)
    reply_to_id = db.Column(UUID(as_uuid=True), db.ForeignKey('payroll_messages.id', ondelete='SET NULL'), nullable=True)
    sender_name = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (
        Index('ix_payroll_messages_business_month', 'business_id', 'processing_month'),
        Index('ix_payroll_messages_counterpart', 'business_id', 'counterpart'),
        Index(
            'uq_payroll_messages_business_external', 'business_id', 'external_id',
            unique=True, postgresql_where=db.text('external_id IS NOT NULL'),
        ),
    )


class PayrollFile(db.Model):
    """A file added to the payroll hub's folders (an Excel, a PDF…): either in
    a month's folder (``site_id`` NULL) or in one site's folder of that month."""
    __tablename__ = 'payroll_files'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    processing_month = db.Column(db.Date, nullable=False)
    site_id = db.Column(UUID(as_uuid=True), db.ForeignKey('sites.id', ondelete='CASCADE'), nullable=True)
    file_name = db.Column(db.Text, nullable=False)
    content_type = db.Column(db.Text, nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    data = db.Column(BYTEA, nullable=False)
    uploaded_by_user_id = db.Column(UUID(as_uuid=True), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (
        Index('ix_payroll_files_business_month', 'business_id', 'processing_month'),
    )
