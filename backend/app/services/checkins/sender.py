"""Sending the planned check-in questions over the WhatsApp listener.

A prompt is marked ``SENT`` and committed before the message goes out, so a
crash or a second worker can never send the same question twice; if the
listener then refuses it, the prompt becomes ``FAILED`` (or goes back to
``PLANNED`` when WhatsApp was simply not connected, to be tried on the next
tick while the day's window is open).
"""
from __future__ import annotations

import logging
import time as _time
from datetime import datetime
from typing import Dict, Optional

from ...extensions import db
from ...models.business import Business
from ...models.checkins import (
    CheckinEmployeeState,
    CheckinPrompt,
    CheckinSettings,
    MODE_OFF,
    PROMPT_FAILED,
    PROMPT_PLANNED,
    PROMPT_SENT,
    PROMPT_SKIPPED,
)
from ...models.sites import Employee
from ..missing_cards_service import normalize_phone_to_whatsapp
from ..whatsapp_listener_client import WhatsAppListenerClient, WhatsAppNotConnectedError
from . import is_enabled, settings_service as cfg
from .scheduler import LATEST_SEND_AFTER, local_now

logger = logging.getLogger(__name__)

# A pause between messages: a burst of identical texts is what gets a number blocked.
SEND_GAP_SECONDS = 3
MAX_PER_TICK = 20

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
             gap_seconds: float = SEND_GAP_SECONDS, business_id=None) -> Dict[str, int]:
    """Send the questions that are planned for real (not dry run) and still in today's window."""
    counts = {'sent': 0, 'failed': 0, 'skipped': 0}
    if not is_enabled():
        return counts
    now = now or local_now()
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

    for index, prompt_id in enumerate(prompt_ids):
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

        prompt.status, prompt.sent_at, prompt.last_error = PROMPT_SENT, now, None
        db.session.commit()
        try:
            client.send(chat_id, text)
            counts['sent'] += 1
        except WhatsAppNotConnectedError as exc:
            prompt.status, prompt.sent_at, prompt.last_error = PROMPT_PLANNED, None, str(exc)[:500]
            db.session.commit()
            logger.warning('[Checkins] WhatsApp is not connected; will retry')
            break
        except Exception as exc:  # noqa: BLE001 - any failure is recorded on the prompt
            prompt.status, prompt.last_error = PROMPT_FAILED, str(exc)[:500]
            db.session.commit()
            counts['failed'] += 1
            logger.warning('[Checkins] sending prompt %s failed: %s', prompt.id, exc)
        if gap_seconds and index < len(prompt_ids) - 1:
            _time.sleep(gap_seconds)
    return counts
