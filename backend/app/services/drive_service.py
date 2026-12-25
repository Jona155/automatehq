"""Drive: the organization's drive for payroll material.

Everything is read live — work cards as they are now, the site reports built
exactly like the downloads — and organised by site or by employee (and by
apartment, in ``drive_apartments``):

  by site:      site › months with material › reports, work cards (by employee), files
  by employee:  employee › months with cards › the employee's work cards (any site)

A month folder exists only when something is in it: a work card filed under
the site (or assigned to the employee), or a file added to the site's month.
"""
import logging
import os
import zipfile
from datetime import datetime
from io import BytesIO

from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload, load_only

from ..extensions import db
from ..models.sites import Employee, Site
from ..models.users import User
from ..models.drive import DriveFile
from ..models.work_cards import WorkCard, WorkCardFile
from ..utils import utc_now
from .sites.report_adjustments_service import REPORT_LOAD_OPTIONS, load_report_site_data
from .sites.report_export import _safe_label, build_salary_workbook, build_summary_workbook
from .sites.report_model import REPORT_SALARY, REPORT_SUMMARY, REPORT_TYPES

logger = logging.getLogger(__name__)

XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
REPORT_TITLES = {REPORT_SUMMARY: 'סיכום חודשי', REPORT_SALARY: 'דוח שכר'}
# Cards the drive never shows: rejected ones, and PDF parents being split into cards.
HIDDEN_CARD_STATUSES = ('REJECTED', 'SPLITTING')
EMPLOYEE_LIST_LIMIT = 200
FILE_MAX_BYTES = 20 * 1024 * 1024
FILE_EXTENSIONS = {'xlsx', 'xls', 'xlsm', 'csv', 'pdf', 'doc', 'docx', 'txt', 'png', 'jpg', 'jpeg', 'zip'}


def is_enabled():
    return os.environ.get('DRIVE_ENABLED', 'false').strip().lower() in ('1', 'true', 'yes', 'on')


class Scope:
    """What a user may see in the drive: ``site_ids`` None means every site of
    the business; ``reports`` False hides the Summary/Salary reports;
    ``can_edit`` False makes the drive view-only (no uploads or deletes);
    ``apartments`` True shows the apartment folders."""

    def __init__(self, site_ids=None, reports=True, can_edit=True, apartments=False):
        self.site_ids = None if site_ids is None else set(site_ids)
        self.reports = reports
        self.can_edit = can_edit
        self.apartments = apartments

    def allows(self, site_id):
        return self.site_ids is None or site_id in self.site_ids

    def card_filter(self):
        return [] if self.site_ids is None else [WorkCard.site_id.in_(list(self.site_ids))]


FULL = Scope()


class DriveError(Exception):
    """A request the drive refuses, with a message fit for the user."""

    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def parse_month(raw):
    """'YYYY-MM' or 'YYYY-MM-DD' -> first of that month."""
    for fmt in ('%Y-%m', '%Y-%m-%d'):
        try:
            return datetime.strptime(raw or '', fmt).date().replace(day=1)
        except ValueError:
            continue
    raise DriveError('Invalid month. Use YYYY-MM')


def month_key(month):
    return month.strftime('%Y-%m')


def _iso(value):
    return value.isoformat() if value else None


def _user_names(user_ids):
    ids = [uid for uid in set(user_ids) if uid]
    if not ids:
        return {}
    return {user.id: user.full_name for user in User.query.filter(User.id.in_(ids)).all()}


def _visible_cards(business_id, scope=FULL):
    """Work cards that have a file, are not hidden and are in ``scope``, as a query over (WorkCard)."""
    return (
        db.session.query(WorkCard)
        .join(WorkCardFile, WorkCardFile.work_card_id == WorkCard.id)
        .filter(
            WorkCard.business_id == business_id, WorkCard.review_status.notin_(HIDDEN_CARD_STATUSES),
            *scope.card_filter(),
        )
    )


