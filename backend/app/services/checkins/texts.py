"""Every message sent to an employee, in each language the account can choose.

Code writes these, never the model. To change a wording or add a language,
this is the only file to touch: add the language to ``models.checkins.LANGUAGES``
and give every key below a text in it (``test_checkin_texts`` fails on a gap).

The Sinhala texts ask for times in 24-hour form: the code that checks a reading
knows "am"/"pm" but not their Sinhala forms, so "16:00" is read more surely.
"""
from __future__ import annotations

from datetime import date, time
from typing import Dict, List, Optional, Sequence, Tuple

from ...models.checkins import KIND_DAY, KIND_END, KIND_START, LANGUAGE_ENGLISH, LANGUAGE_SINHALA, LANGUAGES
from . import time_parser as tp

EN, SI = LANGUAGE_ENGLISH, LANGUAGE_SINHALA

# What a question asks for.
ASKS_BOTH = 'BOTH'
ASKS_START = 'START'
ASKS_END = 'END'

_TEXTS: Dict[str, Dict[str, str]] = {
    # --- the questions ---------------------------------------------------------
    'question.DAY': {
        EN: '{hello} this is {business}.\n'
            'What time did you start and finish work today ({day})?\n'
            'For example: 7:00 to 16:00. If you did not work today, just tell us.',
        SI: 'ආයුබෝවන් {name}! මෙය {business} වෙතින් එවන පණිවිඩයකි.\n'
            'ඔබ අද ({day}) වැඩ පටන් ගත්තේ සහ අවසන් කළේ කීයටද?\n'
            'උදාහරණයක්: 7:00 සිට 16:00 දක්වා. ඔබ අද වැඩ නොකළේ නම්, ඒ බව දන්වන්න.',
    },
    'question.START': {
        EN: 'Good morning {name}, this is {business}.\n'
            'What time did you start work today ({day})?\n'
            'For example: 7:00. If you are not working today, just tell us.',
        SI: 'සුබ උදෑසනක් {name}! මෙය {business} වෙතින් එවන පණිවිඩයකි.\n'
            'ඔබ අද ({day}) වැඩ පටන් ගත්තේ කීයටද?\n'
            'උදාහරණයක්: 7:00. ඔබ අද වැඩ නොකරන්නේ නම්, ඒ බව දන්වන්න.',
    },
    # The evening question when the morning one was answered.
    'question.END': {
        EN: 'Good evening {name}.\n'
            'What time did you finish work today ({day})?\n'
            'For example: 16:00.',
        SI: 'සුබ සන්ධ්‍යාවක් {name}!\n'
            'ඔබ අද ({day}) වැඩ අවසන් කළේ කීයටද?\n'
            'උදාහරණයක්: 16:00.',
    },
    # The evening question when no start time is known yet.
    'question.END_BOTH': {
        EN: 'Good evening {name}, this is {business}.\n'
            'What time did you start and finish work today ({day})?\n'
            'For example: 7:00 to 16:00. If you did not work today, just tell us.',
        SI: 'සුබ සන්ධ්‍යාවක් {name}! මෙය {business} වෙතින් එවන පණිවිඩයකි.\n'
            'ඔබ අද ({day}) වැඩ පටන් ගත්තේ සහ අවසන් කළේ කීයටද?\n'
            'උදාහරණයක්: 7:00 සිට 16:00 දක්වා. ඔබ අද වැඩ නොකළේ නම්, ඒ බව දන්වන්න.',
    },
    # --- follow-ups to a question nobody answered --------------------------------
    'reminder.START': {
        EN: 'Reminder: please send the time you started work today.',
        SI: 'මතක් කිරීමක්: කරුණාකර ඔබ අද වැඩ පටන් ගත් වේලාව එවන්න.',
    },
    'reminder.END': {
        EN: 'Reminder: please send the time you finished work today.',
        SI: 'මතක් කිරීමක්: කරුණාකර ඔබ අද වැඩ අවසන් කළ වේලාව එවන්න.',
    },
    'reminder.BOTH': {
        EN: 'Reminder: please send the times you started and finished work today.',
        SI: 'මතක් කිරීමක්: කරුණාකර ඔබ අද වැඩ පටන් ගත් සහ අවසන් කළ වේලාවන් එවන්න.',
    },
    'sick.question': {
        EN: 'We have not heard from you today. Would you like to report a sick day? Please reply yes or no.',
        SI: 'අද ඔබෙන් පිළිතුරක් ලැබුණේ නැත. ඔබට අසනීප නිවාඩු දිනයක් වාර්තා කිරීමට අවශ්‍යද? '
            'කරුණාකර "ඔව්" හෝ "නැහැ" ලෙස පිළිතුරු දෙන්න.',
    },
    'sick.advice': {
        EN: 'Please contact your field manager, who will arrange for a doctor to come to your home.',
        SI: 'කරුණාකර ඔබේ ක්ෂේත්‍ර කළමනාකරු හා සම්බන්ධ වන්න. එවිට ඔබේ නිවසට වෛද්‍යවරයකු ගෙන්වා දෙනු ඇත.',
    },
    'sick.declined': {
        EN: 'Thank you. Your manager will contact you about today.',
        SI: 'ස්තූතියි. අද දිනය ගැන ඔබේ කළමනාකරු ඔබ හා සම්බන්ධ වනු ඇත.',
    },
    # --- answers to a reply --------------------------------------------------------
    'echo': {
        EN: 'Recorded for {day}: {what}.\n{fix}',
        SI: '{day} දිනය සඳහා සටහන් කළා: {what}.\n{fix}',
    },
    'echo.fix.BOTH': {
        EN: 'If this is wrong, reply with the correct start and finish time.',
        SI: 'මෙය වැරදි නම්, නිවැරදි ආරම්භක සහ අවසන් වේලාවන් එවන්න.',
    },
    'echo.fix.ONE': {
        EN: 'If this is wrong, reply with the correct time.',
        SI: 'මෙය වැරදි නම්, නිවැරදි වේලාව එවන්න.',
    },
    'what.WORKED': {EN: '{start}–{end} ({hours}h)', SI: '{start}–{end} (පැය {hours})'},
    'what.START': {EN: 'started at {start}', SI: 'වැඩ ආරම්භය {start}'},
    'what.END': {EN: 'finished at {end}', SI: 'වැඩ අවසානය {end}'},
    'what.SICK': {EN: 'sick day', SI: 'අසනීප නිවාඩු දිනයක්'},
    'what.VACATION': {EN: 'vacation day', SI: 'නිවාඩු දිනයක්'},
    'what.NOT_WORKED': {EN: 'did not work', SI: 'වැඩ නොකළ දිනයක්'},
    'clarify.choice': {
        EN: 'Just to be sure about {day}: was it {first} or {second}?\n{how}',
        SI: '{day} දිනය ගැන තහවුරු කර ගැනීමට: එය {first} ද, නැතහොත් {second} ද?\n{how}',
    },
    'clarify.BOTH': {
        EN: 'Sorry, I could not read that. What time did you start and finish work on {day}?\n'
            'Please write both times with am/pm, for example: 7:00am to 4:00pm. '
            'If you did not work that day, reply "did not work".',
        SI: 'සමාවන්න, එය කියවීමට නොහැකි විය. {day} දින ඔබ වැඩ පටන් ගත්තේ සහ අවසන් කළේ කීයටද?\n'
            'කරුණාකර වේලාවන් දෙකම පැය 24 ක්‍රමයට ලියන්න. උදාහරණයක්: 7:00 සිට 16:00 දක්වා. '
            'එදින වැඩ නොකළේ නම්, "වැඩ නොකළා" ලෙස පිළිතුරු දෙන්න.',
    },
    'clarify.START': {
        EN: 'Sorry, I could not read that. What time did you start work on {day}?\n'
            'Please write the time with am/pm, for example: 7:00am.',
        SI: 'සමාවන්න, එය කියවීමට නොහැකි විය. {day} දින ඔබ වැඩ පටන් ගත්තේ කීයටද?\n'
            'කරුණාකර වේලාව පැය 24 ක්‍රමයට ලියන්න. උදාහරණයක්: 7:00.',
    },
    'clarify.END': {
        EN: 'Sorry, I could not read that. What time did you finish work on {day}?\n'
            'Please write the time with am/pm, for example: 4:00pm.',
        SI: 'සමාවන්න, එය කියවීමට නොහැකි විය. {day} දින ඔබ වැඩ අවසන් කළේ කීයටද?\n'
            'කරුණාකර වේලාව පැය 24 ක්‍රමයට ලියන්න. උදාහරණයක්: 16:00.',
    },
    'how.BOTH': {
        EN: 'Please reply with both times and am/pm, for example: 7:00am to 4:00pm.',
        SI: 'කරුණාකර වේලාවන් දෙකම පැය 24 ක්‍රමයට ලියන්න. උදාහරණයක්: 7:00 සිට 16:00 දක්වා.',
    },
    'how.ONE': {
        EN: 'Please reply with the time and am/pm, for example: 7:00am.',
        SI: 'කරුණාකර වේලාව පැය 24 ක්‍රමයට ලියන්න. උදාහරණයක්: 16:00.',
    },
    'text_only': {
        EN: 'Please send your start and finish time as a text message, for example: 7:00am to 4:00pm.',
        SI: 'කරුණාකර වේලාව ලිඛිත පණිවිඩයක් (text) ලෙස එවන්න. උදාහරණයක්: 7:00 සිට 16:00 දක්වා.',
    },
    'unreadable_edit': {
        EN: 'We saw that you edited your message but could not read the change. '
            'Please send your start and finish time again.',
        SI: 'ඔබ පණිවිඩය සංස්කරණය කළ බව අපි දුටුවෙමු, නමුත් වෙනස කියවීමට නොහැකි විය. '
            'කරුණාකර වේලාව නැවත එවන්න.',
    },
    'too_long': {
        EN: 'That message is too long for us to read. Please send only your start and finish time, '
            'for example: 7:00 to 16:00.',
        SI: 'එම පණිවිඩය අපට කියවීමට දිග වැඩියි. කරුණාකර වේලාව පමණක් එවන්න. '
            'උදාහරණයක්: 7:00 සිට 16:00 දක්වා.',
    },
    'handed_over': {
        EN: 'Thank you. We could not read the times, so your manager will check this day with you.',
        SI: 'ස්තූතියි. අපට වේලාව කියවීමට නොහැකි වූ බැවින්, ඔබේ කළමනාකරු මෙම දිනය ඔබ සමඟ පරීක්ෂා කරනු ඇත.',
    },
}

