"""apartments: the apartments, the sites they serve and who lives in them

Additive only: three new tables.

Revision ID: h4d5e6f7a8b9
Revises: g3c4d5e6f7a8
Create Date: 2026-12-25 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = 'h4d5e6f7a8b9'
down_revision = 'g3c4d5e6f7a8'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'apartments',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('business_id', UUID(as_uuid=True), sa.ForeignKey('businesses.id'), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('address', sa.Text(), nullable=True),
        sa.Column('landlord_name', sa.Text(), nullable=True),
        sa.Column('landlord_phone', sa.Text(), nullable=True),
        sa.Column('monthly_rent', sa.Numeric(10, 2), nullable=True),
        sa.Column('capacity', sa.SmallInteger(), nullable=True),
        sa.Column('status', sa.Text(), nullable=False, server_default='ACTIVE'),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('ACTIVE', 'MAINTENANCE', 'CLOSED')", name='ck_apartments_status'),
    )
    op.create_index('ix_apartments_business_id', 'apartments', ['business_id'])
    op.create_index('uq_apartments_business_lower_name', 'apartments',
                    ['business_id', sa.text('lower(name)')], unique=True)

    op.create_table(
        'apartment_sites',
        sa.Column('apartment_id', UUID(as_uuid=True),
                  sa.ForeignKey('apartments.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('site_id', UUID(as_uuid=True),
                  sa.ForeignKey('sites.id', ondelete='CASCADE'), primary_key=True),
    )
    op.create_index('ix_apartment_sites_site_id', 'apartment_sites', ['site_id'])

    op.create_table(
        'apartment_residents',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('business_id', UUID(as_uuid=True), sa.ForeignKey('businesses.id'), nullable=False),
        sa.Column('apartment_id', UUID(as_uuid=True),
                  sa.ForeignKey('apartments.id', ondelete='CASCADE'), nullable=False),
        sa.Column('employee_id', UUID(as_uuid=True),
                  sa.ForeignKey('employees.id', ondelete='CASCADE'), nullable=False),
        sa.Column('move_in_date', sa.Date(), nullable=False),
        sa.Column('move_out_date', sa.Date(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('move_out_date IS NULL OR move_out_date >= move_in_date',
                           name='ck_apartment_residents_dates'),
    )
    op.create_index('ix_apartment_residents_apartment', 'apartment_residents', ['apartment_id'])
    op.create_index('ix_apartment_residents_business', 'apartment_residents', ['business_id'])
    op.create_index('ix_apartment_residents_employee', 'apartment_residents', ['employee_id'])
    op.create_index('uq_apartment_residents_current', 'apartment_residents', ['employee_id'], unique=True,
                    postgresql_where=sa.text('move_out_date IS NULL'))


def downgrade():
    op.drop_table('apartment_residents')
    op.drop_table('apartment_sites')
    op.drop_table('apartments')
