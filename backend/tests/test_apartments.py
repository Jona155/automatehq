import os
import unittest
import uuid
from datetime import timedelta
from unittest.mock import patch

from dotenv import load_dotenv

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.apartments import Apartment, ApartmentResident
from backend.app.models.business import Business
from backend.app.models.sites import Employee, Site
from backend.app.models.users import User
from backend.app.repositories.business_repository import BusinessRepository
from backend.app.services.apartments_service import today


class ApartmentsApiTests(unittest.TestCase):
    def setUp(self):
        flag = patch.dict(os.environ, {'APARTMENTS_ENABLED': 'true'})
        flag.start()
        self.addCleanup(flag.stop)
        self.client = create_app().test_client()
        self.ctx = self.client.application.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        self.business_ids = []
        self.addCleanup(self._wipe)

        self.business = self._business()
        self.other = self._business()
        self.admin = self._user(self.business, 'ADMIN')
        self.operator = self._user(self.business, 'OPERATOR_MANAGER')
        self.field_manager = self._user(self.business, 'FIELD_MANAGER')
        self.other_admin = self._user(self.other, 'ADMIN')
        self.site = self._add(Site(business_id=self.business, site_name='Alpha'))
        self.foreign_site = self._add(Site(business_id=self.other, site_name='Foreign'))
        self.dana = self._employee('Dana')
        self.noam = self._employee('Noam')
        self.today = today()

    def _wipe(self):
        db.session.rollback()
        for business_id in self.business_ids:
            BusinessRepository().hard_delete(business_id)

    def _add(self, row):
        db.session.add(row)
        db.session.commit()
        return row.id

    def _business(self):
        code = f'apt-{uuid.uuid4().hex[:8]}'
        business_id = self._add(Business(name=code, code=code))
        self.business_ids.append(business_id)
        return business_id

    def _user(self, business_id, role):
        user_id = self._add(User(business_id=business_id, full_name=role, role=role, password_hash='x',
                                 email=f'{uuid.uuid4().hex}@example.com'))
        return {'Authorization': f'Bearer {encode_auth_token(str(user_id))}'}

    def _employee(self, name, business_id=None, **extra):
        return self._add(Employee(business_id=business_id or self.business, full_name=name,
                                  passport_id=uuid.uuid4().hex, **extra))

    def call(self, method, path='', body=None, headers=None, status=200):
        response = self.client.open(f'/api/apartments{path}', method=method, json=body,
                                    headers=headers or self.admin)
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json().get('data')

    def create(self, name='Herzl 12', **extra):
        return self.call('POST', body={'name': name, **extra}, status=201)

    def move_in(self, apartment, employees, days_ago=0, status=200, **extra):
        return self.call('POST', f"/{apartment['id']}/residents", {
            'employee_ids': [str(e) for e in employees],
            'move_in_date': (self.today - timedelta(days=days_ago)).isoformat(), **extra,
        }, status=status)

    def test_create_and_update(self):
        created = self.create(address=' Herzl 12, Haifa ', landlord_name='Avi', landlord_phone='050-1234567',
                              monthly_rent=5400.5, capacity=6, site_ids=[str(self.site)])
        self.assertEqual(created['address'], 'Herzl 12, Haifa')
        self.assertEqual(created['monthly_rent'], 5400.5)
        self.assertEqual([s['site_name'] for s in created['sites']], ['Alpha'])

        updated = self.call('PUT', f"/{created['id']}", {'capacity': None, 'status': 'MAINTENANCE'})
        self.assertIsNone(updated['capacity'])
        self.assertEqual(updated['status'], 'MAINTENANCE')
        self.assertEqual(updated['address'], 'Herzl 12, Haifa')
        self.assertEqual(len(updated['sites']), 1)
        self.assertEqual(self.call('PUT', f"/{created['id']}", {'site_ids': []})['sites'], [])

    def test_rejects_bad_input(self):
        for bad in ({'name': '  '}, {'capacity': 0}, {'capacity': 2.5}, {'capacity': True}, {'monthly_rent': -1},
                    {'monthly_rent': 'abc'}, {'monthly_rent': 'NaN'}, {'status': 'X'}, {'site_ids': ['nope']},
                    {'site_ids': [str(self.foreign_site)]}, {'address': 5}):
            with self.subTest(bad):
                self.call('POST', body={'name': 'A', **bad}, status=400)
        self.assertEqual(self.call('GET'), [])

    def test_name_is_unique_per_business(self):
        self.create('Dira A')
        second = self.create('Dira B')
        self.call('POST', body={'name': 'dira a'}, status=409)
        self.call('PUT', f"/{second['id']}", {'name': 'DIRA A'}, status=409)
        self.call('POST', body={'name': 'Dira A'}, headers=self.other_admin, status=201)

    def test_moving_between_apartments_needs_confirmation_and_keeps_history(self):
        first, second = self.create('A'), self.create('B')
        self.move_in(first, [self.dana, self.noam], days_ago=10)

        conflict = self.move_in(second, [self.dana], days_ago=3, status=409)['conflicts']
        self.assertEqual([(c['full_name'], c['apartment_name']) for c in conflict], [('Dana', 'A')])

        moved = self.move_in(second, [self.dana], days_ago=3, confirm_move=True)
        self.assertEqual([r['full_name'] for r in moved['residents']], ['Dana'])
        left = self.call('GET', f"/{first['id']}")
        self.assertEqual([r['full_name'] for r in left['residents']], ['Noam'])
        self.assertEqual(left['past_residents'][0]['move_out_date'], moved['residents'][0]['move_in_date'])

    def test_moving_in_twice_changes_nothing(self):
        apartment = self.create()
        self.move_in(apartment, [self.dana], days_ago=5)
        again = self.move_in(apartment, [self.dana, self.noam])
        self.assertEqual(len(again['residents']), 2)
        self.assertEqual(again['past_residents'], [])
        self.assertEqual(again['residents'][0]['move_in_date'], (self.today - timedelta(days=5)).isoformat())

    def test_dates_must_make_sense(self):
        first, second = self.create('A'), self.create('B')
        self.move_in(first, [self.dana], days_ago=-1, status=400)
        stay = self.move_in(first, [self.dana], days_ago=5)['residents'][0]
        out = f"/{first['id']}/residents/{stay['id']}/move-out"
        self.call('POST', out, {'move_out_date': (self.today - timedelta(days=6)).isoformat()}, status=400)
        self.call('POST', out, {'move_out_date': 'x'}, status=400)
        self.move_in(second, [self.dana], days_ago=6, confirm_move=True, status=400)
        self.call('POST', out, {'move_out_date': (self.today - timedelta(days=2)).isoformat()})
        self.call('POST', out, {'move_out_date': self.today.isoformat()}, status=409)
        # A new stay cannot overlap the finished one.
        self.move_in(second, [self.dana], days_ago=3, status=400)
        self.move_in(second, [self.dana], days_ago=2)

    def test_delete_a_stay_entered_by_mistake(self):
        apartment = self.create()
        stay = self.move_in(apartment, [self.dana])['residents'][0]
        after = self.call('DELETE', f"/{apartment['id']}/residents/{stay['id']}")
        self.assertEqual((after['residents'], after['past_residents']), ([], []))

    def test_closing_needs_an_empty_apartment(self):
        apartment = self.create()
        stay = self.move_in(apartment, [self.dana])['residents'][0]
        self.call('PUT', f"/{apartment['id']}", {'status': 'CLOSED'}, status=409)
        self.call('POST', f"/{apartment['id']}/residents/{stay['id']}/move-out",
                  {'move_out_date': self.today.isoformat()})
        self.call('PUT', f"/{apartment['id']}", {'status': 'CLOSED'})
        self.move_in(apartment, [self.noam], status=409)

    def test_only_active_employees_of_the_business(self):
        apartment = self.create()
        self.move_in(apartment, [self._employee('Gone', is_active=False)], status=400)
        self.move_in(apartment, [self._employee('Stranger', business_id=self.other)], status=400)
        self.move_in(apartment, [], status=400)
        self.assertEqual(ApartmentResident.query.filter_by(business_id=self.business).count(), 0)

    def test_deactivated_resident_stays_listed(self):
        apartment = self.create()
        self.move_in(apartment, [self.dana])
        db.session.get(Employee, self.dana).is_active = False
        db.session.commit()
        self.assertFalse(self.call('GET')[0]['residents'][0]['employee_is_active'])

    def test_roles_and_tenants(self):
        apartment = self.create()
        path = f"/{apartment['id']}"
        self.assertEqual(len(self.call('GET', headers=self.operator)), 1)
        self.call('PUT', path, {'name': 'X'}, headers=self.operator, status=403)
        self.call('POST', f'{path}/residents', {}, headers=self.operator, status=403)
        self.call('GET', headers=self.field_manager, status=403)
        self.assertEqual(self.call('GET', '/status', headers=self.operator),
                         {'enabled': True, 'can_view': True, 'can_edit': False})
        self.assertEqual(self.call('GET', headers=self.other_admin), [])
        self.call('GET', path, headers=self.other_admin, status=404)
        self.call('PUT', path, {'name': 'X'}, headers=self.other_admin, status=404)

    def test_off_by_default(self):
        with patch.dict(os.environ):
            del os.environ['APARTMENTS_ENABLED']
            self.call('GET', status=404)
            self.assertFalse(self.call('GET', '/status')['can_view'])

    def test_hard_delete_takes_apartments_along(self):
        business = self._business()
        headers = self._user(business, 'ADMIN')
        site = self._add(Site(business_id=business, site_name='S'))
        apartment = self.call('POST', body={'name': 'A', 'site_ids': [str(site)]}, headers=headers, status=201)
        self.call('POST', f"/{apartment['id']}/residents", headers=headers, body={
            'employee_ids': [str(self._employee('E', business_id=business))],
            'move_in_date': self.today.isoformat()})
        self.assertTrue(BusinessRepository().hard_delete(business))
        self.assertEqual(Apartment.query.filter_by(business_id=business).count(), 0)


if __name__ == '__main__':
    unittest.main()
