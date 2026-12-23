"""Reading a check-in reply by code: the clock times in it and every 24-hour
reading of them that is physically possible.

Pure functions, no database, no model and no configured shift. The model
decides what a reply means (``interpreter``), using the employee's own recent
days as context; this reader is the check on it. It lists the readings that
can be true — a shift of 1 to 16 hours, nothing in the future of the moment
the reply was sent — and a day is recorded only when the model's reading is
one of them (``allows``). When exactly one reading is possible the code and
the model must simply agree; when several are ("2 to 10" sent at night), the
choice is the model's and the echo to the employee is the safety net.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import product
from typing import List, Optional, Tuple

WORKED = 'WORKED'            # exactly one possible reading
SICK = 'SICK'
VACATION = 'VACATION'
NOT_WORKED = 'NOT_WORKED'
AMBIGUOUS = 'AMBIGUOUS'      # times found; several possible readings (``options``) or none
UNREADABLE = 'UNREADABLE'    # no pair of clock times this reader understands

MIN_SHIFT_MINUTES = 60
MAX_SHIFT_MINUTES = 16 * 60
# A reply may come a little before the stated end ("finishing at 4" sent 15:50).
SENT_GRACE_MINUTES = 15

_TIME_RE = re.compile(
    r'(?<![\d:.])'
    r'(?:(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?|(?P<hhmm>\d{4}))'
    r'\s*(?P<mer>a\.?m\.?|p\.?m\.?)?'
    r'(?![\d:])',
    re.IGNORECASE,
)
_DURATION_RE = re.compile(r'\d\s*(hours?|hrs?|h\b|minutes?|mins?\b)', re.IGNORECASE)
_SICK_RE = re.compile(r'\b(sick|ill|unwell|doctor|hospital)\b', re.IGNORECASE)
_VACATION_RE = re.compile(r'\b(vacation|holiday|annual leave|on leave)\b', re.IGNORECASE)
_NOT_WORKED_RE = re.compile(
    r"\b(day off|off today|did ?n[o']?t work|did not work|no work|not working|was off|stayed home)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TimeToken:
    """A clock time as written. ``fixed`` means its 24-hour value is not in
    doubt (am/pm given, an hour of 13+, or a zero-padded hour like "07:00")."""
    hour: int
    minute: int
    fixed: bool

    def candidates(self) -> List[int]:
        """Possible minutes-since-midnight."""
        base = self.hour * 60 + self.minute
        if self.fixed:
            return [base]
        morning = (self.hour % 12) * 60 + self.minute
        return [morning, morning + 12 * 60]


@dataclass(frozen=True)
class Reading:
    kind: str
    start: Optional[time] = None
    end: Optional[time] = None
    hours: Optional[float] = None
    overnight: bool = False
    # Every possible reading, day shifts first.
    options: Tuple[Tuple[time, time], ...] = field(default_factory=tuple)

    def to_json(self) -> dict:
        return {
            'kind': self.kind,
            'start': self.start.strftime('%H:%M') if self.start else None,
            'end': self.end.strftime('%H:%M') if self.end else None,
            'hours': self.hours,
            'overnight': self.overnight,
            'options': [[a.strftime('%H:%M'), b.strftime('%H:%M')] for a, b in self.options],
        }


def find_times(text: str) -> List[TimeToken]:
    """Every clock time written in ``text``; invalid ones (25:00) are dropped."""
    tokens = []
    for match in _TIME_RE.finditer(text or ''):
        meridiem = (match.group('mer') or '').replace('.', '').lower()
        if match.group('hhmm'):
            raw_hour, hour, minute = match.group('hhmm')[:2], int(match.group('hhmm')[:2]), int(match.group('hhmm')[2:])
        else:
            raw_hour, hour, minute = match.group('h'), int(match.group('h')), int(match.group('m') or 0)
        if minute > 59 or hour > 23:
            continue
        if meridiem:
            if not 1 <= hour <= 12:
                continue
            hour = hour % 12 + (12 if meridiem == 'pm' else 0)
            tokens.append(TimeToken(hour, minute, True))
            continue
        fixed = hour >= 13 or hour == 0 or (len(raw_hour) == 2 and raw_hour.startswith('0'))
        tokens.append(TimeToken(hour, minute, fixed))
    return tokens


def _clock(minutes: int) -> time:
    minutes %= 24 * 60
    return time(minutes // 60, minutes % 60)


def resolve(
    start: TimeToken,
    end: TimeToken,
    *,
    work_date: Optional[date] = None,
    sent_at: Optional[datetime] = None,
) -> Reading:
    """Every 24-hour reading of a start and an end time that can be true.

    The shift starts on ``work_date`` and may run past midnight. ``sent_at`` is
    the local moment the reply was sent: nothing in a reply lies in its future,
    which alone settles most "7 to 4" replies, since they arrive in the evening.
    """
    day_start = datetime.combine(work_date, time(0)) if work_date else None
    valid = []
    for s, e in product(start.candidates(), end.candidates()):
        length = (e - s) % (24 * 60)
        if not MIN_SHIFT_MINUTES <= length <= MAX_SHIFT_MINUTES:
            continue
        if sent_at and day_start:
            began = day_start + timedelta(minutes=s)
            if began > sent_at or began + timedelta(minutes=length) > sent_at + timedelta(minutes=SENT_GRACE_MINUTES):
                continue
        valid.append((e <= s, s, e, length))

    valid.sort()
    options = tuple((_clock(s), _clock(e)) for _, s, e, _ in valid)
    if len(valid) != 1:
        return Reading(AMBIGUOUS, options=options)
    overnight, s, e, length = valid[0]
    return Reading(WORKED, start=_clock(s), end=_clock(e), hours=round(length / 60, 2),
                   overnight=overnight, options=options)


def read_reply(text: str, *, work_date: Optional[date] = None, sent_at: Optional[datetime] = None,
               end_first: bool = False) -> Reading:
    """The code's reading of a whole reply. ``end_first`` reads the two times in
    the other order ("finish 5 start 8")."""
    text = text or ''
    tokens = find_times(text)
    if _DURATION_RE.search(text) or len(tokens) != len(_TIME_RE.findall(text)):
        # "worked 8 hours", "30 min break", "25:00": numbers that are not clock times.
        return Reading(UNREADABLE)
    if not tokens:
        if _SICK_RE.search(text):
            return Reading(SICK)
        if _VACATION_RE.search(text):
            return Reading(VACATION)
        if _NOT_WORKED_RE.search(text):
            return Reading(NOT_WORKED)
        return Reading(UNREADABLE)
    if len(tokens) != 2:
        # One number ("7") or three ("7 to 4 and then 6 to 8"): not a start and
        # an end this reader can check.
        return Reading(UNREADABLE)
    first, second = (tokens[1], tokens[0]) if end_first else (tokens[0], tokens[1])
    return resolve(first, second, work_date=work_date, sent_at=sent_at)


def possible(start: time, end: time, *, work_date: Optional[date] = None, sent_at: Optional[datetime] = None) -> bool:
    """Whether a start and end already in 24-hour form can be true: the check
    for a reply this reader could not take apart itself ("seven till four")."""
    reading = resolve(TimeToken(start.hour, start.minute, True), TimeToken(end.hour, end.minute, True),
                      work_date=work_date, sent_at=sent_at)
    return reading.kind == WORKED


def allows(reading: Reading, start: time, end: time) -> bool:
    """Whether ``start``–``end`` (the model's reading) is one this reader found possible."""
    return (start, end) in reading.options
