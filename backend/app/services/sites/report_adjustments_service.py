"""The site report editor: preview payload, saving edits, and report notes.

Edits made in the report are written straight into the attendance data — the
work card day entries the rest of the system reads — exactly like an edit in
the work card review screen. The report, the review screen, analytics, absences
and the missing-cards view therefore always agree. Filling days for an employee
who has no work card that month creates a manual card to hold them.

A note written in the report is likewise the day entry's ``comment`` — the
field the review screen edits — so it shows in both places and is exported as
a cell note in both the Summary and the Salary report.

LEGACY rows are the one thing that stays report-only: adjustments and notes
saved by the first version of the editor, which layered them over the data
instead of changing it. A legacy row keeps applying as an overlay on the report
path (preview + Summary/Salary exports) until it is migrated into the day
entries and stamped ``migrated_at``: by ``flask report-edits migrate``, or by
the first save of its site-month. No new legacy rows are ever created.

The editor is gated by ``REPORT_EDITOR_ENABLED``. When it is off no adjustment
or note query runs.
"""
import calendar
import os
from datetime import datetime

from sqlalchemy.dialects.postgresql import insert as pg_insert

from ...extensions import db
from ...models.audit import AuditEvent
from ...models.report_adjustments import ReportAdjustment, ReportNote, ReportRevision
from ...models.sites import Site
from ...models.users import User
from ...models.work_cards import WorkCard, WorkCardDayEntry, day_entry_has_data
from ...utils import utc_now
from .report_export import (
    OTHER_SITE_LABEL,
    OTHER_SITE_NAMED_PREFIX,
    STATUS_BY_DAY_LABEL,
    STATUS_DAY_LABELS,
    load_hours_matrix_for_sites,
    load_salary_matrix_for_sites,
    other_site_labels_for_site,
)
from .multi_site_hours import load_multi_site_hours
from .report_model import REPORT_SALARY, REPORT_SUMMARY, REPORT_TYPES, build_report_model

MAX_NOTE_LENGTH = 2000
MANUAL_CARD_SOURCE = 'MANUAL'
HUMAN_ENTRY_SOURCE = 'MANUAL'
OTHER_SITE_DAY_MESSAGE = 'יום זה רשום לעובד באתר אחר. כדי לערוך אותו כאן יש להעביר אותו קודם לאתר הזה.'
NOTE_WITHOUT_CARD_MESSAGE = 'לעובד אין כרטיס עבודה בחודש זה. יש למלא קודם שעות או סטטוס, ואז ניתן להוסיף הערה.'
STALE_VALUE_MESSAGE = 'הערך בתא השתנה במקום אחר במערכת מאז שהדוח נפתח. יש לרענן את הדוח ולנסות שוב.'
SATURDAY_LABEL = 'שבת'
_STATUS_BY_LABEL = dict(STATUS_BY_DAY_LABEL)  # current labels plus the ones used before a rename

# How each report is loaded everywhere it is produced. The preview must use the
# same options as the downloads or it would show different employees.
REPORT_LOAD_OPTIONS = {
    REPORT_SUMMARY: {'approved_only': False, 'include_inactive': False},
    REPORT_SALARY: {'approved_only': False, 'include_inactive': True},
}


class ReportConflict(Exception):
    """The report was saved by someone else since the editor loaded it."""

    def __init__(self, current_revision):
        super().__init__('Report was modified by another user')
        self.current_revision = current_revision


class DayWriteBlocked(Exception):
    """This employee-day cannot be changed from this site's report."""


class MigrationMismatch(Exception):
    """Migrating legacy adjustments would have changed what the report shows."""

    def __init__(self, differences):
        super().__init__('Report changed while migrating adjustments')
        self.differences = differences


class ReportValidationError(Exception):
    """One or more submitted cells/notes are invalid. Nothing was saved."""

    def __init__(self, errors):
        super().__init__('Invalid report changes')
        self.errors = errors


def is_enabled():
    return os.environ.get('REPORT_EDITOR_ENABLED', 'false').strip().lower() in ('1', 'true', 'yes', 'on')


# --- values -----------------------------------------------------------------

def _blank():
    return {'hours': None, 'status': None}


def _normalise_value(value):
    value = value or {}
    hours = value.get('hours')
    status = value.get('status') or None
    if status:
        return {'hours': None, 'status': status}
    return {'hours': round(float(hours), 2) if hours is not None else None, 'status': None}


def source_value(site_data, employee_key, day):
    """The value the source attendance data gives this employee-day."""
    status = site_data['status_matrix'].get(employee_key, {}).get(day)
    if status:
        return {'hours': None, 'status': status}
    hours = site_data['matrix'].get(employee_key, {}).get(day)
    return _normalise_value({'hours': hours})


def _adjustment_value(adjustment):
    return _normalise_value({
        'hours': float(adjustment.hours) if adjustment.hours is not None else None,
        'status': adjustment.day_status,
    })


def _write_value(site_data, employee_key, day, value):
    site_data['matrix'].get(employee_key, {}).pop(day, None)
    site_data['status_matrix'].get(employee_key, {}).pop(day, None)
    if value['status']:
        site_data['status_matrix'].setdefault(employee_key, {})[day] = value['status']
    elif value['hours'] is not None:
        site_data['matrix'].setdefault(employee_key, {})[day] = value['hours']


def parse_cell_value(raw):
    """Turn what a user typed/pasted into a value dict. Raises ValueError with a
    user-facing (Hebrew) message when it is not a valid day value."""
    if raw is None:
        return _blank()
    if isinstance(raw, bool):
        raise ValueError('ערך לא תקין')
    if isinstance(raw, (int, float)):
        hours = float(raw)
    else:
        text = str(raw).strip()
        if not text or text == SATURDAY_LABEL or text == OTHER_SITE_LABEL or text.startswith(OTHER_SITE_NAMED_PREFIX):
            return _blank()
        if text in STATUS_DAY_LABELS:
            return {'hours': None, 'status': text}
        if text in _STATUS_BY_LABEL:
            return {'hours': None, 'status': _STATUS_BY_LABEL[text]}
        try:
            hours = float(text.replace(',', '.'))
        except ValueError:
            raise ValueError(
                'ערך לא תקין: יש להזין מספר שעות או סטטוס ('
                + ' / '.join(STATUS_DAY_LABELS.values()) + ')'
            )
    if hours != hours or hours in (float('inf'), float('-inf')):
        raise ValueError('ערך לא תקין')
    if hours < 0 or hours > 24:
        raise ValueError('מספר השעות חייב להיות בין 0 ל-24')
    return {'hours': round(hours, 2), 'status': None}


