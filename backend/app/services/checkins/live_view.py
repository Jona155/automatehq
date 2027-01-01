"""The Live hours page: one site's month as the employees reported it on
WhatsApp, next to what the reports show for the same days.

"What the reports show" is read with the reports' own loader
(``load_report_site_data``, Summary layout), so a day is compared with exactly
the value the Summary report would print for it at this site.
"""
from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, time
from typing import Any, Dict, List, Optional

from ...extensions import db
from ...models.checkins import (
    CheckinDayReport,
    CheckinEmployeeState,
    CheckinMessage,
    CheckinPrompt,
    CheckinSettings,
    PROMPT_ANSWERED,
    PROMPT_FAILED,
    PROMPT_NO_REPLY,
    PROMPT_SENT,
    REPORT_APPROVED,
    REPORT_CONFIRMED,
    REPORT_NEEDS_REVIEW,
)
from ...models.sites import Employee, Site
from ..sites import report_adjustments_service as reports
from ..sites.multi_site_hours import load_multi_site_hours
from ..sites.report_export import STATUS_DAY_LABELS
from . import settings_service as cfg
from . import time_parser as tp

logger = logging.getLogger(__name__)

# Cell states
SELF = 'SELF'                    # only the employee's answer (normal until the card arrives)
APPROVED = 'APPROVED'            # an admin approved the answer into the reports
MATCH = 'MATCH'                  # the reports agree with the answer
DIFFERENT = 'DIFFERENT'          # both exist and disagree
REPORT_ONLY = 'REPORT_ONLY'      # the reports have the day, the employee never reported it
NO_ANSWER = 'NO_ANSWER'          # asked, never answered
WAITING = 'WAITING'              # asked, the answer is still open
NEEDS_REVIEW = 'NEEDS_REVIEW'    # the answer could not be read
NOT_SENT = 'NOT_SENT'            # the question could not be delivered
PARTIAL = 'PARTIAL'              # only the start or only the finish was reported
OTHER_SITE = 'OTHER_SITE'        # the reports count this day at another site

# Hours within this of each other count as the same day (half an hour).
MATCH_TOLERANCE_HOURS = 0.5
SELF_STATUSES = (tp.SICK, tp.VACATION, tp.NOT_WORKED)
SELF_STATUS_LABELS = {**STATUS_DAY_LABELS, tp.NOT_WORKED: 'לא עבד'}
MAX_MANUAL_HOURS = 24


class LiveViewError(Exception):
    """A request the page should show as a message (Hebrew)."""


class NotEnabled(Exception):
    """The site does not take check-ins: nothing of it is shown."""


def enabled_sites(business_id) -> List[Site]:
    ids = set(cfg.enabled_site_ids(business_id))
    return [site for site in cfg.candidate_sites(business_id) if site.id in ids]


def require_site(business_id, site_id) -> Site:
    site = Site.query.filter_by(id=site_id, business_id=business_id).first()
    if site is None:
        raise LookupError('Site not found')
    if site.id not in set(cfg.enabled_site_ids(business_id)):
        raise NotEnabled()
    return site


def _hhmm(value: Optional[time]) -> Optional[str]:
    return value.strftime('%H:%M') if value else None


def _self_json(row: CheckinDayReport, texts: Dict[Any, str]) -> Dict[str, Any]:
    return {
        'from_time': _hhmm(row.from_time),
        'to_time': _hhmm(row.to_time),
        'hours': float(row.total_hours) if row.total_hours is not None else None,
        'status': row.day_status,
        'state': row.state,
        'text': texts.get(row.source_message_id),
        'edited_by_admin': row.updated_by_user_id is not None,
    }


def _same(self_row: CheckinDayReport, report_value: Dict[str, Any]) -> bool:
    if report_value['status'] or self_row.day_status:
        return report_value['status'] == self_row.day_status
    if report_value['hours'] is None or self_row.total_hours is None:
        return False
    return abs(float(self_row.total_hours) - report_value['hours']) <= MATCH_TOLERANCE_HOURS


