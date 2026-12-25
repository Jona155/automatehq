"""Copying the apartments groups out of the WhatsApp listener.

Each group is read from its own cursor. A page is stored, with its files, and
the cursor moves in the same transaction, so a crash repeats a page rather
than losing it; a message seen twice is stored once.
"""
from __future__ import annotations

import logging
import mimetypes
from datetime import datetime, timezone
from typing import Optional

from ...extensions import db
from ...models.apartments import ApartmentGroup, ApartmentItem, ITEM_IGNORED, ITEM_NEW
from ...models.drive import DriveFile
from ...models.whatsapp import WhatsAppGroupConfig
from ..apartments_service import ApartmentError
from ..whatsapp_listener_client import (
    WhatsAppBadRequestError, WhatsAppListenerClient, WhatsAppListenerError, WhatsAppNotConnectedError,
    WhatsAppNumberNotRegisteredError,
)

logger = logging.getLogger(__name__)

PAGE_SIZE = 20
MAX_PAGES_PER_POLL = 10
MAX_TEXT_CHARS = 4000


# ----- which groups -----

def _client() -> WhatsAppListenerClient:
    client = WhatsAppListenerClient.from_env()
    if client is None:
        raise ApartmentError('WhatsApp לא מוגדר בשרת', 503)
    return client


def linked_groups(business_id) -> list:
    groups = ApartmentGroup.query.filter_by(business_id=business_id).order_by(ApartmentGroup.created_at).all()
    return [{'id': str(group.id), 'name': group.chat_name or group.chat_id} for group in groups]


def available_groups(business_id) -> list:
    """Groups the linked WhatsApp account is in that no one uses yet."""
    try:
        groups = _client().list_groups()
    except WhatsAppListenerError as exc:
        raise ApartmentError('אין כרגע חיבור ל-WhatsApp', 503) from exc
    taken = {row[0] for model in (ApartmentGroup, WhatsAppGroupConfig) for row in db.session.query(model.chat_id)}
    return sorted(({'chat_id': chat_id, 'name': name or chat_id} for chat_id, name in groups.items()
                   if chat_id not in taken), key=lambda group: group['name'])


def link_group(business_id, chat_id) -> list:
    if not isinstance(chat_id, str) or not chat_id.endswith('@g.us'):
        raise ApartmentError('יש לבחור קבוצה')
    if (ApartmentGroup.query.filter_by(chat_id=chat_id).first()
            or WhatsAppGroupConfig.query.filter_by(chat_id=chat_id).first()):
        raise ApartmentError('הקבוצה כבר מחוברת', 409)
    client = _client()
    try:
        name = client.list_groups().get(chat_id)
        if name is None:
            raise ApartmentError('הקבוצה לא נמצאה', 404)
        cursor = client.register_group_feed(chat_id)
    except (WhatsAppNumberNotRegisteredError, WhatsAppBadRequestError) as exc:
        # An older listener does not know the address (404).
        raise ApartmentError('יש לעדכן את שירות ה-WhatsApp לגרסה 0.3.0', 502) from exc
    except WhatsAppListenerError as exc:
        raise ApartmentError('אין כרגע חיבור ל-WhatsApp', 503) from exc
    db.session.add(ApartmentGroup(business_id=business_id, chat_id=chat_id, chat_name=name, cursor=cursor))
    db.session.commit()
    return linked_groups(business_id)


def unlink_group(business_id, group_id) -> list:
    """Stop reading a group. What was already read stays."""
    group = ApartmentGroup.query.filter_by(business_id=business_id, id=group_id).first()
    if group is None:
        raise ApartmentError('הקבוצה לא נמצאה', 404)
    try:
        _client().unregister_group_feed(group.chat_id)
    except (ApartmentError, WhatsAppListenerError) as exc:
        logger.warning('[Apartments] listener kept capturing %s: %s', group.chat_id, exc)
    db.session.delete(group)
    db.session.commit()
    return linked_groups(business_id)