# --- overlay ----------------------------------------------------------------

def overlay_site_results(site_results, business_id, month, report_type=None, force=False):
    """Apply not-yet-migrated legacy adjustments (and, for ``report_type``, saved
    notes) onto the loader's per-site results, in place. ``force`` applies them
    even with the editor switched off (used by the migration itself).

    Adds to each site's data:
      ``report_adjustments`` {employee_key: {day: {value, source, conflict, ...}}}
      ``report_notes``       {employee_key: {day: text}}
      ``day_comments``       the review comments as they were before notes merged in
      ``orphan_adjustments`` adjustments whose employee is no longer in the report

    Adjustments are matched by employee and day only — never by position — and
    one that no longer has a home is left unapplied rather than moved.

    The Salary report lists an employee at one site with their whole month, so
    there a legacy row follows the employee: it applies to their row whichever
    site it was saved at, on a day that site's Summary report shows it on (the
    day counts toward that site, or holds nothing).
    """
    for site_data in site_results.values():
        site_data['report_adjustments'] = {}
        site_data['report_notes'] = {}
        site_data['orphan_adjustments'] = []
        site_data['day_comments'] = {
            key: dict(days) for key, days in site_data.get('comment_matrix', {}).items()
        }
    if not site_results or not (force or is_enabled()):
        return site_results

    site_ids = list(site_results.keys())
    employee_keys = {
        site_id: {str(emp.id) for emp in site_data['employees']}
        for site_id, site_data in site_results.items()
    }
    follow_employee = report_type == REPORT_SALARY
    # Salary only: the one site each listed employee is listed at.
    listed_at = {
        str(emp.id): site_id
        for site_id, site_data in site_results.items() for emp in site_data['employees']
    } if follow_employee else {}
    listed_ids = [
        emp.id for site_data in site_results.values() for emp in site_data['employees']
    ] if follow_employee else None

    adjustments = ReportAdjustment.query.filter(
        ReportAdjustment.business_id == business_id,
        ReportAdjustment.processing_month == month,
        _legacy_scope(ReportAdjustment, site_ids, listed_ids),
        ReportAdjustment.migrated_at.is_(None),
    ).order_by(ReportAdjustment.updated_at, ReportAdjustment.id).all()

    for adjustment in adjustments:
        employee_key = str(adjustment.employee_id)
        day = adjustment.day_of_month
        if follow_employee:
            site_data = site_results[listed_at[employee_key]]
            day_site = site_data.get('day_sites', {}).get(employee_key, {}).get(day)
            if day_site not in (None, adjustment.site_id):
                continue  # the day holds another site's data: not shown there either
        else:
            site_data = site_results.get(adjustment.site_id)
        if site_data is None:
            continue
        value = _adjustment_value(adjustment)
        if not follow_employee and employee_key not in employee_keys[adjustment.site_id]:
            site_data['orphan_adjustments'].append({
                'employee_id': employee_key, 'day': day, 'value': value,
            })
            continue
        source = source_value(site_data, employee_key, day)
        site_data['report_adjustments'].setdefault(employee_key, {})[day] = {
            'value': value,
            'source': source,
            'conflict': source != _normalise_value(adjustment.base_value),
            'updated_by_user_id': str(adjustment.updated_by_user_id) if adjustment.updated_by_user_id else None,
            'updated_at': adjustment.updated_at.isoformat() if adjustment.updated_at else None,
        }
        _write_value(site_data, employee_key, day, value)

    if report_type is not None:
        notes = ReportNote.query.filter(
            ReportNote.business_id == business_id,
            ReportNote.processing_month == month,
            ReportNote.report_type == report_type,
            _legacy_scope(ReportNote, site_ids, listed_ids),
            ReportNote.migrated_at.is_(None),
        ).order_by(ReportNote.updated_at, ReportNote.id).all()
        for note in notes:
            employee_key = str(note.employee_id)
            if follow_employee:
                site_data = site_results[listed_at[employee_key]]
            else:
                site_data = site_results.get(note.site_id)
                if site_data is None or employee_key not in employee_keys[note.site_id]:
                    continue
            day = note.day_of_month
            site_data['report_notes'].setdefault(employee_key, {})[day] = note.text
            comments = site_data.setdefault('comment_matrix', {}).setdefault(employee_key, {})
            comments[day] = '\n'.join(part for part in (comments.get(day), note.text) if part)

    return site_results


def _legacy_scope(model, site_ids, employee_ids):
    """Which legacy rows a report reads: those saved at its sites — or, for the
    Salary report (``employee_ids`` given), those of the employees it lists."""
    if employee_ids is None:
        return model.site_id.in_(site_ids)
    return model.employee_id.in_(list(employee_ids))


def load_report_site_data(site_ids, processing_month, approved_only, include_inactive, business_id, report_type):
    """The hours matrix for ``site_ids`` as the given report shows it: the
    attendance data plus report notes and any legacy adjustments still waiting
    to be migrated. Raises if those cannot be loaded — a report must never go
    out silently missing saved changes."""
    month = datetime.strptime(processing_month, '%Y-%m-%d').date()
    site_results = _load_for_report(
        report_type, site_ids, processing_month, approved_only, include_inactive, business_id,
    )
    return overlay_site_results(site_results, business_id, month, report_type)


def _load_for_report(report_type, site_ids, processing_month, approved_only, include_inactive, business_id):
    """The attendance data as ``report_type`` lays it out. The Summary report
    splits an employee's days between the sites they worked at; the Salary
    report lists each employee once, at one site, with the whole month."""
    loader = load_salary_matrix_for_sites if report_type == REPORT_SALARY else load_hours_matrix_for_sites
    return loader(
        site_ids=site_ids,
        processing_month=processing_month,
        approved_only=approved_only,
        include_inactive=include_inactive,
        business_id=business_id,
    )


