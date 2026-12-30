"""Drive: the organization's drive for payroll material.

Most of what the drive shows is read live from existing data (work cards,
the site reports). This table only holds the files people add: to a site's
month folder, or to an employee's month at a site (``employee_id``).
"""
import uuid

from sqlalchemy import Index
from sqlalchemy.dialects.postgresql import BYTEA, UUID

from ..extensions import db
from ..utils import utc_now


class DriveFile(db.Model):
    __tablename__ = 'drive_files'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    site_id = db.Column(UUID(as_uuid=True), db.ForeignKey('sites.id', ondelete='CASCADE'), nullable=False)
    # Set when the file is about one employee; it still belongs to the site above.
    employee_id = db.Column(UUID(as_uuid=True), db.ForeignKey('employees.id', ondelete='SET NULL'), nullable=True)
    processing_month = db.Column(db.Date, nullable=False)
    # DOCUMENT, or WORK_CARD: a card kept for reference only — never extracted,
    # reviewed or counted in a report (those live in ``work_cards``).
    kind = db.Column(db.Text, nullable=False, default='DOCUMENT', server_default='DOCUMENT')
    file_name = db.Column(db.Text, nullable=False)
    content_type = db.Column(db.Text, nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    data = db.Column(BYTEA, nullable=False)
    uploaded_by_user_id = db.Column(UUID(as_uuid=True), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (
        Index('ix_drive_files_business_site_month', 'business_id', 'site_id', 'processing_month'),
        Index('ix_drive_files_employee_month', 'employee_id', 'processing_month'),
    )
