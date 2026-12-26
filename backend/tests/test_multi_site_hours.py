"""An employee's hours across sites: the shared helper, and the screens that carry it
(report editor, site monthly table, work card review panel)."""
import os
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from dotenv import load_dotenv

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.business import Business
from backend.app.models.sites import Employee, Site
from backend.app.models.users import User
from backend.app.models.work_cards import WorkCard, WorkCardDayEntry
from backend.app.repositories.business_repository import BusinessRepository
from backend.app.services.sites.multi_site_hours import load_multi_site_hours

MONTH = date(2026, 12, 1)


class MultiSiteHoursTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'REPORT_EDITOR_ENABLED': 'true'})
        self.env.start()
        self.app = create_app()
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()
        suffix = uuid.uuid4().hex[:8]
        business = Business(name=f'Multi {suffix}', code=f'multi-{suffix}', is_active=True)
        db.session.add(business)
        db.session.flush()
        admin = User(business_id=business.id, full_name='Admin', email=f'multi-{suffix}@example.com',
                     role='ADMIN', password_hash='n/a', is_active=True)
        self.north = Site(business_id=business.id, site_name='North', is_active=True)
        self.south = Site(business_id=business.id, site_name='South', is_active=True)
        db.session.add_all([admin, self.north, self.south])
        db.session.flush()
        self.ravi = Employee(business_id=business.id, site_id=self.north.id, full_name='Ravi K',
                             passport_id=f'R{suffix}', is_active=True)
        self.sunil = Employee(business_id=business.id, site_id=self.north.id, full_name='Sunil P',
                              passport_id=f'S{suffix}', is_active=True)
        db.session.add_all([self.ravi, self.sunil])
        db.session.flush()

        created = datetime(2026, 12, 20, tzinfo=timezone.utc)
        # Ravi's report card (approved): 3 days here, 2 moved to South, a sick day.
        self.card = self._card(self.ravi, 'APPROVED', created, [
            (1, 10, None, None), (2, 10.5, None, None), (3, 9, None, None),
            (4, 8, self.south.id, None), (5, 7.5, self.south.id, None), (6, None, None, 'SICK'),
        ])
        # A newer pending card the reports don't pick (approved comes first): ignored.
        self._card(self.ravi, 'NEEDS_REVIEW', created + timedelta(days=1), [(7, 12, self.south.id, None)])
        # Sunil worked only here.
        self._card(self.sunil, 'APPROVED', created, [(1, 9, None, None)])
        db.session.commit()
        self.business_id = business.id
        self.headers = {'Authorization': f'Bearer {encode_auth_token(admin.id)}'}

    def tearDown(self):
        db.session.rollback()
        try:
            BusinessRepository().hard_delete(self.business_id)
        finally:
            self.ctx.pop()
            self.env.stop()

    def _card(self, employee, status, created, days):
        card = WorkCard(business_id=employee.business_id, site_id=self.north.id, employee_id=employee.id,
                        processing_month=MONTH, source='ADMIN_SINGLE', review_status=status, created_at=created)
        db.session.add(card)
        db.session.flush()
        for day, hours, site_id, status_ in days:
            db.session.add(WorkCardDayEntry(work_card_id=card.id, day_of_month=day, total_hours=hours,
                                            attributed_site_id=site_id, day_status=status_, source='MANUAL'))
        return card

    def _expected(self):
        return {
            'total': 45.0,
            'sites': [
                {'site_id': str(self.north.id), 'site_name': 'North', 'hours': 29.5},
                {'site_id': str(self.south.id), 'site_name': 'South', 'hours': 15.5},
            ],
        }

    def test_helper_reads_the_reports_card_per_site(self):
        result = load_multi_site_hours(self.business_id, MONTH)
        self.assertEqual(result, {str(self.ravi.id): self._expected()})
        self.assertEqual(load_multi_site_hours(self.business_id, MONTH, [self.sunil.id]), {})
        # Approved only: the same card here, so the same figures.
        self.assertEqual(load_multi_site_hours(self.business_id, MONTH, [self.ravi.id], approved_only=True),
                         result)

    def test_report_editor_summary_and_salary(self):
        for report_type in ('summary', 'salary'):
            response = self.client.get(f'/api/sites/{self.north.id}/reports/{report_type}',
                                       query_string={'processing_month': '2026-12-01'}, headers=self.headers)
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            self.assertEqual(response.get_json()['data']['multi_site_hours'],
                             {str(self.ravi.id): self._expected()}, report_type)

    def test_site_monthly_table(self):
        response = self.client.get(f'/api/sites/{self.north.id}/matrix',
                                   query_string={'processing_month': '2026-12-01', 'approved_only': 'false'},
                                   headers=self.headers)
        data = response.get_json()['data']
        self.assertEqual(data['multi_site_hours'], {str(self.ravi.id): self._expected()})
        # The site's own total is untouched: 29.5 here.
        self.assertEqual(sum(data['matrix'][str(self.ravi.id)].values()), 29.5)

    def test_work_card_review_panel(self):
        response = self.client.get(f'/api/work_cards/{self.card.id}/monthly-breakdown', headers=self.headers)
        self.assertEqual(response.get_json()['data']['multi_site_hours'], self._expected())
        response = self.client.get('/api/work_cards/employee-month', headers=self.headers, query_string={
            'employee_id': str(self.ravi.id), 'month': '2026-12-01', 'site_id': str(self.north.id),
        })
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.get_json()['data']['monthly_breakdown']['multi_site_hours'], self._expected())


if __name__ == '__main__':
    unittest.main()
