"""Work card notes export: every note written on the month's work cards, in one sheet.

Two kinds of notes exist:
- a day comment (``WorkCardDayEntry.comment``), written for one day of a card
  on the review screen or in the report editor;
- a card note (``WorkCard.notes``), written for the card as a whole.

Every card of the month counts except rejected ones and cards still being split.
A comment carried from one card to another when they were approved together is
listed once: rows with the same employee, day and text are merged.
"""
from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import joinedload

from ...models.sites import WITHOUT_SITE_NAME, Site
from ...models.work_cards import WorkCard, WorkCardDayEntry
from .report_export import STATUS_DAY_LABELS

HIDDEN_CARD_STATUSES = ('REJECTED', 'SPLITTING')

NOTE_KIND_DAY = 'הערה ליום'
NOTE_KIND_CARD = 'הערה לכרטיס'

CARD_STATUS_LABELS = {
    'APPROVED': 'מאושר',
    'NEEDS_REVIEW': 'ממתין לסקירה',
    'NEEDS_ASSIGNMENT': 'ממתין לשיוך',
}

# date.weekday(): Monday is 0.
WEEKDAY_LABELS = ['שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שבת', 'ראשון']

COLUMNS = [
    ('אתר', 22),
    ('מס׳ סידורי', 12),
    ('שם עובד', 26),
    ('דרכון', 14),
    ('תאריך', 12),
    ('יום', 9),
    ('סוג הערה', 13),
    ('הערה', 60),
    ('שעות', 14),
    ('סה״כ שעות', 10),
    ('סטטוס יום', 14),
    ('סטטוס כרטיס', 14),
]


def _hours_range(entry):
    if not entry.from_time and not entry.to_time:
        return ''
    start = entry.from_time.strftime('%H:%M') if entry.from_time else ''
    end = entry.to_time.strftime('%H:%M') if entry.to_time else ''
    return f'{start}–{end}'


def _identity(card):
    """Employee columns for a card; an unassigned card shows what was read off it."""
    employee = card.employee
    if employee is not None:
        return {
            'key': str(employee.id),
            'serial': employee.external_employee_id or '',
            'name': employee.full_name or '',
            'passport': employee.passport_id or '',
        }
    extraction = card.extraction
    name = (extraction.extracted_employee_name if extraction else None) or ''
    return {
        'key': f'card:{card.id}',
        'serial': '',
        'name': f'{name} (לא משויך)'.strip(),
        'passport': (extraction.extracted_passport_id if extraction else None) or '',
    }


def collect_month_notes(business_id, month: date):
    """Rows for every note on the business's work cards of ``month``, sorted for reading."""
    month_start = month.replace(day=1)
    cards = (
        WorkCard.query
        .options(joinedload(WorkCard.employee), joinedload(WorkCard.extraction))
        .filter(
            WorkCard.business_id == business_id,
            WorkCard.processing_month == month_start,
            WorkCard.review_status.notin_(HIDDEN_CARD_STATUSES),
        )
        .all()
    )
    cards_by_id = {card.id: card for card in cards}
    entries = []
    if cards_by_id:
        entries = (
            WorkCardDayEntry.query
            .filter(
                WorkCardDayEntry.work_card_id.in_(list(cards_by_id)),
                WorkCardDayEntry.comment.isnot(None),
                WorkCardDayEntry.comment != '',
            )
            .all()
        )
    site_names = {
        site.id: site.site_name
        for site in Site.query.filter(Site.business_id == business_id).all()
    }

    def site_name(site_id):
        return site_names.get(site_id) or WITHOUT_SITE_NAME

    rows = []
    seen = set()

    for card in cards:
        text = (card.notes or '').strip()
        if not text:
            continue
        who = _identity(card)
        key = (who['key'], None, text)
        if key in seen:
            continue
        seen.add(key)
        rows.append({
            'site': site_name(card.site_id),
            **who,
            'day': None,
            'date': '',
            'weekday': '',
            'kind': NOTE_KIND_CARD,
            'text': text,
            'hours': '',
            'total_hours': None,
            'day_status': '',
            'card_status': CARD_STATUS_LABELS.get(card.review_status, card.review_status),
        })

    for entry in entries:
        text = entry.comment.strip()
        if not text:
            continue
        card = cards_by_id[entry.work_card_id]
        who = _identity(card)
        key = (who['key'], entry.day_of_month, text)
        if key in seen:
            continue
        seen.add(key)
        try:
            day = month_start.replace(day=entry.day_of_month)
            date_label = day.strftime('%d.%m.%Y')
            weekday = WEEKDAY_LABELS[day.weekday()]
        except ValueError:  # a day past the month's end, read off a card
            date_label = f'{entry.day_of_month}.{month_start.month:02d}.{month_start.year}'
            weekday = ''
        rows.append({
            'site': site_name(entry.attributed_site_id or card.site_id),
            **who,
            'day': entry.day_of_month,
            'date': date_label,
            'weekday': weekday,
            'kind': NOTE_KIND_DAY,
            'text': text,
            'hours': _hours_range(entry),
            'total_hours': float(entry.total_hours) if entry.total_hours is not None else None,
            'day_status': STATUS_DAY_LABELS.get(entry.day_status, entry.day_status or ''),
            'card_status': CARD_STATUS_LABELS.get(card.review_status, card.review_status),
        })

    rows.sort(key=lambda r: (
        r['site'] == WITHOUT_SITE_NAME,
        r['site'].strip().lower(),
        r['name'].strip().lower(),
        r['key'],
        r['day'] is not None,  # the card's own note before its days
        r['day'] or 0,
    ))
    return rows


def build_notes_workbook(rows, month: date) -> BytesIO:
    wb = Workbook()
    ws = wb.active
    ws.title = month.strftime('%Y-%m')
    ws.sheet_view.rightToLeft = True

    ws.append([f'הערות כרטיסי עבודה — {month.strftime("%m/%Y")}'])
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(COLUMNS))
    ws.cell(row=1, column=1).font = Font(bold=True, size=13)

    ws.append([title for title, _ in COLUMNS])
    header_fill = PatternFill('solid', fgColor='D9E1F2')
    for col in range(1, len(COLUMNS) + 1):
        cell = ws.cell(row=2, column=col)
        cell.font = Font(bold=True)
        cell.fill = header_fill
    for idx, (_, width) in enumerate(COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    if not rows:
        ws.append(['אין הערות בכרטיסי העבודה של חודש זה'])
    for row in rows:
        ws.append([
            row['site'], row['serial'], row['name'], row['passport'], row['date'], row['weekday'],
            row['kind'], row['text'], row['hours'], row['total_hours'], row['day_status'], row['card_status'],
        ])

    note_col = [title for title, _ in COLUMNS].index('הערה') + 1
    for r in range(3, ws.max_row + 1):
        ws.cell(row=r, column=note_col).alignment = Alignment(wrap_text=True, vertical='top')
    ws.freeze_panes = 'A3'
    if rows:
        ws.auto_filter.ref = f'A2:{get_column_letter(len(COLUMNS))}{ws.max_row}'

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output
