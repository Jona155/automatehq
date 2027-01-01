"""Who is asked today, and when.

``decide_day`` works out, without writing anything, what happens to every
employee of the sites that have check-ins on: asked, or skipped and why.
``plan_due`` turns the ones whose ask time has come into ``checkin_prompts``
rows — one per employee per date per question (``settings_service.slots``: one
after the shift, or a morning and an evening one), so running it again changes
nothing.

Sending is a separate step (the channel); a prompt planned in dry-run mode is
never sent.
"""
from __future__ import annotations

import calendar
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError

from ...extensions import db
from ...models.absences import AbsenceEmployeeDaySettings, AbsenceMonthSettings
from ...models.checkins import (
    KIND_DAY, MODE_OFF, PROMPT_ANSWERED, PROMPT_NO_REPLY, PROMPT_PLANNED, PROMPT_SENT, PROMPT_SKIPPED,
    CheckinEmployeeState, CheckinPrompt, CheckinSettings,
)
from ...models.sites import Employee
from ..missing_cards_service import _LOCAL_TZ, normalize_phone_to_whatsapp
from . import is_enabled
from . import settings_service as cfg

ASK = 'ASK'
SKIP_NO_PHONE = 'NO_PHONE'
SKIP_SHARED_PHONE = 'SHARED_PHONE'
SKIP_PAUSED = 'PAUSED'
SKIP_NOT_WORKING = 'NOT_WORKING'   # the employee's own non-working day
SKIP_CAP = 'CAP'

# A question is not sent more than this long after its ask time (a worker that
# was down at 18:00 must not message people at midnight).
LATEST_SEND_AFTER = timedelta(hours=3)

_COUNTED_STATUSES = (PROMPT_SENT, PROMPT_ANSWERED, PROMPT_NO_REPLY)


@dataclass
class Decision:
    employee: Employee
    site_id: Any
    ask_time: time
    action: str            # ASK or a SKIP_* reason
    chat_id: Optional[str] = None


def local_now() -> datetime:
    return datetime.now(_LOCAL_TZ)


def _month_start(day: date) -> date:
    return day.replace(day=1)


def is_working_day(settings: CheckinSettings, day: date) -> bool:
    """Per the account: its working weekdays, minus the month's ignored days
    (the same list the absences report uses for holidays)."""
    if day.weekday() not in (settings.work_weekdays or []):
        return False
    month = AbsenceMonthSettings.query.filter_by(
        business_id=settings.business_id, processing_month=_month_start(day),
    ).first()
    return not (month and day.day in (month.ignored_days or []))


def messages_used(business_id, day: date) -> int:
    """Questions and their follow-ups (reminder, sick-day question) actually
    sent in ``day``'s month, plus the questions waiting to go out."""
    first = _month_start(day)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    in_month = (CheckinPrompt.business_id == business_id, CheckinPrompt.work_date.between(first, last))
    per_prompt = 1 + CheckinPrompt.reminders_sent + case((CheckinPrompt.sick_asked_at.isnot(None), 1), else_=0)
    sent = db.session.query(func.coalesce(func.sum(per_prompt), 0)).filter(
        *in_month, CheckinPrompt.status.in_(_COUNTED_STATUSES)).scalar()
    waiting = CheckinPrompt.query.filter(
        *in_month, CheckinPrompt.status == PROMPT_PLANNED, CheckinPrompt.dry_run.is_(False)).count()
    return int(sent) + waiting


