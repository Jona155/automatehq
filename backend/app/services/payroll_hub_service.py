"""Payroll hub: releasing site-month reports to payroll and everything the
accountant does with them (read, download, notes, send to the contractor).

A release freezes both reports of a site-month exactly as the report editor and
the downloads show them at that moment: the workbook bytes and the preview
model read off the same workbook. Nothing in here changes attendance data.
"""
import hashlib
import json
import logging
import os
import zipfile
from datetime import datetime, timedelta, timezone
from io import BytesIO

from sqlalchemy import func
from sqlalchemy.orm import joinedload, load_only

from ..extensions import db
from ..models.audit import AuditEvent
from ..models.contractors import Contractor
from ..models.payroll_hub import PayrollFile, PayrollMessage, PayrollNote, PayrollRelease
from ..models.sites import Employee, Site
from ..models.users import User
from ..models.work_cards import WorkCard, WorkCardFile
from ..utils import normalize_phone, utc_now
from .sites.report_adjustments_service import REPORT_LOAD_OPTIONS, load_report_site_data
from .sites.report_export import _safe_label, build_salary_workbook, build_summary_workbook
from .sites.report_model import REPORT_SALARY, REPORT_SUMMARY, REPORT_TYPES, build_report_model

logger = logging.getLogger(__name__)

XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
REPORT_TITLES = {REPORT_SUMMARY: 'סיכום חודשי', REPORT_SALARY: 'דוח שכר'}
NOTE_MAX_LENGTH = 4000
MESSAGE_MAX_LENGTH = 2000


def is_enabled():
    return os.environ.get('PAYROLL_HUB_ENABLED', 'false').strip().lower() in ('1', 'true', 'yes', 'on')


class HubError(Exception):
    """A request the hub refuses, with a message fit for the user."""

    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def month_label(month):
    return month.strftime('%Y-%m')


def _iso(value):
    return value.isoformat() if value else None


def _user_names(user_ids):
    ids = [uid for uid in set(user_ids) if uid]
    if not ids:
        return {}
    return {user.id: user.full_name for user in User.query.filter(User.id.in_(ids)).all()}


# --- building the reports ------------------------------------------------------

def _report_site_data(site, month, business_id, report_type):
    options = REPORT_LOAD_OPTIONS[report_type]
    return load_report_site_data(
        [site.id], month.strftime('%Y-%m-%d'), options['approved_only'],
        options['include_inactive'], business_id, report_type,
    )[site.id]


def _workbook_bytes(workbook):
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _build_report(site, month, business_id, report_type):
    """(model, xlsx_bytes, site_data) of one report, as downloads build it."""
    site_data = _report_site_data(site, month, business_id, report_type)
    model = build_report_model(report_type, site, site_data, month)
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
    return model, _workbook_bytes(workbook), site_data


def _model_fingerprint_part(model):
    if not model:
        return []
    return sorted(
        [cell['row'], cell['col'], cell.get('value'), cell.get('note')]
        for cell in model.get('cells', [])
    )


def _fingerprint(models):
    payload = {
        report_type: _model_fingerprint_part(models.get(report_type))
        for report_type in REPORT_TYPES
    }
    raw = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _current_models(site, month, business_id):
    """The models both reports would show right now. A report that cannot be
    built (e.g. no salary template for the month) is None, with its error."""
    models, errors, built = {}, {}, {}
    for report_type in REPORT_TYPES:
        try:
            model, xlsx, site_data = _build_report(site, month, business_id, report_type)
        except (FileNotFoundError, ValueError) as exc:
            models[report_type] = None
            errors[report_type] = str(exc)
            continue
        models[report_type] = model
        built[report_type] = (model, xlsx, site_data)
    return models, errors, built


def report_filename(site, month, report_type):
    site_label = _safe_label(site.site_name) or str(site.id)
    prefix = 'summary' if report_type == REPORT_SUMMARY else 'salary'
    return f"{prefix}_{site_label}_{month_label(month)}.xlsx"


# --- releases ----------------------------------------------------------------

def _site_or_404(business_id, site_id):
    site = Site.query.filter_by(id=site_id, business_id=business_id).first()
    if not site:
        raise HubError('Site not found', 404)
    return site


def current_release(site_id, month):
    return (
        PayrollRelease.query
        .filter_by(site_id=site_id, processing_month=month, withdrawn_at=None)
        .order_by(PayrollRelease.version.desc())
        .first()
    )


