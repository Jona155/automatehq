"""Seed demo data for the apartments and their WhatsApp group.

Creates sites, workers, five apartments and a month of messages in a demo
WhatsApp group: bills, receipts, a contract, photos of mould, complaints and
small talk. The messages go through the real intake (stored, read, matched,
filed in the drive); only WhatsApp itself is replaced, and by default the
model's answers are scripted, so no keys are needed.

With ``--ai`` the real model (OPENAI_API_KEY) reads the same messages, and the
script prints where it answered differently from the scripted reading.

Belongs to the business admin@example.com logs into (code `automatehq`). Only
what this script creates is touched, and re-running rebuilds it. It stops if you
already have an apartment with one of the demo's names.

Usage (from repo root, after `flask db upgrade`):
    set -a && . ./.env && set +a
    PYTHONPATH=. venv/bin/python scripts/seed_apartments_demo.py            # (re)create
    PYTHONPATH=. venv/bin/python scripts/seed_apartments_demo.py --ai       # with the real model
    PYTHONPATH=. venv/bin/python scripts/seed_apartments_demo.py --cleanup  # remove it
"""
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from backend.app import create_app, db
from backend.app.models import Business, Employee, Site
from backend.app.models.apartments import (
    Apartment, ApartmentGroup, ApartmentItem, ApartmentResident, ApartmentSite, ITEM_NEW, ITEM_REVIEW,
)
from backend.app.services.apartment_intake import feed, items, reader

TARGET_CODE = 'automatehq'
CHAT_ID = 'demo-apartments@g.us'
PASSPORT_PREFIX = 'DEMO-APT-'
NOTES = 'דירת הדגמה'
FILES = Path(__file__).parent / 'demo_apartments'
TYPES = {'.jpg': ('image', 'image/jpeg'), '.pdf': ('document', 'application/pdf')}

SITES = ['הדגמה דירות – מגדלי הים', 'הדגמה דירות – פארק המדע']
APARTMENTS = [
    # name, address, landlord, phone, rent, beds, site, residents
    ('הרצל 12', 'הרצל 12, חיפה', 'שלמה אזולאי', '050-0000101', 6200, 8, 0,
     ['Li Wei', 'Zhang Min', 'Chen Hao', 'Wang Jun', 'Liu Yang', 'Zhao Lei']),
    ('ויצמן 8', 'ויצמן 8 דירה 5, רחובות', 'מרים ביטון', '050-0000102', 5400, 6, 1,
     ['Ion Popescu', 'Andrei Rusu', 'Mihai Ceban', 'Vasile Munteanu', 'Sergiu Moraru', 'Dumitru Lungu', 'Victor Rotaru']),
    ("ז'בוטינסקי 45", "ז'בוטינסקי 45, נתניה", 'אבי פרץ', '050-0000103', 7100, 8, None,
     ['Rajesh Kumar', 'Sanjay Patel', 'Amit Singh', 'Vijay Sharma', 'Deepak Yadav']),
    ('סוקולוב 21', 'סוקולוב 21, חדרה', 'רחל לוי', '050-0000104', 5800, 6, None, ['Nimal Perera', 'Kamal Silva']),
    ('הגפן 3', 'הגפן 3, חיפה', 'יוסף חדאד', '050-0000105', 4900, 4, 0, ['Sun Peng', 'Ma Chao', 'Hu Bo']),
]
SHLOMI, YAEL = ('שלומי כהן', '972500000001'), ('יעל מזרחי', '972500000002')


def resident(name):
    return name, '972' + phone_of(name)[1:]


def phone_of(name):
    names = [person for *_, people in APARTMENTS for person in people]
    return f'05000002{names.index(name):02d}'


def says(category, summary, apartment=None, sure=0.95, **values):
    """A scripted reading. ``apartment``: its name, when the message or the document shows it."""
    return {'category': category, 'summary': summary, 'apartment': apartment, 'apartment_confidence': sure if apartment else 0,
            'category_confidence': 0.95, **values}