def _site_or_404(business_id, site_id, scope=FULL):
    site = Site.query.filter_by(id=site_id, business_id=business_id).first()
    if site is None or not scope.allows(site.id):
        raise DriveError('Site not found', 404)
    return site


def _employee_or_404(business_id, employee_id, scope=FULL):
    """The employee; a user limited to some sites sees only employees with cards there."""
    employee = Employee.query.filter_by(id=employee_id, business_id=business_id).first()
    if employee is not None and scope.site_ids is not None:
        if not _visible_cards(business_id, scope).filter(WorkCard.employee_id == employee.id).first():
            employee = None
    if employee is None:
        raise DriveError('Employee not found', 404)
    return employee


# --- top level: sites / employees --------------------------------------------------

def _site_month_stats(business_id, site_id=None, scope=FULL):
    """{site_id: {month: {'cards', 'employees', 'files'}}} for months with material."""
    cards = (
        _visible_cards(business_id, scope)
        .with_entities(
            WorkCard.site_id, WorkCard.processing_month,
            func.count(WorkCard.id), func.count(func.distinct(WorkCard.employee_id)),
        )
        .filter(WorkCard.site_id.isnot(None))
    )
    files = (
        db.session.query(DriveFile.site_id, DriveFile.processing_month, func.count(DriveFile.id))
        .filter(DriveFile.business_id == business_id, DriveFile.site_id.isnot(None))
    )
    if site_id is not None:
        cards = cards.filter(WorkCard.site_id == site_id)
        files = files.filter(DriveFile.site_id == site_id)
    if scope.site_ids is not None:
        files = files.filter(DriveFile.site_id.in_(list(scope.site_ids)))
    stats = {}
    for sid, month, card_count, employee_count in cards.group_by(WorkCard.site_id, WorkCard.processing_month).all():
        stats.setdefault(sid, {})[month] = {'cards': card_count, 'employees': employee_count, 'files': 0}
    for sid, month, file_count in files.group_by(DriveFile.site_id, DriveFile.processing_month).all():
        entry = stats.setdefault(sid, {}).setdefault(month, {'cards': 0, 'employees': 0, 'files': 0})
        entry['files'] = file_count
    return stats


def list_sites(business_id, scope=FULL):
    """Every active site in scope, plus inactive ones that still hold material."""
    stats = _site_month_stats(business_id, scope=scope)
    sites = (
        Site.query.options(joinedload(Site.contractor))
        .filter(Site.business_id == business_id)
        .order_by(Site.site_name)
        .all()
    )
    result = []
    for site in sites:
        if not scope.allows(site.id):
            continue
        months = stats.get(site.id, {})
        if not site.is_active and not months:
            continue
        result.append({
            'id': str(site.id),
            'name': site.site_name,
            'code': site.site_code,
            'is_active': bool(site.is_active),
            'contractor_name': site.contractor.name if site.contractor else None,
            'month_count': len(months),
            'card_count': sum(m['cards'] for m in months.values()),
            'file_count': sum(m['files'] for m in months.values()),
            'last_month': month_key(max(months)) if months else None,
        })
    return result


