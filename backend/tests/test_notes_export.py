"""The month's work card notes export (sites page → ייצוא Excel → הערות כרטיסי עבודה)."""
import unittest
import uuid
from datetime import date, time
from io import BytesIO

from dotenv import load_dotenv
from openpyxl import load_workbook

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.business import Business
from backend.app.models.sites import Employee, Site
from backend.app.models.users import User
from backend.app.models.work_cards import WorkCard, WorkCardDayEntry
from backend.app.repositories.business_repository import BusinessRepository

URL = '/api/sites/notes/export'


class NotesExportTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()

        suffix = uuid.uuid4().hex[:8]
        business = Business(name=f'Notes {suffix}', code=f'notes-{suffix}', is_active=True)
        other = Business(name=f'Notes other {suffix}', code=f'notes-other-{suffix}', is_active=True)
        db.session.add_all([business, other])
        db.session.flush()
        admin = User(business_id=business.id, full_name='Notes Admin', email=f'notes-admin-{suffix}@example.com',
                     role='ADMIN', password_hash='n/a', is_active=True)
        operator = User(business_id=business.id, full_name='Notes Operator', email=f'notes-om-{suffix}@example.com',
                        role='OPERATOR_MANAGER', password_hash='n/a', is_active=True)
        north = Site(business_id=business.id, site_name='North', is_active=True)
        south = Site(business_id=business.id, site_name='South', is_active=True)
        foreign_site = Site(business_id=other.id, site_name='Foreign', is_active=True)
        db.session.add_all([admin, operator, north, south, foreign_site])
        db.session.flush()
        alice = Employee(business_id=business.id, site_id=north.id, full_name='Alice A',
                         passport_id=f'A{suffix}', external_employee_id='101', is_active=True)
        stranger = Employee(business_id=other.id, site_id=foreign_site.id, full_name='Stranger',
                            passport_id=f'S{suffix}', is_active=True)
        db.session.add_all([alice, stranger])
        db.session.flush()

        def card(**kw):
            c = WorkCard(business_id=kw.pop('business_id', business.id), processing_month=kw.pop('month', date(2026, 12, 1)),
                         source='ADMIN_SINGLE', **kw)
            db.session.add(c)
            db.session.flush()
            return c

        approved = card(site_id=north.id, employee_id=alice.id, review_status='APPROVED', notes='card level note')
        db.session.add_all([
            WorkCardDayEntry(work_card_id=approved.id, day_of_month=3, from_time=time(7), to_time=time(17, 30),
                             total_hours=10.5, comment='left early', source='MANUAL'),
            # A day moved to the South site keeps its note there.
            WorkCardDayEntry(work_card_id=approved.id, day_of_month=4, total_hours=8, attributed_site_id=south.id,
                             comment='worked at south', source='MANUAL'),
            WorkCardDayEntry(work_card_id=approved.id, day_of_month=5, day_status='SICK', comment='  ', source='MANUAL'),
            WorkCardDayEntry(work_card_id=approved.id, day_of_month=6, total_hours=9, source='MANUAL'),
        ])
        # A later card carrying the same comment is listed once.
        newer = card(site_id=north.id, employee_id=alice.id, review_status='NEEDS_REVIEW')
        db.session.add(WorkCardDayEntry(work_card_id=newer.id, day_of_month=3, total_hours=10.5,
                                        comment='left early', source='CARRIED_FORWARD'))
        rejected = card(site_id=north.id, employee_id=alice.id, review_status='REJECTED', notes='rejected note')
        db.session.add(WorkCardDayEntry(work_card_id=rejected.id, day_of_month=9, comment='from rejected', source='MANUAL'))
        card(site_id=north.id, employee_id=alice.id, review_status='APPROVED', notes='november note',
             month=date(2026, 11, 1))
        card(business_id=other.id, site_id=foreign_site.id, employee_id=stranger.id, review_status='APPROVED',
             notes='other business note')
        db.session.commit()

        self.business_ids = [business.id, other.id]
        self.headers = {'Authorization': f'Bearer {encode_auth_token(admin.id)}'}
        self.operator_headers = {'Authorization': f'Bearer {encode_auth_token(operator.id)}'}

    def tearDown(self):
        db.session.rollback()
        try:
            for business_id in self.business_ids:
                BusinessRepository().hard_delete(business_id)
        finally:
            self.ctx.pop()

    def _rows(self, month='2026-12-01'):
        response = self.client.get(URL, query_string={'processing_month': month}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        ws = load_workbook(BytesIO(response.data)).active
        self.assertTrue(ws.sheet_view.rightToLeft)
        header = [c.value for c in ws[2]]
        return [dict(zip(header, [c.value for c in row])) for row in ws.iter_rows(min_row=3)]

    def test_lists_every_note_of_the_month_once(self):
        rows = self._rows()
        self.assertEqual(
            [(r['אתר'], r['סוג הערה'], r['תאריך'], r['הערה']) for r in rows],
            [
                ('North', 'הערה לכרטיס', None, 'card level note'),
                ('North', 'הערה ליום', '03.12.2026', 'left early'),
                ('South', 'הערה ליום', '04.12.2026', 'worked at south'),
            ],
        )
        day = rows[1]
        self.assertEqual(day['מס׳ סידורי'], '101')
        self.assertEqual(day['שם עובד'], 'Alice A')
        self.assertEqual(day['יום'], 'חמישי')
        self.assertEqual(day['שעות'], '07:00–17:30')
        self.assertEqual(day['סה״כ שעות'], 10.5)
        self.assertEqual(day['סטטוס כרטיס'], 'מאושר')

    def test_month_without_notes(self):
        rows = self._rows('2026-10-01')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['אתר'], 'אין הערות בכרטיסי העבודה של חודש זה')

    def test_admin_only_and_month_required(self):
        response = self.client.get(URL, query_string={'processing_month': '2026-12-01'}, headers=self.operator_headers)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get(URL, headers=self.headers).status_code, 400)


if __name__ == '__main__':
    unittest.main()
