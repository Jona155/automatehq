"""What becomes of a message: read, matched, filed; and what a person changes."""
from __future__ import annotations

import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import distinct, func, or_
from sqlalchemy.orm import defer

from ...extensions import db
from ...models.apartments import (
    Apartment, ApartmentItem, CATEGORIES, DOCUMENT, EXPENSE, ISSUE, ITEM_FILED, ITEM_IGNORED, ITEM_NEW, ITEM_REVIEW,
    OTHER, UPDATE,
)
from ...models.drive import DriveFile
from ...utils import utc_now
from ..apartments_service import ApartmentError, clean_amount, one_issue, _LOCAL_TZ
from . import matcher, reader

logger = logging.getLogger(__name__)

CATEGORY_LABELS = {EXPENSE: 'קבלה', ISSUE: 'תקלה', DOCUMENT: 'מסמך', UPDATE: 'עדכון', OTHER: 'אחר'}
MIN_CATEGORY_CONFIDENCE = 0.6
MAX_ATTEMPTS = 3
RETRY_AFTER = timedelta(minutes=1)
# Messages of the same person this close together are probably about the same thing.
CONTEXT_WINDOW = timedelta(minutes=10)
# Readings one business may spend in a day, whatever is sent to its groups.
MAX_READINGS_PER_DAY = int(os.environ.get('APARTMENT_MAX_READINGS_PER_DAY', '300'))
LIST_LIMIT = 60
UNKNOWN_APARTMENT = 'לא ברור לאיזו דירה'
SUGGESTED_APARTMENT = 'הדירה היא הצעה בלבד'


def local_day(moment: datetime) -> date:
    return moment.astimezone(_LOCAL_TZ).date()


# ----- processing -----

def process_new(read: reader.Reader = None, transcribe=None, business_id=None, limit=50) -> int:
    """Read and file the messages waiting. Each one is its own transaction."""
    handled = 0
    for _ in range(limit):
        query = ApartmentItem.query.filter(
            ApartmentItem.state == ITEM_NEW,
            or_(ApartmentItem.attempts == 0, ApartmentItem.updated_at < utc_now() - RETRY_AFTER))
        if business_id is not None:
            query = query.filter_by(business_id=business_id)
        item = query.order_by(ApartmentItem.sent_at, ApartmentItem.created_at).with_for_update(skip_locked=True).first()
        if item is None:
            db.session.rollback()
            break
        item_id = item.id
        try:
            _process(item, read or reader.read_with_model, transcribe or reader.transcribe)
            db.session.commit()
        except Exception:
            db.session.rollback()
            logger.exception('[Apartments] could not process %s', item_id)
            item = db.session.get(ApartmentItem, item_id)
            if item is not None:
                item.attempts += 1
                if item.attempts >= MAX_ATTEMPTS:
                    _review(item, 'לא הצלחנו לקרוא את ההודעה')
                item.updated_at = utc_now()
                db.session.commit()
        handled += 1
    return handled


def _budget_left(business_id) -> bool:
    since = utc_now() - timedelta(days=1)
    used = ApartmentItem.query.filter(
        ApartmentItem.business_id == business_id, ApartmentItem.read_by_model.is_(True),
        ApartmentItem.created_at > since).count()
    return used < MAX_READINGS_PER_DAY


def _ask_model(item, file, directory, read, transcribe) -> Optional[reader.ModelReading]:
    """None when there is no reading and trying again would not help now."""
    if not _budget_left(item.business_id):
        return None
    try:
        if item.media_type in ('voice', 'audio') and file is not None and not item.text:
            item.text = transcribe(file.data, file.content_type)[:4000] or None
        reading = read(reader.Message(
            text=item.text, sent_at=item.sent_at.astimezone(_LOCAL_TZ),
            apartments=[_describe(a, directory) for a in directory.apartments],
            media_type=item.media_type,
            content_type=file.content_type if file else None,
            file_name=file.file_name if file else None,
            data=file.data if file else None,
        ))
        item.read_by_model = True
        return reading
    except Exception as exc:
        item.attempts += 1
        logger.warning('[Apartments] reading %s failed (%s of %s): %s', item.id, item.attempts, MAX_ATTEMPTS, exc)
        if item.attempts < MAX_ATTEMPTS:
            raise _TryLater from exc
        return None


class _TryLater(Exception):
    pass


