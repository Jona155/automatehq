"""Sending the planned check-in questions over the WhatsApp listener.

A prompt is marked ``SENT`` and committed before the message goes out, so a
crash or a second worker can never send the same question twice. What the
listener answers decides the rest: not connected, not running at all
(connection refused) or too many sends waiting →
back to ``PLANNED`` and tried again every 5 minutes while the day's window is open;
number not on WhatsApp or any other refusal → ``FAILED``; a timeout → stays
``SENT`` (it may have gone out, and asking twice is worse than not at all).

A question nobody answered can be followed up (``send_followups``): one
reminder after the account's ``reminder_minutes``, and for the morning question
one sick-day question after the same wait again. Each follow-up is counted on
the prompt before it goes out, so none is ever sent twice either.

Pacing. The number is a linked WhatsApp device, not the Business API, and what
gets such a number restricted is volume, bursts, machine-regular timing and
people who never answer. So: the listener spaces sends 3–8 seconds apart and
holds the request while it waits; this module sends one at a time, adds its own
random pause after each (``CHECKIN_SEND_GAP_SECONDS``), sends a bounded batch
per tick, and stops following up employees who ignored whole days.
"""
from __future__ import annotations

import logging
import os
import random
import time as _time
from datetime import datetime, timedelta
from typing import Callable, Dict, Optional

from ...extensions import db
from ...models.business import Business
from ...models.checkins import (
    CHANNEL_LISTENER,
    CheckinChannelState,
    CheckinDayReport,
    CheckinEmployeeState,
    CheckinPrompt,
    CheckinSettings,
    KIND_START,
    MODE_OFF,
    PROMPT_ANSWERED,
    PROMPT_FAILED,
    PROMPT_NO_REPLY,
    PROMPT_PLANNED,
    PROMPT_SENT,
    PROMPT_SKIPPED,
    REPORT_APPROVED,
)
from ...models.sites import Employee
from ..missing_cards_service import normalize_phone_to_whatsapp
from ..whatsapp_listener_client import (
    WhatsAppListenerClient,
    WhatsAppNotConnectedError,
    WhatsAppRateLimitedError,
    WhatsAppSendUncertainError,
)
from . import is_enabled, settings_service as cfg, texts
from .scheduler import LATEST_SEND_AFTER, local_now, messages_used

logger = logging.getLogger(__name__)

# Each send can wait up to a minute for its turn, so one tick takes a batch
# (questions first, then follow-ups) and the next tick continues.
MAX_PER_TICK = 20
# A question nobody answered within this long is closed as "no reply".
REPLY_WINDOW = timedelta(hours=36)
# This many working days in a row without an answer pauses the employee.
PAUSE_AFTER_UNANSWERED = 5
PAUSED_NO_REPLY = 'NO_REPLY'

# After the listener could not take a send (down, not connected, too busy),
# nothing is tried again for this long.
RETRY_AFTER = timedelta(minutes=5)
_retry_not_before: Optional[datetime] = None

SKIP_LATE = 'LATE'
SKIP_TURNED_OFF = 'TURNED_OFF'
SKIP_NOT_REACHABLE = 'NOT_REACHABLE'
SKIP_REPORTED = 'REPORTED'       # the day already holds what the question asks for

# No reminder or sick-day question goes out later than this after the question's
# ask time, and none for the morning question once the evening one is due.
FOLLOWUP_UNTIL = timedelta(hours=4)
# An employee who ignored this many working days in a row still gets the daily
# questions (until ``PAUSE_AFTER_UNANSWERED``) but no more follow-ups: repeated
# messages to someone who never answers are what gets a number reported.
NO_FOLLOWUP_AFTER_UNANSWERED = 2

REMINDER = 'reminder'
SICK_QUESTION = 'sick_question'
# How much of the reply feed is looked through for answers nobody has read yet.
UNREAD_PAGE_SIZE = 100
UNREAD_MAX_PAGES = 5


def _gap_from_env() -> tuple:
    raw = os.environ.get('CHECKIN_SEND_GAP_SECONDS', '2-5')
    try:
        low, _, high = raw.partition('-')
        low, high = float(low), float(high or low)
    except ValueError:
        return (2.0, 5.0)
    return (min(low, high), max(low, high)) if low >= 0 and high >= 0 else (0.0, 0.0)


# A random pause of our own after every send, on top of the listener's spacing
# ("0" turns it off).
EXTRA_GAP_SECONDS = _gap_from_env()
_sleep: Callable[[float], None] = _time.sleep


def _pause() -> None:
    low, high = EXTRA_GAP_SECONDS
    if high > 0:
        _sleep(random.uniform(low, high))


def _day_report(prompt: CheckinPrompt) -> Optional[CheckinDayReport]:
    return CheckinDayReport.query.filter_by(
        employee_id=prompt.employee_id, processing_month=prompt.work_date.replace(day=1),
        day_of_month=prompt.work_date.day,
    ).first()


