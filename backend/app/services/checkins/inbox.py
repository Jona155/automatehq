"""Reading the employees' replies from the WhatsApp listener.

One feed for everyone we messaged (``GET /api/messages?scope=direct``), read
in arrival order with a stored cursor. Each entry is matched to the question
it answers by the chat it came from, interpreted (``interpreter``), and then:

- recorded as that day's hours and echoed back to the employee, or
- answered with one follow-up question, or
- left for an admin (``NEEDS_REVIEW``) when it is still unclear.

A day can be asked about in two questions (the start in the morning, the
finish in the evening): the answer to each fills its half of the same day
report, and a reply that gives both times fills both whichever question it
answers.

A later message, an edit or a deletion changes what was recorded; nothing an
admin already approved is touched. Every entry is stored once
(``checkin_messages.provider_message_id`` is unique), so reading a page twice
after a crash changes nothing.
"""
from __future__ import annotations

import logging
import os
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, Optional

from ...extensions import db
from ...models.checkins import (
    CHANNEL_LISTENER,
    CheckinChannelState,
    CheckinDayReport,
    CheckinEmployeeState,
    CheckinMessage,
    CheckinPrompt,
    CheckinSettings,
    KIND_START,
    PROMPT_ANSWERED,
    PROMPT_NO_REPLY,
    PROMPT_SENT,
    REPORT_APPROVED,
    REPORT_CONFIRMED,
    REPORT_NEEDS_REVIEW,
)
from ..missing_cards_service import _LOCAL_TZ
from ..whatsapp_listener_client import WhatsAppListenerClient
from . import interpreter, is_enabled, texts, time_parser as tp
from .interpreter import ASKS_END, ASKS_START, CLARIFY, DECLINE, IGNORE, RECORD, Context, Outcome
from .sender import REPLY_WINDOW

logger = logging.getLogger(__name__)

PAGE_SIZE = 100
MAX_PAGES_PER_POLL = 10
# Model calls for one employee's day; beyond that an admin looks at it.
MAX_MODEL_CALLS_PER_PROMPT = 12
MAX_CLARIFICATIONS = 1
# Our clock and WhatsApp's may differ a little.
SEND_SKEW = timedelta(minutes=2)
# The most readings one account may spend in a day, whatever arrives (about ten
# per employee at 200 employees: two questions a day, each with its answer and
# some chatter). Past it messages are kept for an admin, unread.
MAX_READINGS_PER_DAY = int(os.environ.get('CHECKIN_MAX_READINGS_PER_DAY', '2000'))
# What is stored of any one message.
MAX_STORED_CHARS = 1000
# A reply the model could not be reached for is retried this many polls, then left for an admin.
MAX_MODEL_FAILURES = 3

# checkin_messages.outcome
RECORDED = 'RECORDED'
ASKED_AGAIN = 'ASKED_AGAIN'
NEEDS_REVIEW = 'NEEDS_REVIEW'
NOT_ABOUT_HOURS = 'NOT_ABOUT_HOURS'
AFTER_APPROVAL = 'AFTER_APPROVAL'
REMOVED = 'REMOVED'
REACTION = 'REACTION'
NOTED = 'NOTED'

_model_failures: Dict[str, int] = {}


class ModelUnavailable(Exception):
    """The model could not be reached; the entry is retried on the next poll."""


# --- texts sent to the employee: ``texts.py``, in the account's language ----------
def _language(prompt: CheckinPrompt) -> str:
    row = CheckinSettings.query.with_entities(CheckinSettings.language).filter_by(
        business_id=prompt.business_id).first()
    return row[0] if row else texts.EN


def _sick_advice(prompt: CheckinPrompt) -> bool:
    """Accounts that ask the sick-day question tell whoever reports sick what to do next."""
    row = CheckinSettings.query.with_entities(CheckinSettings.sick_question).filter_by(
        business_id=prompt.business_id).first()
    return bool(row and row[0])