def _release_meta(release, names=None):
    if release is None:
        return None
    names = names if names is not None else _user_names([release.released_by_user_id])
    return {
        'id': str(release.id),
        'version': release.version,
        'released_at': _iso(release.released_at),
        'released_by': names.get(release.released_by_user_id),
        'note': release.note,
        'employee_count': release.employee_count,
        'has_unapproved_cards': release.has_unapproved_cards,
        'reports': {
            REPORT_SUMMARY: release.summary_xlsx is not None,
            REPORT_SALARY: release.salary_xlsx is not None,
        },
        'salary_error': release.salary_error,
        'withdrawn_at': _iso(release.withdrawn_at),
    }


def _audit(business_id, site_id, user_id, event_type, metadata, entity_id=None):
    db.session.add(AuditEvent(
        business_id=business_id, site_id=site_id, actor_user_id=user_id,
        event_type=event_type, entity_type='PAYROLL_RELEASE', entity_id=entity_id or site_id,
        event_metadata=metadata,
    ))


def release_site_month(*, business_id, site_id, month, user_id, note=None):
    """Freeze both reports of the site-month as a new release version."""
    site = _site_or_404(business_id, site_id)
    models, errors, built = _current_models(site, month, business_id)
    if REPORT_SUMMARY not in built:
        raise HubError(f"לא ניתן להפיק את דוח הסיכום: {errors.get(REPORT_SUMMARY)}", 500)

    summary_model, summary_xlsx, summary_data = built[REPORT_SUMMARY]
    employees = summary_data['employees']
    statuses = summary_data.get('status_map', {})
    salary = built.get(REPORT_SALARY)

    # Serialise concurrent releases of the same site-month on the site row.
    db.session.query(Site.id).filter(Site.id == site.id).with_for_update().first()
    last_version = db.session.query(func.max(PayrollRelease.version)).filter(
        PayrollRelease.site_id == site.id, PayrollRelease.processing_month == month,
    ).scalar() or 0

    release = PayrollRelease(
        business_id=business_id,
        site_id=site.id,
        processing_month=month,
        version=last_version + 1,
        note=(note or '').strip()[:NOTE_MAX_LENGTH] or None,
        employee_count=len(employees),
        has_unapproved_cards=any(statuses.get(str(emp.id)) not in (None, 'APPROVED') for emp in employees),
        fingerprint=_fingerprint(models),
        summary_xlsx=summary_xlsx,
        summary_filename=report_filename(site, month, REPORT_SUMMARY),
        summary_model=summary_model,
        salary_xlsx=salary[1] if salary else None,
        salary_filename=report_filename(site, month, REPORT_SALARY) if salary else None,
        salary_model=salary[0] if salary else None,
        salary_error=errors.get(REPORT_SALARY),
        released_by_user_id=user_id,
        released_at=utc_now(),
    )
    db.session.add(release)
    db.session.flush()
    _audit(business_id, site.id, user_id, 'PAYROLL_RELEASED', {
        'processing_month': month.isoformat(), 'version': release.version,
    }, entity_id=release.id)
    db.session.commit()
    return release


def withdraw_release(*, business_id, site_id, month, user_id):
    site = _site_or_404(business_id, site_id)
    release = current_release(site.id, month)
    if release is None:
        raise HubError('אין שחרור פעיל לחודש זה', 404)
    release.withdrawn_at = utc_now()
    release.withdrawn_by_user_id = user_id
    _audit(business_id, site.id, user_id, 'PAYROLL_RELEASE_WITHDRAWN', {
        'processing_month': month.isoformat(), 'version': release.version,
    }, entity_id=release.id)
    db.session.commit()
    return release


def release_status(*, business_id, site_id, month):
    """For the admin: the current release and whether the data moved on since."""
    site = _site_or_404(business_id, site_id)
    release = current_release(site.id, month)
    models, errors, built = _current_models(site, month, business_id)
    summary_data = built.get(REPORT_SUMMARY, (None, None, {}))[2]
    employees = summary_data.get('employees', []) if summary_data else []
    statuses = summary_data.get('status_map', {}) if summary_data else {}
    return {
        'release': _release_meta(release),
        'is_stale': bool(release) and release.fingerprint != _fingerprint(models),
        'employee_count': len(employees),
        'has_unapproved_cards': any(statuses.get(str(emp.id)) not in (None, 'APPROVED') for emp in employees),
        'errors': errors,
    }


def release_history(site_id, month):
    releases = (
        PayrollRelease.query
        .options(load_only(
            PayrollRelease.id, PayrollRelease.version, PayrollRelease.released_at,
            PayrollRelease.released_by_user_id, PayrollRelease.note, PayrollRelease.employee_count,
            PayrollRelease.has_unapproved_cards, PayrollRelease.withdrawn_at, PayrollRelease.salary_error,
        ))
        .filter_by(site_id=site_id, processing_month=month)
        .order_by(PayrollRelease.version.desc())
        .all()
    )
    names = _user_names([r.released_by_user_id for r in releases])
    return [
        {
            'id': str(r.id), 'version': r.version, 'released_at': _iso(r.released_at),
            'released_by': names.get(r.released_by_user_id), 'note': r.note,
            'employee_count': r.employee_count, 'withdrawn_at': _iso(r.withdrawn_at),
        }
        for r in releases
    ]


