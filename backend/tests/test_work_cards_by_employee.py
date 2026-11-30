"""GET /api/work_cards?employee_id=&month= — an employee's cards across sites.

The report's work card pane depends on this: the report picks an employee's
card whatever site it was uploaded under (an employee who changed site keeps
the card at the old one), so the pane lists the cards by employee and labels
the ones uploaded under another site.
"""
import unittest
import uuid
from datetime import date

from dotenv import load_dotenv

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.business import Business
from backend.app.models.sites import Site, Employee
from backend.app.models.users import User
from backend.app.models.work_cards import WorkCard
from backend.app.repositories.business_repository import BusinessRepository

MONTH = date(2026, 11, 1)


class WorkCardsByEmployeeTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()

        suffix = uuid.uuid4().hex[:8]
        self.business = Business(name=f'Emp Cards Biz {suffix}', code=f'empcards-{suffix}', is_active=True)
        db.session.add(self.business)
        db.session.flush()

        self.admin = User(
            full_name='Admin', email=f'admin_{suffix}@example.com',
            role='ADMIN', business_id=self.business.id, is_active=True,
        )
        self.old_site = Site(site_name=f'Old site {suffix}', business_id=self.business.id)
        self.new_site = Site(site_name=f'New site {suffix}', business_id=self.business.id)
        db.session.add_all([self.admin, self.old_site, self.new_site])
        db.session.flush()

        # The employee now belongs to the new site; the card stayed at the old one.
        self.employee = Employee(
            business_id=self.business.id, site_id=self.new_site.id,
            full_name='Moved Employee', passport_id=f'P{suffix}',
        )
        self.other = Employee(
            business_id=self.business.id, site_id=self.old_site.id,
            full_name='Other Employee', passport_id=f'Q{suffix}',
        )
        db.session.add_all([self.employee, self.other])
        db.session.flush()

        self.old_card = self._card(self.employee, self.old_site, MONTH)
        self.new_card = self._card(self.employee, self.new_site, MONTH)
        self._card(self.employee, self.old_site, date(2026, 10, 1))   # another month
        self._card(self.other, self.old_site, MONTH)                  # another employee
        db.session.commit()

        self.headers = {'Authorization': f'Bearer {encode_auth_token(str(self.admin.id))}'}

    def tearDown(self):
        try:
            BusinessRepository().hard_delete(self.business.id)
        except Exception:
            db.session.rollback()
        self.ctx.pop()

    def _card(self, employee, site, month):
        card = WorkCard(
            business_id=self.business.id, site_id=site.id, employee_id=employee.id,
            processing_month=month, source='ADMIN_SINGLE', review_status='NEEDS_REVIEW',
            original_filename='card.jpg',
        )
        db.session.add(card)
        db.session.flush()
        return card

    def _get(self, **params):
        resp = self.client.get('/api/work_cards', query_string=params, headers=self.headers)
        self.assertEqual(resp.status_code, 200)
        return resp.get_json()['data']

    def test_lists_the_employees_cards_from_every_site_with_the_site(self):
        cards = self._get(employee_id=str(self.employee.id), month='2026-11-01', include_site='true')

        self.assertEqual({c['id'] for c in cards}, {str(self.old_card.id), str(self.new_card.id)})
        site_names = {c['id']: c['site']['site_name'] for c in cards}
        self.assertEqual(site_names[str(self.old_card.id)], self.old_site.site_name)
        self.assertEqual(site_names[str(self.new_card.id)], self.new_site.site_name)

    def test_site_listing_misses_the_card_left_at_the_old_site(self):
        """Why the pane cannot list by the report's site."""
        cards = self._get(site_id=str(self.new_site.id), month='2026-11-01')

        self.assertEqual({c['id'] for c in cards}, {str(self.new_card.id)})

    def test_another_business_cannot_read_the_cards(self):
        suffix = uuid.uuid4().hex[:8]
        outsider_business = Business(name=f'Outsider {suffix}', code=f'outsider-{suffix}', is_active=True)
        db.session.add(outsider_business)
        db.session.flush()
        outsider = User(
            full_name='Outsider', email=f'outsider_{suffix}@example.com',
            role='ADMIN', business_id=outsider_business.id, is_active=True,
        )
        db.session.add(outsider)
        db.session.commit()
        try:
            resp = self.client.get(
                '/api/work_cards',
                query_string={'employee_id': str(self.employee.id), 'month': '2026-11-01', 'include_site': 'true'},
                headers={'Authorization': f'Bearer {encode_auth_token(str(outsider.id))}'},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json()['data'], [])
        finally:
            BusinessRepository().hard_delete(outsider_business.id)


if __name__ == '__main__':
    unittest.main()