# --- helpers --------------------------------------------------------------------
def _received_at(entry: dict) -> datetime:
    raw = entry.get('timestamp')
    try:
        parsed = datetime.fromisoformat(str(raw).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _find_prompt(chat_id: str, received_at: datetime) -> Optional[CheckinPrompt]:
    """The latest question sent to this chat that is still open for an answer."""
    return CheckinPrompt.query.filter(
        CheckinPrompt.chat_id == chat_id,
        CheckinPrompt.status.in_((PROMPT_SENT, PROMPT_ANSWERED)),
        CheckinPrompt.sent_at.isnot(None),
        CheckinPrompt.sent_at >= received_at - REPLY_WINDOW,
        # A reply answers a question that was already asked: when the feed is read
        # late (the listener was down overnight), yesterday's answer must not land
        # on the question sent this morning.
        CheckinPrompt.sent_at <= received_at + SEND_SKEW,
        # On a two-question day the later question is the one being answered.
    ).order_by(CheckinPrompt.work_date.desc(), CheckinPrompt.sent_at.desc()).first()


def _report_for(prompt: CheckinPrompt) -> Optional[CheckinDayReport]:
    return CheckinDayReport.query.filter_by(
        employee_id=prompt.employee_id,
        processing_month=prompt.work_date.replace(day=1),
        day_of_month=prompt.work_date.day,
    ).first()


def _report_summary(report: CheckinDayReport) -> str:
    if report.from_time and report.to_time:
        return f'{report.from_time.strftime("%H:%M")}-{report.to_time.strftime("%H:%M")}'
    if report.day_status:
        return report.day_status
    if report.from_time:
        return f'started {report.from_time.strftime("%H:%M")}, no finish time yet'
    if report.to_time:
        return f'finished {report.to_time.strftime("%H:%M")}, no start time yet'
    return 'nothing'


def _whole(report: Optional[CheckinDayReport]) -> bool:
    """A day with nothing missing: a day off, or both times."""
    return report is not None and bool(report.day_status or (report.from_time and report.to_time))


def _span_hours(start: time, end: time) -> float:
    return round((((end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)) % (24 * 60)) / 60, 2)


def _say(client, prompt: CheckinPrompt, text: str) -> None:
    """A message to the employee. A failure is logged, never raised: the reply
    itself is already handled."""
    try:
        client.send(prompt.chat_id, text)
    except Exception as exc:  # noqa: BLE001
        logger.warning('[Checkins] could not answer on prompt %s: %s', prompt.id, exc)


def _context(prompt: CheckinPrompt, message: CheckinMessage, text: str, received_at: datetime,
             report: Optional[CheckinDayReport]) -> Context:
    earlier = [
        ('employee', row.text) for row in CheckinMessage.query.filter(
            CheckinMessage.prompt_id == prompt.id, CheckinMessage.text.isnot(None),
            CheckinMessage.id != message.id, CheckinMessage.event_type.in_(('message', 'edit')),
        ).order_by(CheckinMessage.received_at, CheckinMessage.created_at).all()
    ]
    if prompt.clarifications_asked:
        earlier.append(('us', 'We asked them to send the time again, clearly.'))
    month_reports = CheckinDayReport.query.filter(
        CheckinDayReport.employee_id == prompt.employee_id,
        CheckinDayReport.state.in_((REPORT_CONFIRMED, REPORT_APPROVED)),
    ).order_by(CheckinDayReport.processing_month.desc(), CheckinDayReport.day_of_month.desc()).limit(8).all()
    recent = []
    for row in month_reports:
        day = row.processing_month.replace(day=row.day_of_month)
        if day != prompt.work_date and _whole(row):
            recent.append((day, _report_summary(row)))
    known_start = report.from_time if report is not None and not report.day_status else None
    # The sick-day question is what they are answering only while nothing is recorded yet.
    sick_asked = (prompt.sick_asked_at is not None and prompt.sick_asked_at <= received_at + SEND_SKEW
                  and (report is None or not (report.day_status or report.from_time)))
    return Context(
        text=text,
        work_date=prompt.work_date,
        sent_at=received_at.astimezone(_LOCAL_TZ),
        question=texts.for_model(prompt.kind, known_start is not None, sick_asked),
        earlier=earlier,
        recent_days=list(reversed(recent[:5])),
        recorded=_report_summary(report) if report is not None and report.state != REPORT_NEEDS_REVIEW else None,
        asked=texts.asks(prompt.kind, known_start is not None),
        known_start=known_start if texts.asks(prompt.kind, known_start is not None) == ASKS_END else None,
        sick_asked=sick_asked,
    )


def _write_report(prompt: CheckinPrompt, report: Optional[CheckinDayReport], message: CheckinMessage,
                  outcome: Optional[Outcome], state: str) -> CheckinDayReport:
    if report is None:
        report = CheckinDayReport(
            business_id=prompt.business_id, employee_id=prompt.employee_id, site_id=prompt.site_id,
            processing_month=prompt.work_date.replace(day=1), day_of_month=prompt.work_date.day,
        )
        db.session.add(report)
    report.state = state
    report.source_message_id = message.id
    if outcome is not None and outcome.action == RECORD:
        if outcome.kind != tp.WORKED:
            report.from_time = report.to_time = report.total_hours = None
            report.day_status = outcome.kind
        else:
            # One question's answer fills its half of the day and leaves the other.
            if outcome.part != ASKS_END:
                report.from_time = outcome.start
            if outcome.part != ASKS_START:
                report.to_time = outcome.end
            report.day_status = None
            both = report.from_time is not None and report.to_time is not None
            report.total_hours = _span_hours(report.from_time, report.to_time) if both else None
        report.confidence = outcome.confidence
    return report


def _still_at_work(work_date: date, outcome: Outcome, received_at: datetime) -> bool:
    """Whether the finish time of a full reading lies after the reply (beyond
    the usual few minutes of grace)."""
    start = datetime.combine(work_date, outcome.start, tzinfo=_LOCAL_TZ)
    finish = start + timedelta(hours=_span_hours(outcome.start, outcome.end))
    return finish > received_at.astimezone(_LOCAL_TZ) + timedelta(minutes=tp.SENT_GRACE_MINUTES)


def _reset_streak(employee_id) -> None:
    state = CheckinEmployeeState.query.filter_by(employee_id=employee_id).first()
    if state is not None and state.unanswered_streak:
        state.unanswered_streak = 0


def _forget(message: CheckinMessage) -> None:
    """A message that is not about hours is none of our business: what it said
    is not kept, only that it arrived and what was decided (so it is neither
    read twice nor shown to anyone)."""
    reading = message.model_reading or None
    message.text = None
    message.code_reading = None
    if reading is not None:
        message.model_reading = {'intent': reading.get('intent'), 'decision': reading.get('decision')}


def _hand_to_admin(client, prompt, report, message, tell_employee=True, say='handed_over') -> str:
    """Still unclear: an admin looks at it. A day that is already recorded is
    left exactly as it is — only a message that is read as a new report may
    change it, never one that could not be read (people also write about other
    things in the same chat), and what such a message said is not kept. A day
    with only one of its two times is not such a day: it needs an admin anyway,
    and keeps the time it has."""
    if report is not None and (report.state == REPORT_APPROVED
                               or (report.state == REPORT_CONFIRMED and _whole(report))):
        message.outcome = NOTED
        _forget(message)
        db.session.commit()
        return NOTED
    already_handed = report is not None and report.state == REPORT_NEEDS_REVIEW
    _write_report(prompt, report, message, None, REPORT_NEEDS_REVIEW)
    message.outcome = NEEDS_REVIEW
    db.session.commit()
    if tell_employee and not already_handed:        # said once, however many messages follow
        _say(client, prompt, texts.text(say, _language(prompt)))
    return NEEDS_REVIEW


def _ask_again(client, prompt, report, message, text: str) -> str:
    if prompt.clarifications_asked >= MAX_CLARIFICATIONS:
        return _hand_to_admin(client, prompt, report, message)
    prompt.clarifications_asked += 1
    message.outcome = ASKED_AGAIN
    db.session.commit()
    _say(client, prompt, text)
    return ASKED_AGAIN


def _readings_today(business_id) -> int:
    since = datetime.now(_LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return CheckinMessage.query.filter(
        CheckinMessage.business_id == business_id, CheckinMessage.model_reading.isnot(None),
        CheckinMessage.created_at >= since,
    ).count()


# --- one entry ------------------------------------------------------------------
def _read_text(client, prompt: CheckinPrompt, message: CheckinMessage, text: str, received_at: datetime, reader) -> str:
    """A reply (or the new text of an edited one): interpret it and act."""
    report = _report_for(prompt)
    if report is not None and report.state == REPORT_APPROVED:
        message.outcome = AFTER_APPROVAL
        db.session.commit()
        return AFTER_APPROVAL
    calls = CheckinMessage.query.filter(
        CheckinMessage.prompt_id == prompt.id, CheckinMessage.model_reading.isnot(None),
    ).count()
    if calls >= MAX_MODEL_CALLS_PER_PROMPT:
        return _hand_to_admin(client, prompt, report, message, tell_employee=False)
    if len(text) > interpreter.MAX_REPLY_CHARS:
        # Not an answer to "when did you start and finish": never sent to the model.
        return _ask_again(client, prompt, report, message, texts.text('too_long', _language(prompt)))
    if _readings_today(prompt.business_id) >= MAX_READINGS_PER_DAY:
        logger.error('[Checkins] daily reading limit (%s) reached for business %s; replies are left for an admin',
                     MAX_READINGS_PER_DAY, prompt.business_id)
        return _hand_to_admin(client, prompt, report, message, tell_employee=False)

    ctx = _context(prompt, message, text, received_at, report)
    try:
        outcome, model, code, usage = interpreter.interpret(ctx, reader)
    except Exception as exc:  # noqa: BLE001 - network, quota, a malformed answer
        failures = _model_failures.get(message.provider_message_id, 0) + 1
        _model_failures[message.provider_message_id] = failures
        if failures < MAX_MODEL_FAILURES:
            raise ModelUnavailable(str(exc)) from exc
        logger.error('[Checkins] model failed %s times on %s: %s', failures, message.provider_message_id, exc)
        _model_failures.pop(message.provider_message_id, None)
        return _hand_to_admin(client, prompt, report, message, tell_employee=False)
    _model_failures.pop(message.provider_message_id, None)

    message.model_reading = {**model.model_dump(), 'reason': (model.reason or '')[:300],
                             'decision': outcome.action, 'why': (outcome.why or '')[:300]}
    message.code_reading = code.to_json()
    message.model_name = usage.get('model')
    message.prompt_tokens = usage.get('prompt_tokens')
    message.completion_tokens = usage.get('completion_tokens')

    # Whatever they wrote, they are there: the days-without-an-answer count starts over.
    _reset_streak(prompt.employee_id)
    if outcome.action == IGNORE:
        # "Good morning", "ok": the question itself is still unanswered, so it
        # stays open and its reminder still goes out.
        message.outcome = NOT_ABOUT_HOURS
        _forget(message)
        db.session.commit()
        return NOT_ABOUT_HOURS
    if prompt.status in (PROMPT_SENT, PROMPT_NO_REPLY):
        prompt.status, prompt.answered_at = PROMPT_ANSWERED, received_at

    lang = _language(prompt)
    if outcome.action == DECLINE:
        # Not sick, and no start time either: someone has to find out.
        return _hand_to_admin(client, prompt, report, message, say='sick.declined')
    if outcome.action == CLARIFY:
        return _ask_again(client, prompt, report, message,
                          texts.clarify_text(lang, prompt.work_date, ctx.asked, outcome.options))

    if (outcome.kind == tp.WORKED and outcome.part is None and prompt.kind == KIND_START
            and _still_at_work(prompt.work_date, outcome, received_at)):
        # "7 to 4" answered in the morning is a plan. The start is recorded; the
        # finish is asked for in the evening.
        outcome = replace(outcome, end=None, hours=None, part=ASKS_START)
    report = _write_report(prompt, report, message, outcome, REPORT_CONFIRMED)
    message.outcome = RECORDED
    db.session.commit()
    echo = texts.echo_text(lang, prompt.work_date, outcome.kind, report.from_time, report.to_time,
                           float(report.total_hours) if report.total_hours is not None else None)
    if outcome.kind == tp.SICK and _sick_advice(prompt):
        echo = f"{echo}\n{texts.text('sick.advice', lang)}"
    _say(client, prompt, echo)
    return RECORDED


def handle_entry(entry: dict, client, reader=None) -> Optional[str]:
    """Process one feed entry. Returns its outcome, or ``None`` when it was
    skipped (seen before, or from a chat with no open question)."""
    message_id = entry.get('messageId')
    chat_id = entry.get('chatId')
    if not message_id or not chat_id or entry.get('isGroup'):
        return None
    if CheckinMessage.query.filter_by(provider_message_id=message_id).first() is not None:
        return None
    received_at = _received_at(entry)
    event = entry.get('eventType') or 'message'
    target_id = entry.get('targetMessageId')
    target = CheckinMessage.query.filter_by(provider_message_id=target_id).first() if target_id else None

    prompt = None
    if target is not None and target.prompt_id:
        prompt = db.session.get(CheckinPrompt, target.prompt_id)
    quoted_id = entry.get('quotedMessageId')
    if prompt is None and quoted_id:
        # A reply that quotes one of our questions is about that question's day,
        # even when a newer question is open or that one was closed as unanswered.
        prompt = CheckinPrompt.query.filter(
            CheckinPrompt.chat_id == chat_id,
            (CheckinPrompt.provider_message_id == quoted_id)
            | CheckinPrompt.followup_message_ids.contains([quoted_id]),
            CheckinPrompt.status.in_((PROMPT_SENT, PROMPT_ANSWERED, PROMPT_NO_REPLY)),
        ).first()
    if prompt is None:
        prompt = _find_prompt(chat_id, received_at)
    if prompt is None:
        logger.info('[Checkins] %s from a chat with no open question; skipped', event)
        return None

    text = (entry.get('text') or '')[:MAX_STORED_CHARS] or None
    message = CheckinMessage(
        business_id=prompt.business_id, employee_id=prompt.employee_id, prompt_id=prompt.id,
        provider_message_id=message_id, sender=entry.get('sender'), text=text, received_at=received_at,
        event_type=event, target_message_id=target_id, quoted_message_id=entry.get('quotedMessageId'),
        media_type=entry.get('mediaType'),
    )
    db.session.add(message)
    db.session.flush()

    if event == 'reaction':
        message.outcome = REACTION
        db.session.commit()
        return REACTION

    if event == 'delete':
        report = _report_for(prompt)
        if (target is not None and report is not None and report.source_message_id == target.id
                and report.state != REPORT_APPROVED):
            # The answer the day came from was taken back.
            db.session.delete(report)
            message.outcome = REMOVED
        else:
            message.outcome = NOTED
        db.session.commit()
        return message.outcome

    if event == 'edit' and not (text or '').strip():
        return _ask_again(client, prompt, _report_for(prompt), message,
                          texts.text('unreadable_edit', _language(prompt)))

    if not (text or '').strip():
        # A voice note, a picture, a sticker.
        if prompt.status == PROMPT_SENT:
            prompt.status, prompt.answered_at = PROMPT_ANSWERED, received_at
            _reset_streak(prompt.employee_id)
        return _ask_again(client, prompt, _report_for(prompt), message, texts.text('text_only', _language(prompt)))

    return _read_text(client, prompt, message, text, received_at, reader)


# --- the feed -------------------------------------------------------------------
def poll(client: Optional[WhatsAppListenerClient] = None, reader=None, channel: str = CHANNEL_LISTENER) -> Dict[str, int]:
    """Read everything new in the reply feed."""
    counts = {'read': 0, 'handled': 0}
    if not is_enabled():
        return counts
    client = client or WhatsAppListenerClient.from_env()
    if client is None:
        return counts
    state = db.session.get(CheckinChannelState, channel)
    if state is None:
        state = CheckinChannelState(channel=channel, cursor=None)
        db.session.add(state)
        db.session.commit()

    for _ in range(MAX_PAGES_PER_POLL):
        page = client.fetch_direct(after=state.cursor, limit=PAGE_SIZE)
        for entry in page:
            counts['read'] += 1
            try:
                if handle_entry(entry, client, reader) is not None:
                    counts['handled'] += 1
            except ModelUnavailable as exc:
                # Stop here and keep the cursor before this entry: it is read again next poll.
                db.session.rollback()
                logger.warning('[Checkins] model unavailable, will retry: %s', exc)
                return counts
            except Exception:  # noqa: BLE001 - one bad entry must not block the feed
                db.session.rollback()
                logger.exception('[Checkins] failed on entry %s; skipped', entry.get('messageId'))
            if entry.get('cursor') is not None:
                state = db.session.get(CheckinChannelState, channel)
                state.cursor = entry['cursor']
                db.session.commit()
        if len(page) < PAGE_SIZE:
            break
    return counts