def list_employees(business_id, query=None, limit=EMPLOYEE_LIST_LIMIT, scope=FULL):
    """Employees with at least one work card in the drive, matching ``query``
    (name or passport). Returns (employees, total_matching)."""
    stats = (
        _visible_cards(business_id, scope)
        .with_entities(
            WorkCard.employee_id.label('employee_id'),
            func.count(func.distinct(WorkCard.processing_month)).label('months'),
            func.count(WorkCard.id).label('cards'),
            func.max(WorkCard.processing_month).label('last_month'),
        )
        .filter(WorkCard.employee_id.isnot(None))
        .group_by(WorkCard.employee_id)
        .subquery()
    )
    rows = (
        db.session.query(Employee, stats.c.months, stats.c.cards, stats.c.last_month)
        .join(stats, stats.c.employee_id == Employee.id)
        .filter(Employee.business_id == business_id)
    )
    text = (query or '').strip()
    if text:
        like = f'%{text}%'
        rows = rows.filter(or_(Employee.full_name.ilike(like), Employee.passport_id.ilike(like)))
    total = rows.count()
    found = rows.order_by(Employee.full_name).limit(limit).all()
    site_ids = {emp.site_id for emp, *_ in found if emp.site_id}
    site_names = {
        s.id: s.site_name for s in Site.query.filter(Site.id.in_(site_ids)).all()
    } if site_ids else {}
    return [
        {
            'id': str(emp.id),
            'full_name': emp.full_name,
            'passport_id': emp.passport_id,
            'is_active': bool(emp.is_active),
            'site_name': site_names.get(emp.site_id),
            'month_count': months,
            'card_count': cards,
            'last_month': month_key(last) if last else None,
        }
        for emp, months, cards, last in found
    ], total


# --- site folders ---------------------------------------------------------------------

def site_months(business_id, site_id, scope=FULL):
    site = _site_or_404(business_id, site_id, scope)
    months = _site_month_stats(business_id, site.id, scope).get(site.id, {})
    return {
        'site': {'id': str(site.id), 'name': site.site_name},
        'months': [
            {'month': month_key(month), **counts}
            for month, counts in sorted(months.items(), reverse=True)
        ],
    }


def _card_dict(card, file, site_names=None):
    return {
        'id': str(card.id),
        'file_name': file.file_name or card.original_filename,
        'content_type': file.content_type,
        'size_bytes': file.file_size_bytes,
        'review_status': card.review_status,
        'created_at': _iso(card.created_at),
        'notes': card.notes,
        'site_id': str(card.site_id) if card.site_id else None,
        'site_name': (site_names or {}).get(card.site_id),
    }


def _cards_with_files(business_id, *filters, scope=FULL):
    return (
        db.session.query(WorkCard, WorkCardFile)
        .join(WorkCardFile, WorkCardFile.work_card_id == WorkCard.id)
        .options(
            load_only(
                WorkCard.id, WorkCard.site_id, WorkCard.employee_id, WorkCard.review_status,
                WorkCard.created_at, WorkCard.original_filename, WorkCard.notes, WorkCard.processing_month,
            ),
            load_only(
                WorkCardFile.id, WorkCardFile.work_card_id, WorkCardFile.content_type,
                WorkCardFile.file_name, WorkCardFile.file_size_bytes,
            ),
        )
        .filter(
            WorkCard.business_id == business_id, WorkCard.review_status.notin_(HIDDEN_CARD_STATUSES),
            *filters, *scope.card_filter(),
        )
        .order_by(WorkCard.created_at)
    )


def site_month(business_id, site_id, month, current_user, scope=FULL):
    """A site's month folder: the reports (if the user may see them), the work
    cards by employee and the files."""
    site = _site_or_404(business_id, site_id, scope)
    rows = _cards_with_files(business_id, WorkCard.site_id == site.id, WorkCard.processing_month == month).all()
    employee_ids = {card.employee_id for card, _ in rows if card.employee_id}
    employees = {
        e.id: e for e in Employee.query.filter(Employee.id.in_(employee_ids)).all()
    } if employee_ids else {}
    groups = {}
    for card, file in rows:
        key = str(card.employee_id) if card.employee_id else 'unassigned'
        employee = employees.get(card.employee_id)
        group = groups.setdefault(key, {
            'employee_id': str(card.employee_id) if card.employee_id else None,
            'full_name': employee.full_name if employee else None,
            'passport_id': employee.passport_id if employee else None,
            'cards': [],
        })
        group['cards'].append(_card_dict(card, file))
    return {
        'site': {'id': str(site.id), 'name': site.site_name},
        'month': month_key(month),
        'reports': [{'type': t, 'title': REPORT_TITLES[t]} for t in REPORT_TYPES] if scope.reports else [],
        'employees': sorted(groups.values(), key=lambda g: (g['employee_id'] is None, g['full_name'] or '')),
        'files': list_files(business_id, site.id, month, current_user, scope),
    }


