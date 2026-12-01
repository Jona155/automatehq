"""Seed demo data for testing the vault (הכספת, the payroll hub) in the UI.

Works on the demo sites ("הדגמה…") of the business admin@example.com logs into
(code `automatehq`); run the other demo seeds first so those sites have data.
Only rows this script creates are touched, and re-running rebuilds them.

What you get
  Accountant login: payroll@example.com / password123 (role ACCOUNTANT)

  September 2026  three sites released (an older month in the folders view).
  October 2026    three sites released, notes, a send with a reply, a month file.
  November 2026   every release state (notes and messages are seeded too, for
                  when the reports view returns; the vault shows folders only):
    * מגדל הים      released twice (v1 → v2 after a fix), a full WhatsApp
                    conversation with replies, notes about the site and two
                    employees + the accountant's reply, a file in the site folder.
    * פארק המדע     released, then marked "data changed since release" so the
                    admin is offered to release v2; a failed WhatsApp send.
    * כרטיסים בדוח  released, sent by email, a note about an employee.
    * האתר הקודם    released and then withdrawn: hidden from the accountant,
                    history visible to the admin, can be released again.
    * העברת חודש / האתר הנוכחי / אתר אחר X, Y — not released: the admin can
                    release them from the hub or the report editor ("שכר").
                    העברת חודש already has an admin note the accountant will
                    only see after release.
    Month folder: an Excel, a PDF and a CSV.

  Work cards of these sites that had no image get a generated card image (SVG)
  so the folders and the cards pane show real thumbnails.

  The demo sites get a demo contractor (+972 50-000-0000,
  payroll-demo-contractor@example.com). Pressing "send" in the UI really
  tries to deliver: WhatsApp to that fake number fails and is logged as a
  failed send; email goes out through Resend to an example.com address.

Usage (from repo root):
    set -a && . ./.env && set +a
    PYTHONPATH=. venv/bin/python scripts/seed_payroll_hub_demo.py            # (re)create
    PYTHONPATH=. venv/bin/python scripts/seed_payroll_hub_demo.py --cleanup  # remove it
"""
import calendar
import sys
from datetime import date, timedelta
from io import BytesIO
from xml.sax.saxutils import escape

from openpyxl import Workbook
from werkzeug.security import generate_password_hash

from backend.app import create_app, db
from backend.app.models import Business, Contractor, Employee, Site, User, WorkCard, WorkCardFile
from backend.app.models.audit import AuditEvent
from backend.app.models.payroll_hub import PayrollFile, PayrollMessage, PayrollNote, PayrollRelease
from backend.app.services import payroll_hub_service as hub
from backend.app.utils import utc_now

TARGET_CODE = 'automatehq'
ADMIN_EMAIL = 'admin@example.com'
ACCOUNTANT_EMAIL = 'payroll@example.com'
ACCOUNTANT_PASSWORD = 'password123'
CONTRACTOR_NAME = 'קבלן הדגמה – שכר'
DEMO_PHONE = '972500000000'
DEMO_EMAIL = 'payroll-demo-contractor@example.com'
# Generated card images are SVGs on the demo sites; folder files use these names.
CARD_IMAGE_TYPE = 'image/svg+xml'
MONTH_FILE_NAMES = ['סיכום_שכר_נובמבר.xlsx', 'הנחיות_תשלום.pdf', 'ניכויים.csv', 'סיכום_שכר_אוקטובר.xlsx']
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

SEP, OCT, NOV = date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1)
SITE_TOWER = 'הדגמה דוחות – מגדל הים'
SITE_PARK = 'הדגמה דוחות – פארק המדע'
SITE_CARDS = 'הדגמה – כרטיסים בדוח'
SITE_PREVIOUS = 'הדגמה – האתר הקודם'
SITE_MOVE = 'הדגמה – העברת חודש'
SEP_SITES = ['הדגמה – אתר צפון', 'הדגמה – אתר מרכז', 'הדגמה – אתר דרום']
OCT_SITES = [SITE_TOWER, SITE_PARK, SITE_MOVE]
DEMO_SITE_NAMES = SEP_SITES + [SITE_TOWER, SITE_PARK, SITE_CARDS, SITE_PREVIOUS, SITE_MOVE]