# --- preview payload --------------------------------------------------------

def get_revision(site_id, month):
    row = ReportRevision.query.filter_by(site_id=site_id, processing_month=month).first()
    return row.revision if row else 0


def _flatten(per_employee, value_key):
    return [
        {'employee_id': employee_key, 'day': day, value_key: value}
        for employee_key, per_day in sorted(per_employee.items())
        for day, value in sorted(per_day.items())
    ]


def build_report_payload(site, month, report_type, business_id, show_other_site_names=False):
    if report_type not in REPORT_TYPES:
        raise ValueError(f'Unknown report type: {report_type}')
    options = REPORT_LOAD_OPTIONS[report_type]
    site_data = load_report_site_data(
        [site.id], month.strftime('%Y-%m-%d'), options['approved_only'],
        options['include_inactive'], business_id, report_type,
    )[site.id]

    adjustments = []
    user_ids = set()
    for employee_key, per_day in sorted(site_data['report_adjustments'].items()):
        for day, info in sorted(per_day.items()):
            adjustments.append({'employee_id': employee_key, 'day': day, **info})
            if info['updated_by_user_id']:
                user_ids.add(info['updated_by_user_id'])
    user_names = {}
    if user_ids:
        user_names = {
            str(user.id): user.full_name
            for user in User.query.filter(User.id.in_(list(user_ids))).all()
        }
    for entry in adjustments:
        entry['updated_by_name'] = user_names.get(entry.pop('updated_by_user_id'))

    employees = site_data['employees']
    statuses = site_data.get('status_map', {})
    # Only the Summary report marks days worked at another site.
    has_other_site_days = report_type == REPORT_SUMMARY and any(site_data.get('other_site_days', {}).values())
    show_other_site_names = bool(show_other_site_names) and report_type == REPORT_SUMMARY
    other_site_labels = (
        other_site_labels_for_site(site.id, site_data, business_id)
        if show_other_site_names and has_other_site_days else None
    )
    return {
        'site': {'id': str(site.id), 'name': site.site_name},
        'processing_month': month.strftime('%Y-%m-%d'),
        'report_type': report_type,
        'revision': get_revision(site.id, month),
        'model': build_report_model(report_type, site, site_data, month, other_site_labels),
        'has_other_site_days': has_other_site_days,
        'show_other_site_names': show_other_site_names,
        # Days counted at another site: not editable here until moved here.
        # The Salary report shows the whole month whatever the site, so none
        # of its days is "elsewhere".
        'days_at_other_sites': (
            [] if report_type == REPORT_SALARY
            else days_at_other_sites(business_id, site, month, [emp.id for emp in employees])
        ),
        # Employees whose month is split between sites: hours per site and in all.
        'multi_site_hours': load_multi_site_hours(
            business_id, month, [emp.id for emp in employees], approved_only=options['approved_only'],
        ),
        'adjustments': adjustments,
        # The note of a cell is the work card's day comment (plus any legacy
        # report note still waiting to be migrated, as the export shows it).
        'notes': _flatten(site_data.get('comment_matrix', {}), 'text'),
        'day_comments': [],
        'orphan_adjustments': site_data['orphan_adjustments'],
        'status_labels': STATUS_DAY_LABELS,
        'employee_count': len(employees),
        'has_unapproved_cards': any(
            statuses.get(str(emp.id)) not in (None, 'APPROVED') for emp in employees
        ),
        'load_options': options,
    }


# --- writing into the attendance data ----------------------------------------

def _audit(business_id, site_id, employee_id, user_id, event_type, metadata, work_card_id=None):
    db.session.add(AuditEvent(
        business_id=business_id,
        actor_user_id=user_id,
        event_type=event_type,
        entity_type='SITE_REPORT',
        entity_id=site_id,
        site_id=site_id,
        employee_id=employee_id,
        work_card_id=work_card_id,
        event_metadata=metadata,
    ))


def _report_rank(card):
    """The order the report loader picks an employee's card in: approved first,
    then the newest (see ``load_hours_matrix_for_sites``)."""
    created = card.created_at.timestamp() if card.created_at else 0
    return (0 if card.review_status == 'APPROVED' else 1, -created)