# --- employee folders ---------------------------------------------------------------

def employee_months(business_id, employee_id, scope=FULL):
    employee = _employee_or_404(business_id, employee_id, scope)
    rows = (
        _visible_cards(business_id, scope)
        .with_entities(WorkCard.processing_month, WorkCard.site_id, func.count(WorkCard.id))
        .filter(WorkCard.employee_id == employee.id)
        .group_by(WorkCard.processing_month, WorkCard.site_id)
        .all()
    )
    site_ids = {sid for _, sid, _ in rows if sid}
    site_names = {s.id: s.site_name for s in Site.query.filter(Site.id.in_(site_ids)).all()} if site_ids else {}
    months = {}
    for month, sid, count in rows:
        entry = months.setdefault(month, {'cards': 0, 'sites': []})
        entry['cards'] += count
        if sid and site_names.get(sid) not in entry['sites']:
            entry['sites'].append(site_names.get(sid))
    return {
        'employee': {'id': str(employee.id), 'full_name': employee.full_name, 'passport_id': employee.passport_id},
        'months': [
            {'month': month_key(month), 'cards': info['cards'], 'sites': sorted(s for s in info['sites'] if s)}
            for month, info in sorted(months.items(), reverse=True)
        ],
    }


def employee_month(business_id, employee_id, month, scope=FULL):
    employee = _employee_or_404(business_id, employee_id, scope)
    rows = _cards_with_files(
        business_id, WorkCard.employee_id == employee.id, WorkCard.processing_month == month, scope=scope,
    ).all()
    site_ids = {card.site_id for card, _ in rows if card.site_id}
    site_names = {s.id: s.site_name for s in Site.query.filter(Site.id.in_(site_ids)).all()} if site_ids else {}
    return {
        'employee': {'id': str(employee.id), 'full_name': employee.full_name, 'passport_id': employee.passport_id},
        'month': month_key(month),
        'cards': [_card_dict(card, file, site_names) for card, file in rows],
    }


def card_file(business_id, card_id, scope=FULL):
    row = (
        db.session.query(WorkCard, WorkCardFile)
        .join(WorkCardFile, WorkCardFile.work_card_id == WorkCard.id)
        .filter(WorkCard.id == card_id, WorkCard.business_id == business_id)
        .first()
    )
    if row is None or not scope.allows(row[0].site_id) or row[0].review_status in HIDDEN_CARD_STATUSES:
        raise DriveError('Work card not found', 404)
    return row


# --- live reports ---------------------------------------------------------------------

def build_report(business_id, site_id, month, report_type, scope=FULL):
    """(xlsx_bytes, filename) of the site's report for the month, built exactly
    like the report downloads."""
    if report_type not in REPORT_TYPES:
        raise DriveError('Unknown report type', 404)
    site = _site_or_404(business_id, site_id, scope)
    if not scope.reports:
        raise DriveError('אין הרשאה להוריד דוחות', 403)
    options = REPORT_LOAD_OPTIONS[report_type]
    site_data = load_report_site_data(
        [site.id], month.strftime('%Y-%m-%d'), options['approved_only'],
        options['include_inactive'], business_id, report_type,
    )[site.id]
    try:
        if report_type == REPORT_SUMMARY:
            workbook = build_summary_workbook(
                site, site_data['employees'], site_data['matrix'], month, site_data['status_matrix'],
                site_data.get('monthly_totals'), site_data.get('comment_matrix'), site_data.get('other_site_days'),
            )
        else:
            workbook = build_salary_workbook(
                site, site_data['employees'], site_data['matrix'], month,
                site_data['status_matrix'], site_data.get('comment_matrix'),
            )
    except (FileNotFoundError, ValueError) as exc:
        logger.warning('Drive could not build %s report for site %s %s: %s', report_type, site.id, month, exc)
        raise DriveError(f'לא ניתן להפיק את {REPORT_TITLES[report_type]} לחודש זה', 404) from exc
    output = BytesIO()
    workbook.save(output)
    return output.getvalue(), f"{REPORT_TITLES[report_type]} - {site.site_name} - {month_key(month)}.xlsx"