def nothing_left_to_ask(kind: str, report: Optional[CheckinDayReport]) -> bool:
    """Whether the day already holds what a question of ``kind`` asks for (an
    earlier answer gave it, or an admin entered it)."""
    if report is None:
        return False
    if report.state == REPORT_APPROVED or report.day_status:
        return True
    if kind == KIND_START:
        return report.from_time is not None
    return report.from_time is not None and report.to_time is not None


def _start_known(report: Optional[CheckinDayReport]) -> bool:
    return report is not None and report.from_time is not None


def _blocked(prompt: CheckinPrompt, settings: Optional[CheckinSettings]) -> Optional[str]:
    """Why nothing may be sent for this prompt right now, or ``None``."""
    # The admin may have switched things off since the question was planned.
    if (settings is None or settings.mode == MODE_OFF or settings.dry_run
            or prompt.site_id not in cfg.enabled_site_ids(prompt.business_id, settings)):
        return SKIP_TURNED_OFF
    employee = db.session.get(Employee, prompt.employee_id)
    paused = CheckinEmployeeState.query.filter(
        CheckinEmployeeState.employee_id == prompt.employee_id, CheckinEmployeeState.paused_at.isnot(None),
    ).first()
    if employee is None or not employee.is_active or paused or not normalize_phone_to_whatsapp(employee.phone_number):
        return SKIP_NOT_REACHABLE
    return None


def _skip(prompt: CheckinPrompt, reason: str) -> None:
    prompt.status, prompt.skip_reason = PROMPT_SKIPPED, reason
    db.session.commit()


def _waiting(now: datetime) -> bool:
    """After the listener refused a send, nothing is tried for a while."""
    global _retry_not_before
    if _retry_not_before is not None and now < _retry_not_before:
        return True
    _retry_not_before = None
    return False


def _back_off(now: datetime, exc: Exception) -> None:
    global _retry_not_before
    _retry_not_before = now + RETRY_AFTER
    logger.warning('[Checkins] listener cannot send right now (%s); next try at %s',
                   type(exc).__name__, _retry_not_before.strftime('%H:%M'))


def send_due(now: Optional[datetime] = None, client: Optional[WhatsAppListenerClient] = None,
             business_id=None, limit: int = MAX_PER_TICK) -> Dict[str, int]:
    """Send the questions that are planned for real (not dry run) and still in today's window."""
    counts = {'sent': 0, 'failed': 0, 'skipped': 0}
    if not is_enabled():
        return counts
    # A batch takes minutes: each send is stamped with its own moment.
    clock = (lambda: now) if now is not None else local_now
    if _waiting(clock()):
        return counts
    query = CheckinPrompt.query.with_entities(CheckinPrompt.id).filter(
        CheckinPrompt.status == PROMPT_PLANNED, CheckinPrompt.dry_run.is_(False),
    )
    if business_id is not None:
        query = query.filter(CheckinPrompt.business_id == business_id)
    prompt_ids = [row[0] for row in query.order_by(CheckinPrompt.planned_for).limit(limit)]
    if not prompt_ids:
        return counts
    client = client or WhatsAppListenerClient.from_env()
    if client is None:
        logger.warning('[Checkins] %s question(s) waiting but WA_LISTENER_URL is not set', len(prompt_ids))
        return counts

    for prompt_id in prompt_ids:
        prompt = CheckinPrompt.query.filter_by(id=prompt_id, status=PROMPT_PLANNED).with_for_update(skip_locked=True).first()
        if prompt is None:
            db.session.rollback()
            continue
        moment = clock()
        if prompt.work_date != moment.date() or (prompt.planned_for and moment > prompt.planned_for + LATEST_SEND_AFTER):
            _skip(prompt, SKIP_LATE)
            counts['skipped'] += 1
            continue
        settings = CheckinSettings.query.filter_by(business_id=prompt.business_id).first()
        report = _day_report(prompt)
        reason = _blocked(prompt, settings) or (SKIP_REPORTED if nothing_left_to_ask(prompt.kind, report) else None)
        if reason:
            _skip(prompt, reason)
            counts['skipped'] += 1
            continue
        employee = db.session.get(Employee, prompt.employee_id)
        chat_id = normalize_phone_to_whatsapp(employee.phone_number)
        business = db.session.get(Business, prompt.business_id)
        text = texts.question_text(settings.language, prompt.kind, employee.full_name, business.name,
                                   prompt.work_date, _start_known(report))

        prompt.status, prompt.sent_at, prompt.chat_id, prompt.last_error = PROMPT_SENT, moment, chat_id, None
        db.session.commit()
        try:
            prompt.provider_message_id = client.send(chat_id, text)
            db.session.commit()
            counts['sent'] += 1
        except (WhatsAppNotConnectedError, WhatsAppRateLimitedError) as exc:
            # Nothing went out: try again on the next tick.
            prompt.status, prompt.sent_at, prompt.last_error = PROMPT_PLANNED, None, str(exc)[:500]
            db.session.commit()
            _back_off(moment, exc)
            break
        except WhatsAppSendUncertainError as exc:
            # It may have gone out. Keep it as sent so a reply is still matched; never resend.
            prompt.last_error = f'unconfirmed: {exc}'[:500]
            db.session.commit()
            counts['sent'] += 1
            logger.warning('[Checkins] sending prompt %s timed out; not retried', prompt.id)
        except Exception as exc:  # noqa: BLE001 - any failure is recorded on the prompt
            prompt.status, prompt.last_error = PROMPT_FAILED, str(exc)[:500]
            db.session.commit()
            counts['failed'] += 1
            logger.warning('[Checkins] sending prompt %s failed: %s', prompt.id, exc)
            continue
        _pause()
    return counts


