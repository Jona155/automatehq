"""Drive: the organization's drive for payroll material.

Most of what the drive shows is read live from existing data (work cards,
the site reports). This table only holds files: the ones people add to a
site's or an apartment's month folder (an Excel, a PDF…), and the ones that
arrive in an apartments WhatsApp group.
"""
import uuid

from sqlalchemy import CheckConstraint, Index
from sqlalchemy.dialects.postgresql import BYTEA, UUID

from ..extensions import db
from ..utils import utc_now


class DriveFile(db.Model):
    __tablename__ = 'drive_files'

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = db.Column(UUID(as_uuid=True), db.ForeignKey('businesses.id'), nullable=False)
    site_id = db.Column(UUID(as_uuid=True), db.ForeignKey('sites.id', ondelete='CASCADE'), nullable=True)
    # The apartment folder it is in; empty while a WhatsApp file waits for a person to say which.
    apartment_id = db.Column(UUID(as_uuid=True), db.ForeignKey('apartments.id', ondelete='CASCADE'), nullable=True)
    # The WhatsApp message it arrived with.
    item_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey('apartment_items.id', ondelete='CASCADE'), nullable=True, unique=True)
    processing_month = db.Column(db.Date, nullable=False)
    file_name = db.Column(db.Text, nullable=False)
    content_type = db.Column(db.Text, nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    data = db.Column(BYTEA, nullable=False)
    uploaded_by_user_id = db.Column(UUID(as_uuid=True), db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (
        Index('ix_drive_files_business_site_month', 'business_id', 'site_id', 'processing_month'),
        Index('ix_drive_files_apartment_month', 'apartment_id', 'processing_month'),
        CheckConstraint('num_nonnulls(site_id, apartment_id, item_id) > 0', name='ck_drive_files_owner'),
    )
