import uuid
from sqlalchemy import Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from ..extensions import db
from ..utils import utc_now


# The dedicated site that holds employees who currently belong to no site.
# The employee import creates it on demand; reports treat it as "not a real site".
WITHOUT_SITE_NAME = 'ללא אתר'


class Site(db.Model):
    __tablename__ = 'sites'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    site_name = db.Column(db.Text, nullable=False)
    site_code = db.Column(db.Text, nullable=True)
    responsible_employee_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey('employees.id', ondelete='SET NULL'),
        nullable=True
    )
    field_manager_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey('users.id', ondelete='SET NULL'),
        nullable=True
    )
    # Report-only routing: when a site has no real field_manager_id (e.g. a new
    # site nobody owns yet), the missing-cards report attributes its employees
    # to this manager so somebody chases them. Deliberately NOT a real
    # assignment — it grants no scope anywhere else in the app, and
    # field_manager_id always takes precedence over it.
    report_manager_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey('users.id', ondelete='SET NULL'),
        nullable=True
    )
    hourly_tariff = db.Column(db.Numeric(10, 2), nullable=True)
    # Per-site override for the expected work cards per employee per month.
    # NULL => fall back to the business-level default.
    expected_work_cards_per_month = db.Column(db.SmallInteger, nullable=True)
    contractor_emails = db.Column(JSONB, nullable=True, default=list)
    contractor_phone_number = db.Column(db.Text, nullable=True)
    contractor_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey('contractors.id', ondelete='SET NULL'),
        nullable=True,
    )
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    __table_args__ = (
        Index('ix_sites_business_id', 'business_id'),
        Index('ix_sites_responsible_employee_id', 'responsible_employee_id'),
        Index('ix_sites_field_manager_id', 'field_manager_id'),
        Index('ix_sites_report_manager_id', 'report_manager_id'),
        Index('ix_sites_contractor_id', 'contractor_id'),
        db.UniqueConstraint('business_id', 'site_name', name='uq_sites_business_name'),
    )

    contractor = db.relationship(
        'Contractor',
        back_populates='sites',
        foreign_keys=[contractor_id],
    )


class Employee(db.Model):
    __tablename__ = 'employees'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    site_id = db.Column(UUID(as_uuid=True), db.ForeignKey('sites.id'), nullable=True)
    full_name = db.Column(db.Text, nullable=False)
    passport_id = db.Column(db.Text, nullable=True)
    phone_number = db.Column(db.Text, nullable=True)
    status = db.Column(
        db.Enum(
            'ACTIVE',
            'REPORTED_IN_SPARK',
            'REPORTED_RETURNED_FROM_ESCAPE',
            name='employee_status_enum'
        ),
        nullable=True
    )
    external_employee_id = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    __table_args__ = (
        Index('ix_employees_business_id', 'business_id'),
        Index('ix_employees_site_id', 'site_id'),
        Index('ix_employees_business_passport', 'business_id', 'passport_id', unique=True, postgresql_where='passport_id IS NOT NULL'),
    )