# --- generated files ------------------------------------------------------------

def _xlsx(rows):
    workbook = Workbook()
    sheet = workbook.active
    sheet.sheet_view.rightToLeft = True
    for row in rows:
        sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _pdf(lines):
    """A tiny valid one-page PDF (ASCII text)."""
    text = ' '.join(f'({line}) Tj T*' for line in lines)
    stream = f'BT /F1 14 Tf 16 TL 72 760 Td {text} ET'.encode('latin-1')
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R '
        b'/Resources << /Font << /F1 5 0 R >> >> >>',
        b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    ]
    out = BytesIO()
    out.write(b'%PDF-1.4\n')
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f'{index} 0 obj\n'.encode() + body + b'\nendobj\n')
    xref = out.tell()
    out.write(f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode())
    for offset in offsets:
        out.write(f'{offset:010d} 00000 n \n'.encode())
    out.write(f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return out.getvalue()


STATUS_TEXT = {'SICK': 'מחלה', 'VACATION': 'חופשה', 'ABSENT': 'היעדרות', 'WORK_ACCIDENT': 'תאונת עבודה'}


def _card_svg(card, employee, site):
    """A work-card-looking image with the card's own day entries."""
    month = card.processing_month
    days = calendar.monthrange(month.year, month.month)[1]
    entries = {e.day_of_month: e for e in card.day_entries}
    width, row_h, top = 620, 24, 150
    height = top + row_h * (days + 1) + 40
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'font-family="Arial, sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#fbfaf6"/>',
        f'<rect x="0" y="0" width="{width}" height="64" fill="#1f4e79"/>',
        f'<text x="{width - 24}" y="42" fill="#fff" font-size="26" font-weight="bold" text-anchor="end" '
        f'direction="rtl">כרטיס עבודה – {escape(site.site_name)}</text>',
        f'<text x="{width - 24}" y="96" font-size="18" text-anchor="end" direction="rtl">'
        f'שם העובד: {escape(employee.full_name if employee else "—")}</text>',
        f'<text x="{width - 24}" y="124" font-size="15" fill="#555" text-anchor="end" direction="rtl">'
        f'דרכון: {escape((employee.passport_id or "") if employee else "")}   ·   חודש: {month.month:02d}/{month.year}</text>',
    ]
    headers = [('יום', width - 40), ('כניסה', width - 190), ('יציאה', width - 330), ('סה"כ', width - 470)]
    for label, x in headers:
        parts.append(f'<text x="{x}" y="{top}" font-size="15" font-weight="bold" text-anchor="end" direction="rtl">{label}</text>')
    parts.append(f'<line x1="24" y1="{top + 8}" x2="{width - 24}" y2="{top + 8}" stroke="#333"/>')
    for day in range(1, days + 1):
        y = top + row_h * day
        entry = entries.get(day)
        saturday = date(month.year, month.month, day).weekday() == 5
        if saturday:
            parts.append(f'<rect x="24" y="{y - 17}" width="{width - 48}" height="{row_h}" fill="#eceae4"/>')
        hours = ''
        start, end = '', ''
        if entry is not None and entry.day_status:
            hours = STATUS_TEXT.get(entry.day_status, entry.day_status)
        elif entry is not None and entry.total_hours is not None:
            value = float(entry.total_hours)
            hours = f'{value:g}'
            start = '07:00'
            end_minutes = 7 * 60 + int(round(value * 60))
            end = f'{end_minutes // 60:02d}:{end_minutes % 60:02d}'
        cells = [(str(day), width - 40), (start, width - 190), (end, width - 330), (hours, width - 470)]
        for value, x in cells:
            parts.append(f'<text x="{x}" y="{y}" font-size="14" fill="#1a2a6c" text-anchor="end" '
                         f'font-family="Comic Sans MS, Arial">{escape(value)}</text>')
        parts.append(f'<line x1="24" y1="{y + 7}" x2="{width - 24}" y2="{y + 7}" stroke="#ddd"/>')
    parts.append(f'<text x="24" y="{height - 14}" font-size="12" fill="#999">demo image · payroll hub seed</text>')
    parts.append('</svg>')
    return '\n'.join(parts).encode('utf-8')


