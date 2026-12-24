"""Sending the planned check-in questions over the WhatsApp listener.

A prompt is marked ``SENT`` and committed before the message goes out, so a
crash or a second worker can never send the same question twice. What the
listener answers decides the rest: not connected, not running at all
(connection refused) or too many sends waiting →
back to ``PLANNED`` and tried again every 5 minutes while the day's window is open;
number not on WhatsApp or any other refusal → ``FAILED``; a timeout → stays
``SENT`` (it may have gone out, and asking twice is worse than not at all).

The listener paces sends to phone numbers itself (3–8 seconds apart) and holds
the request while it waits, so questions go one at a time with no delay here.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Dict, Optional

from ...extensions import db
from ...models.business import Business
from ...models.checkins import (
    CheckinEmployeeState,
    CheckinPrompt,
    CheckinSettings,
    MODE_OFF,
    PROMPT_FAILED,
    PROMPT_NO_REPLY,
    PROMPT_PLANNED,
    PROMPT_SENT,
    PROMPT_SKIPPED,
)
from ...models.sites import Employee
from ..missing_cards_service import normalize_phone_to_whatsapp
from ..whatsapp_listener_client import (
    WhatsAppListenerClient,
    WhatsAppNotConnectedError,
    WhatsAppRateLimitedError,
    WhatsAppSendUncertainError,
)
from . import is_enabled, settings_service as cfg
from .scheduler import LATEST_SEND_AFTER, local_now

logger = logging.getLogger(__name__)

# Each send can wait up to a minute for its turn, so one tick takes a batch and
# the next tick continues.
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


def question_text(employee_name: str, business_name: str, work_date) -> str:
    first_name = (employee_name or '').strip().split(' ')[0]
    greeting = f'Hi {first_name},' if first_name else 'Hi,'
    return (
        f'{greeting} this is {business_name}.\n'
        f'What time did you start and finish work today ({work_date.strftime("%a %d %b")})?\n'
        'For example: 7:00 to 16:00. If you did not work today, just tell us.'
    )


def _skip(prompt: CheckinPrompt, reason: str) -> None:
    prompt.status, prompt.skip_reason = PROMPT_SKIPPED, reason
    db.session.commit()


def send_due(now: Optional[datetime] = None, client: Optional[WhatsAppListenerClient] = None,
             business_id=None) -> Dict[str, int]:
    """Send the questions that are planned for real (not dry run) and still in today's window."""
    counts = {'sent': 0, 'failed': 0, 'skipped': 0}
    if not is_enabled():
        return counts
    now = now or local_now()
    global _retry_not_before
    if _retry_not_before is not None and now < _retry_not_before:
        return counts
    _retry_not_before = None
    query = CheckinPrompt.query.with_entities(CheckinPrompt.id).filter(
        CheckinPrompt.status == PROMPT_PLANNED, CheckinPrompt.dry_run.is_(False),
    )
    if business_id is not None:
        query = query.filter(CheckinPrompt.business_id == business_id)
    prompt_ids = [row[0] for row in query.order_by(CheckinPrompt.planned_for).limit(MAX_PER_TICK)]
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
        if prompt.work_date != now.date() or (prompt.planned_for and now > prompt.planned_for + LATEST_SEND_AFTER):
            _skip(prompt, SKIP_LATE)
            counts['skipped'] += 1
            continue
        # The admin may have switched things off since the question was planned.
        settings = CheckinSettings.query.filter_by(business_id=prompt.business_id).first()
        if (settings is None or settings.mode == MODE_OFF or settings.dry_run
                or prompt.site_id not in cfg.enabled_site_ids(prompt.business_id)):
            _skip(prompt, SKIP_TURNED_OFF)
            counts['skipped'] += 1
            continue
        employee = db.session.get(Employee, prompt.employee_id)
        chat_id = normalize_phone_to_whatsapp(employee.phone_number) if employee and employee.is_active else None
        paused = CheckinEmployeeState.query.filter(
            CheckinEmployeeState.employee_id == prompt.employee_id, CheckinEmployeeState.paused_at.isnot(None),
        ).first()
        if not chat_id or paused:
            _skip(prompt, SKIP_NOT_REACHABLE)
            counts['skipped'] += 1
            continue
        business = db.session.get(Business, prompt.business_id)
        text = question_text(employee.full_name, business.name, prompt.work_date)

        prompt.status, prompt.sent_at, prompt.chat_id, prompt.last_error = PROMPT_SENT, now, chat_id, None
        db.session.commit()
        try:
            prompt.provider_message_id = client.send(chat_id, text)
            db.session.commit()
            counts['sent'] += 1
        except (WhatsAppNotConnectedError, WhatsAppRateLimitedError) as exc:
            # Nothing went out: try again on the next tick.
            prompt.status, prompt.sent_at, prompt.last_error = PROMPT_PLANNED, None, str(exc)[:500]
            db.session.commit()
            _retry_not_before = now + RETRY_AFTER
            logger.warning('[Checkins] listener cannot send right now (%s); next try at %s',
                           type(exc).__name__, _retry_not_before.strftime('%H:%M'))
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
    return counts


def close_unanswered(now: Optional[datetime] = None, business_id=None) -> int:
    """Close questions nobody answered, and pause an employee after several in a row."""
    now = now or local_now()
    query = CheckinPrompt.query.filter(CheckinPrompt.status == PROMPT_SENT, CheckinPrompt.sent_at < now - REPLY_WINDOW)
    if business_id is not None:
        query = query.filter(CheckinPrompt.business_id == business_id)
    closed = 0
    for prompt in query.order_by(CheckinPrompt.work_date).all():
        prompt.status = PROMPT_NO_REPLY
        state = CheckinEmployeeState.query.filter_by(employee_id=prompt.employee_id).first()
        if state is None:
            state = CheckinEmployeeState(business_id=prompt.business_id, employee_id=prompt.employee_id, unanswered_streak=0)
            db.session.add(state)
        state.unanswered_streak = (state.unanswered_streak or 0) + 1
        if state.unanswered_streak >= PAUSE_AFTER_UNANSWERED and state.paused_at is None:
            state.paused_at, state.paused_reason = now, PAUSED_NO_REPLY
        closed += 1
    db.session.commit()
    return closed