class _DayWriter:
    """Writes report values into work card day entries for one site-month.

    A report cell shows one day entry of the card the report picks for that
    employee, so that is the entry a new value goes into. An employee with no
    card at all gets a manual card at this site.

    The card's approval is deliberately left alone (the review screen un-approves
    an edited card): the report prefers approved cards, so un-approving one here
    could make the report fall back to an older card's data right after a save.

    ``keep_day_site`` is for the Salary report, whose rows hold the employee's
    whole month whichever site each day was worked at: a day that holds another
    site's data is written in place and stays at that site (collected in
    ``other_site_ids``) instead of being refused.
    """

    def __init__(self, business_id, site, month, employee_ids, keep_day_site=False):
        self.business_id = business_id
        self.site = site
        self.month = month
        self.keep_day_site = keep_day_site
        self.other_site_ids = set()
        self.cards = {}
        self.created_cards = []
        cards = []
        if employee_ids:
            cards = WorkCard.query.filter(
                WorkCard.business_id == business_id,
                WorkCard.processing_month == month,
                WorkCard.employee_id.in_(list(employee_ids)),
            ).all()
        for card in sorted(cards, key=_report_rank):
            self.cards.setdefault(card.employee_id, card)

    def write(self, employee_id, day, value, user_id):
        """Make ``value`` the employee's day at this site. Returns the card.
        Raises DayWriteBlocked, before changing anything, when the day holds
        another site's data."""
        card = self.cards.get(employee_id)
        entry = None
        stays_at_other_site = False
        if card is not None:
            entry = WorkCardDayEntry.query.filter_by(work_card_id=card.id, day_of_month=day).first()
            stays_at_other_site = self._at_other_site(card, entry)

        has_value = value['status'] is not None or value['hours'] is not None
        if entry is None and not has_value:
            return card  # nothing recorded and nothing to record

        if card is None:
            card = WorkCard(
                business_id=self.business_id, site_id=self.site.id, employee_id=employee_id,
                processing_month=self.month, source=MANUAL_CARD_SOURCE,
                uploaded_by_user_id=user_id, review_status='NEEDS_REVIEW',
            )
            db.session.add(card)
            db.session.flush()
            self.cards[employee_id] = card
            self.created_cards.append(card)
            _audit(self.business_id, self.site.id, employee_id, user_id, 'REPORT_MANUAL_CARD_CREATED', {
                'processing_month': self.month.strftime('%Y-%m'),
            }, work_card_id=card.id)

        if entry is None:
            entry = WorkCardDayEntry(work_card_id=card.id, day_of_month=day)
            db.session.add(entry)
        # The report holds a day total, not clock times: stale from/to times
        # would contradict the new figure in the review screen.
        entry.from_time = None
        entry.to_time = None
        entry.total_hours = value['hours']
        entry.day_status = value['status']
        # A human save is authoritative: later automatic extraction and
        # approval consolidation never overwrite it (same as a review-screen save).
        entry.source = HUMAN_ENTRY_SOURCE
        entry.is_valid = True
        entry.validation_errors = None
        entry.updated_by_user_id = user_id
        if not stays_at_other_site:
            # NULL means "the card's own site"; only a genuine cross-site day is stored.
            entry.attributed_site_id = None if card.site_id == self.site.id else self.site.id
        if has_value and card.review_status == 'APPROVED':
            # Keep the approved card's protected range covering every day it holds.
            card.approved_through_day = max(card.approved_through_day or 0, day)
        db.session.flush()
        return card

    def _at_other_site(self, card, entry):
        """Whether the day holds another site's data. Raises DayWriteBlocked
        then, unless this writer keeps such a day where it is."""
        if entry is None or not day_entry_has_data(entry):
            return False
        effective_site = entry.attributed_site_id or card.site_id
        if effective_site == self.site.id:
            return False
        if not self.keep_day_site:
            raise DayWriteBlocked(OTHER_SITE_DAY_MESSAGE)
        self.other_site_ids.add(effective_site)
        return True


# --- days counted at another site ---------------------------------------------

def _entry_value(entry):
    if entry.day_status:
        return {'hours': None, 'status': entry.day_status}
    return _normalise_value({'hours': float(entry.total_hours) if entry.total_hours is not None else None})


def _site_names(business_id, site_ids):
    if not site_ids:
        return {}
    return {
        row.id: row.site_name
        for row in Site.query.filter(Site.business_id == business_id, Site.id.in_(list(site_ids))).all()
    }


def days_at_other_sites(business_id, site, month, employee_ids):
    """The employees' days this month that hold data counted at another site:
    ``[{employee_id, day, site_id, site_name, value}]``.

    These are exactly the days ``_DayWriter`` refuses to write. An employee has
    one entry per day, so a value typed here would take the day away from the
    other site's report without anyone choosing that. The editor shows where
    each such day is and lets the user move it here (``move_report_days``).
    """
    cards = {card.id: card for card in _DayWriter(business_id, site, month, employee_ids).cards.values()}
    if not cards:
        return []
    entries = (
        WorkCardDayEntry.query
        .join(WorkCard, WorkCard.id == WorkCardDayEntry.work_card_id)
        .filter(
            WorkCardDayEntry.work_card_id.in_(list(cards)),
            db.func.coalesce(WorkCardDayEntry.attributed_site_id, WorkCard.site_id) != site.id,
        )
        .all()
    )
    found = []
    for entry in entries:
        if not day_entry_has_data(entry):
            continue
        card = cards[entry.work_card_id]
        found.append((str(card.employee_id), entry.day_of_month, entry.attributed_site_id or card.site_id, entry))
    names = _site_names(business_id, {site_id for _, _, site_id, _ in found})
    return [
        {
            'employee_id': employee_key, 'day': day, 'site_id': str(site_id),
            'site_name': names.get(site_id), 'value': _entry_value(entry),
        }
        for employee_key, day, site_id, entry in sorted(found, key=lambda item: (item[0], item[1]))
    ]