def _state(self_row, report_value, prompt, other_site) -> Optional[str]:
    has_report = report_value['hours'] is not None or report_value['status'] is not None
    if self_row is not None:
        if self_row.state == REPORT_NEEDS_REVIEW:
            return NEEDS_REVIEW
        if self_row.state == REPORT_APPROVED:
            return APPROVED
        if not self_row.day_status and (self_row.from_time is None or self_row.to_time is None):
            # Half a day cannot be compared with the report yet.
            return PARTIAL
        if has_report:
            return MATCH if _same(self_row, report_value) else DIFFERENT
        return SELF
    if has_report:
        return REPORT_ONLY
    if other_site:
        return OTHER_SITE
    # ``prompt`` is the set of statuses of the day's questions (one or two).
    if prompt:
        if prompt & {PROMPT_SENT, PROMPT_ANSWERED}:
            return WAITING
        if PROMPT_NO_REPLY in prompt:
            return NO_ANSWER
        if PROMPT_FAILED in prompt:
            return NOT_SENT
    return None


def build(business_id, site: Site, month: date, today: date) -> Dict[str, Any]:
    month = month.replace(day=1)
    days_in_month = calendar.monthrange(month.year, month.month)[1]
    settings = cfg.get_settings(business_id) or CheckinSettings(business_id=business_id)

    reports_available = True
    try:
        options = reports.REPORT_LOAD_OPTIONS[reports.REPORT_SUMMARY]
        site_data = reports.load_report_site_data(
            [site.id], month.strftime('%Y-%m-%d'), options['approved_only'], options['include_inactive'],
            business_id, reports.REPORT_SUMMARY,
        )[site.id]
    except Exception:  # noqa: BLE001 - the live view still has its own half to show
        logger.exception('[Checkins] could not load the reports for the live view')
        db.session.rollback()
        reports_available = False
        site_data = {'employees': [], 'matrix': {}, 'status_matrix': {}, 'other_site_days': {}}

    self_rows = CheckinDayReport.query.filter_by(
        business_id=business_id, site_id=site.id, processing_month=month).all()
    month_end = month.replace(day=days_in_month)
    prompts = CheckinPrompt.query.filter(
        CheckinPrompt.business_id == business_id, CheckinPrompt.site_id == site.id,
        CheckinPrompt.work_date >= month, CheckinPrompt.work_date <= month_end,
        CheckinPrompt.dry_run.is_(False),
    ).all()
    texts = dict(CheckinMessage.query.with_entities(CheckinMessage.id, CheckinMessage.text).filter(
        CheckinMessage.id.in_([row.source_message_id for row in self_rows if row.source_message_id])))

    by_employee_self: Dict[Any, Dict[int, CheckinDayReport]] = {}
    for row in self_rows:
        by_employee_self.setdefault(row.employee_id, {})[row.day_of_month] = row
    by_employee_prompt: Dict[Any, Dict[int, set]] = {}
    for prompt in prompts:
        by_employee_prompt.setdefault(prompt.employee_id, {}).setdefault(prompt.work_date.day, set()).add(prompt.status)

    # Everyone the Summary report lists, the site's active employees, and
    # anyone who answered or was asked here this month.
    people = {emp.id: emp for emp in site_data['employees']}
    extra_ids = (set(by_employee_self) | set(by_employee_prompt)) - set(people)
    query = Employee.query.filter(Employee.business_id == business_id)
    for emp in query.filter((Employee.id.in_(extra_ids)) | ((Employee.site_id == site.id) & Employee.is_active.is_(True))):
        people.setdefault(emp.id, emp)
    paused = {
        row.employee_id: row for row in CheckinEmployeeState.query.filter(
            CheckinEmployeeState.employee_id.in_(list(people)), CheckinEmployeeState.paused_at.isnot(None))
    } if people else {}

    # The monthly-hours alert is about the employee, not the site: what they
    # reported at other sites this month counts toward it too.
    other_site_self_hours: Dict[Any, float] = {}
    if people:
        for row in CheckinDayReport.query.filter(
            CheckinDayReport.business_id == business_id,
            CheckinDayReport.processing_month == month,
            CheckinDayReport.employee_id.in_(list(people)),
            CheckinDayReport.site_id != site.id,
            CheckinDayReport.state != REPORT_NEEDS_REVIEW,
            CheckinDayReport.total_hours.isnot(None),
        ):
            other_site_self_hours[row.employee_id] = other_site_self_hours.get(row.employee_id, 0.0) + float(row.total_hours)
    # Employees whose month (by the reports) is split between sites.
    multi_site = load_multi_site_hours(
        business_id, month, list(people), approved_only=options['approved_only'],
    ) if reports_available and people else {}

    daily_limit = float(settings.daily_hours_threshold or 12)
    monthly_limit = float(settings.monthly_hours_threshold or 236)
    missing_limit = int(settings.missing_days_threshold or 3)

    rows, alerts, review = [], [], []
    counts = {state: 0 for state in (SELF, APPROVED, MATCH, DIFFERENT, REPORT_ONLY, NO_ANSWER, WAITING,
                                     NEEDS_REVIEW, NOT_SENT, OTHER_SITE, PARTIAL)}
    total_self_hours = 0.0
    for emp in sorted(people.values(), key=lambda e: e.full_name or ''):
        key = str(emp.id)
        other_days = set(site_data.get('other_site_days', {}).get(key, []))
        cells, self_hours, report_hours = [], 0.0, 0.0
        missing_days, long_days = [], []
        for day in range(1, days_in_month + 1):
            self_row = by_employee_self.get(emp.id, {}).get(day)
            prompt = by_employee_prompt.get(emp.id, {}).get(day)
            report_value = reports.source_value(site_data, key, day)
            state = _state(self_row, report_value, prompt, day in other_days)
            if report_value['hours'] is not None:
                report_hours += report_value['hours']
            if state is None:
                continue
            counts[state] += 1
            cell: Dict[str, Any] = {'day': day, 'state': state}
            if self_row is not None:
                cell['self'] = _self_json(self_row, texts)
                if state != NEEDS_REVIEW and self_row.total_hours is not None:
                    hours = float(self_row.total_hours)
                    self_hours += hours
                    if hours > daily_limit:
                        long_days.append(day)
                if state == NEEDS_REVIEW:
                    review.append({'employee_id': key, 'full_name': emp.full_name, 'day': day,
                                   'text': texts.get(self_row.source_message_id)})
            if report_value['hours'] is not None or report_value['status'] is not None:
                cell['report'] = report_value
            if state == NO_ANSWER or (self_row is not None and self_row.day_status == tp.NOT_WORKED
                                      and state != NEEDS_REVIEW):
                missing_days.append(day)
            cells.append(cell)
        total_self_hours += self_hours
        rows.append({
            'employee_id': key,
            'full_name': emp.full_name,
            'passport_id': emp.passport_id,
            'is_active': bool(emp.is_active),
            'paused': emp.id in paused,
            'self_hours': round(self_hours, 2),
            'report_hours': round(report_hours, 2),
            'multi_site_hours': multi_site.get(key),
            'cells': cells,
        })
        base = {'employee_id': key, 'full_name': emp.full_name}
        if len(missing_days) >= missing_limit:
            alerts.append({**base, 'kind': 'MISSING_DAYS', 'count': len(missing_days), 'days': missing_days})
        if long_days:
            alerts.append({**base, 'kind': 'LONG_DAY', 'count': len(long_days), 'days': long_days})
        month_self_hours = self_hours + other_site_self_hours.get(emp.id, 0.0)
        if month_self_hours >= monthly_limit:
            alert = {**base, 'kind': 'MONTH_HOURS', 'hours': round(month_self_hours, 2)}
            if emp.id in other_site_self_hours:
                alert['site_hours'] = round(self_hours, 2)
            alerts.append(alert)
        if emp.id in paused and paused[emp.id].paused_reason == 'NO_REPLY':
            alerts.append({**base, 'kind': 'NOT_ANSWERING'})

    today_prompts = [p for p in prompts if p.work_date == today and p.status in (PROMPT_SENT, PROMPT_ANSWERED, PROMPT_NO_REPLY)]
    return {
        'site': {'id': str(site.id), 'name': site.site_name},
        'month': month.strftime('%Y-%m'),
        'days_in_month': days_in_month,
        'today': today.isoformat(),
        'weekdays': [date(month.year, month.month, d).weekday() for d in range(1, days_in_month + 1)],
        'work_weekdays': list(settings.work_weekdays or []),
        'reports_available': reports_available,
        'employees': rows,
        'counts': counts,
        'tiles': {
            # Employees, not questions: a day may hold two questions each.
            'asked_today': len({p.employee_id for p in today_prompts}),
            'answered_today': len({p.employee_id for p in today_prompts if p.status == PROMPT_ANSWERED}),
            'self_hours': round(total_self_hours, 2),
            'employees_with_alerts': len({a['employee_id'] for a in alerts}),
            'to_decide': counts[NEEDS_REVIEW] + counts[DIFFERENT],
        },
        'alerts': alerts,
        'review': review,
        'thresholds': {'daily_hours': daily_limit, 'monthly_hours': monthly_limit, 'missing_days': missing_limit},
        'status_labels': SELF_STATUS_LABELS,
    }


