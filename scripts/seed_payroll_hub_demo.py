"""Seed demo data for trying out the payroll hub (מרכז שכר).

In the business admin@example.com logs into (code `automatehq`):
  * an ACCOUNTANT user  payroll@example.com / password123
  * November 2026 released to payroll for the demo sites that already have
    data (report-editor and report-cards demos), with a few notes from the
    admin and one reply from the accountant.
  * on the first site, a demo WhatsApp send to a fake number (+972 50-000-0000)
    with a contractor reply, so the conversation view has content (nothing is
    actually sent), plus a demo Excel file in the month folder and the site folder.

Run the other report demo seeds first so those sites exist. Only rows this
script creates are touched.

Usage (from repo root, env loaded):
    set -a && . ./.env && set +a
    PAYROLL_HUB_ENABLED=true PYTHONPATH=. venv/bin/python scripts/seed_payroll_hub_demo.py            # (re)create
    PYTHONPATH=. venv/bin/python scripts/seed_payroll_hub_demo.py --cleanup                           # remove it
"""
import sys
from datetime import date

from werkzeug.security import generate_password_hash

from backend.app import create_app, db
from backend.app.models import Business, Employee, Site, User
from backend.app.models.audit import AuditEvent
from datetime import timedelta
from io import BytesIO

from openpyxl import Workbook

from backend.app.models.payroll_hub import PayrollFile, PayrollMessage, PayrollNote, PayrollRelease
from backend.app.services import payroll_hub_service as hub
from backend.app.utils import utc_now

TARGET_CODE = 'automatehq'
ADMIN_EMAIL = 'admin@example.com'
ACCOUNTANT_EMAIL = 'payroll@example.com'
ACCOUNTANT_PASSWORD = 'password123'
MONTH = date(2026, 11, 1)
DEMO_PHONE = '972500000000'
RELEASE_SITES = [
    'הדגמה דוחות – מגדל הים',
    'הדגמה דוחות – פארק המדע',
    'הדגמה – כרטיסים בדוח',
    'הדגמה – האתר הקודם',
]


XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def _demo_workbook():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(['אתר', 'עובדים', 'שעות'])
    sheet.append(['הדגמה', 7, 1234])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def cleanup(business):
    accountant = User.query.filter_by(email=ACCOUNTANT_EMAIL).first()
    site_ids = [s.id for s in Site.query.filter(Site.business_id == business.id, Site.site_name.in_(RELEASE_SITES)).all()]
    if site_ids:
        filters = (PayrollRelease.site_id.in_(site_ids), PayrollRelease.processing_month == MONTH)
        release_ids = [r.id for r in PayrollRelease.query.filter(*filters).all()]
        msg_filter = (PayrollMessage.site_id.in_(site_ids), PayrollMessage.processing_month == MONTH)
        PayrollMessage.query.filter(*msg_filter, PayrollMessage.reply_to_id.isnot(None)).delete(synchronize_session=False)
        PayrollMessage.query.filter(*msg_filter).delete(synchronize_session=False)
        PayrollNote.query.filter(PayrollNote.site_id.in_(site_ids), PayrollNote.processing_month == MONTH).delete(synchronize_session=False)
        if release_ids:
            AuditEvent.query.filter(AuditEvent.entity_id.in_(release_ids)).delete(synchronize_session=False)
        PayrollRelease.query.filter(*filters).delete(synchronize_session=False)
    PayrollFile.query.filter(PayrollFile.business_id == business.id, PayrollFile.processing_month == MONTH,
                             PayrollFile.file_name.like('demo_%')).delete(synchronize_session=False)
    if accountant:
        PayrollFile.query.filter_by(uploaded_by_user_id=accountant.id).delete(synchronize_session=False)
        PayrollNote.query.filter_by(author_user_id=accountant.id).delete(synchronize_session=False)
        db.session.delete(accountant)
    db.session.commit()