# --- files in a site's month folder ------------------------------------------------

def _file_dict(item, names, current_user, scope=FULL):
    return {
        'id': str(item.id),
        'file_name': item.file_name,
        'content_type': item.content_type,
        'size_bytes': item.size_bytes,
        'uploaded_by': names.get(item.uploaded_by_user_id),
        # A file that came with a WhatsApp message is handled there, not deleted here.
        'can_delete': scope.can_edit and item.item_id is None and (
            item.uploaded_by_user_id == current_user.id or current_user.role == 'ADMIN'),
        'created_at': _iso(item.created_at),
    }


def list_files(business_id, site_id, month, current_user, scope=FULL):
    items = (
        DriveFile.query
        .options(load_only(
            DriveFile.id, DriveFile.file_name, DriveFile.content_type, DriveFile.size_bytes,
            DriveFile.uploaded_by_user_id, DriveFile.created_at, DriveFile.item_id,
        ))
        .filter_by(business_id=business_id, site_id=site_id, processing_month=month)
        .order_by(DriveFile.created_at)
        .all()
    )
    names = _user_names([i.uploaded_by_user_id for i in items])
    return [_file_dict(i, names, current_user, scope) for i in items]


def _require_edit(scope):
    if not scope.can_edit:
        raise DriveError('הרשאת צפייה בלבד: אין אפשרות לשנות את התיקייה', 403)


def add_file(business_id, site_id, month, user, file_name, content_type, data, scope=FULL):
    _require_edit(scope)
    site = _site_or_404(business_id, site_id, scope)
    return make_file(business_id, month, user, file_name, content_type, data, site_id=site.id)


def make_file(business_id, month, user, file_name, content_type, data, **owner):
    """Check and save an uploaded file in a site's or an apartment's folder."""
    name = (file_name or '').strip().replace('/', '_').replace('\\', '_')
    if not name:
        raise DriveError('לקובץ אין שם')
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in FILE_EXTENSIONS:
        raise DriveError(f'סוג קובץ לא נתמך. אפשר להעלות: {", ".join(sorted(FILE_EXTENSIONS))}')
    if not data:
        raise DriveError('הקובץ ריק')
    if len(data) > FILE_MAX_BYTES:
        raise DriveError(f'הקובץ גדול מדי (עד {FILE_MAX_BYTES // (1024 * 1024)}MB)', 413)
    item = DriveFile(
        business_id=business_id, processing_month=month, file_name=name, **owner,
        content_type=content_type or 'application/octet-stream', size_bytes=len(data), data=data,
        uploaded_by_user_id=user.id, created_at=utc_now(),
    )
    db.session.add(item)
    db.session.commit()
    return item


def get_file(business_id, file_id, scope=FULL):
    item = DriveFile.query.filter_by(id=file_id, business_id=business_id).first()
    # A WhatsApp file nobody assigned to an apartment yet is in no folder.
    allowed = item is not None and (
        scope.allows(item.site_id) if item.site_id else scope.apartments and item.apartment_id is not None)
    if not allowed:
        raise DriveError('File not found', 404)
    return item


def delete_file(business_id, file_id, user, scope=FULL):
    _require_edit(scope)
    item = get_file(business_id, file_id, scope)
    if item.item_id is not None:
        raise DriveError('הקובץ הגיע מ-WhatsApp. אפשר לשנות את השיוך שלו במסך הדירות', 409)
    if item.uploaded_by_user_id != user.id and user.role != 'ADMIN':
        raise DriveError('אפשר למחוק רק קבצים שהעלית', 403)
    db.session.delete(item)
    db.session.commit()