def _describe(apartment, directory) -> str:
    parts = [apartment.name]
    if apartment.address and apartment.address != apartment.name:
        parts.append(f'address: {apartment.address}')
    sites = directory.site_names.get(apartment.id)
    if sites:
        parts.append(f"work sites: {', '.join(sites)}")
    return ' | '.join(parts)


def _process(item, read, transcribe) -> None:
    file = _file_of(item)
    directory = matcher.load_directory(item.business_id)
    try:
        reading = _ask_model(item, file, directory, read, transcribe)
    except _TryLater:
        item.updated_at = utc_now()
        return
    if reading is not None:
        item.category = reading.category
        item.summary = (reading.summary or '').strip()[:200] or None
        item.document_date = _document_date(reading.document_date, item)
        if item.category == EXPENSE:
            item.vendor = (reading.vendor or '').strip()[:200] or None
            item.amount = _amount(reading.amount)
    chosen = None
    if reading is not None and reading.apartment and 1 <= reading.apartment <= len(directory.apartments):
        chosen = directory.apartments[reading.apartment - 1].id

    linked, linked_by = _linked(item)
    found = matcher.match(
        directory, text=item.text, sender_phone=item.sender_phone, category=item.category,
        linked=linked, linked_by=linked_by, model_apartment_id=chosen,
        model_confidence=reading.apartment_confidence if reading else 0.0,
        context_apartment_id=_context(item),
    )
    item.apartment_id, item.matched_by = found.apartment_id, found.by
    has_file = file is not None or item.media_error is not None

    if reading is None:
        _review(item, 'ההודעה לא נקראה אוטומטית')
    elif item.category == OTHER and (not has_file or reading.category_confidence >= matcher.MIN_MODEL_CONFIDENCE):
        item.state = ITEM_IGNORED
    elif item.category == UPDATE and item.apartment_id is None and not has_file and not found.several:
        item.state = ITEM_IGNORED  # general news, about no apartment in particular
    elif item.media_error:
        _review(item, 'הקובץ לא התקבל, כדאי לבקש לשלוח שוב')
    elif reading.category_confidence < MIN_CATEGORY_CONFIDENCE:
        _review(item, 'לא ברור מה סוג ההודעה')
    elif item.apartment_id is None:
        _review(item, 'מוזכרות כמה דירות' if found.several else UNKNOWN_APARTMENT)
    elif not found.sure:
        _review(item, SUGGESTED_APARTMENT)
    elif item.category == EXPENSE and item.amount is None:
        _review(item, 'לא זוהה סכום')
    elif item.category == EXPENSE and _duplicate_of(item):
        _review(item, 'ייתכן שהקבלה הזאת כבר נשמרה')
    else:
        _file(item)
    if item.apartment_id and found.sure:
        _help_neighbours(item, found.by)


def _review(item, reason) -> None:
    item.state, item.review_reason = ITEM_REVIEW, reason


def _linked(item):
    """The apartment of the message it answers, or of a photo in the same album."""
    same_chat = ApartmentItem.query.filter(
        ApartmentItem.business_id == item.business_id, ApartmentItem.chat_id == item.chat_id,
        ApartmentItem.apartment_id.isnot(None), ApartmentItem.state == ITEM_FILED)
    if item.album_id:
        other = same_chat.filter(ApartmentItem.album_id == item.album_id, ApartmentItem.id != item.id).first()
        if other:
            return other.apartment_id, matcher.ALBUM
    if item.quoted_message_id:
        other = same_chat.filter(ApartmentItem.message_id == item.quoted_message_id).first()
        if other:
            return other.apartment_id, matcher.QUOTE
    return None, None


def _nearby(item):
    return ApartmentItem.query.filter(
        ApartmentItem.business_id == item.business_id, ApartmentItem.chat_id == item.chat_id,
        ApartmentItem.id != item.id, ApartmentItem.sender_phone == item.sender_phone,
        ApartmentItem.sent_at.between(item.sent_at - CONTEXT_WINDOW, item.sent_at),
    ).order_by(ApartmentItem.sent_at.desc())


def _context(item):
    """What the same person was just writing about."""
    if not item.sender_phone:
        return None
    previous = _nearby(item).filter(
        ApartmentItem.apartment_id.isnot(None), ApartmentItem.matched_by != matcher.CONTEXT).first()
    return previous.apartment_id if previous else None


