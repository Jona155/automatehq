"""
Apartment intake — a background daemon thread inside the worker process.

Copies new messages from the apartments WhatsApp groups
(``app.services.apartment_intake.feed``), then reads and files them
(``items``). Separate from ``whatsapp_poller``, which reads the work-card
group. Safe to run in more than one worker.

Environment variables:
    APARTMENTS_ENABLED            — the thread is not started unless true
    WA_LISTENER_URL               — required
    APARTMENT_POLL_SECONDS        — default 10
"""
import logging
import os
import sys
import time

# Add backend to path (same pattern as run.py)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'backend'))

from app.extensions import db
from app.services.apartment_intake import feed, items

logger = logging.getLogger('apartment_runner')

POLL_SECONDS = int(os.environ.get('APARTMENT_POLL_SECONDS', '10'))


def tick(flask_app) -> None:
    with flask_app.app_context():
        try:
            stored = feed.poll()
            handled = items.process_new()
            if stored or handled:
                logger.info("[Apartments] messages stored=%s processed=%s", stored, handled)
        except Exception:
            db.session.rollback()
            logger.exception("[Apartments] tick failed")
        finally:
            db.session.remove()


def run_apartment_loop(flask_app) -> None:
    logger.info("[Apartments] intake started (every %ss)", POLL_SECONDS)
    while True:
        tick(flask_app)
        time.sleep(POLL_SECONDS)
