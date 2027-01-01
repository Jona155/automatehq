"""Every message sent to an employee, in each language the account can choose
(``checkin_settings.language``).

Code writes these, never the model. To change a wording or add a language,
this is the only file to touch: add the language to ``models.checkins.LANGUAGES``
and give every key below a text in it (``test_checkin_texts`` fails on a gap).

The Sinhala texts ask for times in 24-hour form: the code that checks a reading
knows "am"/"pm" but not their Sinhala forms, so "16:00" is read more surely.
"""
from __future__ import annotations

from datetime import date, time
from typing import Dict, List, Optional, Sequence, Tuple

from ...models.checkins import LANGUAGE_ENGLISH, LANGUAGE_SINHALA, LANGUAGES
from . import time_parser as tp

EN, SI = LANGUAGE_ENGLISH, LANGUAGE_SINHALA

_TEXTS: Dict[str, Dict[str, str]] = {
    'question': {
        EN: '{hello} this is {business}.\n'
            'What time did you start and finish work today ({day})?\n'
            'For example: 7:00 to 16:00. If you did not work today, just tell us.',
        SI: '{hello} මෙය {business} වෙතින් එවන පණිවිඩයකි.\n'
            'ඔබ අද ({day}) වැඩ පටන් ගත්තේ සහ අවසන් කළේ කීයටද?\n'
            'උදාහරණයක්: 7:00 සිට 16:00 දක්වා. ඔබ අද වැඩ නොකළේ නම්, ඒ බව දන්වන්න.',
    },
    'hello': {EN: 'Hi {name},', SI: 'ආයුබෝවන් {name}!'},
    'hello.nameless': {EN: 'Hi,', SI: 'ආයුබෝවන්!'},
    'echo': {
        EN: 'Recorded for {day}: {what}.\nIf this is wrong, reply with the correct start and finish time.',
        SI: '{day} දිනය සඳහා සටහන් කළා: {what}.\nමෙය වැරදි නම්, නිවැරදි ආරම්භක සහ අවසන් වේලාවන් එවන්න.',
    },
    'what.WORKED': {EN: '{start}–{end} ({hours}h)', SI: '{start}–{end} (පැය {hours})'},
    'what.SICK': {EN: 'sick day', SI: 'අසනීප නිවාඩු දිනයක්'},
    'what.VACATION': {EN: 'vacation day', SI: 'නිවාඩු දිනයක්'},
    'what.NOT_WORKED': {EN: 'did not work', SI: 'වැඩ නොකළ දිනයක්'},
    'clarify.choice': {
        EN: 'Just to be sure about {day}: was it {first} or {second}?\n'
            'Please reply with both times and am/pm, for example: 7:00am to 4:00pm.',
        SI: '{day} දිනය ගැන තහවුරු කර ගැනීමට: එය {first} ද, නැතහොත් {second} ද?\n'
            'කරුණාකර වේලාවන් දෙකම පැය 24 ක්‍රමයට ලියන්න. උදාහරණයක්: 7:00 සිට 16:00 දක්වා.',
    },
    'clarify': {
        EN: 'Sorry, I could not read that. What time did you start and finish work on {day}?\n'
            'Please write both times with am/pm, for example: 7:00am to 4:00pm. '
            'If you did not work that day, reply "did not work".',
        SI: 'සමාවන්න, එය කියවීමට නොහැකි විය. {day} දින ඔබ වැඩ පටන් ගත්තේ සහ අවසන් කළේ කීයටද?\n'
            'කරුණාකර වේලාවන් දෙකම පැය 24 ක්‍රමයට ලියන්න. උදාහරණයක්: 7:00 සිට 16:00 දක්වා. '
            'එදින වැඩ නොකළේ නම්, "වැඩ නොකළා" ලෙස පිළිතුරු දෙන්න.',
    },
    'text_only': {
        EN: 'Please send your start and finish time as a text message, for example: 7:00am to 4:00pm.',
        SI: 'කරුණාකර වේලාවන් ලිඛිත පණිවිඩයක් (text) ලෙස එවන්න. උදාහරණයක්: 7:00 සිට 16:00 දක්වා.',
    },
    'unreadable_edit': {
        EN: 'We saw that you edited your message but could not read the change. '
            'Please send your start and finish time again.',
        SI: 'ඔබ පණිවිඩය සංස්කරණය කළ බව අපි දුටුවෙමු, නමුත් වෙනස කියවීමට නොහැකි විය. '
            'කරුණාකර ආරම්භක සහ අවසන් වේලාවන් නැවත එවන්න.',
    },
    'too_long': {
        EN: 'That message is too long for us to read. Please send only your start and finish time, '
            'for example: 7:00 to 16:00.',
        SI: 'එම පණිවිඩය අපට කියවීමට දිග වැඩියි. කරුණාකර ආරම්භක සහ අවසන් වේලාවන් පමණක් එවන්න. '
            'උදාහරණයක්: 7:00 සිට 16:00 දක්වා.',
    },
    'handed_over': {
        EN: 'Thank you. We could not read the times, so your manager will check this day with you.',
        SI: 'ස්තූතියි. අපට වේලාවන් කියවීමට නොහැකි වූ බැවින්, ඔබේ කළමනාකරු මෙම දිනය ඔබ සමඟ පරීක්ෂා කරනු ඇත.',
    },
}