def released_report(*, business_id, site_id, month, report_type, version=None):
    """(release, model, xlsx_bytes, filename) of a released report."""
    if report_type not in REPORT_TYPES:
        raise HubError('Unknown report type', 404)
    site = _site_or_404(business_id, site_id)
    if version is None:
        release = current_release(site.id, month)
    else:
        release = PayrollRelease.query.filter_by(site_id=site.id, processing_month=month, version=version).first()
    if release is None:
        raise HubError('הדוח של אתר זה טרם שוחרר לשכר לחודש זה', 404)
    if report_type == REPORT_SUMMARY:
        model, xlsx, filename = release.summary_model, release.summary_xlsx, release.summary_filename
    else:
        model, xlsx, filename = release.salary_model, release.salary_xlsx, release.salary_filename
    if xlsx is None:
        raise HubError(release.salary_error or 'הדוח אינו חלק מהשחרור', 404)
    return release, model, xlsx, filename


# --- overview ----------------------------------------------------------------

def _released_site_ids(business_id, month):
    """site_id -> current (not withdrawn, newest) release meta row."""
    rows = (
        db.session.query(
            PayrollRelease.id, PayrollRelease.site_id, PayrollRelease.version, PayrollRelease.released_at,
            PayrollRelease.released_by_user_id, PayrollRelease.employee_count,
            PayrollRelease.has_unapproved_cards, PayrollRelease.note,
            PayrollRelease.summary_filename, PayrollRelease.salary_filename,
        )
        .filter(
            PayrollRelease.business_id == business_id,
            PayrollRelease.processing_month == month,
            PayrollRelease.withdrawn_at.is_(None),
        )
        .order_by(PayrollRelease.site_id, PayrollRelease.version.desc())
        .all()
    )
    current = {}
    for row in rows:
        current.setdefault(row.site_id, row)
    return current


def _count_by_site(model, business_id, month):
    return dict(
        db.session.query(model.site_id, func.count(model.id))
        .filter(model.business_id == business_id, model.processing_month == month)
        .group_by(model.site_id)
        .all()
    )


def overview(*, business_id, month, released_only):
    releases = _released_site_ids(business_id, month)
    sites_query = Site.query.options(joinedload(Site.contractor)).filter(Site.business_id == business_id)
    if released_only:
        if not releases:
            return {
                'processing_month': month.isoformat(), 'sites': [], 'released_count': 0, 'site_count': 0,
                'month_file_count': file_counts_by_site(business_id, month).get(None, 0),
            }
        sites_query = sites_query.filter(Site.id.in_(list(releases.keys())))
    else:
        # Active sites, plus any inactive site that still has a release this month.
        active = Site.is_active.is_(True)
        sites_query = sites_query.filter(db.or_(active, Site.id.in_(list(releases.keys()))) if releases else active)
    sites = sites_query.order_by(Site.site_name).all()

    note_counts = _count_by_site(PayrollNote, business_id, month)
    message_counts = _count_by_site(PayrollMessage, business_id, month)
    card_counts = dict(
        db.session.query(WorkCard.site_id, func.count(WorkCard.id))
        .join(WorkCardFile, WorkCardFile.work_card_id == WorkCard.id)
        .filter(
            WorkCard.business_id == business_id,
            WorkCard.processing_month == month,
            WorkCard.review_status != 'REJECTED',
        )
        .group_by(WorkCard.site_id)
        .all()
    )
    names = _user_names([r.released_by_user_id for r in releases.values()])
    reply_counts = reply_counts_by_site(business_id, month)
    file_counts = file_counts_by_site(business_id, month)

    result = []
    for site in sites:
        release = releases.get(site.id)
        result.append({
            'id': str(site.id),
            'name': site.site_name,
            'code': site.site_code,
            'is_active': bool(site.is_active),
            'contractor_name': site.contractor.name if site.contractor else None,
            'release': None if release is None else {
                'id': str(release.id),
                'version': release.version,
                'released_at': _iso(release.released_at),
                'released_by': names.get(release.released_by_user_id),
                'employee_count': release.employee_count,
                'has_unapproved_cards': release.has_unapproved_cards,
                'note': release.note,
                'reports': {
                    REPORT_SUMMARY: release.summary_filename is not None,
                    REPORT_SALARY: release.salary_filename is not None,
                },
            },
            'note_count': note_counts.get(site.id, 0),
            'message_count': message_counts.get(site.id, 0),
            'reply_count': reply_counts.get(site.id, 0),
            'file_count': file_counts.get(site.id, 0),
            'card_count': card_counts.get(site.id, 0),
        })
    return {
        'processing_month': month.isoformat(),
        'sites': result,
        'month_file_count': file_counts.get(None, 0),
        'released_count': len([s for s in result if s['release']]),
        'site_count': len(result),
    }