def move_report_days(*, business_id, site, month, base_revision, days, target_site, user_id):
    """Make ``target_site`` the site employee-days count toward.

    ``days``: [{employee_id, day}] of employees shown in ``site``'s report. Only
    the site changes: the hours, status and comment stay as they are, as with
    the per-day site choice of the review screen. It works in both directions —
    a day counted elsewhere is brought to this report's site, a day counted
    here is sent to another one. A day with nothing recorded, or already at the
    target, is skipped.

    A moved day is a human decision (``source`` becomes manual, so a later
    automatic extraction does not undo it). The card's approval is left alone,
    as for any report edit.

    All-or-nothing. Returns ``{'revision', 'moved', 'skipped'}``.
    """
    if not isinstance(days, list) or not days:
        raise ReportValidationError([{'message': 'יש לבחור ימים להעברה'}])

    try:
        revision = _lock_revision(business_id, site.id, month)
        if revision.revision != base_revision:
            raise ReportConflict(revision.revision)

        # Legacy overlays become real data first; otherwise a moved day would
        # leave its old overlay behind on this report.
        migrated = apply_pending_adjustments(business_id, site, month)
        changed = any(item['outcome'] in ('applied', 'already_matches') for item in migrated)

        employees = {str(emp.id): emp for emp in _load_source(business_id, site, month)['employees']}
        days_in_month = calendar.monthrange(month.year, month.month)[1]
        errors = []
        wanted = {}
        for item in days:
            employee_key = str(item.get('employee_id')) if isinstance(item, dict) else None
            day = item.get('day') if isinstance(item, dict) else None
            if employee_key not in employees:
                errors.append({'employee_id': employee_key, 'day': day, 'message': 'העובד אינו מופיע בדוח זה'})
            elif isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= days_in_month:
                errors.append({'employee_id': employee_key, 'day': day, 'message': 'יום לא תקין'})
            else:
                wanted[(employee_key, day)] = employees[employee_key]
        if errors:
            raise ReportValidationError(errors)

        writer = _DayWriter(business_id, site, month, list({emp.id for emp in wanted.values()}))
        cards = {card.id: card for card in writer.cards.values()}
        entries = {}
        if cards:
            for entry in WorkCardDayEntry.query.filter(
                WorkCardDayEntry.work_card_id.in_(list(cards)),
                WorkCardDayEntry.day_of_month.in_(list({day for _, day in wanted})),
            ).all():
                entries[(str(cards[entry.work_card_id].employee_id), entry.day_of_month)] = entry

        moves = []
        for (employee_key, day), employee in sorted(wanted.items(), key=lambda item: item[0]):
            entry = entries.get((employee_key, day))
            if entry is None or not day_entry_has_data(entry):
                continue
            card = cards[entry.work_card_id]
            from_site_id = entry.attributed_site_id or card.site_id
            if from_site_id == target_site.id:
                continue
            # NULL means "the card's own site"; only a genuine cross-site day is stored.
            entry.attributed_site_id = None if card.site_id == target_site.id else target_site.id
            entry.source = HUMAN_ENTRY_SOURCE
            entry.updated_by_user_id = user_id
            moves.append((employee, day, from_site_id, entry, card))

        if moves:
            month_label = month.strftime('%Y-%m')
            names = _site_names(business_id, {from_site_id for _, _, from_site_id, _, _ in moves} | {target_site.id})
            for employee, day, from_site_id, entry, card in moves:
                _audit(business_id, site.id, employee.id, user_id, 'REPORT_DAY_MOVED', {
                    'processing_month': month_label, 'day': day,
                    'from_site_id': str(from_site_id), 'from_site_name': names.get(from_site_id),
                    'to_site_id': str(target_site.id), 'to_site_name': names.get(target_site.id),
                    'value': _entry_value(entry),
                }, work_card_id=card.id)
            changed = True
            # The other sites' reports changed too: an editor open on one of
            # them must not save over what it no longer shows.
            touched = ({from_site_id for _, _, from_site_id, _, _ in moves} | {target_site.id}) - {site.id}
            for other_site_id in sorted(touched, key=str):
                other = _lock_revision(business_id, other_site_id, month)
                other.revision += 1
                other.updated_by_user_id = user_id

        if changed:
            revision.revision += 1
            revision.updated_by_user_id = user_id
        result = {'revision': revision.revision, 'moved': len(moves), 'skipped': len(wanted) - len(moves)}
        db.session.commit()
        return result
    except Exception:
        db.session.rollback()
        raise


# --- approving an employee's month from the report ----------------------------

_PENDING_STATUSES = ('NEEDS_REVIEW', 'NEEDS_ASSIGNMENT')


def _shown_days(card):
    """What the report shows from ``card``: {day: (site, hours, status, comment)}."""
    shown = {}
    if card is None:
        return shown
    for entry in WorkCardDayEntry.query.filter_by(work_card_id=card.id).all():
        hours = float(entry.total_hours) if entry.total_hours is not None else None
        if not entry.day_status and hours is None and not entry.comment:
            continue
        shown[entry.day_of_month] = (
            entry.attributed_site_id or card.site_id, hours, entry.day_status or None, entry.comment or None,
        )
    return shown


def _card_created(card):
    return card.created_at.timestamp() if card.created_at else 0


def approve_employee_month(*, business_id, site, month, base_revision, employee_id, user_id, report_type=None):
    """Approve an employee's month from the report, exactly as the report shows it.

    The report shows one card per employee (approved first, then the newest;
    see ``_report_rank``). Approving it must not change a single value: days
    other cards hold that the report never showed are not folded in, unlike
    the review screen's approval, whose table shows those days merged.

    Every other card still waiting for review is approved as superseded. When
    one of those is newer than the shown card, it would rank first afterwards,
    so it is made to hold exactly the shown card's days first. The values the
    report shows are compared before and after; any difference refuses the
    approval.

    A month of manual cards only (made in the report) is approved as the whole
    month, so the missing-cards view counts it as complete.

    Returns ``{'revision', 'approved_card_id', 'superseded'}``.
    """
    try:
        revision = _lock_revision(business_id, site.id, month)
        if revision.revision != base_revision:
            raise ReportConflict(revision.revision)

        # Legacy overlays are part of what the report shows; make them data first.
        apply_pending_adjustments(business_id, site, month)

        employee_key = str(employee_id)
        employees = {str(emp.id): emp for emp in _load_source(business_id, site, month, report_type)['employees']}
        if employee_key not in employees:
            raise ReportValidationError([{'employee_id': employee_key, 'message': 'העובד אינו מופיע בדוח זה'}])
        employee = employees[employee_key]

        cards = WorkCard.query.filter(
            WorkCard.business_id == business_id,
            WorkCard.processing_month == month,
            WorkCard.employee_id == employee.id,
        ).with_for_update().all()
        if not cards:
            raise ReportValidationError([{'employee_id': employee_key, 'message': 'אין לעובד כרטיס עבודה לאישור'}])
        shown_card = sorted(cards, key=_report_rank)[0]
        pending = [c for c in cards if c.review_status in _PENDING_STATUSES and c.id != shown_card.id]
        if shown_card.review_status == 'APPROVED' and not pending:
            raise ReportValidationError([{'employee_id': employee_key, 'message': 'כרטיסי העובד כבר מאושרים'}])

        before = _shown_days(shown_card)
        before_total = shown_card.monthly_total_hours

        # The card the report reads once everything below is approved.
        approved_after = [c for c in cards if c.review_status == 'APPROVED' or c in pending or c is shown_card]
        target = max(approved_after, key=lambda c: (_card_created(c), c is shown_card))
        if target is not shown_card:
            for entry in WorkCardDayEntry.query.filter_by(work_card_id=target.id).all():
                db.session.delete(entry)
            db.session.flush()
            for entry in WorkCardDayEntry.query.filter_by(work_card_id=shown_card.id).all():
                effective_site = entry.attributed_site_id or shown_card.site_id
                db.session.add(WorkCardDayEntry(
                    work_card_id=target.id, day_of_month=entry.day_of_month,
                    from_time=entry.from_time, to_time=entry.to_time,
                    total_hours=entry.total_hours, day_status=entry.day_status, comment=entry.comment,
                    attributed_site_id=None if effective_site == target.site_id else effective_site,
                    # A human value stays protected from later extraction; the
                    # rest is now part of an approved month.
                    source=entry.source if entry.source != 'EXTRACTED' else 'CARRIED_FORWARD',
                    is_valid=True, updated_by_user_id=user_id,
                ))
            target.monthly_total_hours = shown_card.monthly_total_hours
            db.session.flush()

        now = utc_now()
        days_with_data = [
            entry.day_of_month
            for entry in WorkCardDayEntry.query.filter_by(work_card_id=target.id).all()
            if day_entry_has_data(entry)
        ]
        prior_boundary = max((c.approved_through_day or 0 for c in cards if c.review_status == 'APPROVED'), default=0)
        target.approved_through_day = max([prior_boundary, *days_with_data]) or None
        if all(c.source == MANUAL_CARD_SOURCE for c in cards):
            target.approved_through_day = calendar.monthrange(month.year, month.month)[1]

        superseded = []
        for card in [shown_card, target, *pending]:
            if card.review_status == 'APPROVED':
                continue
            card.review_status = 'APPROVED'
            card.approved_by_user_id = user_id
            card.approved_at = now
            if card is not target and card is not shown_card:
                superseded.append(card)
        db.session.flush()

        # Fail closed: the approval may change statuses, never what the report shows.
        after_card = sorted(cards, key=_report_rank)[0]
        if after_card is not target or _shown_days(after_card) != before or after_card.monthly_total_hours != before_total:
            raise RuntimeError('Approving would change the report; nothing was approved')

        _audit(business_id, site.id, employee.id, user_id, 'REPORT_EMPLOYEE_APPROVED', {
            'processing_month': month.strftime('%Y-%m'),
            'shown_card_id': str(shown_card.id),
            'approved_card_id': str(target.id),
            'copied_from_shown_card': target is not shown_card,
            'superseded_card_ids': [str(c.id) for c in superseded],
        }, work_card_id=target.id)

        revision.revision += 1
        revision.updated_by_user_id = user_id
        result = {'revision': revision.revision, 'approved_card_id': str(target.id), 'superseded': len(superseded)}
        db.session.commit()
        return result
    except Exception:
        db.session.rollback()
        raise


