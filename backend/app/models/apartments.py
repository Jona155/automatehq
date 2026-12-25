"""Apartments the business rents for its employees, and who lives in them.

A stay (``ApartmentResident``) is never rewritten when somebody moves: it is
closed with a move-out date and a new one is opened, so the history of every
apartment and every employee stays readable.
"""
import uuid

from sqlalchemy import CheckConstraint, Index, func, text
from sqlalchemy.dialects.postgresql import UUID

from ..extensions import db
from ..utils import utc_now


class Apartment(db.Model):
    __tablename__ = 'apartments'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    # The short name people use for the apartment ("הרצל 12", "דירה 7").
    name = db.Column(db.Text, nullable=False)
    address = db.Column(db.Text, nullable=True)
    landlord_name = db.Column(db.Text, nullable=True)
    landlord_phone = db.Column(db.Text, nullable=True)
    monthly_rent = db.Column(db.Numeric(10, 2), nullable=True)
    capacity = db.Column(db.SmallInteger, nullable=True)
    # ACTIVE, MAINTENANCE (being repaired, not taking people), CLOSED (no longer rented)
    status = db.Column(db.Text, nullable=False, default='ACTIVE', server_default='ACTIVE')
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    __table_args__ = (
        Index('ix_apartments_business_id', 'business_id'),
        Index('uq_apartments_business_lower_name', 'business_id', func.lower(name), unique=True),
        CheckConstraint("status IN ('ACTIVE', 'MAINTENANCE', 'CLOSED')", name='ck_apartments_status'),
    )


class ApartmentSite(db.Model):
    """A site whose workers the apartment serves. Many-to-many: a site can use
    several apartments and an apartment can serve several sites."""
    __tablename__ = 'apartment_sites'

    apartment_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey('apartments.id', ondelete='CASCADE'), primary_key=True)
    site_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey('sites.id', ondelete='CASCADE'), primary_key=True)

    __table_args__ = (
        Index('ix_apartment_sites_site_id', 'site_id'),
    )


class ApartmentResident(db.Model):
    """One employee's stay in one apartment; current while ``move_out_date`` is
    empty. The move-out day is the first day they no longer live there, so a
    move between apartments uses the same date on both stays."""
    __tablename__ = 'apartment_residents'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    apartment_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey('apartments.id', ondelete='CASCADE'), nullable=False)
    employee_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey('employees.id', ondelete='CASCADE'), nullable=False)
    move_in_date = db.Column(db.Date, nullable=False)
    move_out_date = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    __table_args__ = (
        Index('ix_apartment_residents_apartment', 'apartment_id'),
        Index('ix_apartment_residents_business', 'business_id'),
        Index('ix_apartment_residents_employee', 'employee_id'),
        # An employee lives in one apartment at a time.
        Index('uq_apartment_residents_current', 'employee_id', unique=True,
              postgresql_where=text('move_out_date IS NULL')),
        CheckConstraint('move_out_date IS NULL OR move_out_date >= move_in_date',
                        name='ck_apartment_residents_dates'),
    )


class ApartmentGroup(db.Model):
    """A WhatsApp group about the apartments. A business may have several."""
    __tablename__ = 'apartment_groups'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    chat_id = db.Column(db.Text, nullable=False, unique=True)
    chat_name = db.Column(db.Text, nullable=True)
    # Position in the listener's group feed up to which this group was read.
    cursor = db.Column(db.BigInteger, nullable=False, default=0, server_default='0')
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (Index('ix_apartment_groups_business', 'business_id'),)


ITEM_NEW, ITEM_REVIEW, ITEM_FILED, ITEM_IGNORED = 'NEW', 'REVIEW', 'FILED', 'IGNORED'
EXPENSE, ISSUE, DOCUMENT, UPDATE, OTHER = 'EXPENSE', 'ISSUE', 'DOCUMENT', 'UPDATE', 'OTHER'
CATEGORIES = (EXPENSE, ISSUE, DOCUMENT, UPDATE, OTHER)


class ApartmentItem(db.Model):
    """One message from an apartments group and what was understood from it.

    NEW (stored, not read yet) -> FILED (belongs to an apartment), REVIEW (a
    person has to settle it) or IGNORED (chatter, or deleted by its writer).
    Its file, if any, is the ``DriveFile`` with this ``item_id``."""
    __tablename__ = 'apartment_items'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    chat_id = db.Column(db.Text, nullable=False)
    message_id = db.Column(db.Text, nullable=False)
    sent_at = db.Column(db.DateTime(timezone=True), nullable=False)
    sender_phone = db.Column(db.Text, nullable=True)
    sender_name = db.Column(db.Text, nullable=True)
    # What was written; for a voice note, what was said.
    text = db.Column(db.Text, nullable=True)
    media_type = db.Column(db.Text, nullable=True)
    media_error = db.Column(db.Text, nullable=True)
    quoted_message_id = db.Column(db.Text, nullable=True)
    album_id = db.Column(db.Text, nullable=True)

    state = db.Column(db.Text, nullable=False, default=ITEM_NEW)
    # Why a person has to look at it (REVIEW only), shown as is.
    review_reason = db.Column(db.Text, nullable=True)
    category = db.Column(db.Text, nullable=True)
    apartment_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey('apartments.id', ondelete='SET NULL'), nullable=True)
    # TEXT, QUOTE, ALBUM, MODEL, SITE, SENDER, CONTEXT, or MANUAL when a person chose
    matched_by = db.Column(db.Text, nullable=True)
    summary = db.Column(db.Text, nullable=True)
    amount = db.Column(db.Numeric(10, 2), nullable=True)
    vendor = db.Column(db.Text, nullable=True)
    document_date = db.Column(db.Date, nullable=True)
    # An issue that was taken care of.
    done_at = db.Column(db.DateTime(timezone=True), nullable=True)
    attempts = db.Column(db.SmallInteger, nullable=False, default=0, server_default='0')
    read_by_model = db.Column(db.Boolean, nullable=False, default=False, server_default='false')
    reviewed_by_user_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    __table_args__ = (
        Index('uq_apartment_items_message', 'business_id', 'chat_id', 'message_id', unique=True),
        Index('ix_apartment_items_business_state', 'business_id', 'state', 'sent_at'),
        Index('ix_apartment_items_apartment', 'apartment_id', 'sent_at'),
    )