def released_months(business_id):
    """Months with at least one current release or a file in the month folder,
    newest first, with counts."""
    rows = dict(
        db.session.query(PayrollRelease.processing_month, func.count(func.distinct(PayrollRelease.site_id)))
        .filter(PayrollRelease.business_id == business_id, PayrollRelease.withdrawn_at.is_(None))
        .group_by(PayrollRelease.processing_month)
        .all()
    )
    files = dict(
        db.session.query(PayrollFile.processing_month, func.count(PayrollFile.id))
        .filter(PayrollFile.business_id == business_id, PayrollFile.site_id.is_(None))
        .group_by(PayrollFile.processing_month)
        .all()
    )
    months = sorted(set(rows) | set(files), reverse=True)
    return [
        {'processing_month': m.isoformat(), 'site_count': rows.get(m, 0), 'file_count': files.get(m, 0)}
        for m in months
    ]


# --- work cards --------------------------------------------------------------

def _cards_query(business_id, month, site_ids):
    return (
        db.session.query(WorkCard, WorkCardFile)
        .join(WorkCardFile, WorkCardFile.work_card_id == WorkCard.id)
        .options(
            load_only(
                WorkCard.id, WorkCard.site_id, WorkCard.employee_id, WorkCard.review_status,
                WorkCard.created_at, WorkCard.original_filename, WorkCard.notes, WorkCard.source_page_number,
            ),
        )
        .filter(
            WorkCard.business_id == business_id,
            WorkCard.processing_month == month,
            WorkCard.site_id.in_(site_ids),
            WorkCard.review_status != 'REJECTED',
        )
        .order_by(WorkCard.created_at)
    )


def _file_columns():
    return load_only(
        WorkCardFile.id, WorkCardFile.work_card_id, WorkCardFile.content_type,
        WorkCardFile.file_name, WorkCardFile.file_size_bytes,
    )