def decide_day(settings: CheckinSettings, day: date, check_calendar: bool = True) -> List[Decision]:
    """Every employee of the enabled sites and what happens to them on ``day``.
    Empty when the account is off or ``day`` is not a working day
    (``check_calendar=False`` answers "who could be asked at all")."""
    if settings.mode == MODE_OFF or (check_calendar and not is_working_day(settings, day)):
        return []
    business_id = settings.business_id
    site_ids = cfg.enabled_site_ids(business_id, settings)
    if not site_ids:
        return []
    rows = cfg.site_rows(business_id)
    employees = Employee.query.filter(
        Employee.business_id == business_id, Employee.is_active.is_(True), Employee.site_id.in_(site_ids),
    ).order_by(Employee.full_name).all()
    if not employees:
        return []
    employee_ids = [e.id for e in employees]

    # A phone number used by more than one active employee of the business
    # cannot tell us who is answering.
    phones = Counter(
        chat for chat in (
            normalize_phone_to_whatsapp(phone) for (phone,) in
            Employee.query.with_entities(Employee.phone_number).filter(
                Employee.business_id == business_id, Employee.is_active.is_(True),
            )
        ) if chat
    )
    paused = {
        row.employee_id for row in CheckinEmployeeState.query.filter(
            CheckinEmployeeState.employee_id.in_(employee_ids), CheckinEmployeeState.paused_at.isnot(None),
        )
    }
    own_days_off = {
        row.employee_id for row in AbsenceEmployeeDaySettings.query.filter(
            AbsenceEmployeeDaySettings.business_id == business_id,
            AbsenceEmployeeDaySettings.processing_month == _month_start(day),
            AbsenceEmployeeDaySettings.employee_id.in_(employee_ids),
        ) if day.day in (row.ignored_days or [])
    }

    decisions = []
    for employee in employees:
        ask_time = settings.ask_time  # one time for every site
        chat_id = normalize_phone_to_whatsapp(employee.phone_number)
        if employee.id in paused:
            action = SKIP_PAUSED
        elif employee.id in own_days_off:
            action = SKIP_NOT_WORKING
        elif not chat_id:
            action = SKIP_NO_PHONE
        elif phones[chat_id] > 1:
            action = SKIP_SHARED_PHONE
        else:
            action = ASK
        decisions.append(Decision(employee, employee.site_id, ask_time, action, chat_id))
    return decisions


def plan_business(settings: CheckinSettings, now: datetime) -> Dict[str, int]:
    """Create today's prompts for the questions whose ask time has come."""
    today = now.date()
    counts = {'planned': 0, 'skipped': 0}
    due = []
    for kind, ask_time in cfg.slots(settings):
        ask_at = datetime.combine(today, ask_time, tzinfo=now.tzinfo)
        if ask_at <= now <= ask_at + LATEST_SEND_AFTER:
            due.append((kind, ask_at))
    if not due:
        return counts
    decisions = decide_day(settings, today)
    if not decisions:
        return counts
    existing: Dict[Any, set] = {}
    for employee_id, kind in CheckinPrompt.query.with_entities(CheckinPrompt.employee_id, CheckinPrompt.kind).filter(
        CheckinPrompt.business_id == settings.business_id, CheckinPrompt.work_date == today,
    ):
        existing.setdefault(employee_id, set()).add(kind)
    used = messages_used(settings.business_id, today)
    for kind, ask_at in due:
        counts = _plan_slot(settings, decisions, kind, ask_at, existing, used, counts)
        used += counts.pop('_used')
    db.session.commit()
    return counts


def _plan_slot(settings, decisions, kind, ask_at, existing, used, counts) -> Dict[str, int]:
    today, added = ask_at.date(), 0
    for decision in decisions:
        kinds = existing.get(decision.employee.id, set())
        # The schedule was changed during the day: someone already asked for the
        # whole day is not asked again in parts, and the other way round.
        if kind in kinds or (kinds and (kind == KIND_DAY or KIND_DAY in kinds)):
            continue
        action = decision.action
        if action == ASK and not settings.dry_run:
            if used + added >= settings.monthly_message_cap:
                action = SKIP_CAP
            else:
                added += 1
        prompt = CheckinPrompt(
            business_id=settings.business_id, employee_id=decision.employee.id, site_id=decision.site_id,
            work_date=today, kind=kind, planned_for=ask_at, dry_run=settings.dry_run, channel=settings.channel,
            status=PROMPT_PLANNED if action == ASK else PROMPT_SKIPPED,
            skip_reason=None if action == ASK else action,
        )
        try:
            # A savepoint per row: another worker may have planned the same employee.
            with db.session.begin_nested():
                db.session.add(prompt)
        except IntegrityError:
            continue
        existing.setdefault(decision.employee.id, set()).add(kind)
        counts['planned' if action == ASK else 'skipped'] += 1
    return {**counts, '_used': added}


def plan_due(now: Optional[datetime] = None, business_id=None) -> Dict[str, int]:
    """One scheduler tick, for every account with check-ins on (or just one)."""
    totals = {'planned': 0, 'skipped': 0}
    if not is_enabled():
        return totals
    now = now or local_now()
    query = CheckinSettings.query.filter(CheckinSettings.mode != MODE_OFF)
    if business_id is not None:
        query = query.filter(CheckinSettings.business_id == business_id)
    for settings in query.all():
        counts = plan_business(settings, now)
        for key in totals:
            totals[key] += counts[key]
    return totals