KEYS = tuple(_TEXTS)


def _lang(lang: Optional[str]) -> str:
    return lang if lang in LANGUAGES else EN


def text(key: str, lang: Optional[str], **values) -> str:
    return _TEXTS[key][_lang(lang)].format(**values)


def day_label(work_date: date, lang: Optional[str]) -> str:
    """English keeps the weekday ("Tue 22 Dec"); elsewhere the date in digits."""
    return work_date.strftime('%a %d %b') if _lang(lang) == EN else work_date.strftime('%d/%m')


def _clock(value: time) -> str:
    return value.strftime('%H:%M')


def _first_name(full_name: Optional[str]) -> str:
    return (full_name or '').strip().split(' ')[0]


def asks(kind: str, start_known: bool) -> str:
    """What a question of ``kind`` asks for. The evening question asks only for
    the finish when the morning one was answered, and for both otherwise."""
    if kind == KIND_START:
        return ASKS_START
    if kind == KIND_END and start_known:
        return ASKS_END
    return ASKS_BOTH


def question_text(lang: Optional[str], kind: str, employee_name: str, business_name: str, work_date: date,
                  start_known: bool = False) -> str:
    name = _first_name(employee_name)
    key = {KIND_START: 'question.START', KIND_DAY: 'question.DAY'}.get(
        kind, 'question.END' if start_known else 'question.END_BOTH')
    return text(key, lang, name=name, business=business_name, day=day_label(work_date, lang),
                hello=f'Hi {name},' if name else 'Hi,').replace('  ', ' ').replace(' !', '!').replace(' ,', ',')


