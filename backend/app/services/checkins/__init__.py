"""Daily WhatsApp check-ins. Gated by ``CHECKINS_ENABLED`` (off by default)."""
import os


def is_enabled() -> bool:
    return os.environ.get('CHECKINS_ENABLED', 'false').strip().lower() in ('1', 'true', 'yes', 'on')