# ----- reading them -----

def poll(client: Optional[WhatsAppListenerClient] = None, business_id=None) -> int:
    """Store whatever is new in every linked group. Returns how many messages."""
    client = client or WhatsAppListenerClient.from_env()
    if client is None:
        return 0
    query = db.session.query(ApartmentGroup.id)
    if business_id is not None:
        query = query.filter_by(business_id=business_id)
    stored = 0
    for (group_id,) in query.all():
        try:
            for _ in range(MAX_PAGES_PER_POLL):
                count, more = _poll_page(client, group_id)
                stored += count
                if not more:
                    break
        except WhatsAppNotConnectedError:
            db.session.rollback()
            logger.warning('[Apartments] listener not reachable')
            return stored
        except Exception:  # one group must not stop the others
            db.session.rollback()
            logger.exception('[Apartments] reading group %s failed', group_id)
    return stored


def _poll_page(client, group_id):
    # Locked: a second worker waits, then finds the cursor already moved.
    group = ApartmentGroup.query.filter_by(id=group_id).with_for_update().first()
    if group is None:
        return 0, False
    entries = client.fetch_group_feed(group.chat_id, after=group.cursor, limit=PAGE_SIZE)
    count = 0
    for entry in entries:
        count += _store(client, group, entry)
        group.cursor = entry['cursor']
    db.session.commit()
    return count, len(entries) == PAGE_SIZE


def _find(group, message_id):
    return ApartmentItem.query.filter_by(
        business_id=group.business_id, chat_id=group.chat_id, message_id=message_id).first()


def _store(client, group, entry) -> int:
    kind = entry.get('eventType')
    if kind in ('edit', 'delete'):
        item = _find(group, entry.get('targetMessageId'))
        # Once a person has settled it, the group no longer changes it.
        if item is None or item.reviewed_by_user_id is not None:
            return 0
        from .items import unfile
        if kind == 'delete':
            unfile(item)
            item.state = ITEM_IGNORED
        elif entry.get('text'):
            item.text = entry['text'][:MAX_TEXT_CHARS]
            unfile(item)
            item.state, item.attempts = ITEM_NEW, 0
        return 1
    if kind != 'message' or _find(group, entry['messageId']) is not None:
        return 0
    if entry.get('mediaType') == 'sticker':
        return 0

    data, media_error = None, entry.get('mediaError')
    if entry.get('mediaId'):
        try:
            data = client.fetch_media(entry['mediaId'])
        except WhatsAppNumberNotRegisteredError:  # 404: the listener no longer has it
            media_error = 'expired'
    sent_at = datetime.fromisoformat(entry['timestamp'].replace('Z', '+00:00')).astimezone(timezone.utc)
    item = ApartmentItem(
        business_id=group.business_id, chat_id=group.chat_id, message_id=entry['messageId'], sent_at=sent_at,
        sender_phone=entry.get('sender'), sender_name=entry.get('pushName'),
        text=(entry.get('text') or '')[:MAX_TEXT_CHARS] or None,
        media_type=entry.get('mediaType'), media_error=media_error,
        quoted_message_id=entry.get('quotedMessageId'), album_id=entry.get('albumId'),
    )
    db.session.add(item)
    db.session.flush()
    if data:
        content_type = entry.get('mimetype') or 'application/octet-stream'
        extension = {'image/jpeg': '.jpg', 'audio/ogg': '.ogg'}.get(content_type) or mimetypes.guess_extension(content_type) or ''
        name = (entry.get('fileName') or f"{entry.get('mediaType')}{extension}").replace('/', '_').replace('\\', '_')
        db.session.add(DriveFile(
            business_id=group.business_id, item_id=item.id, processing_month=sent_at.date().replace(day=1),
            file_name=name[-200:], content_type=content_type, size_bytes=len(data), data=data))
    return 1