# --- follow-ups: the reminder, then the sick-day question --------------------------
def _next_step(prompt: CheckinPrompt, settings: CheckinSettings, now: datetime) -> Optional[str]:
    """The follow-up this unanswered prompt is due for at ``now``, if any."""
    if not settings.reminder_minutes or prompt.sent_at is None:
        return None
    wait = timedelta(minutes=settings.reminder_minutes)
    if not prompt.reminders_sent:
        step, due_at = REMINDER, prompt.sent_at + wait
    elif prompt.kind == KIND_START and settings.sick_question and prompt.sick_asked_at is None:
        step, due_at = SICK_QUESTION, (prompt.reminded_at or prompt.sent_at) + wait
    else:
        return None
    if now < due_at or prompt.work_date != now.date():
        return None
    if prompt.planned_for is not None and now > prompt.planned_for + FOLLOWUP_UNTIL:
        return None
    if prompt.kind == KIND_START and now >= datetime.combine(now.date(), settings.ask_time, tzinfo=now.tzinfo):
        return None     # the evening question takes over
    return step


def _chats_with_unread_replies(client, channel: str) -> Optional[set]:
    """Chats whose replies are in the listener's feed but not read yet (the
    reader is a thread of its own and can be minutes behind in the morning
    rush). ``None`` when that cannot be known: the feed could not be fetched,
    or the backlog is longer than we look through."""
    state = db.session.get(CheckinChannelState, channel)
    cursor = state.cursor if state is not None else None
    chats = set()
    try:
        for _ in range(UNREAD_MAX_PAGES):
            page = client.fetch_direct(after=cursor, limit=UNREAD_PAGE_SIZE)
            chats.update(entry.get('chatId') for entry in page)
            if len(page) < UNREAD_PAGE_SIZE:
                return chats
            cursor = page[-1].get('cursor')
    except Exception as exc:  # noqa: BLE001 - not knowing is a reason to wait, not to send
        logger.warning('[Checkins] could not check for unread replies (%s); no follow-ups this tick', exc)
    return None