# --- legacy adjustments -> day entries ---------------------------------------

def _write_comment(writer, employee_id, day, text, user_id):
    """Make ``text`` the comment of the employee's day at the writer's site
    (empty text removes it). Returns the card. Raises DayWriteBlocked, before
    changing anything, when the employee has no card or the day holds another
    site's data.

    Only the comment changes: the day's value, its source and the card's
    approval are left alone. A day with no entry yet gets an empty one to carry
    the comment.
    """
    card = writer.cards.get(employee_id)
    if card is None:
        # A card holding nothing but a note would make the employee look like
        # they submitted one on the missing-cards view.
        raise DayWriteBlocked(NOTE_WITHOUT_CARD_MESSAGE)
    entry = WorkCardDayEntry.query.filter_by(work_card_id=card.id, day_of_month=day).first()
    writer._at_other_site(card, entry)
    if entry is None:
        if not text:
            return card
        entry = WorkCardDayEntry(
            work_card_id=card.id, day_of_month=day, source=HUMAN_ENTRY_SOURCE, is_valid=True,
            attributed_site_id=None if card.site_id == writer.site.id else writer.site.id,
        )
        db.session.add(entry)
    entry.comment = text or None
    entry.updated_by_user_id = user_id
    db.session.flush()
    return card


def _load_source(business_id, site, month, report_type=None):
    """Attendance data for the site-month with every employee any report shows
    (``report_type``: with every employee that report shows)."""
    return _load_for_report(
        report_type, [site.id], month.strftime('%Y-%m-%d'),
        approved_only=False, include_inactive=True, business_id=business_id,
    )[site.id]


def _shown_values(business_id, site, month):
    """Every non-blank employee-day the reports show for the site-month, legacy
    adjustments included: {(employee_id, day): value}."""
    site_data = load_hours_matrix_for_sites(
        site_ids=[site.id], processing_month=month.strftime('%Y-%m-%d'),
        approved_only=False, include_inactive=True, business_id=business_id,
    )
    site_data = overlay_site_results(site_data, business_id, month, force=True)[site.id]
    shown = {}
    for employee_key, per_day in site_data['matrix'].items():
        for day, hours in per_day.items():
            shown[(employee_key, day)] = _normalise_value({'hours': hours})
    for employee_key, per_day in site_data['status_matrix'].items():
        for day, status in per_day.items():
            shown[(employee_key, day)] = {'hours': None, 'status': status}
    return shown


def pending_adjustment_groups(business_id=None):
    """(business_id, site_id, month) of every site-month with legacy adjustments
    not yet migrated."""
    groups = set()
    for model in (ReportAdjustment, ReportNote):
        query = db.session.query(
            model.business_id, model.site_id, model.processing_month,
        ).filter(model.migrated_at.is_(None))
        if business_id is not None:
            query = query.filter(model.business_id == business_id)
        groups.update(tuple(row) for row in query.distinct())
    return sorted(groups, key=lambda g: (str(g[0]), g[2], str(g[1])))