def reminder_text(lang: Optional[str], kind: str, start_known: bool = False) -> str:
    return text(f'reminder.{asks(kind, start_known)}', lang)


def describe(lang: Optional[str], kind: str, start: Optional[time], end: Optional[time], hours) -> str:
    """What was recorded, in words: a full day, one of its two times, or a day off."""
    if kind != tp.WORKED:
        return text(f'what.{kind}' if f'what.{kind}' in _TEXTS else 'what.NOT_WORKED', lang)
    if start is not None and end is not None:
        return text('what.WORKED', lang, start=_clock(start), end=_clock(end), hours=f'{hours:g}')
    if start is not None:
        return text('what.START', lang, start=_clock(start))
    return text('what.END', lang, end=_clock(end))


def echo_text(lang: Optional[str], work_date: date, kind: str, start: Optional[time], end: Optional[time], hours) -> str:
    whole = kind != tp.WORKED or (start is not None and end is not None)
    return text('echo', lang, day=day_label(work_date, lang), what=describe(lang, kind, start, end, hours),
                fix=text('echo.fix.BOTH' if whole else 'echo.fix.ONE', lang))


def clarify_text(lang: Optional[str], work_date: date, asked: str,
                 options: Sequence[Tuple[Optional[time], Optional[time]]] = ()) -> str:
    """The one follow-up question. ``options`` are the readings the written
    times allow: two of them are offered as a choice."""
    day = day_label(work_date, lang)
    if len(options) >= 2:
        def show(option):
            return '–'.join(_clock(value) for value in option if value is not None)
        single = any(a is None or b is None for a, b in options[:2])
        return text('clarify.choice', lang, day=day, first=show(options[0]), second=show(options[1]),
                    how=text('how.ONE' if single else 'how.BOTH', lang))
    return text(f'clarify.{asked}', lang, day=day)


