"""Seed demo data for work cards that stayed at an employee's previous site.

The case: a card is uploaded under site OLD, and afterwards the employee import
moves the employee to site NEW. The card stays filed under OLD. The report of
NEW still reads that card (it picks an employee's card whatever site it is
filed under), so the work card pane beside the report must show it too, with a
"הועלה באתר: …" label.

Adds two demo sites (site codes XSDEMO-OLD / XSDEMO-NEW) to the business that
admin@example.com logs into (code `automatehq`), all for November 2026:

  A  moved to NEW, approved card at OLD, every day assigned to NEW
     (a reviewer already spread the days) — the report shows the hours.
  B  moved to NEW, the card at OLD still waits for review; days 16-30 are
     assigned to NEW — approving from the pane asks first.
  C  moved to NEW, an approved card at OLD and a newer pending card at NEW —
     two thumbnails, only the OLD one is labelled.
  D  always at NEW, card at NEW — control: nothing is labelled.
  E  moved to NEW, approved card at OLD, no day assigned anywhere — the report
     shows "עבד באתר אחר" on every worked day, and the pane shows the card.
  F  always at OLD, card at OLD — so the OLD site has a report of its own.

The same data shows moving days between sites from the report: a day counted at
the old site is locked in the NEW report ("עבד באתר אחר") until the cell popover
moves it here; a day counted here can be sent to another site the same way.

No AI call is made: extraction records and day entries are written directly.

Usage (from repo root):
    set -a && . ./.env && set +a
    PYTHONPATH=. venv/bin/python scripts/seed_cards_across_sites_demo.py            # (re)create
    PYTHONPATH=. venv/bin/python scripts/seed_cards_across_sites_demo.py --cleanup  # remove it

Idempotent: earlier demo rows are removed and rebuilt on every run.
"""
import hashlib
import sys
from datetime import date, datetime, time, timedelta, timezone

import cv2
import numpy as np

from backend.app import create_app, db
from backend.app.models import Business, Employee, Site, User, WorkCard, WorkCardDayEntry
from backend.app.models.audit import AuditEvent
from backend.app.models.work_cards import WorkCardExtraction, WorkCardFile

TARGET_CODE = 'automatehq'
ADMIN_EMAIL = 'admin@example.com'
SITE_PREFIX = 'XSDEMO-'
PASSPORT_TAG = 'XSDEMO'
FILE_TAG = 'xsdemo_'

MONTH = date(2026, 11, 1)
MONTH_PARAM = '2026-11'
LAST_DAY = 30

OLD_COLOUR = (150, 90, 20)   # BGR header of a card uploaded at the old site
NEW_COLOUR = (40, 120, 40)


def is_saturday(day):
    return date(MONTH.year, MONTH.month, day).weekday() == 5


def worked_days(first, last):
    return [d for d in range(first, last + 1) if not is_saturday(d)]