# --- helpers ------------------------------------------------------------------------

def _sites(business):
    found = {
        s.site_name: s for s in Site.query.filter(
            Site.business_id == business.id, Site.site_name.in_(DEMO_SITE_NAMES + ['הדגמה – האתר הנוכחי']),
        ).all()
    }
    return found


def _employees(site, month, limit=3):
    ids = [row[0] for row in db.session.query(WorkCard.employee_id).filter(
        WorkCard.site_id == site.id, WorkCard.processing_month == month, WorkCard.employee_id.isnot(None),
    ).distinct().all()]
    return Employee.query.filter(Employee.id.in_(ids)).order_by(Employee.full_name).limit(limit).all() if ids else []


def _ago(**delta):
    return utc_now() - timedelta(**delta)


def cleanup(business):
    accountant = User.query.filter_by(email=ACCOUNTANT_EMAIL).first()
    site_ids = [s.id for s in Site.query.filter(Site.business_id == business.id, Site.site_name.like('הדגמה%')).all()]
    if site_ids:
        release_ids = [r.id for r in PayrollRelease.query.filter(PayrollRelease.site_id.in_(site_ids)).all()]
        PayrollMessage.query.filter(PayrollMessage.site_id.in_(site_ids), PayrollMessage.reply_to_id.isnot(None)).delete(synchronize_session=False)
        PayrollMessage.query.filter(PayrollMessage.site_id.in_(site_ids)).delete(synchronize_session=False)
        PayrollNote.query.filter(PayrollNote.site_id.in_(site_ids)).delete(synchronize_session=False)
        PayrollFile.query.filter(PayrollFile.site_id.in_(site_ids)).delete(synchronize_session=False)
        if release_ids:
            AuditEvent.query.filter(AuditEvent.entity_id.in_(release_ids)).delete(synchronize_session=False)
        PayrollRelease.query.filter(PayrollRelease.site_id.in_(site_ids)).delete(synchronize_session=False)
        card_ids = [c.id for c in WorkCard.query.filter(WorkCard.site_id.in_(site_ids)).all()]
        if card_ids:
            WorkCardFile.query.filter(
                WorkCardFile.work_card_id.in_(card_ids), WorkCardFile.content_type == CARD_IMAGE_TYPE,
            ).delete(synchronize_session=False)
    PayrollFile.query.filter(
        PayrollFile.business_id == business.id, PayrollFile.site_id.is_(None),
        PayrollFile.file_name.in_(MONTH_FILE_NAMES),
    ).delete(synchronize_session=False)
    contractor = Contractor.query.filter_by(business_id=business.id, name=CONTRACTOR_NAME).first()
    if contractor:
        Site.query.filter_by(contractor_id=contractor.id).update({'contractor_id': None}, synchronize_session=False)
        db.session.delete(contractor)
    if accountant:
        PayrollFile.query.filter_by(uploaded_by_user_id=accountant.id).delete(synchronize_session=False)
        PayrollNote.query.filter_by(author_user_id=accountant.id).delete(synchronize_session=False)
        PayrollMessage.query.filter_by(sent_by_user_id=accountant.id).delete(synchronize_session=False)
        db.session.delete(accountant)
    db.session.commit()


# --- seeding ----------------------------------------------------------------------

