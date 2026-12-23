"""
Check-in runner — a background daemon thread inside the worker process.

Every minute it plans the daily check-in questions that have come due
(``app.services.checkins.scheduler.plan_due``) and sends the ones planned for
real over the WhatsApp listener (``sender.send_due``; dry-run prompts are never
sent). Both are safe to repeat after a restart or with a second worker.

Reading the replies is not built yet.

Environment variables:
    CHECKINS_ENABLED              — the thread is not started unless true
    CHECKIN_TICK_SECONDS          — default 60
"""
import logging
import os
import sys
import time

# Add backend to path (same pattern as run.py)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'backend'))

from app.extensions import db
from app.services.checkins import scheduler, sender

logger = logging.getLogger('checkin_runner')

TICK_SECONDS = int(os.environ.get('CHECKIN_TICK_SECONDS', '60'))


def tick(flask_app) -> None:
    with flask_app.app_context():
        try:
            counts = scheduler.plan_due()
            if counts['planned'] or counts['skipped']:
                logger.info("[Checkins] planned=%s skipped=%s", counts['planned'], counts['skipped'])
            sent = sender.send_due()
            if any(sent.values()):
                logger.info("[Checkins] sent=%s failed=%s skipped=%s", sent['sent'], sent['failed'], sent['skipped'])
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