def apply_pending_adjustments(business_id, site, month):
    """Write the site-month's not-yet-migrated legacy adjustments and notes into
    the work card day entries and stamp them migrated. Stages changes in the
    current transaction; the caller commits or rolls back.

    A legacy note replaces the day's comment on the card (it is what the user
    last wrote about that day in the report). Notes of the same day from both
    report types are joined.

    The reports must come out identical before and after: the values they show
    are compared, and ``MigrationMismatch`` is raised if anything moved (the
    caller must then roll back).

    Returns one outcome dict per adjustment (``kind='value'``) and per noted
    day (``kind='note'``, with ``value``/``previous`` holding the texts):
      applied              written into the day entries
      already_matches      the data already holds this value; just stamped
      skipped_not_in_report  the employee is in no report of this site-month
                           (not applied today either) — left as is
      blocked              the day holds another site's data (or, for a
                           note, the employee has no card) — left as an
                           overlay, so the report keeps showing it
    """
    pending = ReportAdjustment.query.filter(
        ReportAdjustment.site_id == site.id,
        ReportAdjustment.processing_month == month,
        ReportAdjustment.migrated_at.is_(None),
    ).order_by(ReportAdjustment.employee_id, ReportAdjustment.day_of_month).all()
    pending_notes = ReportNote.query.filter(
        ReportNote.site_id == site.id,
        ReportNote.processing_month == month,
        ReportNote.migrated_at.is_(None),
    ).order_by(ReportNote.employee_id, ReportNote.day_of_month, ReportNote.report_type.desc()).all()
    if not pending and not pending_notes:
        return []

    before = _shown_values(business_id, site, month)
    source = _load_source(business_id, site, month)
    employees = {str(emp.id): emp for emp in source['employees']}
    writer = _DayWriter(business_id, site, month, [emp.id for emp in employees.values()])
    month_label = month.strftime('%Y-%m')
    now = utc_now()

    outcomes = []
    for adjustment in pending:
        employee_key = str(adjustment.employee_id)
        employee = employees.get(employee_key)
        value = _adjustment_value(adjustment)
        outcome = {
            'kind': 'value',
            'employee_id': employee_key,
            'employee_name': employee.full_name if employee else None,
            'day': adjustment.day_of_month,
            'value': value,
            'previous': None,
            'created_manual_card': False,
        }
        outcomes.append(outcome)
        if employee is None:
            outcome['outcome'] = 'skipped_not_in_report'
            continue
        current = source_value(source, employee_key, adjustment.day_of_month)
        outcome['previous'] = current
        if current == value:
            adjustment.migrated_at = now
            outcome['outcome'] = 'already_matches'
            continue
        cards_before = len(writer.created_cards)
        try:
            card = writer.write(employee.id, adjustment.day_of_month, value, adjustment.updated_by_user_id)
        except DayWriteBlocked:
            outcome['outcome'] = 'blocked'
            continue
        adjustment.migrated_at = now
        outcome['outcome'] = 'applied'
        outcome['created_manual_card'] = len(writer.created_cards) > cards_before
        _audit(business_id, site.id, employee.id, adjustment.updated_by_user_id, 'REPORT_ADJUSTMENT_MIGRATED', {
            'processing_month': month_label, 'day': adjustment.day_of_month,
            'previous_value': current, 'new_value': value,
        }, work_card_id=card.id if card else None)

    # Notes, after the values so a manual card created above can carry them.
    notes_by_day = {}
    for note in pending_notes:
        notes_by_day.setdefault((note.employee_id, note.day_of_month), []).append(note)
    for (employee_id, day), day_notes in notes_by_day.items():
        employee = employees.get(str(employee_id))
        text = '\n'.join(dict.fromkeys(note.text.strip() for note in day_notes if note.text.strip()))
        outcome = {
            'kind': 'note', 'employee_id': str(employee_id),
            'employee_name': employee.full_name if employee else None,
            'day': day, 'value': text, 'previous': None, 'created_manual_card': False,
        }
        outcomes.append(outcome)
        if employee is None:
            outcome['outcome'] = 'skipped_not_in_report'
            continue
        current = source.get('comment_matrix', {}).get(str(employee_id), {}).get(day) or ''
        outcome['previous'] = current
        if current != text:
            try:
                card = _write_comment(writer, employee.id, day, text, day_notes[0].updated_by_user_id)
            except DayWriteBlocked:
                outcome['outcome'] = 'blocked'
                continue
            _audit(business_id, site.id, employee.id, day_notes[0].updated_by_user_id, 'REPORT_NOTE_MIGRATED', {
                'processing_month': month_label, 'day': day, 'previous_text': current, 'new_text': text,
            }, work_card_id=card.id)
        outcome['outcome'] = 'applied' if current != text else 'already_matches'
        for note in day_notes:
            note.migrated_at = now

    db.session.flush()
    after = _shown_values(business_id, site, month)
    if before != after:
        raise MigrationMismatch([
            {'employee_id': key[0], 'day': key[1], 'before': before.get(key), 'after': after.get(key)}
            for key in sorted(set(before) | set(after), key=lambda k: (k[0], k[1]))
            if before.get(key) != after.get(key)
        ])
    return outcomes


# --- saving -----------------------------------------------------------------

def _lock_revision(business_id, site_id, month):
    """Fetch the site-month revision row with a row lock, creating it if needed.
    Serialises concurrent saves of the same report."""
    db.session.execute(
        pg_insert(ReportRevision.__table__)
        .values(business_id=business_id, site_id=site_id, processing_month=month, revision=0)
        .on_conflict_do_nothing(constraint='uq_report_revisions_site_month')
    )
    return (
        ReportRevision.query
        .filter_by(site_id=site_id, processing_month=month)
        .with_for_update()
        .one()
    )