def card_tree(*, business_id, site_id, month):
    """The site-month's work cards grouped by employee (no image bytes)."""
    rows = _cards_query(business_id, month, [site_id]).options(_file_columns()).all()
    employee_ids = {card.employee_id for card, _ in rows if card.employee_id}
    employees = {
        emp.id: emp for emp in Employee.query.filter(Employee.id.in_(employee_ids)).all()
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
        group['cards'].append({
            'id': str(card.id),
            'file_name': file.file_name or card.original_filename,
            'content_type': file.content_type,
            'size_bytes': file.file_size_bytes,
            'review_status': card.review_status,
            'created_at': _iso(card.created_at),
            'page': card.source_page_number,
            'notes': card.notes,
        })
    ordered = sorted(groups.values(), key=lambda g: (g['employee_id'] is None, g['full_name'] or ''))
    return ordered


def card_file(*, business_id, card_id):
    """(card, file) for a card the hub may show."""
    row = (
        db.session.query(WorkCard, WorkCardFile)
        .join(WorkCardFile, WorkCardFile.work_card_id == WorkCard.id)
        .filter(WorkCard.id == card_id, WorkCard.business_id == business_id)
        .first()
    )
    if row is None:
        raise HubError('Work card not found', 404)
    return row


# --- notes -------------------------------------------------------------------

def _note_dict(note, names, employees, current_user_id):
    employee = employees.get(note.employee_id)
    return {
        'id': str(note.id),
        'body': note.body,
        'employee_id': str(note.employee_id) if note.employee_id else None,
        'employee_name': employee.full_name if employee else None,
        'author_name': names.get(note.author_user_id),
        'author_role': None,
        'is_mine': note.author_user_id == current_user_id,
        'created_at': _iso(note.created_at),
        'updated_at': _iso(note.updated_at),
    }


def list_notes(*, business_id, site_id, month, current_user_id):
    notes = (
        PayrollNote.query
        .filter_by(business_id=business_id, site_id=site_id, processing_month=month)
        .order_by(PayrollNote.created_at)
        .all()
    )
    authors = {}
    author_ids = {n.author_user_id for n in notes if n.author_user_id}
    if author_ids:
        authors = {u.id: u for u in User.query.filter(User.id.in_(author_ids)).all()}
    names = {uid: u.full_name for uid, u in authors.items()}
    employee_ids = {n.employee_id for n in notes if n.employee_id}
    employees = {
        e.id: e for e in Employee.query.filter(Employee.id.in_(employee_ids)).all()
    } if employee_ids else {}
    result = []
    for note in notes:
        entry = _note_dict(note, names, employees, current_user_id)
        author = authors.get(note.author_user_id)
        entry['author_role'] = author.role if author else None
        result.append(entry)
    return result


def add_note(*, business_id, site_id, month, user, body, employee_id=None):
    site = _site_or_404(business_id, site_id)
    text = (body or '').strip()
    if not text:
        raise HubError('ההערה ריקה')
    if len(text) > NOTE_MAX_LENGTH:
        raise HubError(f'ההערה ארוכה מדי (עד {NOTE_MAX_LENGTH} תווים)')
    if employee_id:
        employee = Employee.query.filter_by(id=employee_id, business_id=business_id).first()
        if employee is None:
            raise HubError('Employee not found', 404)
    note = PayrollNote(
        business_id=business_id, site_id=site.id, processing_month=month,
        employee_id=employee_id or None, author_user_id=user.id, body=text,
        created_at=utc_now(),
    )
    db.session.add(note)
    db.session.commit()
    return note


def delete_note(*, business_id, note_id, user):
    note = PayrollNote.query.filter_by(id=note_id, business_id=business_id).first()
    if note is None:
        raise HubError('Note not found', 404)
    if note.author_user_id != user.id and user.role != 'ADMIN':
        raise HubError('אפשר למחוק רק הערות שכתבת', 403)
    db.session.delete(note)
    db.session.commit()


def note_counts_by_employee(business_id, site_id, month):
    return {
        str(emp_id): count for emp_id, count in
        db.session.query(PayrollNote.employee_id, func.count(PayrollNote.id))
        .filter(
            PayrollNote.business_id == business_id, PayrollNote.site_id == site_id,
            PayrollNote.processing_month == month, PayrollNote.employee_id.isnot(None),
        )
        .group_by(PayrollNote.employee_id)
        .all()
    }


# --- contacts & messages -----------------------------------------------------

def site_contacts(site):
    """Where a report of this site goes: the site's own contractor contact,
    falling back to the contractor record."""
    contractor = site.contractor
    phone = site.contractor_phone_number or (contractor.phone_number if contractor else None)
    emails = [e for e in (site.contractor_emails or []) if e]
    if not emails and contractor and contractor.email:
        emails = [contractor.email]
    return {
        'contractor_id': str(contractor.id) if contractor else None,
        'contractor_name': contractor.name if contractor else None,
        'phone': phone,
        'emails': emails,
    }


def list_messages(*, business_id, site_id, month):
    messages = (
        PayrollMessage.query
        .filter_by(business_id=business_id, site_id=site_id, processing_month=month)
        .order_by(PayrollMessage.created_at)
        .all()
    )
    names = _user_names([m.sent_by_user_id for m in messages])
    return [
        {
            'id': str(m.id),
            'reply_to_id': str(m.reply_to_id) if m.reply_to_id else None,
            'sender_name': m.sender_name,
            'direction': m.direction,
            'channel': m.channel,
            'counterpart': m.counterpart,
            'body': m.body,
            'attachments': m.attachments or [],
            'status': m.status,
            'error': m.error,
            'sent_by': names.get(m.sent_by_user_id),
            'created_at': _iso(m.created_at),
        }
        for m in messages
    ]


def _default_message(site, month, business_name):
    return (
        f"שלום,\n"
        f"מצורפים הדוחות של אתר {site.site_name} לחודש {month.strftime('%m/%Y')}.\n"
        f"בברכה,\n{business_name}"
    ).strip()


def send_reports(*, business_id, business_name, site_id, month, user, channel, report_types, body=None,
                 whatsapp_client=None, email_sender=None):
    """Send released reports of the site-month to its contractor and log it.

    The send is logged even when it fails, so the hub shows the attempt."""
    site = _site_or_404(business_id, site_id)
    channel = (channel or '').upper()
    if channel not in ('WHATSAPP', 'EMAIL'):
        raise HubError('ערוץ שליחה לא נתמך')
    report_types = [rt for rt in (report_types or []) if rt in REPORT_TYPES]
    if not report_types:
        raise HubError('יש לבחור לפחות דוח אחד לשליחה')
    release = current_release(site.id, month)
    if release is None:
        raise HubError('הדוח של אתר זה טרם שוחרר לשכר לחודש זה', 409)

    attachments = []
    for report_type in report_types:
        xlsx = release.summary_xlsx if report_type == REPORT_SUMMARY else release.salary_xlsx
        if xlsx is None:
            raise HubError(f"{REPORT_TITLES[report_type]} אינו חלק מהשחרור")
        filename = f"{REPORT_TITLES[report_type]} - {site.site_name} - {month_label(month)}.xlsx"
        attachments.append((xlsx, filename))

    text = (body or '').strip() or _default_message(site, month, business_name)
    if len(text) > MESSAGE_MAX_LENGTH:
        raise HubError(f'ההודעה ארוכה מדי (עד {MESSAGE_MAX_LENGTH} תווים)')
    contacts = site_contacts(site)

    if channel == 'WHATSAPP':
        if not contacts['phone']:
            raise HubError('לא הוגדר מספר טלפון לקבלן של אתר זה')
        counterpart = contacts['phone']
    else:
        if not contacts['emails']:
            raise HubError('לא הוגדרו כתובות מייל לקבלן של אתר זה')
        counterpart = ', '.join(contacts['emails'])

    message = PayrollMessage(
        business_id=business_id, site_id=site.id, processing_month=month, release_id=release.id,
        contractor_id=contacts['contractor_id'], direction='OUT', channel=channel,
        counterpart=counterpart, body=text, attachments=[name for _, name in attachments],
        status='SENT', sent_by_user_id=user.id, created_at=utc_now(),
    )
    try:
        if channel == 'WHATSAPP':
            client = whatsapp_client
            if client is None:
                raise HubError('שירות הוואטסאפ לא מוגדר', 503)
            chat_id = f"{contacts['phone']}@s.whatsapp.net"
            client.send(chat_id=chat_id, text=text)
            for xlsx, filename in attachments:
                client.send_document(chat_id=chat_id, file_bytes=xlsx, filename=filename, mimetype=XLSX_MIME)
            _follow_chat(client, chat_id)
        else:
            if email_sender is None:
                raise HubError('שירות המייל לא מוגדר', 503)
            html = '<div dir="rtl" style="font-family: Arial, sans-serif;">' + ''.join(
                f'<p>{_escape(line) or "&nbsp;"}</p>' for line in text.split('\n')
            ) + '</div>'
            email_sender(
                to=contacts['emails'],
                subject=f"דוחות {site.site_name} - {month_label(month)}",
                html_body=html,
                attachments=attachments,
            )
    except HubError as exc:
        message.status = 'FAILED'
        message.error = exc.message
        db.session.add(message)
        db.session.commit()
        raise
    except Exception as exc:  # noqa: BLE001 - logged and reported to the user
        logger.exception('Payroll hub send failed for site %s', site.id)
        message.status = 'FAILED'
        message.error = str(exc)[:500]
        db.session.add(message)
        db.session.commit()
        raise HubError(f'השליחה נכשלה: {_friendly_send_error(exc)}', 502) from exc

    db.session.add(message)
    _audit(business_id, site.id, user.id, 'PAYROLL_REPORTS_SENT', {
        'processing_month': month.isoformat(), 'channel': channel, 'reports': report_types,
    }, entity_id=release.id)
    db.session.commit()
    return message


def _friendly_send_error(exc):
    name = type(exc).__name__
    return {
        'WhatsAppNumberNotRegisteredError': 'המספר אינו רשום בוואטסאפ',
        'WhatsAppNotConnectedError': 'שירות הוואטסאפ אינו מחובר כרגע',
        'WhatsAppPayloadTooLargeError': 'הקובץ גדול מדי לשליחה בוואטסאפ',
    }.get(name, 'שגיאה בשירות השליחה')


def _escape(text):
    return (
        text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    )


# --- contractor replies (WhatsApp) --------------------------------------------

# Replies are looked for this long after a report was sent.
REPLY_WINDOW_DAYS = 45


def chat_id_for(phone):
    return f"{phone}@s.whatsapp.net" if phone else None


def _follow_chat(client, chat_id):
    """Ask the listener to keep the contractor's chat, so replies can be read
    back. Work-card intake only reads chats linked as WhatsApp groups, so this
    never turns the contractor's messages into work cards."""
    try:
        if chat_id not in (client.get_listen_list() or []):
            client.register(chat_id)
    except Exception:  # noqa: BLE001 - replies are a nice-to-have; the send succeeded
        logger.warning('Payroll hub could not follow chat %s for replies', chat_id, exc_info=True)


def _parse_listener_ts(raw):
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _same_phone(a, b):
    return bool(a) and bool(b) and normalize_phone(a) == normalize_phone(b)


def sync_replies(*, business_id, phone, client):
    """Read the contractor's WhatsApp chat back from the listener and store new
    messages as replies. Each reply goes to the report send it follows (the
    latest one to this number before it), so a contractor with several sites
    has each answer filed under the right site and month. Returns how many
    replies were added; never raises for listener trouble."""
    if not phone or client is None:
        return 0
    cutoff = utc_now() - timedelta(days=REPLY_WINDOW_DAYS)
    sent = (
        PayrollMessage.query
        .filter(
            PayrollMessage.business_id == business_id,
            PayrollMessage.direction == 'OUT',
            PayrollMessage.channel == 'WHATSAPP',
            PayrollMessage.status == 'SENT',
            PayrollMessage.counterpart == phone,
            PayrollMessage.created_at >= cutoff,
        )
        .order_by(PayrollMessage.created_at)
        .all()
    )
    if not sent:
        return 0
    chat_id = chat_id_for(phone)
    try:
        messages = client.fetch_messages(chat_id=chat_id, since=sent[0].created_at.isoformat(), limit=200) or []
    except Exception:  # noqa: BLE001
        logger.warning('Payroll hub could not read replies from %s', chat_id, exc_info=True)
        return 0

    ids = [m.get('messageId') for m in messages if m.get('messageId')]
    known = set()
    if ids:
        known = {
            row[0] for row in db.session.query(PayrollMessage.external_id).filter(
                PayrollMessage.business_id == business_id, PayrollMessage.external_id.in_(ids),
            ).all()
        }
    added = 0
    for item in sorted(messages, key=lambda m: m.get('timestamp') or ''):
        message_id = item.get('messageId')
        when = _parse_listener_ts(item.get('timestamp'))
        if not message_id or message_id in known or when is None:
            continue
        # Only the contractor's own messages (not ours, not a group).
        if item.get('isGroup') or not _same_phone(item.get('sender'), phone):
            continue
        answered = None
        for out in sent:
            if out.created_at <= when:
                answered = out
        if answered is None:
            continue
        media = item.get('mediaType')
        db.session.add(PayrollMessage(
            business_id=business_id, site_id=answered.site_id, processing_month=answered.processing_month,
            release_id=answered.release_id, contractor_id=answered.contractor_id, direction='IN',
            channel='WHATSAPP', counterpart=phone, body=item.get('text'),
            attachments=[f'[{media}]'] if media else [], status='RECEIVED',
            external_id=message_id, reply_to_id=answered.id, sender_name=item.get('pushName'),
            created_at=when,
        ))
        known.add(message_id)
        added += 1
    if added:
        db.session.commit()
    return added


def sync_site_replies(*, business_id, site, client):
    return sync_replies(business_id=business_id, phone=site_contacts(site)['phone'], client=client)


def reply_counts_by_site(business_id, month):
    return dict(
        db.session.query(PayrollMessage.site_id, func.count(PayrollMessage.id))
        .filter(
            PayrollMessage.business_id == business_id,
            PayrollMessage.processing_month == month,
            PayrollMessage.direction == 'IN',
        )
        .group_by(PayrollMessage.site_id)
        .all()
    )


# --- files in the folders ------------------------------------------------------

FILE_MAX_BYTES = 20 * 1024 * 1024
FILE_EXTENSIONS = {
    'xlsx', 'xls', 'xlsm', 'csv', 'pdf', 'doc', 'docx', 'txt', 'png', 'jpg', 'jpeg', 'zip',
}


def _file_dict(item, names, current_user):
    return {
        'id': str(item.id),
        'file_name': item.file_name,
        'content_type': item.content_type,
        'size_bytes': item.size_bytes,
        'site_id': str(item.site_id) if item.site_id else None,
        'uploaded_by': names.get(item.uploaded_by_user_id),
        'can_delete': item.uploaded_by_user_id == current_user.id or current_user.role == 'ADMIN',
        'created_at': _iso(item.created_at),
    }


def list_files(*, business_id, month, site_id, current_user):
    query = (
        PayrollFile.query
        .options(load_only(
            PayrollFile.id, PayrollFile.file_name, PayrollFile.content_type, PayrollFile.size_bytes,
            PayrollFile.site_id, PayrollFile.uploaded_by_user_id, PayrollFile.created_at,
        ))
        .filter(PayrollFile.business_id == business_id, PayrollFile.processing_month == month)
    )
    query = query.filter(PayrollFile.site_id == site_id) if site_id else query.filter(PayrollFile.site_id.is_(None))
    items = query.order_by(PayrollFile.created_at).all()
    names = _user_names([i.uploaded_by_user_id for i in items])
    return [_file_dict(i, names, current_user) for i in items]


def add_file(*, business_id, month, site_id, user, file_name, content_type, data):
    if site_id:
        _site_or_404(business_id, site_id)
    name = (file_name or '').strip().replace('/', '_').replace('\\', '_')
    if not name:
        raise HubError('לקובץ אין שם')
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in FILE_EXTENSIONS:
        raise HubError(f'סוג קובץ לא נתמך. אפשר להעלות: {", ".join(sorted(FILE_EXTENSIONS))}')
    if not data:
        raise HubError('הקובץ ריק')
    if len(data) > FILE_MAX_BYTES:
        raise HubError(f'הקובץ גדול מדי (עד {FILE_MAX_BYTES // (1024 * 1024)}MB)', 413)
    item = PayrollFile(
        business_id=business_id, processing_month=month, site_id=site_id or None, file_name=name,
        content_type=content_type or 'application/octet-stream', size_bytes=len(data), data=data,
        uploaded_by_user_id=user.id, created_at=utc_now(),
    )
    db.session.add(item)
    db.session.commit()
    return item


def get_file(*, business_id, file_id):
    item = PayrollFile.query.filter_by(id=file_id, business_id=business_id).first()
    if item is None:
        raise HubError('File not found', 404)
    return item


def delete_file(*, business_id, file_id, user):
    item = get_file(business_id=business_id, file_id=file_id)
    if item.uploaded_by_user_id != user.id and user.role != 'ADMIN':
        raise HubError('אפשר למחוק רק קבצים שהעלית', 403)
    db.session.delete(item)
    db.session.commit()


def file_counts_by_site(business_id, month):
    return dict(
        db.session.query(PayrollFile.site_id, func.count(PayrollFile.id))
        .filter(PayrollFile.business_id == business_id, PayrollFile.processing_month == month)
        .group_by(PayrollFile.site_id)
        .all()
    )


# --- folders download ----------------------------------------------------------

def _zip_name(value, fallback):
    label = _safe_label(value or '')
    return label or fallback


def build_zip(*, business_id, month, site_ids, include_cards=True, include_month_files=False):
    """A ZIP of released site-months: <month>/<site>/reports/*.xlsx and
    <month>/<site>/work_cards/<employee>/<file>, plus files added to the folders
    (<month>/<site>/files/, and <month>/files/ when ``include_month_files``).
    Only released sites go in."""
    releases = _released_site_ids(business_id, month)
    site_ids = [sid for sid in site_ids if sid in releases]
    if not site_ids:
        raise HubError('אין דוחות משוחררים להורדה', 404)
    sites = {s.id: s for s in Site.query.filter(Site.id.in_(site_ids)).all()}
    full_releases = {
        r.id: r for r in PayrollRelease.query.filter(PayrollRelease.id.in_([releases[sid].id for sid in site_ids])).all()
    }
    root = month_label(month)
    buffer = BytesIO()
    used = set()

    def unique(path):
        candidate, index = path, 2
        while candidate in used:
            stem, dot, ext = path.rpartition('.')
            candidate = f"{stem}_{index}.{ext}" if dot else f"{path}_{index}"
            index += 1
        used.add(candidate)
        return candidate

    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for site_id in site_ids:
            site = sites[site_id]
            release = full_releases[releases[site_id].id]
            site_dir = f"{root}/{_zip_name(site.site_name, str(site.id))}"
            if release.summary_xlsx is not None:
                zipf.writestr(unique(f"{site_dir}/reports/{release.summary_filename}"), release.summary_xlsx)
            if release.salary_xlsx is not None:
                zipf.writestr(unique(f"{site_dir}/reports/{release.salary_filename}"), release.salary_xlsx)
            for item in PayrollFile.query.filter_by(business_id=business_id, processing_month=month, site_id=site_id).all():
                zipf.writestr(unique(f"{site_dir}/files/{item.file_name}"), item.data)
            if not include_cards:
                continue
            rows = _cards_query(business_id, month, [site_id]).options(joinedload(WorkCard.employee)).all()
            for card, file in rows:
                employee = card.employee
                folder = (
                    _zip_name(f"{employee.full_name}_{employee.passport_id or ''}", str(employee.id))
                    if employee else 'unassigned'
                )
                original = file.file_name or card.original_filename or str(card.id)
                ext = original.rsplit('.', 1)[-1].lower() if '.' in original else 'bin'
                name = f"{card.created_at.strftime('%Y-%m-%d')}_{str(card.id)[:8]}.{ext}"
                zipf.writestr(unique(f"{site_dir}/work_cards/{folder}/{name}"), file.image_bytes)
        if include_month_files:
            for item in PayrollFile.query.filter_by(business_id=business_id, processing_month=month, site_id=None).all():
                zipf.writestr(unique(f"{root}/files/{item.file_name}"), item.data)
    buffer.seek(0)
    return buffer


def parse_month(raw):
    if not raw:
        raise HubError('processing_month is required')
    try:
        return datetime.strptime(raw, '%Y-%m-%d').date().replace(day=1)
    except (TypeError, ValueError):
        try:
            return datetime.strptime(raw, '%Y-%m').date().replace(day=1)
        except (TypeError, ValueError):
            raise HubError('Invalid date format. Use YYYY-MM-DD') from None

