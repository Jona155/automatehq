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
