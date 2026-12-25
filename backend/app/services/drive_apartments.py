"""The drive by apartment: apartment › months › receipts, photos, documents.

Next to "by site" and "by employee" in ``drive_service``. The files arrive by
themselves from the apartments WhatsApp groups, once a message is filed (see
``apartment_intake``), or are added by hand like in a site's folder. The month
is the one the bill is dated. Each month also has a live expenses sheet.
"""
from collections import defaultdict
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import func
from sqlalchemy.orm import defer

from ..extensions import db
from ..models.apartments import Apartment, ApartmentItem, DOCUMENT, EXPENSE, ISSUE, ITEM_FILED, UPDATE
from ..models.drive import DriveFile
from .apartment_intake.items import local_day
from .apartments_service import expense_day
from .drive_service import (
    DriveError, _file_dict, _require_edit, _user_names, _zip_label, _ZipWriter, FULL, make_file, month_key,
)

# Subfolders, in the order they are shown.
FOLDERS = ((EXPENSE, 'קבלות וחשבוניות'), (ISSUE, 'תקלות'), (DOCUMENT, 'מסמכים'), (UPDATE, 'עדכונים'))
ADDED_BY_HAND = 'קבצים שנוספו ידנית'
EXPENSES_TITLE = 'הוצאות'


def _require(scope):
    if not scope.apartments:
        raise DriveError('Not found', 404)


def _apartment(business_id, apartment_id, scope):
    _require(scope)
    apartment = Apartment.query.filter_by(id=apartment_id, business_id=business_id).first()
    if apartment is None:
        raise DriveError('הדירה לא נמצאה', 404)
    return apartment


def _ref(apartment):
    return {'id': str(apartment.id), 'name': apartment.name, 'address': apartment.address}


def _stats(business_id, apartment_id=None):
    """{apartment_id: {month: {'files', 'expenses'}}} for months with material."""
    files = db.session.query(DriveFile.apartment_id, DriveFile.processing_month, func.count(DriveFile.id)).filter(
        DriveFile.business_id == business_id, DriveFile.apartment_id.isnot(None))
    month = func.date_trunc('month', expense_day())
    expenses = db.session.query(ApartmentItem.apartment_id, month, func.sum(ApartmentItem.amount)).filter(
        ApartmentItem.business_id == business_id, ApartmentItem.state == ITEM_FILED,
        ApartmentItem.category == EXPENSE)
    if apartment_id is not None:
        files = files.filter(DriveFile.apartment_id == apartment_id)
        expenses = expenses.filter(ApartmentItem.apartment_id == apartment_id)
    stats = defaultdict(lambda: defaultdict(lambda: {'files': 0, 'expenses': 0.0}))
    for aid, file_month, count in files.group_by(DriveFile.apartment_id, DriveFile.processing_month).all():
        stats[aid][file_month]['files'] = count
    for aid, expense_month, total in expenses.group_by(ApartmentItem.apartment_id, month).all():
        stats[aid][expense_month.date()]['expenses'] = float(total or 0)
    return stats


def list_apartments(business_id, scope=FULL):
    """Every open apartment, plus closed ones that still hold material."""
    _require(scope)
    stats = _stats(business_id)
    result = []
    for apartment in Apartment.query.filter_by(business_id=business_id).order_by(Apartment.name).all():
        months = stats.get(apartment.id, {})
        if apartment.status == 'CLOSED' and not months:
            continue
        result.append({
            **_ref(apartment),
            'is_active': apartment.status != 'CLOSED',
            'month_count': len(months),
            'file_count': sum(m['files'] for m in months.values()),
            'last_month': month_key(max(months)) if months else None,
        })
    return result


def apartment_months(business_id, apartment_id, scope=FULL):
    apartment = _apartment(business_id, apartment_id, scope)
    months = _stats(business_id, apartment.id).get(apartment.id, {})
    return {
        'apartment': _ref(apartment),
        'months': [{'month': month_key(m), **counts} for m, counts in sorted(months.items(), reverse=True)],
    }


def _month_files(business_id, apartment_id, month):
    return (
        db.session.query(DriveFile, ApartmentItem)
        .outerjoin(ApartmentItem, ApartmentItem.id == DriveFile.item_id)
        .filter(DriveFile.business_id == business_id, DriveFile.apartment_id == apartment_id,
                DriveFile.processing_month == month)
        .order_by(func.coalesce(ApartmentItem.sent_at, DriveFile.created_at))
    )