# when, who, text, what the model answers, extras (file, id, quoted, album)
MESSAGES = [
    ('2026-11-16 09:12', YAEL, 'ארנונה', says(
        'EXPENSE', 'ארנונה נובמבר-דצמבר', "ז'בוטינסקי 45", amount=1240, vendor='עיריית חוף השרון', document_date='2026-11-15'),
     {'file': 'municipal-tax.pdf'}),
    ('2026-11-22 20:40', resident('Rajesh Kumar'), 'Hello sir, washing machine not working, water stay inside', says(
        'ISSUE', 'מכונת הכביסה לא עובדת'), {'id': 'washer'}),
    ('2026-11-24 13:05', SHLOMI, 'טופל, החליפו משאבה. שילמתי 320 לטכנאי', says(
        'EXPENSE', 'תיקון מכונת כביסה', amount=320, vendor='טכנאי מכונות כביסה'), {'quoted': 'washer'}),
    ('2026-11-30 11:20', SHLOMI, None, says(
        'EXPENSE', 'חשבון חשמל אוקטובר-נובמבר', 'הרצל 12', amount=690.2, vendor='אור הצפון חשמל', document_date='2026-11-28'),
     {'file': 'electric-bill.jpg'}),
    ('2026-12-01 10:00', YAEL, 'חוזה חתום סוקולוב', says(
        'DOCUMENT', 'הסכם שכירות חתום', 'סוקולוב 21', document_date='2026-12-01'), {'file': 'rental-contract.pdf'}),
    ('2026-12-01 10:02', YAEL, 'מפתחות של סוקולוב 21 אצלי, 3 סטים', says('UPDATE', 'שלושה סטים של מפתחות אצל יעל', 'סוקולוב 21'), {}),
    ('2026-12-06 08:15', YAEL, 'מים ויצמן', says(
        'EXPENSE', 'חשבון מים אוקטובר-נובמבר', 'ויצמן 8', amount=213.9, vendor='מי השפלה הדגמה', document_date='2026-12-03'),
     {'file': 'water-bill.pdf'}),
    ('2026-12-08 19:31', resident('Li Wei'), 'Water leaking under kitchen sink, floor all wet', says(
        'ISSUE', 'נזילה מתחת לכיור במטבח'), {'id': 'leak'}),
    ('2026-12-08 19:45', SHLOMI, 'שולח מחר את דני', says('UPDATE', 'אינסטלטור יגיע מחר'), {'quoted': 'leak'}),
    ('2026-12-09 14:50', SHLOMI, 'דני סיים בהרצל 12, הנה הקבלה', says(
        'EXPENSE', 'תיקון נזילה והחלפת סיפון', 'הרצל 12', amount=450, vendor='דני אינסטלציה', document_date='2026-12-09'),
     {'file': 'plumber-receipt.jpg'}),
    ('2026-12-14 11:03', SHLOMI, None, says(
        'EXPENSE', 'מנעול, סיליקון, נורות וברז', amount=187.6, vendor='כל-בו הבית והגינה', document_date='2026-12-14'),
     {'file': 'hardware-receipt.jpg'}),
    ('2026-12-16 16:20', YAEL, "3 מזרנים לז'בוטינסקי 45, מגיעים מחר", says(
        'EXPENSE', 'שלושה מזרנים כולל משלוח', "ז'בוטינסקי 45", amount=1170, vendor='מזרני העמק', document_date='2026-12-16'),
     {'file': 'mattress-receipt.jpg'}),
    ('2026-12-17 07:58', SHLOMI, 'בוקר טוב לכולם', says('OTHER', 'ברכת בוקר'), {}),
    ('2026-12-20 18:10', resident('Ion Popescu'), 'mold in bedroom again, bad smell. please help', says(
        'ISSUE', 'עובש וריח רע בחדר השינה'), {'file': 'mold-1.jpg', 'album': 'mold'}),
    ('2026-12-20 18:10', resident('Ion Popescu'), None, says('ISSUE', 'עובש בקיר ליד השקע'), {'file': 'mold-2.jpg', 'album': 'mold'}),
    ('2026-12-21 09:30', YAEL, 'שילמתי 280 ש"ח הדברה הגפן 3', says('EXPENSE', 'הדברה', 'הגפן 3', amount=280), {}),
    ('2026-12-22 12:15', SHLOMI, "ראג'ש עובר מחר מז'בוטינסקי 45 לסוקולוב 21", says(
        'UPDATE', "ראג'ש עובר דירה מחר", sure=0), {}),
    ('2026-12-23 21:44', resident('Sun Peng'), 'no hot water 2 days', says('ISSUE', 'אין מים חמים כבר יומיים'), {}),
    ('2026-12-24 08:05', YAEL, 'תודה שלומי', says('OTHER', 'תודה'), {}),
]


class DemoListener:
    """Hands over MESSAGES the way the WhatsApp listener would."""

    def fetch_group_feed(self, chat_id, after, limit=50):
        entries = []
        for number, (when, (name, phone), text, _, extra) in enumerate(MESSAGES, start=1):
            sent = datetime.strptime(when, '%Y-%m-%d %H:%M').replace(tzinfo=ZoneInfo('Asia/Jerusalem'))
            entry = {
                'chatId': chat_id, 'eventType': 'message', 'messageId': extra.get('id', f'demo-{number}'), 'cursor': number,
                'timestamp': sent.isoformat(), 'sender': phone, 'pushName': name, 'text': text,
                'quotedMessageId': extra.get('quoted'), 'albumId': extra.get('album'),
            }
            if 'file' in extra:
                media, mimetype = TYPES[Path(extra['file']).suffix]
                entry.update(mediaType=media, mimetype=mimetype, mediaId=extra['file'],
                             fileName=extra['file'] if media == 'document' else None)
            entries.append(entry)
        return [entry for entry in entries if entry['cursor'] > after][:limit]

    def fetch_media(self, media_id):
        return (FILES / media_id).read_bytes()


def _expected(message):
    for when, _, text, answer, extra in MESSAGES:
        data = (FILES / extra['file']).read_bytes() if 'file' in extra else None
        if (text, data, when) == (message.text, message.data, message.sent_at.strftime('%Y-%m-%d %H:%M')):
            return answer
    raise LookupError(message.text)