# --- what the model is told we asked (always English) ---------------------------
def for_model(kind: str, start_known: bool, sick_asked: bool) -> str:
    if sick_asked:
        return ('We asked when they started work today, reminded them, and then asked: '
                '"Would you like to report a sick day? Please reply yes or no."')
    return {
        ASKS_START: 'What time did you start work today? (the start time only)',
        ASKS_END: 'What time did you finish work today? (the finish time only)',
        ASKS_BOTH: 'What time did you start and finish work today? If you did not work today, just tell us.',
    }[asks(kind, start_known)]


# --- the settings page: what employees will receive ------------------------------
def preview(settings, business_name: str, work_date: date) -> List[Dict[str, str]]:
    """The messages the saved settings lead to, in order, so an admin (or a
    native speaker they forward it to) can read them before anything is sent."""
    lang = settings.language
    name = {EN: 'Nimal', SI: 'නිමල්'}[_lang(lang)]
    rows: List[Tuple[str, str]] = []

    def question(key, kind, start_known=False):
        rows.append((key, question_text(lang, kind, name, business_name, work_date, start_known)))

    reminders = bool(settings.reminder_minutes)
    if settings.morning_enabled:
        question('morning', KIND_START)
        if reminders:
            rows.append(('morning_reminder', reminder_text(lang, KIND_START)))
            if settings.sick_question:
                rows.append(('sick_question', text('sick.question', lang)))
                rows.append(('sick_yes', text('sick.advice', lang)))
                rows.append(('sick_no', text('sick.declined', lang)))
        question('evening', KIND_END, True)
        if reminders:
            rows.append(('evening_reminder', reminder_text(lang, KIND_END, True)))
        question('evening_no_start', KIND_END, False)
        rows.append(('recorded_start', echo_text(lang, work_date, tp.WORKED, time(7, 0), None, None)))
    else:
        question('day', KIND_DAY)
        if reminders:
            rows.append(('day_reminder', reminder_text(lang, KIND_DAY)))
    rows.append(('recorded', echo_text(lang, work_date, tp.WORKED, time(7, 0), time(16, 0), 9.0)))
    return [{'key': key, 'text': value} for key, value in rows]
