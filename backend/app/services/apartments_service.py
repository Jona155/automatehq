"""Apartments: details, the sites each one serves, and who lives there.

Dates are calendar days in Israel. Only days up to today are accepted: a stay
describes what happened, not a plan. Error messages are shown to the user as is.
"""
import os
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import String, cast, distinct, func
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.apartments import (
    Apartment, ApartmentItem, ApartmentResident, ApartmentSite, EXPENSE, ISSUE, ITEM_FILED,
)
from ..models.sites import Employee, Site

_LOCAL_TZ = ZoneInfo('Asia/Jerusalem')

STATUSES = ('ACTIVE', 'MAINTENANCE', 'CLOSED')
TEXT_FIELDS = ('address', 'landlord_name', 'landlord_phone', 'notes')
MAX_TEXT = 2000
MAX_CAPACITY = 500
MAX_AMOUNT = Decimal('99999999.99')


class ApartmentError(Exception):
    def __init__(self, message, status_code=400, data=None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.data = data


def is_enabled():
    return os.environ.get('APARTMENTS_ENABLED', 'false').strip().lower() in ('1', 'true', 'yes', 'on')


def today():
    return datetime.now(_LOCAL_TZ).date()


# ----- reading -----

def list_apartments(business_id):
    apartments = Apartment.query.filter_by(business_id=business_id).order_by(func.lower(Apartment.name)).all()
    return _to_dicts(business_id, apartments)


def get_apartment(business_id, apartment_id):
    """One apartment with its past residents too."""
    apartment = _apartment(business_id, apartment_id)
    data = _to_dicts(business_id, [apartment])[0]
    past = _stays(business_id, ApartmentResident.apartment_id == apartment.id,
                  ApartmentResident.move_out_date.isnot(None))
    past.sort(key=lambda row: (row[0].move_out_date, row[0].move_in_date), reverse=True)
    data['past_residents'] = [_stay_dict(*row) for row in past]
    return data


def _apartment(business_id, apartment_id, lock=False):
    query = Apartment.query.filter_by(business_id=business_id, id=apartment_id)
    apartment = (query.with_for_update() if lock else query).first()
    if apartment is None:
        raise ApartmentError('הדירה לא נמצאה', 404)
    return apartment


def _stays(business_id, *filters):
    return (
        db.session.query(ApartmentResident, Employee, Site.site_name)
        .join(Employee, Employee.id == ApartmentResident.employee_id)
        .outerjoin(Site, Site.id == Employee.site_id)
        .filter(ApartmentResident.business_id == business_id, *filters)
        .order_by(func.lower(Employee.full_name))
        .all()
    )


def _stay_dict(stay, employee, site_name):
    return {
        'id': str(stay.id),
        'employee_id': str(employee.id),
        'full_name': employee.full_name,
        'phone_number': employee.phone_number,
        'site_id': str(employee.site_id) if employee.site_id else None,
        'site_name': site_name,
        # A worker who left the company may still be listed as living here.
        'employee_is_active': bool(employee.is_active),
        'move_in_date': stay.move_in_date.isoformat(),
        'move_out_date': stay.move_out_date.isoformat() if stay.move_out_date else None,
    }


def _to_dicts(business_id, apartments):
    ids = [apartment.id for apartment in apartments]
    residents, sites, open_issues, spent = defaultdict(list), defaultdict(list), {}, {}
    if ids:
        for row in _stays(business_id, ApartmentResident.apartment_id.in_(ids),
                          ApartmentResident.move_out_date.is_(None)):
            residents[row[0].apartment_id].append(_stay_dict(*row))
        links = (
            db.session.query(ApartmentSite.apartment_id, Site)
            .join(Site, Site.id == ApartmentSite.site_id)
            .filter(ApartmentSite.apartment_id.in_(ids), Site.business_id == business_id)
            .order_by(func.lower(Site.site_name))
        )
        for apartment_id, site in links:
            sites[apartment_id].append(
                {'id': str(site.id), 'site_name': site.site_name, 'is_active': bool(site.is_active)})
        filed = ApartmentItem.query.filter(ApartmentItem.apartment_id.in_(ids), ApartmentItem.state == ITEM_FILED)
        open_issues = dict(
            filed.filter(ApartmentItem.category == ISSUE, ApartmentItem.done_at.is_(None))
            .with_entities(ApartmentItem.apartment_id, func.count(distinct(one_issue()))).group_by(ApartmentItem.apartment_id).all())
        spent = dict(
            filed.filter(ApartmentItem.category == EXPENSE, expense_day() >= today().replace(day=1))
            .with_entities(ApartmentItem.apartment_id, func.sum(ApartmentItem.amount))
            .group_by(ApartmentItem.apartment_id).all())
    return [{
        'id': str(a.id),
        'name': a.name,
        'address': a.address,
        'landlord_name': a.landlord_name,
        'landlord_phone': a.landlord_phone,
        'monthly_rent': float(a.monthly_rent) if a.monthly_rent is not None else None,
        'capacity': a.capacity,
        'status': a.status,
        'notes': a.notes,
        'sites': sites[a.id],
        'residents': residents[a.id],
        'open_issues': open_issues.get(a.id, 0),
        'month_expenses': float(spent.get(a.id) or 0),
    } for a in apartments]


# ----- the apartment itself -----

def create_apartment(business_id, payload):
    values = _clean(payload, creating=True)
    sites = _sites(business_id, payload.get('site_ids') or [])
    apartment = Apartment(business_id=business_id, **values)
    db.session.add(apartment)
    _flush_unique_name()
    _set_sites(apartment, sites)
    db.session.commit()
    return get_apartment(business_id, apartment.id)


def update_apartment(business_id, apartment_id, payload):
    values = _clean(payload)
    apartment = _apartment(business_id, apartment_id, lock=True)
    if values.get('status') == 'CLOSED' and apartment.status != 'CLOSED':
        if ApartmentResident.query.filter_by(apartment_id=apartment.id, move_out_date=None).first():
            raise ApartmentError('יש להוציא את כל הדיירים לפני סגירת הדירה', 409)
    for key, value in values.items():
        setattr(apartment, key, value)
    _flush_unique_name()
    if 'site_ids' in payload:
        _set_sites(apartment, _sites(business_id, payload['site_ids'] or []))
    db.session.commit()
    return get_apartment(business_id, apartment.id)


def _flush_unique_name():
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise ApartmentError('כבר קיימת דירה בשם הזה', 409) from exc


def _clean(payload, creating=False):
    values = {}
    if creating or 'name' in payload:
        name = payload.get('name')
        if not isinstance(name, str) or not name.strip():
            raise ApartmentError('שם הדירה הוא שדה חובה')
        if len(name.strip()) > 200:
            raise ApartmentError('שם הדירה ארוך מדי')
        values['name'] = name.strip()
    for field in TEXT_FIELDS:
        if field in payload:
            value = payload[field]
            if value is not None and not isinstance(value, str):
                raise ApartmentError('ערך לא תקין')
            value = (value or '').strip()
            if len(value) > MAX_TEXT:
                raise ApartmentError('הטקסט ארוך מדי')
            values[field] = value or None
    if 'monthly_rent' in payload:
        values['monthly_rent'] = clean_amount(payload['monthly_rent'])
    if 'capacity' in payload:
        capacity = payload['capacity']
        if capacity is not None and (
                isinstance(capacity, bool) or not isinstance(capacity, int) or not 1 <= capacity <= MAX_CAPACITY):
            raise ApartmentError(f'מספר המיטות חייב להיות מספר שלם בין 1 ל-{MAX_CAPACITY}')
        values['capacity'] = capacity
    if 'status' in payload:
        if payload['status'] not in STATUSES:
            raise ApartmentError('סטטוס לא תקין')
        values['status'] = payload['status']
    return values


def one_issue():
    """SQL: photos sent together report one issue, not one each."""
    return func.coalesce(ApartmentItem.album_id, cast(ApartmentItem.id, String))


def expense_day():
    """SQL: the date on the bill, else the day it was sent (in Israel)."""
    return func.coalesce(
        ApartmentItem.document_date, func.date(func.timezone('Asia/Jerusalem', ApartmentItem.sent_at)))


def clean_amount(raw):
    """A sum in shekels as a Decimal, or None when empty."""
    if raw is None:
        return None
    try:
        if isinstance(raw, bool):
            raise ValueError
        amount = Decimal(str(raw))
        if not amount.is_finite() or not 0 <= amount <= MAX_AMOUNT:
            raise ValueError
    except (InvalidOperation, ValueError) as exc:
        raise ApartmentError('הסכום חייב להיות מספר חיובי') from exc
    return amount.quantize(Decimal('0.01'))


def _uuids(raw, message):
    if not isinstance(raw, list):
        raise ApartmentError(message)
    try:
        return list(dict.fromkeys(UUID(str(item)) for item in raw))
    except ValueError as exc:
        raise ApartmentError(message) from exc


def _sites(business_id, raw_ids):
    ids = _uuids(raw_ids, 'רשימת האתרים לא תקינה')
    sites = Site.query.filter(Site.business_id == business_id, Site.id.in_(ids)).all() if ids else []
    if len(sites) != len(ids):
        raise ApartmentError('אחד האתרים לא נמצא')
    return sites


def _set_sites(apartment, sites):
    ApartmentSite.query.filter_by(apartment_id=apartment.id).delete(synchronize_session=False)
    db.session.add_all([ApartmentSite(apartment_id=apartment.id, site_id=site.id) for site in sites])


# ----- residents -----

def add_residents(business_id, apartment_id, payload):
    """Move employees in. Whoever currently lives in another apartment is moved
    only with ``confirm_move``; otherwise the answer lists them (409)."""
    apartment = _apartment(business_id, apartment_id, lock=True)
    if apartment.status != 'ACTIVE':
        raise ApartmentError('אפשר לשכן עובדים רק בדירה פעילה', 409)
    move_in = _day(payload.get('move_in_date'))
    ids = _uuids(payload.get('employee_ids'), 'רשימת העובדים לא תקינה')
    if not ids:
        raise ApartmentError('לא נבחרו עובדים')
    # Locked in a fixed order so two people assigning the same workers wait for each other.
    employees = (
        Employee.query.filter(Employee.business_id == business_id, Employee.id.in_(ids))
        .order_by(Employee.id).with_for_update().all()
    )
    if len(employees) != len(ids):
        raise ApartmentError('אחד העובדים לא נמצא')
    inactive = [e.full_name for e in employees if not e.is_active]
    if inactive:
        raise ApartmentError(f'עובד לא פעיל: {", ".join(inactive)}')

    names = {e.id: e.full_name for e in employees}
    current, conflicts = {}, []
    history = ApartmentResident.query.filter(
        ApartmentResident.business_id == business_id, ApartmentResident.employee_id.in_(ids)).all()
    for stay in history:
        if stay.move_out_date is None:
            current[stay.employee_id] = stay
    apartment_names = dict(
        db.session.query(Apartment.id, Apartment.name)
        .filter(Apartment.id.in_({stay.apartment_id for stay in current.values()})).all()
    ) if current else {}
    for employee_id, stay in current.items():
        if stay.apartment_id != apartment.id:
            conflicts.append({
                'employee_id': str(employee_id),
                'full_name': names[employee_id],
                'apartment_id': str(stay.apartment_id),
                'apartment_name': apartment_names.get(stay.apartment_id),
            })
    if conflicts and payload.get('confirm_move') is not True:
        raise ApartmentError('חלק מהעובדים כבר גרים בדירה אחרת', 409, {'conflicts': conflicts})

    moving = [e.id for e in employees
              if not (e.id in current and current[e.id].apartment_id == apartment.id)]
    for stay in history:
        if stay.employee_id not in moving:
            continue
        # The new stay starts after everything recorded so far for the employee.
        latest = stay.move_out_date or stay.move_in_date
        if move_in < latest:
            raise ApartmentError(
                f'תאריך הכניסה של {names[stay.employee_id]} מוקדם ממגורים קודמים שלו ({latest:%d/%m/%Y})')
    for employee_id in moving:
        if employee_id in current:
            current[employee_id].move_out_date = move_in
    # Close the old stays before opening new ones: one open stay per employee.
    db.session.flush()
    db.session.add_all([
        ApartmentResident(business_id=business_id, apartment_id=apartment.id,
                          employee_id=employee_id, move_in_date=move_in)
        for employee_id in moving
    ])
    db.session.commit()
    return get_apartment(business_id, apartment.id)


def move_out(business_id, apartment_id, resident_id, payload):
    stay = _stay(business_id, apartment_id, resident_id)
    if stay.move_out_date is not None:
        raise ApartmentError('העובד כבר יצא מהדירה', 409)
    day = _day(payload.get('move_out_date'))
    if day < stay.move_in_date:
        raise ApartmentError(f'תאריך היציאה מוקדם מתאריך הכניסה ({stay.move_in_date:%d/%m/%Y})')
    stay.move_out_date = day
    db.session.commit()
    return get_apartment(business_id, apartment_id)


def delete_stay(business_id, apartment_id, resident_id):
    """Remove a stay recorded by mistake, as if it never happened."""
    db.session.delete(_stay(business_id, apartment_id, resident_id))
    db.session.commit()
    return get_apartment(business_id, apartment_id)


def _stay(business_id, apartment_id, resident_id):
    stay = ApartmentResident.query.filter_by(
        business_id=business_id, apartment_id=apartment_id, id=resident_id).with_for_update().first()
    if stay is None:
        raise ApartmentError('הרישום לא נמצא', 404)
    return stay


def _day(raw):
    try:
        day = date.fromisoformat(raw)
    except (TypeError, ValueError) as exc:
        raise ApartmentError('תאריך לא תקין') from exc
    if day > today():
        raise ApartmentError('אי אפשר לבחור תאריך עתידי')
    return day