def _month_expenses(business_id, month, apartment_id=None):
    query = (
        db.session.query(ApartmentItem, Apartment.name, DriveFile.file_name)
        .join(Apartment, Apartment.id == ApartmentItem.apartment_id)
        .outerjoin(DriveFile, DriveFile.item_id == ApartmentItem.id)
        .filter(ApartmentItem.business_id == business_id, ApartmentItem.state == ITEM_FILED,
                ApartmentItem.category == EXPENSE, func.date_trunc('month', expense_day()) == month)
    )
    if apartment_id is not None:
        query = query.filter(ApartmentItem.apartment_id == apartment_id)
    return query.order_by(Apartment.name, expense_day(), ApartmentItem.sent_at).all()


def apartment_month(business_id, apartment_id, month, current_user, scope=FULL):
    apartment = _apartment(business_id, apartment_id, scope)
    rows = _month_files(business_id, apartment.id, month).options(defer(DriveFile.data)).all()
    names = _user_names([file.uploaded_by_user_id for file, _ in rows])
    by_folder, added = defaultdict(list), []
    for file, item in rows:
        entry = _file_dict(file, names, current_user, scope)
        if item is None:
            added.append(entry)
            continue
        by_folder[item.category].append({
            **entry,
            'uploaded_by': item.sender_name or item.sender_phone,
            'created_at': item.sent_at.isoformat(),
            'summary': item.summary,
            'amount': float(item.amount) if item.amount is not None else None,
        })
    expenses = _month_expenses(business_id, month, apartment.id)
    return {
        'apartment': _ref(apartment),
        'month': month_key(month),
        'expense_count': len(expenses),
        'expense_total': float(sum(item.amount or 0 for item, *_ in expenses)),
        'folders': [{'category': key, 'title': title, 'files': by_folder[key]}
                    for key, title in FOLDERS if by_folder[key]],
        'files': added,
    }


def add_file(business_id, apartment_id, month, user, file_name, content_type, data, scope=FULL):
    _require_edit(scope)
    apartment = _apartment(business_id, apartment_id, scope)
    return make_file(business_id, month, user, file_name, content_type, data, apartment_id=apartment.id)


def expenses_workbook(business_id, month, scope=FULL, apartment_id=None):
    """(xlsx_bytes, filename): one line per expense, of one apartment or all."""
    _require(scope)
    label = _apartment(business_id, apartment_id, scope).name if apartment_id else 'כל הדירות'
    rows = _month_expenses(business_id, month, apartment_id)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = EXPENSES_TITLE
    sheet.sheet_view.rightToLeft = True
    sheet.append(['דירה', 'תאריך', 'ספק', 'תיאור', 'סכום (₪)', 'נשלח על ידי', 'קובץ'])
    for item, apartment_name, file_name in rows:
        day = item.document_date or local_day(item.sent_at)
        sheet.append([None, day, None, None, item.amount, None, None])
        texts = {1: apartment_name, 3: item.vendor, 4: item.summary, 6: item.sender_name or item.sender_phone, 7: file_name}
        for column, value in texts.items():
            cell = sheet.cell(sheet.max_row, column, value)
            if value:
                cell.data_type = 's'  # written by others: never a formula
        sheet.cell(sheet.max_row, 2).number_format = 'dd/mm/yyyy'
        sheet.cell(sheet.max_row, 5).number_format = '#,##0.00'
    sheet.append(['סה"כ', None, None, None, f'=SUM(E2:E{len(rows) + 1})' if rows else 0])
    sheet.cell(sheet.max_row, 5).number_format = '#,##0.00'
    for row in (1, sheet.max_row):
        for cell in sheet[row]:
            cell.font = Font(bold=True)
    for column, width in zip('ABCDEFG', (24, 12, 24, 32, 12, 20, 48)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = 'A2'
    output = BytesIO()
    workbook.save(output)
    return output.getvalue(), f'{EXPENSES_TITLE} - {_zip_label(label, "apartment")} - {month_key(month)}.xlsx'


def apartment_month_zip(business_id, apartment_id, month, scope=FULL):
    """<apartment>_<month>/<folder>/* and the expenses sheet."""
    apartment = _apartment(business_id, apartment_id, scope)
    root = f'{_zip_label(apartment.name, str(apartment.id))}_{month_key(month)}'
    titles = dict(FOLDERS)
    rows = _month_files(business_id, apartment.id, month).all()
    has_expenses = bool(_month_expenses(business_id, month, apartment.id))
    if not rows and not has_expenses:
        raise DriveError('אין קבצים בתיקייה', 404)
    out = _ZipWriter()
    if has_expenses:
        data, filename = expenses_workbook(business_id, month, scope, apartment.id)
        out.add(f'{root}/{filename}', data)
    for file, item in rows:
        folder = titles.get(item.category, ADDED_BY_HAND) if item else ADDED_BY_HAND
        out.add(f'{root}/{folder}/{file.file_name}', file.data)
    return out.close(), f'{root}.zip'