class Seeder:
    def __init__(self, business, admin):
        self.business = business
        self.admin = admin
        self.accountant = None
        self.sites = {}

    def run(self):
        self.accountant = User(
            business_id=self.business.id, full_name='רונית - חשבת שכר', email=ACCOUNTANT_EMAIL, role='ACCOUNTANT',
            password_hash=generate_password_hash(ACCOUNTANT_PASSWORD, method='pbkdf2:sha256'), is_active=True,
        )
        contractor = Contractor(
            business_id=self.business.id, name=CONTRACTOR_NAME, phone_number=DEMO_PHONE, email=DEMO_EMAIL,
        )
        db.session.add_all([self.accountant, contractor])
        db.session.flush()
        self.sites = _sites(self.business)
        missing = [name for name in DEMO_SITE_NAMES if name not in self.sites]
        if missing:
            print('Missing demo sites (run the other demo seeds first):', ', '.join(missing))
        for site in self.sites.values():
            if site.contractor_id is None and not site.contractor_phone_number and not site.contractor_emails:
                site.contractor_id = contractor.id
        db.session.commit()

        self.card_images()
        self.september()
        self.october()
        self.november()
        self.month_files()

    # work card images
    def card_images(self):
        added = 0
        site_ids = [s.id for s in self.sites.values()]
        cards = WorkCard.query.filter(
            WorkCard.site_id.in_(site_ids), WorkCard.processing_month.in_([SEP, OCT, NOV]),
            WorkCard.review_status != 'REJECTED',
        ).all()
        by_id = {s.id: s for s in self.sites.values()}
        for card in cards:
            if card.files is not None:
                continue
            employee = Employee.query.get(card.employee_id) if card.employee_id else None
            svg = _card_svg(card, employee, by_id[card.site_id])
            db.session.add(WorkCardFile(
                work_card_id=card.id, content_type=CARD_IMAGE_TYPE,
                file_name=f'כרטיס_{(employee.full_name if employee else "עבודה").replace(" ", "_")}.svg',
                file_size_bytes=len(svg), image_bytes=svg,
            ))
            added += 1
        db.session.commit()
        print(f'Added {added} generated work card images')

    # releases & content
    def release(self, name, month, note=None, released_ago=None):
        site = self.sites.get(name)
        if site is None:
            return None
        try:
            release = hub.release_site_month(
                business_id=self.business.id, site_id=site.id, month=month, user_id=self.admin.id, note=note,
            )
        except hub.HubError as exc:
            print(f'  could not release {name} {month:%Y-%m}: {exc.message}')
            return None
        if released_ago is not None:
            release.released_at = _ago(**released_ago)
            db.session.commit()
        print(f'  released {name} {month:%Y-%m} v{release.version} ({release.employee_count} employees'
              f'{", no salary report: " + release.salary_error if release.salary_error else ""})')
        return release

    def note(self, name, month, body, author=None, employee=None, ago=None):
        site = self.sites.get(name)
        if site is None:
            return
        db.session.add(PayrollNote(
            business_id=self.business.id, site_id=site.id, processing_month=month,
            employee_id=employee.id if employee else None, author_user_id=(author or self.admin).id, body=body,
            created_at=_ago(**(ago or {'minutes': 5})),
        ))
        db.session.commit()

    def send(self, name, month, release, *, channel='WHATSAPP', reports=('summary',), body=None,
             status='SENT', error=None, ago=None, by=None):
        site = self.sites[name]
        titles = {'summary': 'סיכום חודשי', 'salary': 'דוח שכר'}
        message = PayrollMessage(
            business_id=self.business.id, site_id=site.id, processing_month=month, release_id=release.id,
            contractor_id=site.contractor_id, direction='OUT', channel=channel,
            counterpart=DEMO_PHONE if channel == 'WHATSAPP' else DEMO_EMAIL,
            body=body or (f'שלום,\nמצורפים הדוחות של אתר {name} לחודש {month:%m/%Y}.\nבברכה,\n{self.business.name}'),
            attachments=[f'{titles[r]} - {name} - {month:%Y-%m}.xlsx' for r in reports],
            status=status, error=error, sent_by_user_id=(by or self.accountant).id,
            created_at=_ago(**(ago or {'hours': 1})),
        )
        db.session.add(message)
        db.session.commit()
        return message

    def reply(self, sent, body, ago, media=None):
        db.session.add(PayrollMessage(
            business_id=self.business.id, site_id=sent.site_id, processing_month=sent.processing_month,
            release_id=sent.release_id, contractor_id=sent.contractor_id, direction='IN', channel='WHATSAPP',
            counterpart=DEMO_PHONE, body=body, attachments=[f'[{media}]'] if media else [], status='RECEIVED',
            external_id=f'demo-{sent.id}-{ago}', reply_to_id=sent.id, sender_name='יוסי – ' + CONTRACTOR_NAME,
            created_at=_ago(**ago),
        ))
        db.session.commit()

    def site_file(self, name, month, file_name, data, content_type, by=None, ago=None):
        site = self.sites.get(name) if name else None
        if name and site is None:
            return
        db.session.add(PayrollFile(
            business_id=self.business.id, processing_month=month, site_id=site.id if site else None,
            file_name=file_name, content_type=content_type, size_bytes=len(data), data=data,
            uploaded_by_user_id=(by or self.admin).id, created_at=_ago(**(ago or {'hours': 2})),
        ))
        db.session.commit()

    def september(self):
        print('September 2026')
        for name in SEP_SITES:
            self.release(name, SEP, released_ago={'days': 60})
        self.note(SEP_SITES[0], SEP, 'החודש נסגר. אין שינויים פתוחים.', ago={'days': 60})

    def october(self):
        print('October 2026')
        releases = {name: self.release(name, OCT, released_ago={'days': 30}) for name in OCT_SITES}
        tower = releases.get(SITE_TOWER)
        if tower:
            employees = _employees(self.sites[SITE_TOWER], OCT, 1)
            self.note(SITE_TOWER, OCT, 'שעות נוספות אושרו על ידי מנהל העבודה לכל השבוע השני.', ago={'days': 30})
            if employees:
                self.note(SITE_TOWER, OCT, 'התחיל לעבוד ב-6 לחודש, לא לשלם על ימים קודמים.', employee=employees[0], ago={'days': 30})
            sent = self.send(SITE_TOWER, OCT, tower, reports=('summary', 'salary'), ago={'days': 29})
            self.reply(sent, 'מאושר מצידנו, תודה.', ago={'days': 29, 'hours': -2})
        if releases.get(SITE_MOVE):
            self.note(SITE_MOVE, OCT, 'חלק מהכרטיסים הועברו מנובמבר לאוקטובר — הדוח כבר כולל אותם.', ago={'days': 29})

    def november(self):
        print('November 2026')
        tower_employees = _employees(self.sites[SITE_TOWER], NOV) if SITE_TOWER in self.sites else []

        # מגדל הים: v1, conversation, fix, v2, more conversation
        v1 = self.release(SITE_TOWER, NOV, note='דוח ראשון לחודש נובמבר', released_ago={'days': 3})
        if v1:
            self.note(SITE_TOWER, NOV, 'האתר עבר לקבלן חדש באמצע החודש — הדוח כולל את שתי התקופות.', ago={'days': 3})
            if tower_employees:
                self.note(SITE_TOWER, NOV, 'היה בחופשה ללא תשלום בשבוע האחרון. השעות בדוח נכונות.',
                          employee=tower_employees[0], ago={'days': 3})
            if len(tower_employees) > 1:
                self.note(SITE_TOWER, NOV, 'הכרטיס המקורי לא היה קריא, השעות הוזנו ידנית לפי אישור מנהל העבודה.',
                          employee=tower_employees[1], ago={'days': 2, 'hours': 20})
            sent1 = self.send(SITE_TOWER, NOV, v1, ago={'days': 2, 'hours': 22})
            who = tower_employees[0].full_name if tower_employees else 'אחד העובדים'
            self.reply(sent1, f'קיבלתי, תודה. אצל {who} חסר יום 5 — הוא עבד, אשלח צילום של הכרטיס.',
                       ago={'days': 2, 'hours': 21})
            self.reply(sent1, None, ago={'days': 2, 'hours': 20, 'minutes': 50}, media='image')
            self.note(SITE_TOWER, NOV, 'הקבלן טוען שחסר יום 5. ביקשתי מהמשרד לבדוק מול הכרטיס.',
                      author=self.accountant, ago={'days': 2, 'hours': 19})
            self.note(SITE_TOWER, NOV, 'בדקתי — תוקן בדוח ושוחררה גרסה 2.', ago={'days': 1, 'hours': 3})
            v2 = self.release(SITE_TOWER, NOV, note='תוקן יום 5 לפי בקשת הקבלן', released_ago={'days': 1, 'hours': 2})
            if v2:
                sent2 = self.send(SITE_TOWER, NOV, v2, reports=('summary', 'salary'),
                                  body='שלום,\nמצורפת גרסה מתוקנת של הדוחות (יום 5 עודכן).\nבברכה', ago={'days': 1})
                self.reply(sent2, 'מעולה, הכול מאושר. תודה!', ago={'hours': 20})
            self.site_file(SITE_TOWER, NOV, 'תיאום_שעות_מגדל_הים.xlsx',
                           _xlsx([['עובד', 'יום', 'שעות לפני', 'שעות אחרי'], [who, 5, 0, 9]]), XLSX,
                           by=self.accountant, ago={'hours': 19})

        # פארק המדע: released, then data changed; a failed send
        park = self.release(SITE_PARK, NOV, released_ago={'days': 2})
        if park:
            park.fingerprint = 'demo: data changed after release'
            db.session.commit()
            self.note(SITE_PARK, NOV, 'שימו לב: בעקבות בדיקה נוספת ייתכן שיעודכנו שעות של שני עובדים.', ago={'days': 1})
            self.send(SITE_PARK, NOV, park, status='FAILED', error='המספר אינו רשום בוואטסאפ', ago={'hours': 30})

        # כרטיסים בדוח: email send + employee note + a PDF in the site folder
        cards = self.release(SITE_CARDS, NOV, released_ago={'days': 1})
        if cards:
            employees = _employees(self.sites[SITE_CARDS], NOV, 1)
            if employees:
                self.note(SITE_CARDS, NOV, 'לעובד יש שני כרטיסים החודש — הדוח מחבר את שניהם.',
                          employee=employees[0], ago={'hours': 26})
            self.send(SITE_CARDS, NOV, cards, channel='EMAIL', reports=('summary', 'salary'), ago={'hours': 25})
            self.site_file(SITE_CARDS, NOV, 'אישור_קבלן.pdf',
                           _pdf(['Contractor confirmation - demo', 'November 2026', 'Signed: Demo contractor']),
                           'application/pdf', ago={'hours': 24})

        # האתר הקודם: released, then withdrawn
        previous = self.release(SITE_PREVIOUS, NOV, released_ago={'days': 2})
        if previous:
            hub.withdraw_release(business_id=self.business.id, site_id=previous.site_id, month=NOV, user_id=self.admin.id)
            print(f'  withdrew {SITE_PREVIOUS} {NOV:%Y-%m} v{previous.version}')

        # העברת חודש: not released, but already has a note
        self.note(SITE_MOVE, NOV, 'ממתין לכרטיס אחרון מהקבלן לפני שחרור.', ago={'hours': 6})

    def month_files(self):
        self.site_file(None, NOV, 'סיכום_שכר_נובמבר.xlsx',
                       _xlsx([['אתר', 'עובדים', 'סה"כ שעות'], [SITE_TOWER, 7, 1260], [SITE_PARK, 5, 880]]), XLSX,
                       by=self.accountant, ago={'hours': 12})
        self.site_file(None, NOV, 'הנחיות_תשלום.pdf',
                       _pdf(['Payment instructions - demo', 'Pay by the 9th of the month']), 'application/pdf',
                       ago={'days': 2})
        self.site_file(None, NOV, 'ניכויים.csv', 'עובד,ניכוי\nדמו,150\n'.encode('utf-8'), 'text/csv',
                       by=self.accountant, ago={'hours': 8})
        self.site_file(None, OCT, 'סיכום_שכר_אוקטובר.xlsx',
                       _xlsx([['אתר', 'עובדים'], [SITE_TOWER, 8]]), XLSX, by=self.accountant, ago={'days': 28})


def main():
    app = create_app()
    with app.app_context():
        business = Business.query.filter_by(code=TARGET_CODE).first()
        admin = User.query.filter_by(email=ADMIN_EMAIL).first()
        if not business or not admin:
            sys.exit(f'Business {TARGET_CODE!r} or {ADMIN_EMAIL} not found')
        cleanup(business)
        if '--cleanup' in sys.argv:
            print('Payroll hub demo data removed')
            return
        Seeder(business, admin).run()
        print(f'\nAccountant login: {ACCOUNTANT_EMAIL} / {ACCOUNTANT_PASSWORD}')


if __name__ == '__main__':
    main()