def seed(business, admin):
    accountant = User(
        business_id=business.id, full_name='רונית - חשבת שכר', email=ACCOUNTANT_EMAIL, role='ACCOUNTANT',
        password_hash=generate_password_hash(ACCOUNTANT_PASSWORD, method='pbkdf2:sha256'), is_active=True,
    )
    db.session.add(accountant)
    db.session.commit()

    demo_xlsx = _demo_workbook()
    db.session.add(PayrollFile(
        business_id=business.id, processing_month=MONTH, site_id=None,
        file_name='demo_סיכום_שכר_נובמבר.xlsx', content_type=XLSX, size_bytes=len(demo_xlsx),
        data=demo_xlsx, uploaded_by_user_id=accountant.id, created_at=utc_now(),
    ))
    db.session.commit()

    sites = {s.site_name: s for s in Site.query.filter(Site.business_id == business.id, Site.site_name.in_(RELEASE_SITES)).all()}
    missing = [name for name in RELEASE_SITES if name not in sites]
    if missing:
        print('Skipping sites that do not exist (run the other demo seeds first):', ', '.join(missing))

    for index, name in enumerate(RELEASE_SITES):
        site = sites.get(name)
        if site is None:
            continue
        release = hub.release_site_month(
            business_id=business.id, site_id=site.id, month=MONTH, user_id=admin.id,
            note='דוח סופי לחודש נובמבר' if index == 0 else None,
        )
        print(f'Released {name}: version {release.version}, {release.employee_count} employees')

        employees = Employee.query.filter_by(site_id=site.id, business_id=business.id).order_by(Employee.full_name).limit(2).all()
        notes = [
            (None, 'האתר עבר לקבלן חדש באמצע החודש — הדוח כולל את שתי התקופות.'),
        ]
        if employees:
            notes.append((employees[0].id, 'העובד היה בחופשה ללא תשלום בשבוע האחרון. השעות בדוח נכונות.'))
        if len(employees) > 1:
            notes.append((employees[1].id, 'הכרטיס המקורי לא היה קריא, השעות הוזנו ידנית לפי אישור מנהל העבודה.'))
        if index < 2:
            for employee_id, body in notes:
                db.session.add(PayrollNote(
                    business_id=business.id, site_id=site.id, processing_month=MONTH,
                    employee_id=employee_id, author_user_id=admin.id, body=body, created_at=utc_now(),
                ))
            if index == 0:
                sent_at = utc_now() - timedelta(hours=3)
                sent = PayrollMessage(
                    business_id=business.id, site_id=site.id, processing_month=MONTH, release_id=release.id,
                    direction='OUT', channel='WHATSAPP', counterpart=DEMO_PHONE,
                    body=f'שלום,\nמצורפים הדוחות של אתר {name} לחודש 11/2026.\nבברכה,\n{business.name}',
                    attachments=[f'סיכום חודשי - {name} - 2026-11.xlsx'], status='SENT',
                    sent_by_user_id=accountant.id, created_at=sent_at,
                )
                db.session.add(sent)
                db.session.flush()
                db.session.add(PayrollMessage(
                    business_id=business.id, site_id=site.id, processing_month=MONTH, release_id=release.id,
                    direction='IN', channel='WHATSAPP', counterpart=DEMO_PHONE, status='RECEIVED',
                    body='קיבלתי, תודה. אצל אנדריי חסר יום 5 — הוא עבד, אשלח צילום של הכרטיס.',
                    attachments=[], external_id=f'demo-reply-{site.id}', reply_to_id=sent.id,
                    sender_name='קבלן הדגמה', created_at=sent_at + timedelta(minutes=40),
                ))
                db.session.add(PayrollFile(
                    business_id=business.id, processing_month=MONTH, site_id=site.id,
                    file_name='demo_תיאום_שעות_מגדל_הים.xlsx', content_type=XLSX, size_bytes=len(demo_xlsx),
                    data=demo_xlsx, uploaded_by_user_id=admin.id, created_at=utc_now(),
                ))
                db.session.add(PayrollNote(
                    business_id=business.id, site_id=site.id, processing_month=MONTH,
                    author_user_id=accountant.id, body='תודה, ראיתי. אעדכן את הקבלן.', created_at=utc_now(),
                ))
            db.session.commit()
    print(f'Accountant login: {ACCOUNTANT_EMAIL} / {ACCOUNTANT_PASSWORD}')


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
        seed(business, admin)


if __name__ == '__main__':
    main()