# --- ZIP downloads --------------------------------------------------------------------

def _zip_label(value, fallback):
    return _safe_label(value or '') or fallback


class _ZipWriter:
    def __init__(self):
        self.buffer = BytesIO()
        self.zip = zipfile.ZipFile(self.buffer, 'w', zipfile.ZIP_DEFLATED)
        self.used = set()

    def add(self, path, data):
        candidate, index = path, 2
        while candidate in self.used:
            stem, dot, ext = path.rpartition('.')
            candidate = f'{stem}_{index}.{ext}' if dot else f'{path}_{index}'
            index += 1
        self.used.add(candidate)
        self.zip.writestr(candidate, data)

    def close(self):
        self.zip.close()
        self.buffer.seek(0)
        return self.buffer


def _card_entry_name(card, file, prefix):
    original = file.file_name or card.original_filename or str(card.id)
    ext = original.rsplit('.', 1)[-1].lower() if '.' in original else 'bin'
    return f"{prefix}_{card.created_at.strftime('%Y-%m-%d')}_{str(card.id)[:8]}.{ext}"


def site_month_zip(business_id, site_id, month, scope=FULL):
    """<site>_<month>/reports/*.xlsx (when allowed), work_cards/<employee>/*, files/*."""
    site = _site_or_404(business_id, site_id, scope)
    root = f"{_zip_label(site.site_name, str(site.id))}_{month_key(month)}"
    out = _ZipWriter()
    for report_type in (REPORT_TYPES if scope.reports else ()):
        try:
            data, filename = build_report(business_id, site.id, month, report_type, scope)
        except DriveError:
            continue
        out.add(f'{root}/reports/{filename}', data)
    rows = (
        db.session.query(WorkCard, WorkCardFile)
        .join(WorkCardFile, WorkCardFile.work_card_id == WorkCard.id)
        .options(joinedload(WorkCard.employee))
        .filter(
            WorkCard.business_id == business_id, WorkCard.site_id == site.id, WorkCard.processing_month == month,
            WorkCard.review_status.notin_(HIDDEN_CARD_STATUSES),
        )
        .all()
    )
    for card, file in rows:
        employee = card.employee
        folder = (
            _zip_label(f'{employee.full_name}_{employee.passport_id or ""}', str(employee.id)) if employee else 'unassigned'
        )
        out.add(f'{root}/work_cards/{folder}/{_card_entry_name(card, file, folder)}', file.image_bytes)
    for item in DriveFile.query.filter_by(business_id=business_id, site_id=site.id, processing_month=month).all():
        out.add(f'{root}/files/{item.file_name}', item.data)
    return out.close(), f"{root}.zip"


def employee_month_zip(business_id, employee_id, month, scope=FULL):
    """<employee>_<month>/<site>_<date>_<id>.<ext> for each of the month's cards."""
    employee = _employee_or_404(business_id, employee_id, scope)
    root = f"{_zip_label(employee.full_name, str(employee.id))}_{month_key(month)}"
    rows = (
        db.session.query(WorkCard, WorkCardFile)
        .join(WorkCardFile, WorkCardFile.work_card_id == WorkCard.id)
        .options(joinedload(WorkCard.site))
        .filter(
            WorkCard.business_id == business_id, WorkCard.employee_id == employee.id,
            WorkCard.processing_month == month, WorkCard.review_status.notin_(HIDDEN_CARD_STATUSES),
            *scope.card_filter(),
        )
        .all()
    )
    if not rows:
        raise DriveError('אין כרטיסי עבודה בתיקייה', 404)
    out = _ZipWriter()
    for card, file in rows:
        prefix = _zip_label(card.site.site_name, 'site') if card.site else 'no_site'
        out.add(f'{root}/{_card_entry_name(card, file, prefix)}', file.image_bytes)
    return out.close(), f"{root}.zip"
