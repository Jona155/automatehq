"""Reading a check-in reply by code: the clock times in it and every 24-hour
reading of them that is physically possible.

Pure functions, no database, no model and no configured shift. The model
decides what a reply means (``interpreter``), using the employee's own recent
days as context; this reader is the check on it. It lists the readings that
the written times allow, and a day is recorded only when the model's reading
is one of them (``allows``). Neither the moment the reply was sent nor the
length of the day rules a reading out (the employee knows what they worked, may
answer before the shift ends, and may have worked a very long day); they only
order the readings: a day of 1-16 hours finished by then, else begun by then,
else still to come, else a shorter or longer day. When exactly one reading is possible the code and
the model must simply agree; when several are ("2 to 10" sent at night), the
choice is the model's and the echo to the employee is the safety net.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import product
from typing import List, Optional, Tuple

WORKED = 'WORKED'            # one reading stands out (``start``/``end``); ``options`` lists all
SICK = 'SICK'
VACATION = 'VACATION'
NOT_WORKED = 'NOT_WORKED'
AMBIGUOUS = 'AMBIGUOUS'      # times found; several readings (``options``) with none standing out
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


def usual_length(minutes: int) -> bool:
    return MIN_SHIFT_MINUTES <= minutes <= MAX_SHIFT_MINUTES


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
    # Every reading the written times allow, the likeliest for the reply time first.
    # For a reply to a question about one time only (``read_single``) the other
    # half of each pair is ``None``.
    options: Tuple[Tuple[Optional[time], Optional[time]], ...] = field(default_factory=tuple)

    def to_json(self) -> dict:
        return {
            'kind': self.kind,
            'start': self.start.strftime('%H:%M') if self.start else None,
            'end': self.end.strftime('%H:%M') if self.end else None,
            'hours': self.hours,
            'overnight': self.overnight,
            'options': [[value.strftime('%H:%M') if value else None for value in pair] for pair in self.options],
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
    the local moment the reply was sent. It settles most "7 to 4" replies, since
    they arrive in the evening and 04:00 the next morning has not happened yet,
    but it only ever chooses between readings: see the order below.
    """
    day_start = datetime.combine(work_date, time(0)) if work_date else None
    finished, begun, rest, unusual = [], [], [], []
    for s, e in product(start.candidates(), end.candidates()):
        length = (e - s) % (24 * 60)
        if not length:
            continue                      # the same time twice is not a day
        row = (e <= s, s, e, length)
        if not usual_length(length):
            unusual.append(row)
        elif not (sent_at and day_start):
            finished.append(row)
        elif day_start + timedelta(minutes=s + length) <= sent_at + timedelta(minutes=SENT_GRACE_MINUTES):
            finished.append(row)
        elif day_start + timedelta(minutes=s) <= sent_at:
            begun.append(row)
        else:
            rest.append(row)
    # Nothing here rules a reading out: the employee knows what they worked.
    # The order only says which reading this reader would pick when the written
    # times allow several: a day of usual length (1-16 hours) that had finished
    # when the reply was sent, then one that had begun (people answer before
    # they leave: "9-16" sent 15:43), then one still to come. All of those stay
    # in ``options`` for the model to choose from. A very short or very long day
    # is read only when the times allow no usual one ("05:00-23:00" is recorded
    # as written; "7 to 4" is never a 21-hour day).
    tiers = [sorted(t) for t in (finished, begun, rest) if t] or ([sorted(unusual)] if unusual else [])
    options = tuple((_clock(s), _clock(e)) for tier in tiers for _, s, e, _ in tier)
    if not tiers or len(tiers[0]) != 1:
        return Reading(AMBIGUOUS, options=options)
    overnight, s, e, length = tiers[0][0]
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


START = 'START'
END = 'END'


def read_single(text: str, part: str, *, work_date: Optional[date] = None, sent_at: Optional[datetime] = None,
                known_start: Optional[time] = None) -> Reading:
    """The code's reading of a reply to a question about one time only: the
    start (``part=START``) or the finish (``part=END``, with the start already
    recorded). ``UNREADABLE`` unless exactly one clock time is written.

    As everywhere here, nothing is ruled out, only ordered. A start: the reading
    that had begun when the reply was sent ("7" sent at 07:10 is 07:00); when
    neither had, the earlier one ("8" sent at 07:10 is 08:00); when both had
    ("7" sent at 20:00), none stands out. A finish is read against the known
    start exactly as a full reply would be.
    """
    text = text or ''
    tokens = find_times(text)
    if _DURATION_RE.search(text) or len(tokens) != len(_TIME_RE.findall(text)) or len(tokens) != 1:
        return Reading(UNREADABLE)
    token = tokens[0]
    if part == END:
        if known_start is None:
            return Reading(UNREADABLE)
        whole = resolve(TimeToken(known_start.hour, known_start.minute, True), token,
                        work_date=work_date, sent_at=sent_at)
        options = tuple((None, end) for _, end in whole.options)
        if whole.kind != WORKED:
            return Reading(AMBIGUOUS, options=options)
        return Reading(WORKED, end=whole.end, hours=whole.hours, overnight=whole.overnight, options=options)
    candidates = sorted(token.candidates())
    day_start = datetime.combine(work_date, time(0)) if work_date else None
    if sent_at and day_start:
        limit = sent_at + timedelta(minutes=SENT_GRACE_MINUTES)
        begun = [c for c in candidates if day_start + timedelta(minutes=c) <= limit]
    else:
        begun = list(candidates)
    ordered = begun + [c for c in candidates if c not in begun]
    options = tuple((_clock(c), None) for c in ordered)
    if len(begun) > 1:
        return Reading(AMBIGUOUS, options=options)
    return Reading(WORKED, start=_clock(ordered[0]), options=options)


def possible(start: time, end: time, *, work_date: Optional[date] = None, sent_at: Optional[datetime] = None) -> bool:
    """Whether a start and end already in 24-hour form can be true: the check
    for a reply this reader could not take apart itself ("seven till four")."""
    reading = resolve(TimeToken(start.hour, start.minute, True), TimeToken(end.hour, end.minute, True),
                      work_date=work_date, sent_at=sent_at)
    return reading.kind == WORKED


def allows(reading: Reading, start: Optional[time], end: Optional[time]) -> bool:
    """Whether ``start``–``end`` (the model's reading) is one this reader found possible."""
    return (start, end) in reading.options