def save_report_changes(*, business_id, site, month, report_type, base_revision, cells, notes, user_id):
    """Persist a batch of cell and note changes atomically.

    ``cells``: [{employee_id, day, value, expected?}] writes the value into the
    employee's work card day entry. ``expected`` is the value the editor was
    showing; when given and the data has changed since, the cell is rejected
    instead of overwriting someone else's edit. ``{.., reset: true}`` drops a
    legacy adjustment that could not be migrated (there is no other "original"
    to reset to any more).
    ``notes``: [{employee_id, day, text}] sets the day's comment on the work
    card; empty text removes it.

    All-or-nothing: on a validation error or a revision mismatch nothing is
    written. Returns ``{'revision', 'created_manual_cards'}``.
    """
    if report_type not in REPORT_TYPES:
        raise ValueError(f'Unknown report type: {report_type}')
    if not isinstance(cells, list) or not isinstance(notes, list):
        raise ReportValidationError([{'message': 'cells and notes must be lists'}])

    try:
        revision = _lock_revision(business_id, site.id, month)
        if revision.revision != base_revision:
            raise ReportConflict(revision.revision)

        # Edits saved by the old editor become real data first, so everything
        # below works against one source of truth.
        migrated = apply_pending_adjustments(business_id, site, month)
        changed = any(item['outcome'] in ('applied', 'already_matches') for item in migrated)

        options = REPORT_LOAD_OPTIONS[report_type]
        site_data = _load_for_report(
            report_type, [site.id], month.strftime('%Y-%m-%d'),
            options['approved_only'], options['include_inactive'], business_id,
        )[site.id]
        employees = {str(emp.id): emp for emp in site_data['employees']}
        days_in_month = calendar.monthrange(month.year, month.month)[1]
        # Legacy adjustments that could not be migrated still overlay the report.
        legacy_scope = [emp.id for emp in employees.values()] if report_type == REPORT_SALARY else None
        day_sites = site_data.get('day_sites', {})
        leftover = {
            (str(adj.employee_id), adj.day_of_month): adj
            for adj in ReportAdjustment.query.filter(
                ReportAdjustment.business_id == business_id,
                _legacy_scope(ReportAdjustment, [site.id], legacy_scope),
                ReportAdjustment.processing_month == month,
                ReportAdjustment.migrated_at.is_(None),
            ).order_by(ReportAdjustment.updated_at, ReportAdjustment.id).all()
            # As overlaid: not on a day that holds another site's data.
            if legacy_scope is None
            or day_sites.get(str(adj.employee_id), {}).get(adj.day_of_month) in (None, adj.site_id)
        }

        errors = []

        def locate(item):
            employee_key = str(item.get('employee_id')) if isinstance(item, dict) else None
            day = item.get('day') if isinstance(item, dict) else None
            if employee_key not in employees:
                errors.append({'employee_id': employee_key, 'day': day, 'message': 'העובד אינו מופיע בדוח זה'})
                return None
            if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= days_in_month:
                errors.append({'employee_id': employee_key, 'day': day, 'message': 'יום לא תקין'})
                return None
            return employee_key, day

        parsed_cells = {}
        for item in cells:
            located = locate(item)
            if located is None:
                continue
            if item.get('reset'):
                parsed_cells[located] = None
                continue
            try:
                value = parse_cell_value(item.get('value'))
                # A cell under a leftover legacy adjustment shows that value, not
                # the data, so there is nothing meaningful to compare against.
                if 'expected' in item and located not in leftover:
                    if parse_cell_value(item.get('expected')) != source_value(site_data, *located):
                        raise ValueError(STALE_VALUE_MESSAGE)
                parsed_cells[located] = value
            except ValueError as exc:
                errors.append({'employee_id': located[0], 'day': located[1], 'message': str(exc)})

        parsed_notes = {}
        for item in notes:
            located = locate(item)
            if located is None:
                continue
            text = item.get('text')
            text = text.strip() if isinstance(text, str) else ''
            if len(text) > MAX_NOTE_LENGTH:
                errors.append({
                    'employee_id': located[0], 'day': located[1], 'field': 'note',
                    'message': f'ההערה ארוכה מדי (עד {MAX_NOTE_LENGTH} תווים)',
                })
                continue
            parsed_notes[located] = text

        if errors:
            raise ReportValidationError(errors)

        month_label = month.strftime('%Y-%m')
        writer = _DayWriter(
            business_id, site, month, [emp.id for emp in employees.values()],
            keep_day_site=report_type == REPORT_SALARY,
        )

        for (employee_key, day), new_value in parsed_cells.items():
            employee = employees[employee_key]
            source = source_value(site_data, employee_key, day)
            adjustment = leftover.get((employee_key, day))
            shown = _adjustment_value(adjustment) if adjustment else source
            if adjustment is not None:
                # The user's decision replaces the legacy adjustment either way.
                db.session.delete(adjustment)
                changed = True
            target = source if new_value is None else new_value
            if target != source:
                try:
                    card = writer.write(employee.id, day, target, user_id)
                except DayWriteBlocked as exc:
                    errors.append({'employee_id': employee_key, 'day': day, 'message': str(exc)})
                    continue
                changed = True
            elif adjustment is None:
                continue
            else:
                card = writer.cards.get(employee.id)
            _audit(business_id, site.id, employee.id, user_id, 'REPORT_DAY_EDIT', {
                'processing_month': month_label, 'day': day, 'report_type': report_type,
                'previous_value': shown, 'new_value': target,
            }, work_card_id=card.id if card else None)

        if errors:
            raise ReportValidationError(errors)

        # A note is the work card's day comment. A legacy report note that could
        # not be migrated is still shown appended to it; saving the cell's note
        # replaces both with the text the user now sees.
        leftover_notes = {}
        for note in ReportNote.query.filter(
            ReportNote.business_id == business_id,
            _legacy_scope(ReportNote, [site.id], legacy_scope), ReportNote.processing_month == month,
            ReportNote.migrated_at.is_(None),
        ).all():
            leftover_notes.setdefault((str(note.employee_id), note.day_of_month), []).append(note)
        card_comments = site_data.get('comment_matrix', {})
        for (employee_key, day), text in parsed_notes.items():
            employee = employees[employee_key]
            old_notes = leftover_notes.get((employee_key, day), [])
            card_comment = card_comments.get(employee_key, {}).get(day) or ''
            shown_text = '\n'.join(part for part in (
                card_comment, *(n.text for n in old_notes if n.report_type == report_type),
            ) if part)
            if text == shown_text:
                continue
            try:
                card = _write_comment(writer, employee.id, day, text, user_id)
            except DayWriteBlocked as exc:
                errors.append({'employee_id': employee_key, 'day': day, 'field': 'note', 'message': str(exc)})
                continue
            for note in old_notes:
                note.migrated_at = utc_now()
            changed = True
            _audit(business_id, site.id, employee.id, user_id, 'REPORT_NOTE', {
                'processing_month': month_label, 'day': day, 'report_type': report_type,
                'previous_text': shown_text, 'new_text': text,
            }, work_card_id=card.id)

        if errors:
            raise ReportValidationError(errors)

        if changed:
            revision.revision += 1
            revision.updated_by_user_id = user_id
            # A Salary edit of a day worked at another site changed that site's
            # reports too: an editor open on one of them must not save over
            # what it no longer shows.
            for other_site_id in sorted(writer.other_site_ids - {site.id}, key=str):
                other = _lock_revision(business_id, other_site_id, month)
                other.revision += 1
                other.updated_by_user_id = user_id
        result = {'revision': revision.revision, 'created_manual_cards': len(writer.created_cards)}
        db.session.commit()
        return result
    except Exception:
        db.session.rollback()
        raise