def _help_neighbours(item, matched_by) -> None:
    """A photo often comes just before the message that says where it is from."""
    if item.album_id:
        for other in ApartmentItem.query.filter_by(
                business_id=item.business_id, chat_id=item.chat_id, album_id=item.album_id, state=ITEM_REVIEW,
                reviewed_by_user_id=None, apartment_id=None).all():
            # Read again: this time its album has an apartment.
            other.state, other.review_reason, other.attempts = ITEM_NEW, None, 0
    if matched_by == matcher.TEXT and item.sender_phone:
        for other in _nearby(item).filter_by(
                state=ITEM_REVIEW, reviewed_by_user_id=None, review_reason=UNKNOWN_APARTMENT).all():
            other.apartment_id, other.matched_by = item.apartment_id, matcher.CONTEXT
            other.review_reason = SUGGESTED_APARTMENT


def _document_date(raw, item) -> Optional[date]:
    try:
        day = date.fromisoformat(raw or '')
    except ValueError:
        return None
    sent = local_day(item.sent_at)
    # Anything else is a misread year or a contract's end date.
    return day if sent - timedelta(days=400) <= day <= sent + timedelta(days=60) else None


def _amount(value):
    try:
        return clean_amount(value) or None
    except ApartmentError:
        return None


def _duplicate_of(item):
    if item.document_date is None:
        return None
    return ApartmentItem.query.filter(
        ApartmentItem.id != item.id, ApartmentItem.business_id == item.business_id,
        ApartmentItem.state == ITEM_FILED, ApartmentItem.category == EXPENSE,
        ApartmentItem.apartment_id == item.apartment_id, ApartmentItem.amount == item.amount,
        ApartmentItem.document_date == item.document_date).first()


# ----- filing in the drive -----

def _file_of(item) -> Optional[DriveFile]:
    return DriveFile.query.filter_by(item_id=item.id).first()


def month_of(item) -> date:
    """The month folder: the bill's own month, else when it was sent."""
    day = item.document_date if item.category in (EXPENSE, DOCUMENT) and item.document_date else local_day(item.sent_at)
    return day.replace(day=1)


def _file(item) -> None:
    item.state, item.review_reason = ITEM_FILED, None
    file = _file_of(item)
    if file is None:
        return
    file.apartment_id, file.processing_month = item.apartment_id, month_of(item)
    extension = re.search(r'\.\w{1,5}$', file.file_name)
    day = item.document_date or local_day(item.sent_at)
    title = ' - '.join(filter(None, [CATEGORY_LABELS[item.category], item.vendor or item.summary, day.isoformat()]))
    file.file_name = re.sub(r'[\\/:*?"<>|\r\n]+', ' ', title)[:150] + (extension.group(0).lower() if extension else '')


def unfile(item) -> None:
    """Take its file out of the apartment's folder."""
    file = _file_of(item)
    if file is not None:
        file.apartment_id = None


# ----- for the screens -----

def _query(business_id):
    return (
        db.session.query(ApartmentItem, Apartment.name, DriveFile)
        .outerjoin(Apartment, Apartment.id == ApartmentItem.apartment_id)
        .outerjoin(DriveFile, DriveFile.item_id == ApartmentItem.id).options(defer(DriveFile.data))
        .filter(ApartmentItem.business_id == business_id)
    )


def item_dict(item, apartment_name, file) -> dict:
    return {
        'id': str(item.id),
        'sent_at': item.sent_at.isoformat(),
        'sender_name': item.sender_name or item.sender_phone,
        'text': item.text,
        'media_type': item.media_type,
        'state': item.state,
        'review_reason': item.review_reason,
        'category': item.category,
        'apartment_id': str(item.apartment_id) if item.apartment_id else None,
        'apartment_name': apartment_name,
        'summary': item.summary,
        'amount': float(item.amount) if item.amount is not None else None,
        'vendor': item.vendor,
        'document_date': item.document_date.isoformat() if item.document_date else None,
        'done': item.done_at is not None,
        'file': {
            'name': file.file_name, 'content_type': file.content_type, 'month': file.processing_month.strftime('%Y-%m'),
        } if file else None,
    }


