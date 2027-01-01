"""The WhatsApp poller must not lose a message that reaches the listener late.

The listener's `since` is strictly-after with one-second timestamps, and images
arrive a few seconds after their timestamp. Polling "after the cursor" dropped
every message stamped at (or before) the cursor that showed up afterwards —
silently: no card, no ingest record, no ack.
"""
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import whatsapp_poller as wp

IMAGE = 'data:image/jpeg;base64,aGVsbG8='


def _ts(second: int) -> datetime:
    return datetime(2026, 12, 31, 18, 28, second, tzinfo=timezone.utc)


def _msg(message_id: str, second: int) -> dict:
    return {
        'messageId': message_id,
        'timestamp': _ts(second).strftime('%Y-%m-%dT%H:%M:%S.000Z'),
        'mediaType': 'image',
        'mediaData': IMAGE,
    }


class FakeListener:
    """Behaves like the real one: `since` is strictly-after, newest `limit` kept."""

    def __init__(self):
        self.messages = []
        self.sent = []

    def fetch_messages(self, chat_id=None, since=None, limit=None):
        after = datetime.fromisoformat(since) if since else None
        found = [
            m for m in self.messages
            if after is None or wp._parse_ts(m['timestamp']) > after
        ]
        found.sort(key=lambda m: m['timestamp'])
        return found[-limit:] if limit else found

    def send(self, chat_id, text):
        self.sent.append(text)


class FakeConfigRepo:
    def __init__(self, config):
        self.config = config
        self.writes = 0

    def update_cursor(self, config_id, last_seen):
        self.config.last_seen_timestamp = last_seen
        self.writes += 1


class FakeIngestedRepo:
    def __init__(self):
        self.rows = {}

    def exists_by_message_id(self, message_id):
        return message_id in self.rows

    def create(self, **kwargs):
        self.rows[kwargs['message_id']] = kwargs


def _setup(monkeypatch):
    config = SimpleNamespace(id='cfg', chat_id='group@g.us', business_id='biz',
                             last_seen_timestamp=None, previous_month_cutoff_day=10)
    config_repo = FakeConfigRepo(config)
    ingested_repo = FakeIngestedRepo()
    monkeypatch.setattr(wp, 'WhatsAppGroupConfigRepository', lambda: config_repo)
    monkeypatch.setattr(wp, 'WhatsAppIngestedMessageRepository', lambda: ingested_repo)
    monkeypatch.setattr(wp, '_ingest_image', lambda **kw: (f"card-{kw['message_id']}", False))
    return config, config_repo, ingested_repo, FakeListener()


def test_fetch_since_moves_the_cursor_back():
    cursor = _ts(50)
    assert wp.fetch_since(cursor, 900) == (cursor - timedelta(seconds=900)).isoformat()
    assert wp.fetch_since(None, 900) is None


def test_same_second_message_arriving_late_is_ingested(monkeypatch):
    """The Mizhav case: three photos stamped 18:28:50, one in the listener at
    poll time, the other two a moment later."""
    config, _, ingested_repo, listener = _setup(monkeypatch)

    listener.messages = [_msg('A', 50)]
    wp._process_config(listener, config)
    assert set(ingested_repo.rows) == {'A'}
    assert config.last_seen_timestamp == _ts(50)

    listener.messages += [_msg('B', 50), _msg('C', 50)]
    wp._process_config(listener, config)
    assert set(ingested_repo.rows) == {'A', 'B', 'C'}
    assert len(listener.sent) == 3  # one ack per new image, none repeated


def test_message_older_than_the_cursor_arriving_late_is_ingested(monkeypatch):
    config, _, ingested_repo, listener = _setup(monkeypatch)

    listener.messages = [_msg('A', 50), _msg('D', 58)]
    wp._process_config(listener, config)
    assert config.last_seen_timestamp == _ts(58)

    listener.messages.append(_msg('B', 50))  # stamped before the cursor
    wp._process_config(listener, config)
    assert 'B' in ingested_repo.rows


def test_reread_messages_are_not_ingested_twice_and_cursor_never_goes_back(monkeypatch):
    config, config_repo, ingested_repo, listener = _setup(monkeypatch)
    calls = []
    monkeypatch.setattr(wp, '_ingest_image',
                        lambda **kw: (calls.append(kw['message_id']) or 'card', False))

    listener.messages = [_msg('A', 50), _msg('D', 58)]
    wp._process_config(listener, config)
    writes = config_repo.writes

    wp._process_config(listener, config)  # same window again, nothing new
    assert calls == ['A', 'D']
    assert config.last_seen_timestamp == _ts(58)
    assert config_repo.writes == writes  # no cursor write when nothing moved
    assert len(listener.sent) == 2
