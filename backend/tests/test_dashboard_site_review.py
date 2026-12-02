"""The dashboard's sites review table: each active employee counts once for the
month, at the site of the card the reports read for them (or their home site
while they have no card), and a site with cards but no employees still shows."""
import unittest
import uuid
from datetime import date, datetime, timezone

from dotenv import load_dotenv

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.business import Business
from backend.app.models.sites import Employee, Site
from backend.app.models.users import User
from backend.app.models.work_cards import WorkCard
from backend.app.repositories.business_repository import BusinessRepository

MONTH = date(2026, 11, 1)


class DashboardSiteReviewTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()

        suffix = uuid.uuid4().hex[:8]
        business = Business(name=f'Dashboard {suffix}', code=f'dashboard-{suffix}', is_active=True)
        db.session.add(business)
        db.session.flush()
        self.business_id = business.id
        admin = User(business_id=business.id, full_name='Admin', email=f'dash-{suffix}@example.com',
                     role='ADMIN', password_hash='n/a', is_active=True)
        db.session.add(admin)

        def site(name, active=True):
            s = Site(business_id=business.id, site_name=name, is_active=active)
            db.session.add(s)
            db.session.flush()
            return s

        self.old = site('Old Site')            # where the moved employee's card is filed
        self.none = site('No Site')            # where the import moved them
        self.visited = site('Visited Site')    # no employees, cards of people homed elsewhere
        self.inbox = site('Inbox Site')        # no employees, one card waiting for assignment
        self.former = site('Former Site')      # only an outranked card, all done
        self.empty = site('Empty Site')        # nothing at all this month
        self.closed = site('Closed Site', active=False)

        def employee(name, home, active=True):
            e = Employee(business_id=business.id, site_id=home.id, full_name=name,
                         passport_id=f'{name[:1]}{suffix}', is_active=active)
            db.session.add(e)
            db.session.flush()
            return e

        def card(employee_, site_, status, created_day=10):
            db.session.add(WorkCard(
                business_id=business.id, site_id=site_.id, employee_id=employee_.id if employee_ else None,
                processing_month=MONTH, source='WHATSAPP', review_status=status,
                created_at=datetime(2026, 11, created_day, tzinfo=timezone.utc),
            ))

        stayed = employee('Stayer', self.old)
        moved = employee('Mover', self.none)                 # card left at the old site
        waiting = employee('Waiter', self.none)              # no card yet
        visitor = employee('Visitor', self.none)             # card filed at the visited site
        two_cards = employee('Twocards', self.old)           # pending here, approved at the visited site
        employee('Gone', self.old, active=False)

        card(stayed, self.old, 'APPROVED')
        card(moved, self.old, 'APPROVED')
        card(visitor, self.visited, 'NEEDS_REVIEW')
        card(two_cards, self.old, 'NEEDS_REVIEW', created_day=20)
        card(two_cards, self.visited, 'APPROVED', created_day=5)
        card(two_cards, self.former, 'APPROVED', created_day=1)   # older approved card: outranked
        card(None, self.inbox, 'NEEDS_ASSIGNMENT')
        db.session.commit()
        self.headers = {'Authorization': f'Bearer {encode_auth_token(admin.id)}'}

    def tearDown(self):
        db.session.rollback()
        try:
            BusinessRepository().hard_delete(self.business_id)
        finally:
            self.ctx.pop()

    def _table(self):
        response = self.client.get('/api/dashboard/summary?month=2026-11&bust_cache=1', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return {row['site_name']: row for row in response.get_json()['data']['sites_review_table']}

    def _people(self, row):
        return (row['active_employee_count'], row['employees_with_cards'], row['approved'], row['missing_work_cards'])

    def test_people_count_at_the_site_of_their_card(self):
        table = self._table()

        # Stayer and Mover (both approved here); Twocards counts where the reports read them.
        self.assertEqual(self._people(table['Old Site']), (2, 2, 2, 0))
        self.assertEqual(table['Old Site']['needs_review'], 1)   # Twocards' pending card is still work here

        # Only Waiter, who has no card yet, is left at the site the import moved people to.
        self.assertEqual(self._people(table['No Site']), (1, 0, 0, 1))

        # A site whose cards belong to people homed elsewhere shows up.
        self.assertEqual(self._people(table['Visited Site']), (2, 2, 1, 0))
        self.assertEqual(table['Visited Site']['needs_review'], 1)

        # Every active employee is counted exactly once.
        self.assertEqual(sum(row['active_employee_count'] for row in table.values()), 5)

    def test_site_without_employees_shows_only_while_its_cards_need_work(self):
        table = self._table()
        self.assertEqual(self._people(table['Inbox Site']), (0, 0, 0, 0))
        self.assertEqual(table['Inbox Site']['needs_assignment'], 1)
        # An outranked, already approved card leaves nothing to do there.
        self.assertNotIn('Former Site', table)
        self.assertNotIn('Empty Site', table)
        self.assertNotIn('Closed Site', table)


if __name__ == '__main__':
    unittest.main()