def send_followups(now: Optional[datetime] = None, client: Optional[WhatsAppListenerClient] = None,
                   business_id=None, limit: int = MAX_PER_TICK, channel: str = CHANNEL_LISTENER) -> Dict[str, int]:
    """Remind the employees who have not answered a question at all, and ask
    the ones who ignored the morning reminder too whether they are sick.

    Only a prompt still ``SENT`` qualifies: any reply about hours (even one that
    could not be read, which has its own follow-up) ends the reminders. Nobody
    is reminded while a reply of theirs is waiting to be read."""
    counts = {REMINDER: 0, SICK_QUESTION: 0}
    if not is_enabled() or limit <= 0:
        return counts
    clock = (lambda: now) if now is not None else local_now
    started = clock()
    if _waiting(started):
        return counts
    shortest_wait = timedelta(minutes=cfg.REMINDER_MINUTES_RANGE[0])
    query = CheckinPrompt.query.filter(
        CheckinPrompt.status == PROMPT_SENT, CheckinPrompt.dry_run.is_(False),
        CheckinPrompt.work_date == started.date(), CheckinPrompt.sent_at <= started - shortest_wait,
        (CheckinPrompt.reminders_sent == 0)
        | ((CheckinPrompt.kind == KIND_START) & CheckinPrompt.sick_asked_at.is_(None)),
    )
    if business_id is not None:
        query = query.filter(CheckinPrompt.business_id == business_id)
    settings_by_business: Dict = {}
    due = []
    for prompt in query.order_by(CheckinPrompt.sent_at).all():
        if prompt.business_id not in settings_by_business:
            settings_by_business[prompt.business_id] = CheckinSettings.query.filter_by(
                business_id=prompt.business_id).first()
        settings = settings_by_business[prompt.business_id]
        if settings is not None and _next_step(prompt, settings, started):
            due.append(prompt.id)
    db.session.rollback()       # nothing was changed; the rows are read again one by one, locked
    if not due:
        return counts
    client = client or WhatsAppListenerClient.from_env()
    if client is None:
        return counts
    unread = _chats_with_unread_replies(client, channel)
    if unread is None:
        return counts

    capped = set()
    for prompt_id in due:
        if counts[REMINDER] + counts[SICK_QUESTION] >= limit:
            break
        prompt = CheckinPrompt.query.filter_by(id=prompt_id, status=PROMPT_SENT).with_for_update(skip_locked=True).first()
        if prompt is None:              # answered meanwhile, or another worker has it
            db.session.rollback()
            continue
        moment = clock()
        settings = CheckinSettings.query.filter_by(business_id=prompt.business_id).first()
        step = _next_step(prompt, settings, moment) if settings is not None else None
        report = _day_report(prompt)
        state = CheckinEmployeeState.query.filter_by(employee_id=prompt.employee_id).first()
        ignoring = state is not None and (state.unanswered_streak or 0) >= NO_FOLLOWUP_AFTER_UNANSWERED
        if (step is None or ignoring or not prompt.chat_id or prompt.chat_id in unread
                or _blocked(prompt, settings) or nothing_left_to_ask(prompt.kind, report)):
            db.session.rollback()
            continue
        if messages_used(prompt.business_id, moment.date()) >= settings.monthly_message_cap:
            if prompt.business_id not in capped:
                capped.add(prompt.business_id)
                logger.warning('[Checkins] monthly message cap reached for business %s; no follow-ups',
                               prompt.business_id)
            db.session.rollback()
            continue

        # Counted before it goes out: a crash here loses one follow-up, never doubles it.
        before = (prompt.reminders_sent, prompt.reminded_at, prompt.sick_asked_at)
        if step == REMINDER:
            prompt.reminders_sent, prompt.reminded_at = (prompt.reminders_sent or 0) + 1, moment
            text = texts.reminder_text(settings.language, prompt.kind, _start_known(report))
        else:
            prompt.sick_asked_at = moment
            text = texts.text('sick.question', settings.language)
        chat_id = prompt.chat_id
        db.session.commit()
        try:
            message_id = client.send(chat_id, text)
            if message_id:
                prompt.followup_message_ids = [*(prompt.followup_message_ids or []), message_id]
            db.session.commit()
            counts[step] += 1
        except (WhatsAppNotConnectedError, WhatsAppRateLimitedError) as exc:
            # Nothing went out: undo the count so a later tick tries again.
            prompt.reminders_sent, prompt.reminded_at, prompt.sick_asked_at = before
            db.session.commit()
            _back_off(moment, exc)
            break
        except Exception as exc:  # noqa: BLE001 - a timeout may have gone out; nothing here is retried
            prompt.last_error = f'{step}: {exc}'[:500]
            db.session.commit()
            logger.warning('[Checkins] %s for prompt %s failed: %s', step, prompt.id, exc)
            continue
        _pause()
    return counts


def close_unanswered(now: Optional[datetime] = None, business_id=None) -> int:
    """Close questions nobody answered, and pause an employee after several days in a row."""
    now = now or local_now()
    query = CheckinPrompt.query.filter(CheckinPrompt.status == PROMPT_SENT, CheckinPrompt.sent_at < now - REPLY_WINDOW)
    if business_id is not None:
        query = query.filter(CheckinPrompt.business_id == business_id)
    closed = 0
    for prompt in query.order_by(CheckinPrompt.work_date).all():
        prompt.status = PROMPT_NO_REPLY
        closed += 1
        db.session.flush()
        # The streak counts days, not questions: a day with two questions counts
        # once, and not at all when the employee answered the other one.
        siblings = {status for (status,) in CheckinPrompt.query.with_entities(CheckinPrompt.status).filter(
            CheckinPrompt.employee_id == prompt.employee_id, CheckinPrompt.work_date == prompt.work_date,
            CheckinPrompt.id != prompt.id)}
        if siblings & {PROMPT_ANSWERED, PROMPT_NO_REPLY}:
            continue
        state = CheckinEmployeeState.query.filter_by(employee_id=prompt.employee_id).first()
        if state is None:
            state = CheckinEmployeeState(business_id=prompt.business_id, employee_id=prompt.employee_id, unanswered_streak=0)
            db.session.add(state)
        state.unanswered_streak = (state.unanswered_streak or 0) + 1
        if state.unanswered_streak >= PAUSE_AFTER_UNANSWERED and state.paused_at is None:
            state.paused_at, state.paused_reason = now, PAUSED_NO_REPLY
    db.session.commit()
    return closed
