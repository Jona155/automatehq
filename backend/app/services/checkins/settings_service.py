"""Check-in settings: the account's row, the per-site switches, and which
sites are on."""
from __future__ import annotations

from datetime import time
from typing import Any, Dict, Iterable, List, Optional

from ...extensions import db
from ...models.checkins import (
    CHANNELS, KIND_DAY, KIND_END, KIND_START, LANGUAGES, MODE_ALL_SITES, MODE_OFF, MODE_SELECTED_SITES, MODES,
    CheckinSettings, CheckinSiteSettings,
)
from ...models.sites import WITHOUT_SITE_NAME, Site


# The morning question must leave room for its reminder and the sick-day
# question before the evening one goes out.
MIN_HOURS_BETWEEN_QUESTIONS = 2
REMINDER_MINUTES_RANGE = (10, 180)


class SettingsError(ValueError):
    """A setting value that cannot be saved; the message is shown to the admin."""


def slots(settings: CheckinSettings) -> List[tuple]:
    """The day's questions as ``(kind, ask time)``: one after the shift, or the
    start in the morning and the finish in the evening."""
    if settings.morning_enabled:
        return [(KIND_START, settings.morning_ask_time), (KIND_END, settings.ask_time)]
    return [(KIND_DAY, settings.ask_time)]


def messages_per_day(settings: CheckinSettings) -> int:
    """The most questions and follow-ups one employee can get in a day (answers
    to their own replies are not counted)."""
    reminder = 1 if settings.reminder_minutes else 0
    if not settings.morning_enabled:
        return 1 + reminder
    return 2 + 2 * reminder + (1 if reminder and settings.sick_question else 0)


def get_settings(business_id) -> Optional[CheckinSettings]:
    return CheckinSettings.query.filter_by(business_id=business_id).first()


def get_or_create_settings(business_id) -> CheckinSettings:
    settings = get_settings(business_id)
    if settings is None:
        settings = CheckinSettings(business_id=business_id)
        db.session.add(settings)
        db.session.flush()
    return settings


def site_rows(business_id) -> Dict[Any, CheckinSiteSettings]:
    rows = CheckinSiteSettings.query.filter_by(business_id=business_id).all()
    return {row.site_id: row for row in rows}


def site_is_on(mode: str, row: Optional[CheckinSiteSettings]) -> bool:
    if mode == MODE_ALL_SITES:
        return row is None or row.enabled
    if mode == MODE_SELECTED_SITES:
        return row is not None and row.enabled
    return False


def candidate_sites(business_id) -> List[Site]:
    """Sites that can take check-ins: active, and not the "no site" bucket."""
    return Site.query.filter(
        Site.business_id == business_id, Site.is_active.is_(True), Site.site_name != WITHOUT_SITE_NAME,
    ).order_by(Site.site_name).all()


def enabled_site_ids(business_id, settings: Optional[CheckinSettings] = None) -> List[Any]:
    settings = settings or get_settings(business_id)
    if settings is None or settings.mode == MODE_OFF:
        return []
    rows = site_rows(business_id)
    return [site.id for site in candidate_sites(business_id) if site_is_on(settings.mode, rows.get(site.id))]


# --- parsing what the settings page sends -------------------------------------
def parse_time(value, label, allow_none=False) -> Optional[time]:
    if value in (None, ''):
        if allow_none:
            return None
        raise SettingsError(f'{label}: חסרה שעה')
    try:
        hour, minute = str(value).strip().split(':')[:2]
        return time(int(hour), int(minute))
    except (ValueError, TypeError):
        raise SettingsError(f'{label}: שעה לא תקינה (HH:MM)')


def _number(value, label, low, high, integer=False):
    try:
        number = int(value) if integer else float(value)
    except (ValueError, TypeError):
        raise SettingsError(f'{label}: ערך לא תקין')
    if isinstance(value, bool) or not low <= number <= high:
        raise SettingsError(f'{label}: הערך חייב להיות בין {low} ל-{high}')
    return number


def _weekdays(value: Iterable) -> List[int]:
    try:
        days = sorted({int(day) for day in value})
    except (ValueError, TypeError):
        raise SettingsError('ימי עבודה: ערך לא תקין')
    if not days or any(day < 0 or day > 6 for day in days):
        raise SettingsError('ימי עבודה: יש לבחור לפחות יום אחד')
    return days