def placeholder_png(case, uploaded_at_site, colour, status, days):
    """A white 'timesheet' that says where the card was uploaded."""
    img = np.full((300 + 30 * len(days), 760, 3), 255, np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.rectangle(img, (0, 0), (759, 96), colour, -1)
    cv2.putText(img, f'UPLOADED AT: {uploaded_at_site} SITE', (24, 62), font, 1.2, (255, 255, 255), 3, cv2.LINE_AA)
    cv2.putText(img, f'Employee: Demo {case}', (24, 136), font, 0.7, (0, 0, 0), 2, cv2.LINE_AA)
    cv2.putText(img, f'Status: {status}', (24, 168), font, 0.6, (60, 60, 60), 1, cv2.LINE_AA)
    y = 230
    for x, label in ((24, 'Day'), (150, 'In'), (300, 'Out'), (450, 'Total')):
        cv2.putText(img, label, (x, y), font, 0.6, (0, 0, 0), 2, cv2.LINE_AA)
    cv2.line(img, (20, y + 10), (740, y + 10), (0, 0, 0), 2)
    for day in days:
        y += 30
        for x, value in ((24, str(day)), (150, '07:00'), (300, '16:00'), (450, '9')):
            cv2.putText(img, value, (x, y), font, 0.6, (40, 40, 40), 1, cv2.LINE_AA)
        cv2.line(img, (20, y + 9), (740, y + 9), (215, 215, 215), 1)
    ok, buf = cv2.imencode('.png', img)
    assert ok
    return buf.tobytes()


class Seeder:
    def __init__(self, business, admin, old_site, new_site):
        self.business = business
        self.admin = admin
        self.old_site = old_site
        self.new_site = new_site
        self.log = []

    def employee(self, case, name, home):
        emp = Employee(
            business_id=self.business.id, site_id=home.id, full_name=name,
            passport_id=f'{PASSPORT_TAG}{case}', external_employee_id=f'XS-{case}',
            is_active=True, status='ACTIVE',
        )
        db.session.add(emp)
        db.session.flush()
        return emp

    def card(self, case, emp, site, status, uploaded_day, days, assigned_to_new=()):
        """A card filed under ``site``; ``assigned_to_new`` days count toward the NEW site."""
        at_old = site.id == self.old_site.id
        created = datetime(2026, 11, uploaded_day, 10, tzinfo=timezone.utc)
        png = placeholder_png(case, 'OLD' if at_old else 'NEW', OLD_COLOUR if at_old else NEW_COLOUR, status, days)
        card = WorkCard(
            business_id=self.business.id, site_id=site.id, employee_id=emp.id,
            processing_month=MONTH, source='WHATSAPP',
            original_filename=f'{FILE_TAG}{case}_{"old" if at_old else "new"}.png',
            mime_type='image/png', file_size_bytes=len(png),
            sha256_hash=hashlib.sha256(png).hexdigest(),
            review_status=status, created_at=created,
        )
        db.session.add(card)
        db.session.flush()
        db.session.add(WorkCardFile(
            work_card_id=card.id, content_type='image/png',
            file_name=card.original_filename, file_size_bytes=len(png), image_bytes=png,
        ))
        db.session.add(WorkCardExtraction(
            work_card_id=card.id, status='DONE', extraction_mode='FULL', attempts=1,
            started_at=created, finished_at=created + timedelta(seconds=20),
            extracted_employee_name=emp.full_name, extracted_passport_id=emp.passport_id,
            matched_employee_id=emp.id, match_method='passport_exact', match_confidence=1,
            model_name='demo-seed', pipeline_version='demo',
        ))
        assigned = set(assigned_to_new)
        for day in days:
            db.session.add(WorkCardDayEntry(
                work_card_id=card.id, day_of_month=day,
                source='MANUAL' if day in assigned else 'EXTRACTED',
                from_time=time(7, 0), to_time=time(16, 0), total_hours=9, is_valid=True,
                attributed_site_id=self.new_site.id if day in assigned and at_old else None,
            ))
        if status == 'APPROVED':
            card.approved_by_user_id = self.admin.id
            card.approved_at = created + timedelta(hours=2)
            card.approved_through_day = max(days)
        db.session.flush()
        return card

    def expect(self, case, name, text):
        self.log.append((case, name, text))


def cleanup(biz):
    """Remove every demo-tagged row from `biz`."""
    emp_ids = [e.id for e in Employee.query.filter(
        Employee.business_id == biz.id, Employee.passport_id.like(f'{PASSPORT_TAG}%'))]
    card_ids = [c.id for c in WorkCard.query.filter(
        WorkCard.business_id == biz.id, WorkCard.employee_id.in_(emp_ids))] if emp_ids else []
    if card_ids:
        AuditEvent.query.filter(AuditEvent.work_card_id.in_(card_ids)).delete(synchronize_session=False)
        WorkCardDayEntry.query.filter(WorkCardDayEntry.work_card_id.in_(card_ids)).delete(synchronize_session=False)
        WorkCardExtraction.query.filter(WorkCardExtraction.work_card_id.in_(card_ids)).delete(synchronize_session=False)
        WorkCardFile.query.filter(WorkCardFile.work_card_id.in_(card_ids)).delete(synchronize_session=False)
        WorkCard.query.filter(WorkCard.id.in_(card_ids)).delete(synchronize_session=False)
    if emp_ids:
        AuditEvent.query.filter(AuditEvent.employee_id.in_(emp_ids)).delete(synchronize_session=False)
        Employee.query.filter(Employee.id.in_(emp_ids)).delete(synchronize_session=False)
    site_ids = [s.id for s in Site.query.filter(Site.business_id == biz.id, Site.site_code.like(f'{SITE_PREFIX}%'))]
    if site_ids:
        AuditEvent.query.filter(AuditEvent.site_id.in_(site_ids)).delete(synchronize_session=False)
        Site.query.filter(Site.id.in_(site_ids)).delete(synchronize_session=False)
    db.session.commit()
    return len(emp_ids), len(card_ids), len(site_ids)


def build():
    biz = Business.query.filter_by(code=TARGET_CODE).first()
    admin = User.query.filter_by(email=ADMIN_EMAIL, business_id=biz.id).first() if biz else None
    if not biz or not admin:
        sys.exit(f"Business '{TARGET_CODE}' with admin {ADMIN_EMAIL} not found")

    removed = cleanup(biz)
    if '--cleanup' in sys.argv:
        print(f'Removed {removed[0]} demo employees, {removed[1]} demo cards, {removed[2]} demo sites')
        return

    old = Site(business_id=biz.id, site_name='הדגמה – האתר הקודם', site_code=f'{SITE_PREFIX}OLD', is_active=True)
    new = Site(business_id=biz.id, site_name='הדגמה – האתר הנוכחי', site_code=f'{SITE_PREFIX}NEW', is_active=True)
    db.session.add_all([old, new])
    db.session.flush()
    s = Seeder(biz, admin, old, new)
    month = worked_days(1, LAST_DAY)

    name = 'הדגמה A – כרטיס באתר הקודם, הימים שויכו לכאן'
    s.card('A', s.employee('A', name, new), old, 'APPROVED', 5, month, assigned_to_new=month)
    s.expect('A', name, 'Hours on every worked day. The pane shows the card with the blue '
                        '"הועלה באתר: הדגמה – האתר הקודם" chip. No approve button (already approved).')

    name = 'הדגמה B – כרטיס ממתין באתר הקודם'
    s.card('B', s.employee('B', name, new), old, 'NEEDS_REVIEW', 12, month,
           assigned_to_new=worked_days(16, LAST_DAY))
    s.expect('B', name, 'Days 1-15 show "עבד באתר אחר", days 16-30 show hours. The pane shows the chip '
                        'and a green "אשר" button: clicking it opens a blue box naming the other '
                        'site, with "אשר בכל זאת" / "ביטול".')

    name = 'הדגמה C – כרטיס בכל אתר'
    emp = s.employee('C', name, new)
    s.card('C', emp, old, 'APPROVED', 8, worked_days(1, 10))
    s.card('C', emp, new, 'NEEDS_REVIEW', 24, worked_days(11, LAST_DAY))
    s.expect('C', name, 'Strip "1 / 2". Thumbnail 1 is the OLD-site card (approved): blue number bar '
                        'with a pin icon, the chip, and "השעות בדוח נלקחות מכרטיס זה". Thumbnail 2 is '
                        'the NEW-site card: no chip. "אשר" here approves the NEW-site card, so it '
                        'does not ask.')

    name = 'הדגמה D – תמיד באתר הזה'
    s.card('D', s.employee('D', name, new), new, 'APPROVED', 6, month)
    s.expect('D', name, 'Control: hours on every worked day, the card has no chip — exactly as before.')

    name = 'הדגמה E – כרטיס באתר הקודם, ללא שיוך ימים'
    s.card('E', s.employee('E', name, new), old, 'APPROVED', 7, month)
    s.expect('E', name, 'Every worked day shows "עבד באתר אחר" (the hours still count at the old site). '
                        'The pane shows the card with the chip — before the change it was empty.')

    name = 'הדגמה F – תמיד באתר הקודם'
    s.card('F', s.employee('F', name, old), old, 'APPROVED', 6, month)

    db.session.commit()

    def editor(site):
        return f'http://localhost:5173/{TARGET_CODE}/sites/{site.id}/reports?type=summary&month={MONTH_PARAM}'

    print(f"\nDemo data added to business '{biz.name}' (code: {TARGET_CODE}).")
    print(f"  Login:            {ADMIN_EMAIL} (your existing login)")
    print(f"  Report to open:   {editor(new)}")
    print(f"     ('{new.site_name}' — the site the employees were moved to)")
    print(f"  Viewer tab:       http://localhost:5173/{TARGET_CODE}/sites/{new.id}/reports/cards?month={MONTH_PARAM}")
    print(f"  Old site report:  {editor(old)}")
    print("  Click any day cell in an employee's column; the pane on the left shows that employee's cards.\n")
    for case, emp_name, text in s.log:
        print(f"  {case}  {emp_name}\n     expect: {text}\n")
    print("Re-run this script to reset, or pass --cleanup to remove it.")


if __name__ == '__main__':
    app = create_app()
    with app.app_context():
        build()