def list_items(business_id, view='all', apartment_id=None, before=None) -> dict:
    """``view``: review, issues (open ones), expenses, all (without chatter) or ignored."""
    query = _query(business_id)
    if view == 'review':
        query = query.filter(ApartmentItem.state == ITEM_REVIEW)
    elif view == 'issues':
        query = query.filter(ApartmentItem.state == ITEM_FILED, ApartmentItem.category == ISSUE,
                             ApartmentItem.done_at.is_(None))
    elif view == 'expenses':
        query = query.filter(ApartmentItem.state == ITEM_FILED, ApartmentItem.category == EXPENSE)
    elif view == 'ignored':
        query = query.filter(ApartmentItem.state == ITEM_IGNORED)
    elif view == 'all':
        query = query.filter(ApartmentItem.state.in_((ITEM_FILED, ITEM_REVIEW)))
    else:
        raise ApartmentError('תצוגה לא מוכרת')
    if apartment_id is not None:
        query = query.filter(ApartmentItem.apartment_id == apartment_id)
    if before is not None:
        try:
            query = query.filter(ApartmentItem.sent_at < datetime.fromisoformat(before).astimezone(timezone.utc))
        except ValueError as exc:
            raise ApartmentError('תאריך לא תקין') from exc
    rows = query.order_by(ApartmentItem.sent_at.desc(), ApartmentItem.id).limit(LIST_LIMIT + 1).all()
    return {'items': [item_dict(*row) for row in rows[:LIST_LIMIT]], 'more': len(rows) > LIST_LIMIT}


def counts(business_id) -> dict:
    rows = db.session.query(
        func.count().filter(ApartmentItem.state == ITEM_REVIEW),
        func.count(distinct(one_issue())).filter(
            ApartmentItem.state == ITEM_FILED, ApartmentItem.category == ISSUE, ApartmentItem.done_at.is_(None)),
    ).filter(ApartmentItem.business_id == business_id).one()
    return {'review': rows[0], 'issues': rows[1]}


def _get(business_id, item_id, lock=False):
    query = ApartmentItem.query.filter_by(business_id=business_id, id=item_id)
    item = (query.with_for_update() if lock else query).first()
    if item is None:
        raise ApartmentError('ההודעה לא נמצאה', 404)
    return item


def get_file(business_id, item_id) -> DriveFile:
    file = _file_of(_get(business_id, item_id))
    if file is None:
        raise ApartmentError('אין קובץ להודעה', 404)
    return file


def update_item(business_id, item_id, user_id, payload) -> dict:
    """A person settles or corrects a message. ``done`` alone only opens or
    closes an issue; anything else files it (or ignores it, as OTHER)."""
    item = _get(business_id, item_id, lock=True)
    if 'done' in payload:
        if not isinstance(payload['done'], bool):
            raise ApartmentError('ערך לא תקין')
        item.done_at = (item.done_at or utc_now()) if payload['done'] else None
        if item.album_id:  # photos sent together are one issue
            ApartmentItem.query.filter_by(
                business_id=business_id, chat_id=item.chat_id, album_id=item.album_id, category=ISSUE,
            ).update({'done_at': item.done_at})
    if set(payload) - {'done'}:
        if 'category' in payload:
            if payload['category'] not in CATEGORIES:
                raise ApartmentError('סוג לא תקין')
            item.category = payload['category']
        if 'apartment_id' in payload:
            apartment = None
            if payload['apartment_id'] is not None:
                try:
                    apartment = Apartment.query.filter_by(business_id=business_id, id=payload['apartment_id']).first()
                except Exception as exc:  # not a UUID
                    raise ApartmentError('הדירה לא נמצאה') from exc
                if apartment is None:
                    raise ApartmentError('הדירה לא נמצאה')
            if item.apartment_id != (apartment.id if apartment else None):
                item.apartment_id, item.matched_by = (apartment.id if apartment else None), matcher.MANUAL
        for key in ('summary', 'vendor'):
            if key in payload:
                if payload[key] is not None and not isinstance(payload[key], str):
                    raise ApartmentError('ערך לא תקין')
                setattr(item, key, (payload[key] or '').strip()[:200] or None)
        if 'amount' in payload:
            item.amount = clean_amount(payload['amount'])
        if 'document_date' in payload:
            try:
                item.document_date = date.fromisoformat(payload['document_date']) if payload['document_date'] else None
            except (TypeError, ValueError) as exc:
                raise ApartmentError('תאריך לא תקין') from exc
        item.reviewed_by_user_id = user_id
        if item.category == OTHER:
            unfile(item)
            item.state, item.review_reason = ITEM_IGNORED, None
        elif item.category is None:
            raise ApartmentError('יש לבחור סוג')
        elif item.apartment_id is None:
            raise ApartmentError('יש לבחור דירה')
        else:
            if item.category != EXPENSE:
                item.amount = item.vendor = None
            _file(item)
    db.session.commit()
    return item_dict(*_query(business_id).filter(ApartmentItem.id == item.id).one())
