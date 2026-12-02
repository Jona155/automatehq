"""Seed demo data for testing the vault (הכספת) in the UI.

Works on the demo sites ("הדגמה…") of the business admin@example.com logs into
(code `automatehq`); run the other demo seeds first so those sites have work
cards. Only rows this script creates are touched, and re-running rebuilds them.

What you get
  * Accountant login: payroll@example.com / password123 (role ACCOUNTANT) —
    sees only the vault.
  * A generated work-card image (SVG) for every demo work card that had no
    image, so site and employee folders show real thumbnails.
  * Files in a few site month folders (an Excel, a PDF, a CSV), uploaded by
    the admin and by the accountant.

Everything else in the vault (sites, employees, months, the reports) is the
live data already in the database.

Usage (from repo root):
    set -a && . ./.env && set +a
    PYTHONPATH=. venv/bin/python scripts/seed_vault_demo.py            # (re)create
    PYTHONPATH=. venv/bin/python scripts/seed_vault_demo.py --cleanup  # remove it
"""
import calendar
import sys
from datetime import date, timedelta
from io import BytesIO
from xml.sax.saxutils import escape

from openpyxl import Workbook
from werkzeug.security import generate_password_hash

from backend.app import create_app, db
from backend.app.models import Business, Employee, Site, User, WorkCard, WorkCardFile
from backend.app.models.vault import VaultFile
from backend.app.utils import utc_now

TARGET_CODE = 'automatehq'
ADMIN_EMAIL = 'admin@example.com'
ACCOUNTANT_EMAIL = 'payroll@example.com'
ACCOUNTANT_PASSWORD = 'password123'
DEMO_SITE_PREFIX = 'הדגמה'
# Generated card images are SVGs; nothing else in the app stores that type.
CARD_IMAGE_TYPE = 'image/svg+xml'
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
STATUS_TEXT = {'SICK': 'מחלה', 'VACATION': 'חופשה', 'ABSENT': 'היעדרות', 'WORK_ACCIDENT': 'תאונת עבודה'}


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
        if date(month.year, month.month, day).weekday() == 5:
            parts.append(f'<rect x="24" y="{y - 17}" width="{width - 48}" height="{row_h}" fill="#eceae4"/>')
        hours, start, end = '', '', ''
        if entry is not None and entry.day_status:
            hours = STATUS_TEXT.get(entry.day_status, entry.day_status)
        elif entry is not None and entry.total_hours is not None:
            value = float(entry.total_hours)
            hours = f'{value:g}'
            start = '07:00'
            end_minutes = 7 * 60 + int(round(value * 60))
            end = f'{end_minutes // 60:02d}:{end_minutes % 60:02d}'
        for value, x in [(str(day), width - 40), (start, width - 190), (end, width - 330), (hours, width - 470)]:
            parts.append(f'<text x="{x}" y="{y}" font-size="14" fill="#1a2a6c" text-anchor="end" '
                         f'font-family="Comic Sans MS, Arial">{escape(value)}</text>')
        parts.append(f'<line x1="24" y1="{y + 7}" x2="{width - 24}" y2="{y + 7}" stroke="#ddd"/>')
    parts.append(f'<text x="24" y="{height - 14}" font-size="12" fill="#999">demo image · vault seed</text>')
    parts.append('</svg>')
    return '\n'.join(parts).encode('utf-8')


def _demo_sites(business):
    return Site.query.filter(Site.business_id == business.id, Site.site_name.like(f'{DEMO_SITE_PREFIX}%')).all()


def cleanup(business):
    site_ids = [s.id for s in _demo_sites(business)]
    if site_ids:
        VaultFile.query.filter(VaultFile.site_id.in_(site_ids)).delete(synchronize_session=False)
        card_ids = [row[0] for row in db.session.query(WorkCard.id).filter(WorkCard.site_id.in_(site_ids)).all()]
        if card_ids:
            WorkCardFile.query.filter(
                WorkCardFile.work_card_id.in_(card_ids), WorkCardFile.content_type == CARD_IMAGE_TYPE,
            ).delete(synchronize_session=False)
    accountant = User.query.filter_by(email=ACCOUNTANT_EMAIL).first()
    if accountant:
        VaultFile.query.filter_by(uploaded_by_user_id=accountant.id).delete(synchronize_session=False)
        db.session.delete(accountant)
    db.session.commit()


def seed(business, admin):
    accountant = User(
        business_id=business.id, full_name='רונית - חשבת שכר', email=ACCOUNTANT_EMAIL, role='ACCOUNTANT',
        password_hash=generate_password_hash(ACCOUNTANT_PASSWORD, method='pbkdf2:sha256'), is_active=True,
    )
    db.session.add(accountant)
    db.session.commit()

    sites = {s.id: s for s in _demo_sites(business)}
    if not sites:
        print('No demo sites found — run the other demo seeds first.')
        return
    cards = WorkCard.query.filter(
        WorkCard.site_id.in_(list(sites)), WorkCard.review_status.notin_(('REJECTED', 'SPLITTING')),
    ).all()
    added = 0
    for card in cards:
        if card.files is not None:
            continue
        employee = db.session.get(Employee, card.employee_id) if card.employee_id else None
        svg = _card_svg(card, employee, sites[card.site_id])
        db.session.add(WorkCardFile(
            work_card_id=card.id, content_type=CARD_IMAGE_TYPE,
            file_name=f'כרטיס_{(employee.full_name if employee else "עבודה").replace(" ", "_")}.svg',
            file_size_bytes=len(svg), image_bytes=svg,
        ))
        added += 1
    db.session.commit()
    print(f'Added {added} generated work card images')

    # Files in the busiest demo site-months.
    busiest = (
        db.session.query(WorkCard.site_id, WorkCard.processing_month)
        .filter(WorkCard.site_id.in_(list(sites)))
        .group_by(WorkCard.site_id, WorkCard.processing_month)
        .order_by(db.func.count(WorkCard.id).desc(), WorkCard.processing_month.desc())
        .limit(3)
        .all()
    )
    samples = [
        ('תיאום_שעות.xlsx', XLSX, _xlsx([['עובד', 'יום', 'שעות לפני', 'שעות אחרי'], ['דמו', 5, 0, 9]]), accountant),
        ('אישור_קבלן.pdf', 'application/pdf', _pdf(['Contractor confirmation - demo', 'Signed: Demo contractor']), admin),
        ('ניכויים.csv', 'text/csv', 'עובד,ניכוי\nדמו,150\n'.encode('utf-8'), accountant),
    ]
    for index, (site_id, month) in enumerate(busiest):
        for name, content_type, data, uploader in samples[: 3 - index]:
            db.session.add(VaultFile(
                business_id=business.id, site_id=site_id, processing_month=month, file_name=name,
                content_type=content_type, size_bytes=len(data), data=data, uploaded_by_user_id=uploader.id,
                created_at=utc_now() - timedelta(hours=index * 5 + 1),
            ))
        print(f'Added files to {sites[site_id].site_name} {month:%Y-%m}')
    db.session.commit()


def main():
    app = create_app()
    with app.app_context():
        business = Business.query.filter_by(code=TARGET_CODE).first()
        admin = User.query.filter_by(email=ADMIN_EMAIL).first()
        if not business or not admin:
            sys.exit(f'Business {TARGET_CODE!r} or {ADMIN_EMAIL} not found')
        cleanup(business)
        if '--cleanup' in sys.argv:
            print('Vault demo data removed')
            return
        seed(business, admin)
        print(f'\nAccountant login: {ACCOUNTANT_EMAIL} / {ACCOUNTANT_PASSWORD}')


if __name__ == '__main__':
    main()