def update_settings(business_id, payload: Dict[str, Any], user_id) -> CheckinSettings:
    settings = get_or_create_settings(business_id)
    if 'mode' in payload:
        if payload['mode'] not in MODES:
            raise SettingsError('מצב הפעלה לא תקין')
        settings.mode = payload['mode']
    if 'channel' in payload:
        if payload['channel'] not in CHANNELS:
            raise SettingsError('ערוץ לא תקין')
        settings.channel = payload['channel']
    if 'dry_run' in payload:
        if not isinstance(payload['dry_run'], bool):
            raise SettingsError('ערך לא תקין')
        settings.dry_run = payload['dry_run']
    if 'ask_time' in payload:
        settings.ask_time = parse_time(payload['ask_time'], 'שעת השאלה')
    for key in ('morning_enabled', 'sick_question'):
        if key in payload:
            if not isinstance(payload[key], bool):
                raise SettingsError('ערך לא תקין')
            setattr(settings, key, payload[key])
    if 'morning_ask_time' in payload:
        settings.morning_ask_time = parse_time(payload['morning_ask_time'], 'שעת שאלת הבוקר')
    if 'reminder_minutes' in payload:
        minutes = payload['reminder_minutes']
        if minutes != 0 or isinstance(minutes, bool):       # 0 switches the reminder off
            minutes = _number(minutes, 'תזכורת (דקות)', *REMINDER_MINUTES_RANGE, integer=True)
        settings.reminder_minutes = minutes
    if 'language' in payload:
        if payload['language'] not in LANGUAGES:
            raise SettingsError('שפה לא נתמכת')
        settings.language = payload['language']
    if settings.morning_enabled:
        gap = (settings.ask_time.hour * 60 + settings.ask_time.minute
               - settings.morning_ask_time.hour * 60 - settings.morning_ask_time.minute)
        if gap < MIN_HOURS_BETWEEN_QUESTIONS * 60:
            raise SettingsError(
                f'שאלת הבוקר חייבת לצאת לפחות {MIN_HOURS_BETWEEN_QUESTIONS} שעות לפני שאלת הערב')
    # The sick-day question follows the morning reminder: without both it is never asked.
    if not (settings.morning_enabled and settings.reminder_minutes):
        settings.sick_question = False
    if 'work_weekdays' in payload:
        settings.work_weekdays = _weekdays(payload['work_weekdays'])
    if 'missing_days_threshold' in payload:
        settings.missing_days_threshold = _number(payload['missing_days_threshold'], 'ימי חוסר', 1, 31, integer=True)
    if 'daily_hours_threshold' in payload:
        settings.daily_hours_threshold = _number(payload['daily_hours_threshold'], 'שעות ביום', 1, 24)
    if 'monthly_hours_threshold' in payload:
        settings.monthly_hours_threshold = _number(payload['monthly_hours_threshold'], 'שעות בחודש', 1, 744)
    if 'monthly_message_cap' in payload:
        settings.monthly_message_cap = _number(payload['monthly_message_cap'], 'תקרת הודעות', 0, 1000000, integer=True)
    settings.updated_by_user_id = user_id
    db.session.flush()
    return settings


def update_site(business_id, site_id, payload: Dict[str, Any]) -> CheckinSiteSettings:
    site = Site.query.filter_by(id=site_id, business_id=business_id).first()
    if site is None or site.site_name == WITHOUT_SITE_NAME:
        raise LookupError('Site not found')
    row = CheckinSiteSettings.query.filter_by(site_id=site_id).first()
    if row is None:
        row = CheckinSiteSettings(business_id=business_id, site_id=site_id, enabled=False)
        db.session.add(row)
    if 'enabled' in payload:
        if not isinstance(payload['enabled'], bool):
            raise SettingsError('ערך לא תקין')
        row.enabled = payload['enabled']
    db.session.flush()
    return row


def _hhmm(value: Optional[time]) -> Optional[str]:
    return value.strftime('%H:%M') if value else None


def settings_json(settings: CheckinSettings) -> Dict[str, Any]:
    return {
        'mode': settings.mode,
        'dry_run': settings.dry_run,
        'ask_time': _hhmm(settings.ask_time),
        'morning_enabled': settings.morning_enabled,
        'morning_ask_time': _hhmm(settings.morning_ask_time),
        'reminder_minutes': settings.reminder_minutes,
        'sick_question': settings.sick_question,
        'language': settings.language,
        'work_weekdays': list(settings.work_weekdays or []),
        'missing_days_threshold': settings.missing_days_threshold,
        'daily_hours_threshold': float(settings.daily_hours_threshold),
        'monthly_hours_threshold': float(settings.monthly_hours_threshold),
        'monthly_message_cap': settings.monthly_message_cap,
        'channel': settings.channel,
    }


def site_json(site: Site, settings: CheckinSettings, row: Optional[CheckinSiteSettings]) -> Dict[str, Any]:
    return {
        'id': str(site.id),
        'name': site.site_name,
        'on': site_is_on(settings.mode, row),
        'enabled': row.enabled if row is not None else None,
    }