def scripted(message):
    answer = dict(_expected(message))
    name = answer.pop('apartment')
    number = next((n for n, label in enumerate(message.apartments, start=1) if label.split(' | ')[0] == name), None)
    return reader.ModelReading(**answer, apartment=number)


def compared(message):
    """The real model's reading, after printing what differs from the scripted one."""
    actual, wanted = reader.read_with_model(message), scripted(message)
    keys = ('category', 'amount', 'document_date') + (('apartment',) if wanted.apartment else ())
    wrong = [f'{key}: {getattr(actual, key)} (expected {getattr(wanted, key)})'
             for key in keys if getattr(actual, key) != getattr(wanted, key)]
    print(f"  {'DIFFERENT' if wrong else 'ok       '} {message.file_name or ''} {message.text or ''} -> {actual.summary}"
          + ''.join(f'\n      {line}' for line in wrong))
    return actual


def cleanup(business_id):
    apartment_ids = [row[0] for row in db.session.query(Apartment.id).filter_by(business_id=business_id, notes=NOTES)]
    ApartmentItem.query.filter_by(business_id=business_id, chat_id=CHAT_ID).delete()  # with their files
    ApartmentGroup.query.filter_by(business_id=business_id, chat_id=CHAT_ID).delete()
    # Messages of a real group filed in a demo apartment go back to waiting.
    ApartmentItem.query.filter(ApartmentItem.apartment_id.in_(apartment_ids)).update(
        {'state': ITEM_REVIEW, 'review_reason': 'הדירה נמחקה', 'apartment_id': None})
    ApartmentResident.query.filter(ApartmentResident.apartment_id.in_(apartment_ids)).delete()
    Apartment.query.filter(Apartment.id.in_(apartment_ids)).delete()
    Employee.query.filter(Employee.business_id == business_id, Employee.passport_id.startswith(PASSPORT_PREFIX)).delete()
    Site.query.filter(Site.business_id == business_id, Site.site_name.in_(SITES)).delete()
    db.session.commit()


def seed(business_id, read):
    taken = Apartment.query.filter(
        Apartment.business_id == business_id, Apartment.name.in_([row[0] for row in APARTMENTS])).all()
    if taken:
        sys.exit(f"You already have apartments with the demo's names: {', '.join(a.name for a in taken)}. "
                 'Rename them and run this again.')
    sites = [Site(business_id=business_id, site_name=name) for name in SITES]
    db.session.add_all(sites)
    db.session.flush()
    for name, address, landlord, phone, rent, beds, site, people in APARTMENTS:
        apartment = Apartment(business_id=business_id, name=name, address=address, landlord_name=landlord,
                              landlord_phone=phone, monthly_rent=rent, capacity=beds, notes=NOTES)
        db.session.add(apartment)
        db.session.flush()
        if site is not None:
            db.session.add(ApartmentSite(apartment_id=apartment.id, site_id=sites[site].id))
        for person in people:
            employee = Employee(business_id=business_id, full_name=person, passport_id=PASSPORT_PREFIX + phone_of(person),
                                phone_number=phone_of(person), site_id=sites[site or 0].id)
            db.session.add(employee)
            db.session.flush()
            db.session.add(ApartmentResident(business_id=business_id, apartment_id=apartment.id, employee_id=employee.id,
                                             move_in_date=date(2026, 9, 1)))
    db.session.add(ApartmentGroup(business_id=business_id, chat_id=CHAT_ID, chat_name='דירות – קבוצת הדגמה'))
    db.session.commit()

    # Only this group: other groups of the business belong to the worker.
    group_id = ApartmentGroup.query.filter_by(chat_id=CHAT_ID).one().id
    feed._poll_page(DemoListener(), group_id)
    items.process_new(read, business_id=business_id)
    rows = ApartmentItem.query.filter_by(business_id=business_id, chat_id=CHAT_ID).all()
    # Whatever was fixed since.
    for item in rows:
        if item.message_id in ('washer', 'leak') and item.state == 'FILED':
            item.done_at = item.sent_at
    db.session.commit()
    waiting = sum(item.state == ITEM_NEW for item in rows)
    print(f'{len(APARTMENTS)} apartments, {len(rows)} messages: '
          + ', '.join(f'{sum(item.state == state for item in rows)} {label}'
                      for state, label in (('FILED', 'filed'), ('REVIEW', 'to review'), ('IGNORED', 'ignored'))))
    if waiting:
        print(f'{waiting} could not be read yet (is OPENAI_API_KEY set?). The worker tries them again.')


def main():
    with create_app().app_context():
        business = Business.query.filter_by(code=TARGET_CODE).first()
        if business is None:
            sys.exit(f'No business with code {TARGET_CODE}')
        cleanup(business.id)
        if '--cleanup' in sys.argv:
            print('Demo apartments removed')
            return
        seed(business.id, compared if '--ai' in sys.argv else scripted)


if __name__ == '__main__':
    main()
