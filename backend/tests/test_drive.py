"""Drive: browsing work cards, live reports and files by site and
by employee; who may reach it."""
import os
import unittest
import uuid
import zipfile
from datetime import date
from io import BytesIO
from unittest.mock import patch

from dotenv import load_dotenv
from openpyxl import load_workbook

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.business import Business
from backend.app.models.sites import Employee, Site
from backend.app.models.users import User
from backend.app.models.drive import DriveFile
from backend.app.models.work_cards import WorkCard, WorkCardDayEntry, WorkCardFile
from backend.app.repositories.business_repository import BusinessRepository

PNG = b'\x89PNG\r\n\x1a\nfake-image-bytes'
FEB, MAR = date(2026, 2, 1), date(2026, 3, 1)


def _sheet_values(xlsx_bytes):
    """Every cell of a generated report, for comparing two downloads (their raw
    bytes differ by the build timestamp the workbook carries)."""
    sheet = load_workbook(BytesIO(xlsx_bytes)).active
    return [[cell.value for cell in row] for row in sheet.iter_rows()]


class DriveTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'DRIVE_ENABLED': 'true'})
        self.env.start()
        self.app = create_app()
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()

        suffix = uuid.uuid4().hex[:8]
        self.business = Business(name=f'Drive {suffix}', code=f'drive-{suffix}', is_active=True)
        self.other_business = Business(name=f'Drive Other {suffix}', code=f'drive-other-{suffix}', is_active=True)
        db.session.add_all([self.business, self.other_business])
        db.session.flush()

        def user(role, name):
            return User(business_id=self.business.id, full_name=name, role=role, password_hash='n/a',
                        email=f'{name.lower().replace(" ", "-")}-{suffix}@example.com', is_active=True)

        self.admin = user('ADMIN', 'Drive Admin')
        self.accountant = user('ACCOUNTANT', 'Drive Accountant')
        self.field_manager = user('FIELD_MANAGER', 'Drive Field')
        self.operator = user('OPERATOR_MANAGER', 'Drive Operator')
        self.app_manager = user('APPLICATION_MANAGER', 'Drive App Manager')
        self.site = Site(business_id=self.business.id, site_name=f'North {suffix}', is_active=True, hourly_tariff=50)
        self.site_b = Site(business_id=self.business.id, site_name=f'South {suffix}', is_active=True)
        self.empty_site = Site(business_id=self.business.id, site_name=f'Empty {suffix}', is_active=True)
        self.old_site = Site(business_id=self.business.id, site_name=f'Closed {suffix}', is_active=False)
        self.foreign_site = Site(business_id=self.other_business.id, site_name=f'Foreign {suffix}', is_active=True)
        db.session.add_all([self.admin, self.accountant, self.field_manager, self.operator, self.app_manager, self.site, self.site_b,
                            self.empty_site, self.old_site, self.foreign_site])
        db.session.flush()
        self.site.field_manager_id = self.field_manager.id  # the field manager runs North only

        self.alice = Employee(business_id=self.business.id, site_id=self.site.id, full_name='Alice Cohen',
                              passport_id=f'A{suffix}', is_active=True)
        self.bob = Employee(business_id=self.business.id, site_id=self.site.id, full_name='Bob Levi',
                            passport_id=f'B{suffix}', is_active=True)
        self.carol = Employee(business_id=self.business.id, site_id=self.site.id, full_name='Carol NoCards',
                              passport_id=f'C{suffix}', is_active=True)
        db.session.add_all([self.alice, self.bob, self.carol])
        db.session.flush()

        def card(site, employee, month, status='APPROVED', with_file=True, name='card.png'):
            item = WorkCard(business_id=self.business.id, site_id=site.id if site else None,
                            employee_id=employee.id if employee else None, processing_month=month,
                            source='ADMIN_SINGLE', review_status=status, original_filename=name)
            db.session.add(item)
            db.session.flush()
            if with_file:
                db.session.add(WorkCardFile(work_card_id=item.id, content_type='image/png', file_name=name,
                                            file_size_bytes=len(PNG), image_bytes=PNG))
            return item

        self.alice_feb = card(self.site, self.alice, FEB, name='alice-feb.png')
        self.alice_mar_b = card(self.site_b, self.alice, MAR, status='NEEDS_REVIEW', name='alice-mar.png')
        self.bob_feb = card(self.site, self.bob, FEB, name='bob-feb.png')
        self.rejected = card(self.site, self.bob, MAR, status='REJECTED')
        self.splitting = card(self.site, None, MAR, status='SPLITTING')
        self.manual = card(self.site, self.bob, MAR, with_file=False)  # no image: not in the drive
        self.unassigned = card(self.site, None, FEB, status='NEEDS_ASSIGNMENT', name='who.png')
        self.closed_card = card(self.old_site, self.bob, FEB)
        db.session.add(WorkCardDayEntry(work_card_id=self.alice_feb.id, day_of_month=2, total_hours=8,
                                        source='EXTRACTED', is_valid=True))
        db.session.commit()

        self.business_id = self.business.id
        self.other_business_id = self.other_business.id
        self.headers = {
            'admin': {'Authorization': f'Bearer {encode_auth_token(self.admin.id)}'},
            'accountant': {'Authorization': f'Bearer {encode_auth_token(self.accountant.id)}'},
            'field': {'Authorization': f'Bearer {encode_auth_token(self.field_manager.id)}'},
            'operator': {'Authorization': f'Bearer {encode_auth_token(self.operator.id)}'},
            'app_manager': {'Authorization': f'Bearer {encode_auth_token(self.app_manager.id)}'},
        }

    def tearDown(self):
        db.session.rollback()
        try:
            BusinessRepository().hard_delete(self.business_id)
            BusinessRepository().hard_delete(self.other_business_id)
        finally:
            self.ctx.pop()
            self.env.stop()

    def _get(self, path, who='accountant', **params):
        return self.client.get(f'/api/drive{path}', headers=self.headers[who], query_string=params)

    def _data(self, path, who='accountant', **params):
        response = self._get(path, who, **params)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()['data']

    def _upload(self, who='accountant', name='hours.xlsx', data=b'xlsx-bytes', site=None, month='2026-02'):
        return self.client.post(
            f'/api/drive/sites/{(site or self.site).id}/months/{month}/files', headers=self.headers[who],
            data={'file': (BytesIO(data), name)}, content_type='multipart/form-data',
        )

    # --- access ---

    def test_accountant_reaches_only_the_drive_and_auth(self):
        self.assertEqual(self.client.get('/api/auth/me', headers=self.headers['accountant']).status_code, 200)
        self.assertEqual(self.client.get('/api/sites', headers=self.headers['accountant']).status_code, 403)
        self.assertEqual(
            self.client.get(f'/api/work_cards/{self.alice_feb.id}/file', headers=self.headers['accountant']).status_code,
            403,
        )
        self.assertEqual(self._get('/sites').status_code, 200)

    def test_other_roles_are_kept_out(self):
        self.assertEqual(self._get('/sites', 'app_manager').status_code, 403)
        self.assertFalse(self._data('/status', 'app_manager')['can_view'])

    # --- operator manager: every site, reports included, view only ---

    def test_operator_manager_views_every_site_read_only(self):
        status = self._data('/status', 'operator')
        self.assertTrue(status['can_view'])
        self.assertFalse(status['can_edit'])
        self.assertTrue(self._data('/status', 'admin')['can_edit'])
        names = {s['name'] for s in self._data('/sites', 'operator')}
        self.assertIn(self.site.site_name, names)
        self.assertIn(self.site_b.site_name, names)
        self.assertEqual(self._get(f'/cards/{self.alice_mar_b.id}/file', 'operator').data, PNG)

        admin_file = self._upload('admin').get_json()['data'][0]
        folder = self._data(f'/sites/{self.site.id}/months/2026-02', 'operator')
        self.assertFalse(folder['files'][0]['can_delete'])
        self.assertEqual(self._get(f"/files/{admin_file['id']}/download", 'operator').data, b'xlsx-bytes')

        self.assertEqual(self._upload('operator').status_code, 403)
        self.assertEqual(
            self.client.delete(f"/api/drive/files/{admin_file['id']}", headers=self.headers['operator']).status_code, 403,
        )
        self.assertEqual(DriveFile.query.filter_by(business_id=self.business_id).count(), 1)

    def test_operator_manager_reads_the_same_reports_as_an_admin(self):
        # Reading a report is allowed on the reports screen, so the drive shows
        # the same ones — byte for byte, since both build the live export.
        self.assertTrue(self._data('/status', 'operator')['can_see_reports'])
        self.assertEqual(
            self._data(f'/sites/{self.site.id}/months/2026-02', 'operator')['reports'],
            self._data(f'/sites/{self.site.id}/months/2026-02', 'admin')['reports'],
        )
        for report_type in ('summary', 'salary'):
            path = f'/sites/{self.site.id}/months/2026-02/reports/{report_type}'
            as_operator = self._get(path, 'operator')
            self.assertEqual(as_operator.status_code, 200, report_type)
            # The files carry their build time, so compare what is in the sheet.
            self.assertEqual(_sheet_values(as_operator.data), _sheet_values(self._get(path, 'admin').data),
                             report_type)

        operator_zip = zipfile.ZipFile(BytesIO(self._get(f'/sites/{self.site.id}/months/2026-02/zip', 'operator').data))
        admin_zip = zipfile.ZipFile(BytesIO(self._get(f'/sites/{self.site.id}/months/2026-02/zip', 'admin').data))
        self.assertTrue(any('/reports/' in n for n in operator_zip.namelist()), operator_zip.namelist())
        self.assertEqual(operator_zip.namelist(), admin_zip.namelist())

    # --- field manager: own sites only, no reports ---

    def test_field_manager_sees_only_their_sites(self):
        status = self._data('/status', 'field')
        self.assertTrue(status['can_view'])
        self.assertFalse(status['can_see_reports'])
        self.assertEqual([s['name'] for s in self._data('/sites', 'field')], [self.site.site_name])
        self.assertEqual(self._get(f'/sites/{self.site_b.id}/months', 'field').status_code, 404)
        self.assertEqual(self._get(f'/sites/{self.site_b.id}/months/2026-03', 'field').status_code, 404)

    def test_field_manager_employees_are_limited_to_their_sites(self):
        names = [e['full_name'] for e in self._data('/employees', 'field')['employees']]
        self.assertEqual(names, ['Alice Cohen', 'Bob Levi', 'Carol NoCards'])
        # Alice's March card is at South: not visible to North's field manager.
        months = self._data(f'/employees/{self.alice.id}/months', 'field')['months']
        self.assertEqual([m['month'] for m in months], ['2026-02'])
        self.assertEqual(self._get(f'/employees/{self.alice.id}/months/2026-03/zip', 'field').status_code, 404)
        self.assertEqual(self._get(f'/cards/{self.alice_mar_b.id}/file', 'field').status_code, 404)
        self.assertEqual(self._get(f'/cards/{self.alice_feb.id}/file', 'field').data, PNG)

    def test_field_manager_does_not_get_reports(self):
        folder = self._data(f'/sites/{self.site.id}/months/2026-02', 'field')
        self.assertEqual(folder['reports'], [])
        self.assertEqual(len(folder['employees']), 3)
        self.assertEqual(self._get(f'/sites/{self.site.id}/months/2026-02/reports/summary', 'field').status_code, 403)
        names = zipfile.ZipFile(BytesIO(self._get(f'/sites/{self.site.id}/months/2026-02/zip', 'field').data)).namelist()
        self.assertFalse(any('/reports/' in n for n in names), names)
        self.assertTrue(any('/work_cards/' in n for n in names), names)

    def test_field_manager_files_follow_their_sites(self):
        self.assertEqual(self._upload('field').status_code, 201)
        self.assertEqual(self._upload('field', site=self.site_b).status_code, 404)
        south_file = self._upload('admin', site=self.site_b, month='2026-03').get_json()['data'][0]
        self.assertEqual(self._get(f"/files/{south_file['id']}/download", 'field').status_code, 404)

    def test_disabled_flag_hides_the_drive(self):
        with patch.dict(os.environ, {'DRIVE_ENABLED': 'false'}):
            self.assertEqual(self._get('/sites').status_code, 404)
            self.assertFalse(self._data('/status')['enabled'])

    def test_tenant_isolation(self):
        self.assertEqual(self._get(f'/sites/{self.foreign_site.id}/months').status_code, 404)

    # --- by site ---

    def test_sites_list_counts_and_skips_empty_closed_sites(self):
        sites = {s['name']: s for s in self._data('/sites')}
        north = sites[self.site.site_name]
        # alice-feb, bob-feb, unassigned (Feb); nothing visible in March for North.
        self.assertEqual(north['card_count'], 3)
        self.assertEqual(north['month_count'], 1)
        self.assertEqual(north['last_month'], '2026-02')
        self.assertIn(self.empty_site.site_name, sites)  # active sites are always listed
        self.assertEqual(sites[self.empty_site.site_name]['month_count'], 0)
        self.assertIn(self.old_site.site_name, sites)  # inactive, but has material
        self.assertNotIn(self.foreign_site.site_name, sites)

    def test_site_months_are_only_months_with_material(self):
        months = self._data(f'/sites/{self.site.id}/months')['months']
        self.assertEqual([m['month'] for m in months], ['2026-02'])
        self.assertEqual(months[0]['cards'], 3)
        # A file added to a month makes that month a folder too.
        self.assertEqual(self._upload(month='2026-04').status_code, 201)
        months = self._data(f'/sites/{self.site.id}/months')['months']
        self.assertEqual([m['month'] for m in months], ['2026-04', '2026-02'])
        self.assertEqual(months[0]['files'], 1)

    def test_site_month_folder(self):
        folder = self._data(f'/sites/{self.site.id}/months/2026-02')
        names = [(g['full_name'], [c['file_name'] for c in g['cards']]) for g in folder['employees']]
        self.assertEqual(names, [('Alice Cohen', ['alice-feb.png']), ('Bob Levi', ['bob-feb.png']), (None, ['who.png'])])
        self.assertEqual([r['type'] for r in folder['reports']], ['summary', 'salary'])

    def test_live_report_download(self):
        response = self._get(f'/sites/{self.site.id}/months/2026-02/reports/summary')
        self.assertEqual(response.status_code, 200)
        sheet = load_workbook(BytesIO(response.data)).worksheets[0]
        values = [cell.value for row in sheet.iter_rows() for cell in row]
        self.assertIn(8, values)  # Alice's day 2, read live
        entry = WorkCardDayEntry.query.filter_by(work_card_id=self.alice_feb.id, day_of_month=2).one()
        entry.total_hours = 6
        db.session.commit()
        sheet = load_workbook(BytesIO(self._get(f'/sites/{self.site.id}/months/2026-02/reports/summary').data)).worksheets[0]
        self.assertIn(6, [cell.value for row in sheet.iter_rows() for cell in row])

    def test_site_month_zip(self):
        self._upload()
        response = self._get(f'/sites/{self.site.id}/months/2026-02/zip')
        self.assertEqual(response.status_code, 200)
        names = zipfile.ZipFile(BytesIO(response.data)).namelist()
        self.assertTrue(any('/reports/' in n for n in names), names)
        self.assertEqual(len([n for n in names if '/work_cards/' in n]), 3, names)
        self.assertTrue(any(n.endswith('/files/hours.xlsx') for n in names), names)

    # --- by employee ---

    def test_employee_list_and_search(self):
        data = self._data('/employees')
        names = [e['full_name'] for e in data['employees']]
        self.assertEqual(names, ['Alice Cohen', 'Bob Levi', 'Carol NoCards'])  # active: listed without cards
        alice = data['employees'][0]
        self.assertEqual((alice['month_count'], alice['card_count'], alice['last_month']), (2, 2, '2026-03'))
        self.assertEqual([e['full_name'] for e in self._data('/employees', q='levi')['employees']], ['Bob Levi'])
        self.assertEqual(self._data('/employees', q=self.alice.passport_id)['total'], 1)

    def test_employee_months_span_sites(self):
        months = self._data(f'/employees/{self.alice.id}/months')['months']
        self.assertEqual([(m['month'], m['cards'], m['sites']) for m in months], [
            ('2026-03', 1, [self.site_b.site_name]),
            ('2026-02', 1, [self.site.site_name]),
        ])
        folder = self._data(f'/employees/{self.alice.id}/months/2026-03')
        self.assertEqual([(c['file_name'], c['site_name']) for c in folder['cards']], [('alice-mar.png', self.site_b.site_name)])

    def test_employee_hidden_cards_do_not_make_months(self):
        # Bob's March cards are rejected or have no image: March is not a folder.
        months = [m['month'] for m in self._data(f'/employees/{self.bob.id}/months')['months']]
        self.assertEqual(months, ['2026-02'])

    def test_employee_month_zip(self):
        response = self._get(f'/employees/{self.alice.id}/months/2026-02/zip')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(zipfile.ZipFile(BytesIO(response.data)).namelist()), 1)
        self.assertEqual(self._get(f'/employees/{self.carol.id}/months/2026-02/zip').status_code, 404)

    def test_card_file(self):
        response = self._get(f'/cards/{self.alice_feb.id}/file')
        self.assertEqual(response.data, PNG)

    # --- files of an employee ---

    def _upload_employee(self, who='accountant', employee=None, month='2026-05', name='id.pdf', **form):
        return self.client.post(
            f'/api/drive/employees/{(employee or self.carol).id}/months/{month}/files', headers=self.headers[who],
            data={'file': (BytesIO(b'doc'), name), **form}, content_type='multipart/form-data',
        )

    def test_employee_file_shows_in_both_views(self):
        response = self._upload_employee()
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        item = response.get_json()['data'][0]
        self.assertEqual((item['site_name'], item['kind']), (self.site.site_name, 'DOCUMENT'))  # her current site
        self.assertEqual(self._data(f'/employees/{self.carol.id}/months')['months'],
                         [{'month': '2026-05', 'cards': 0, 'files': 1, 'sites': [self.site.site_name]}])
        carol = self._data('/employees', q='carol')['employees'][0]
        self.assertEqual((carol['month_count'], carol['card_count'], carol['file_count'], carol['last_month']),
                         (1, 0, 1, '2026-05'))
        # In the site's month she has a folder of her own; the site's files stay apart.
        self._upload(month='2026-05')
        folder = self._data(f'/sites/{self.site.id}/months/2026-05')
        self.assertEqual([(g['full_name'], len(g['cards']), len(g['files'])) for g in folder['employees']],
                         [('Carol NoCards', 0, 1)])
        self.assertEqual([f['file_name'] for f in folder['files']], ['hours.xlsx'])
        self.assertIn({'month': '2026-05', 'cards': 0, 'employees': 1, 'files': 2},
                      self._data(f'/sites/{self.site.id}/months')['months'])
        # And in both ZIPs.
        names = zipfile.ZipFile(BytesIO(self._get(f'/sites/{self.site.id}/months/2026-05/zip').data)).namelist()
        self.assertTrue(any('/files/Carol' in n and n.endswith('/id.pdf') for n in names), names)
        names = zipfile.ZipFile(BytesIO(self._get(f'/employees/{self.carol.id}/months/2026-05/zip').data)).namelist()
        self.assertEqual([n.split('/', 1)[1] for n in names], ['files/id.pdf'])

    def test_card_and_file_of_one_employee_count_once(self):
        self._upload_employee(employee=self.alice, month='2026-02')
        north = self._data(f'/sites/{self.site.id}/months')['months'][0]
        self.assertEqual((north['cards'], north['employees'], north['files']), (3, 2, 1))
        alice = self._data('/employees', q='alice')['employees'][0]
        self.assertEqual((alice['month_count'], alice['card_count'], alice['file_count']), (2, 2, 1))

    def test_stored_work_card_never_becomes_a_work_card(self):
        before = WorkCard.query.filter_by(business_id=self.business_id).count()
        item = self._upload_employee(name='card.png', kind='WORK_CARD', site_id=str(self.site_b.id)).get_json()['data'][0]
        self.assertEqual((item['kind'], item['site_name']), ('WORK_CARD', self.site_b.site_name))
        self.assertEqual(WorkCard.query.filter_by(business_id=self.business_id).count(), before)
        self.assertEqual(self._upload_employee(kind='OTHER').status_code, 400)

    def test_employee_file_needs_a_site_in_reach(self):
        self.assertEqual(self._upload_employee(site_id=str(self.foreign_site.id)).status_code, 404)
        self.assertEqual(self._upload_employee(site_id='nope').status_code, 404)
        self.assertEqual(self._upload_employee('operator').status_code, 403)
        self.carol.site_id = None
        db.session.commit()
        self.assertEqual(self._upload_employee().status_code, 400)

    def test_field_manager_employee_files_follow_their_sites(self):
        self.assertEqual(self._upload_employee('field').status_code, 201)
        self.assertEqual(self._upload_employee('field', site_id=str(self.site_b.id)).status_code, 404)
        self.assertEqual(self._upload_employee('admin', site_id=str(self.site_b.id)).status_code, 201)
        self.assertEqual(len(self._data(f'/employees/{self.carol.id}/months/2026-05', 'field')['files']), 1)
        self.assertEqual(len(self._data(f'/employees/{self.carol.id}/months/2026-05')['files']), 2)
        # After she moves to South her file at North is still theirs to see.
        self.carol.site_id = self.site_b.id
        db.session.commit()
        self.assertEqual(self._data('/employees', 'field', q='carol')['total'], 1)
        self.assertIsNone(self._data(f'/employees/{self.carol.id}/months', 'field')['employee']['site_id'])
        # Someone who was never at North is out of reach.
        dan = Employee(business_id=self.business_id, site_id=self.site_b.id, full_name='Dan South', is_active=True)
        db.session.add(dan)
        db.session.commit()
        self.assertEqual(self._get(f'/employees/{dan.id}/months', 'field').status_code, 404)
        self.assertEqual(self._upload_employee('field', employee=dan, site_id=str(self.site.id)).status_code, 404)

    def test_inactive_employees_are_listed_only_with_material(self):
        self.carol.is_active = False
        db.session.commit()
        self.assertEqual(self._data('/employees', q='carol')['total'], 0)
        self._upload_employee()
        self.assertEqual(self._data('/employees', q='carol')['total'], 1)

    # --- files ---

    def test_files_upload_download_delete(self):
        response = self._upload()
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        files = response.get_json()['data']
        self.assertTrue(files[0]['can_delete'])
        self.assertEqual(self._get(f"/files/{files[0]['id']}/download", 'admin').data, b'xlsx-bytes')
        # The accountant cannot delete the admin's file; the admin can delete anyone's.
        admin_file = self._upload('admin', name='admin.pdf').get_json()['data'][-1]
        self.assertEqual(
            self.client.delete(f"/api/drive/files/{admin_file['id']}", headers=self.headers['accountant']).status_code, 403,
        )
        self.assertEqual(
            self.client.delete(f"/api/drive/files/{files[0]['id']}", headers=self.headers['admin']).status_code, 200,
        )
        self.assertEqual(DriveFile.query.filter_by(business_id=self.business_id).count(), 1)

    def test_a_file_opens_a_month_that_had_nothing(self):
        # No work card is needed: any month of an active site can be opened, and
        # it is listed for as long as it holds a file.
        folder = self._data(f'/sites/{self.empty_site.id}/months/2026-05')
        self.assertEqual((folder['employees'], folder['files']), ([], []))
        self.assertEqual(self._data(f'/sites/{self.empty_site.id}/months')['months'], [])
        uploaded = self._upload('admin', site=self.empty_site, month='2026-05')
        self.assertEqual(uploaded.status_code, 201)
        self.assertEqual(
            self._data(f'/sites/{self.empty_site.id}/months')['months'],
            [{'month': '2026-05', 'cards': 0, 'employees': 0, 'files': 1}],
        )
        file_id = uploaded.get_json()['data'][0]['id']
        self.client.delete(f'/api/drive/files/{file_id}', headers=self.headers['admin'])
        self.assertEqual(self._data(f'/sites/{self.empty_site.id}/months')['months'], [])

    def test_file_checks(self):
        self.assertEqual(self._upload(name='run.exe').status_code, 400)
        self.assertEqual(self._upload(data=b'').status_code, 400)
        self.assertEqual(self._upload(site=self.foreign_site).status_code, 404)


if __name__ == '__main__':
    unittest.main()