def _parse_clock(value, label) -> time:
    try:
        return datetime.strptime(str(value), '%H:%M').time()
    except (TypeError, ValueError):
        raise LiveViewError(f'{label}: שעה לא תקינה')


def set_day(business_id, site: Site, employee_id, day: date, payload: Dict[str, Any], user_id, today: date):
    """An admin sets, corrects or clears what is recorded for an employee's day
    (also how a "needs review" day is settled)."""
    if day > today:
        raise LiveViewError('לא ניתן לעדכן יום עתידי')
    employee = Employee.query.filter_by(id=employee_id, business_id=business_id).first()
    if employee is None:
        raise LookupError('Employee not found')
    month = day.replace(day=1)
    row = CheckinDayReport.query.filter_by(employee_id=employee.id, processing_month=month, day_of_month=day.day).first()
    if row is not None and row.state == REPORT_APPROVED:
        raise LiveViewError('היום כבר אושר לדוחות ואינו ניתן לשינוי כאן')
    if row is not None and row.site_id != site.id:
        raise LiveViewError('היום הזה דווח באתר אחר')

    if payload.get('clear'):
        if row is not None:
            db.session.delete(row)
        db.session.flush()
        return None

    status = payload.get('day_status') or None
    if status is not None:
        if status not in SELF_STATUSES:
            raise LiveViewError('סטטוס לא תקין')
        start = end = hours = None
    else:
        start = _parse_clock(payload.get('from_time'), 'שעת התחלה')
        end = _parse_clock(payload.get('to_time'), 'שעת סיום')
        minutes = ((end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)) % (24 * 60)
        if minutes == 0:
            raise LiveViewError('שעת ההתחלה והסיום זהות')
        hours = round(minutes / 60, 2)
        if hours > MAX_MANUAL_HOURS:
            raise LiveViewError('משך המשמרת ארוך מדי')

    if row is None:
        row = CheckinDayReport(business_id=business_id, employee_id=employee.id, site_id=site.id,
                               processing_month=month, day_of_month=day.day)
        db.session.add(row)
    row.from_time, row.to_time, row.total_hours, row.day_status = start, end, hours, status
    row.state = REPORT_CONFIRMED
    row.confidence = None
    row.updated_by_user_id = user_id
    db.session.flush()
    return row