KEYS = tuple(_TEXTS)

# What the model is told we asked: always English, whatever language it was sent in.
QUESTION_FOR_MODEL = 'What time did you start and finish work today? If you did not work today, just tell us.'


def _lang(lang: Optional[str]) -> str:
    """An unknown language falls back to English instead of failing a send."""
    return lang if lang in LANGUAGES else EN


def text(key: str, lang: Optional[str], **values) -> str:
    return _TEXTS[key][_lang(lang)].format(**values)


def day_label(work_date: date, lang: Optional[str]) -> str:
    """English keeps the weekday ("Tue 22 Dec"); elsewhere the date in digits."""
    return work_date.strftime('%a %d %b') if _lang(lang) == EN else work_date.strftime('%d/%m')


def _clock(value: time) -> str:
    return value.strftime('%H:%M')


def question_text(lang: Optional[str], employee_name: str, business_name: str, work_date: date) -> str:
    first_name = (employee_name or '').strip().split(' ')[0]
    hello = text('hello', lang, name=first_name) if first_name else text('hello.nameless', lang)
    return text('question', lang, hello=hello, business=business_name, day=day_label(work_date, lang))


def describe(lang: Optional[str], kind: str, start: Optional[time], end: Optional[time], hours) -> str:
    if kind == tp.WORKED:
        return text('what.WORKED', lang, start=_clock(start), end=_clock(end), hours=f'{hours:g}')
    return text(f'what.{kind}' if f'what.{kind}' in _TEXTS else 'what.NOT_WORKED', lang)


def echo_text(lang: Optional[str], work_date: date, kind: str, start: Optional[time], end: Optional[time], hours) -> str:
    return text('echo', lang, day=day_label(work_date, lang), what=describe(lang, kind, start, end, hours))


def clarify_text(lang: Optional[str], work_date: date, options: Sequence[Tuple[time, time]] = ()) -> str:
    """The one follow-up question. ``options`` are the readings the written
    times allow: two of them are offered as a choice."""
    day = day_label(work_date, lang)
    if len(options) >= 2:
        first, second = (f'{_clock(a)}–{_clock(b)}' for a, b in options[:2])
        return text('clarify.choice', lang, day=day, first=first, second=second)
    return text('clarify', lang, day=day)


def preview(lang: Optional[str], business_name: str, work_date: date) -> List[Dict[str, str]]:
    """The messages employees get in ``lang``, so an admin (or a native speaker
    they forward it to) can read them before anything is sent."""
    name = {EN: 'Nimal', SI: 'නිමල්'}[_lang(lang)]
    return [
        {'key': 'question', 'text': question_text(lang, name, business_name, work_date)},
        {'key': 'recorded', 'text': echo_text(lang, work_date, tp.WORKED, time(7, 0), time(16, 0), 9.0)},
        {'key': 'recorded_sick', 'text': echo_text(lang, work_date, tp.SICK, None, None, None)},
        {'key': 'choice', 'text': clarify_text(lang, work_date, ((time(2, 0), time(10, 0)), (time(14, 0), time(22, 0))))},
        {'key': 'unclear', 'text': clarify_text(lang, work_date)},
        {'key': 'text_only', 'text': text('text_only', lang)},
        {'key': 'too_long', 'text': text('too_long', lang)},
        {'key': 'handed_over', 'text': text('handed_over', lang)},
    ]
