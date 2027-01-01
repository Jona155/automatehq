"""
Check-in runner — a background daemon thread inside the worker process.

Every minute it plans the daily check-in questions that have come due
(``app.services.checkins.scheduler.plan_due``) and sends the ones planned for
real over the WhatsApp listener (``sender.send_due``; dry-run prompts are never
sent), then the reminders and sick-day questions that have come due for
questions nobody answered (``sender.send_followups``). All are safe to repeat
after a restart or with a second worker.

A second thread reads the employees' replies from the listener every few
seconds (``inbox.poll``): each is interpreted, recorded and answered. It is a
thread of its own because sending a day's questions can take many minutes.

Environment variables:
    CHECKINS_ENABLED              — the thread is not started unless true
    CHECKIN_TICK_SECONDS          — default 60
    CHECKIN_POLL_SECONDS          — replies, default 15
    CHECKIN_SEND_GAP_SECONDS      — our own random pause after each send, default "2-5"
"""
import logging
import os
import sys
import time

# Add backend to path (same pattern as run.py)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'backend'))

from app.extensions import db
from app.services.checkins import inbox, scheduler, sender

logger = logging.getLogger('checkin_runner')

TICK_SECONDS = int(os.environ.get('CHECKIN_TICK_SECONDS', '60'))
POLL_SECONDS = int(os.environ.get('CHECKIN_POLL_SECONDS', '15'))


def tick(flask_app) -> None:
    with flask_app.app_context():
        try:
            counts = scheduler.plan_due()
            if counts['planned'] or counts['skipped']:
                logger.info("[Checkins] planned=%s skipped=%s", counts['planned'], counts['skipped'])
            sent = sender.send_due()
            if any(sent.values()):
                logger.info("[Checkins] sent=%s failed=%s skipped=%s", sent['sent'], sent['failed'], sent['skipped'])
            # One batch per tick in all: questions first, follow-ups with what is left.
            followed = sender.send_followups(limit=sender.MAX_PER_TICK - sent['sent'] - sent['failed'])
            if any(followed.values()):
                logger.info("[Checkins] reminders=%s sick_questions=%s",
                            followed[sender.REMINDER], followed[sender.SICK_QUESTION])
            closed = sender.close_unanswered()
            if closed:
                logger.info("[Checkins] closed %s unanswered question(s)", closed)
        except Exception:
            db.session.rollback()
            logger.exception("[Checkins] tick failed")
        finally:
            db.session.remove()


def run_checkin_loop(flask_app) -> None:
    logger.info("[Checkins] runner started (tick=%ss)", TICK_SECONDS)
    while True:
        tick(flask_app)
        time.sleep(TICK_SECONDS)


def poll_replies(flask_app) -> None:
    with flask_app.app_context():
        try:
            counts = inbox.poll()
            if counts['read']:
                logger.info("[Checkins] replies read=%s handled=%s", counts['read'], counts['handled'])
        except Exception:
            db.session.rollback()
            logger.exception("[Checkins] reading replies failed")
        finally:
            db.session.remove()


def run_inbox_loop(flask_app) -> None:
    logger.info("[Checkins] reply reader started (every %ss)", POLL_SECONDS)
    while True:
        poll_replies(flask_app)
        time.sleep(POLL_SECONDS)
