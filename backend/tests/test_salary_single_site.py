"""The Salary report lists every employee once, at one site, with the whole
month — while the Summary report keeps splitting days between sites.

Scenario (February 2026, 28 days):

  Dana  home B          card at B: days 1-3 at A, days 4-5 at B
  Eli   home "ללא אתר"  card at A: day 2 at A, day 10 at B, day 12 at "ללא אתר"
  Fay   home "ללא אתר"  card at "ללא אתר": day 3
  Gil   home "ללא אתר"  no card
  Hen   home A          no card
  Ido   home C (inactive site)  card at A: days 6-7
  Kim   home "ללא אתר"  card at A: day 5 at B, sick on day 20 at A, stray day 30 at B
  Lea   home "ללא אתר"  card at B (not approved): days 8-9
"""
import os
import unittest
import uuid
from datetime import date
from io import BytesIO
from unittest.mock import patch

from dotenv import load_dotenv
from openpyxl import load_workbook

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.business import Business
from backend.app.models.report_adjustments import ReportAdjustment, ReportNote, ReportRevision
from backend.app.models.sites import WITHOUT_SITE_NAME, Employee, Site
from backend.app.models.users import User
from backend.app.models.work_cards import WorkCard, WorkCardDayEntry
from backend.app.repositories.business_repository import BusinessRepository
from backend.app.services import drive_service
from backend.app.services.sites import report_export as R

MONTH = '2026-02-01'
MONTH_DATE = date(2026, 2, 1)
SICK = R.STATUS_DAY_LABELS['SICK']


class SalarySingleSiteTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'REPORT_EDITOR_ENABLED': 'true'})
        self.env.start()
        self.app = create_app()
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()

        suffix = uuid.uuid4().hex[:8]
        self.suffix = suffix
        self.business = Business(name=f'Salary Single {suffix}', code=f'salary-single-{suffix}', is_active=True)
        db.session.add(self.business)
        db.session.flush()
        self.business_id = self.business.id
        self.admin = User(business_id=self.business_id, full_name='Salary Admin',
                          email=f'salary-admin-{suffix}@example.com', role='ADMIN',
                          password_hash='n/a', is_active=True)
        db.session.add(self.admin)

        def site(name, active=True):
            row = Site(business_id=self.business_id, site_name=name, is_active=active, hourly_tariff=50)
            db.session.add(row)
            return row

        self.a = site(f'A {suffix}')
        self.b = site(f'B {suffix}')
        self.c = site(f'C {suffix}', active=False)
        self.n = site(WITHOUT_SITE_NAME)
        db.session.flush()

        self.emp = {}
        self.passport = {}

        def employee(name, home):
            row = Employee(business_id=self.business_id, site_id=home.id, full_name=name,
                           passport_id=f'{name}{suffix}', is_active=True)
            db.session.add(row)
            db.session.flush()
            self.emp[name] = row
            self.passport[name] = row.passport_id
            return row

        def card(name, filed_at, days, status='APPROVED'):
            row = WorkCard(business_id=self.business_id, site_id=filed_at.id, employee_id=self.emp[name].id,
                           processing_month=MONTH_DATE, source='ADMIN_SINGLE', review_status=status)
            db.session.add(row)
            db.session.flush()
            for day, value, at in days:
                db.session.add(WorkCardDayEntry(
                    work_card_id=row.id, day_of_month=day, source='EXTRACTED', is_valid=True,
                    total_hours=value if not isinstance(value, str) else None,
                    day_status=value if isinstance(value, str) else None,
                    attributed_site_id=None if at is None or at.id == filed_at.id else at.id,
                ))
            return row

        for name, home in [('Dana', self.b), ('Eli', self.n), ('Fay', self.n), ('Gil', self.n),
                           ('Hen', self.a), ('Ido', self.c), ('Kim', self.n), ('Lea', self.n)]:
            employee(name, home)

        self.dana_card = card('Dana', self.b, [(1, 8, self.a), (2, 8, self.a), (3, 8, self.a), (4, 9, None), (5, 9, None)])
        card('Eli', self.a, [(2, 7, None), (10, 7, self.b), (12, 7, self.n)])
        card('Fay', self.n, [(3, 6, None)])
        card('Ido', self.a, [(6, 5, None), (7, 5, None)])
        card('Kim', self.a, [(5, 4, self.b), (20, 'SICK', None), (30, 4, self.b)])
        self.lea_card = card('Lea', self.b, [(8, 3, None), (9, 3, None)], status='NEEDS_REVIEW')
        db.session.commit()

        self.sites = {'A': self.a, 'B': self.b, 'C': self.c, 'N': self.n}
        self.site_ids = {key: row.id for key, row in self.sites.items()}
        self.headers = {'Authorization': f'Bearer {encode_auth_token(self.admin.id)}'}

    def tearDown(self):
        db.session.rollback()
        try:
            BusinessRepository().hard_delete(self.business_id)
        except Exception:
            db.session.rollback()
            raise
        finally:
            self.ctx.pop()
            self.env.stop()

    # --- helpers ---

    def _salary(self, keys='ABCN', **options):
        options = {'approved_only': False, 'include_inactive': True, **options}
        data = R.load_salary_matrix_for_sites(
            [self.site_ids[k] for k in keys], MONTH, business_id=self.business_id, **options)
        return {key: data[self.site_ids[key]] for key in keys}

    def _summary(self, keys='ABCN'):
        data = R.load_hours_matrix_for_sites(
            [self.site_ids[k] for k in keys], MONTH, approved_only=False, include_inactive=True,
            business_id=self.business_id)
        return {key: data[self.site_ids[key]] for key in keys}

    @staticmethod
    def _names(site_data):
        return [emp.full_name for emp in site_data['employees']]

    def _days(self, site_data, name):
        key = str(self.emp[name].id)
        days = dict(site_data['matrix'].get(key, {}))
        days.update(site_data['status_matrix'].get(key, {}))
        return days

    def _salary_rows(self, ws):
        """{passport: {day: value}} of a salary sheet (Saturdays left out)."""
        columns = R._extract_salary_day_columns_map(ws, MONTH_DATE)
        rows = {}
        for row in range(2, R._find_salary_instruction_row(ws)):
            passport = ws.cell(row=row, column=1).value
            if not passport:
                continue
            rows[passport] = {
                day: ws.cell(row=row, column=col).value
                for day, col in columns.items()
                if ws.cell(row=row, column=col).value not in (None, 'שבת')
            }
        return rows

    def _workbook(self, path):
        response = self.client.get(path, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.data[:300])
        return load_workbook(BytesIO(response.data))

    def _salary_export(self, key):
        return self._salary_rows(self._workbook(
            f'/api/sites/{self.site_ids[key]}/salary-template/export?processing_month={MONTH}&include_inactive=true'
        ).worksheets[0])

    def _summary_column(self, key, name):
        """{day: value} of the employee's column in the site's summary export, or None."""
        ws = self._workbook(f'/api/sites/{self.site_ids[key]}/summary/export?processing_month={MONTH}').worksheets[0]
        for col in range(2, ws.max_column + 1):
            if {ws.cell(row=1, column=col).value, ws.cell(row=2, column=col).value} & {name, self.passport[name]}:
                return {
                    day: ws.cell(row=day + 2, column=col).value
                    for day in range(1, 29) if ws.cell(row=day + 2, column=col).value is not None
                }
        return None

    def _report(self, key, report_type):
        response = self.client.get(
            f'/api/sites/{self.site_ids[key]}/reports/{report_type}?processing_month={MONTH}', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.data[:300])
        return response.get_json()['data']

    def _put(self, key, report_type, revision, cells=None, notes=None):
        return self.client.put(f'/api/sites/{self.site_ids[key]}/reports/{report_type}', headers=self.headers, json={
            'processing_month': MONTH, 'base_revision': revision, 'cells': cells or [], 'notes': notes or [],
        })

    def _entry(self, card, day):
        db.session.expire_all()
        return WorkCardDayEntry.query.filter_by(work_card_id=card.id, day_of_month=day).first()

    def _revision(self, key):
        db.session.expire_all()
        row = ReportRevision.query.filter_by(site_id=self.site_ids[key], processing_month=MONTH_DATE).first()
        return row.revision if row else 0

    # --- where each employee lands ---

    def test_every_employee_is_in_exactly_one_salary_report(self):
        salary = self._salary()
        self.assertEqual(self._names(salary['A']), ['Hen', 'Kim'])
        self.assertEqual(self._names(salary['B']), ['Dana', 'Eli', 'Lea'])
        self.assertEqual(self._names(salary['C']), ['Ido'])
        self.assertEqual(self._names(salary['N']), ['Fay', 'Gil'])
        listed = [name for data in salary.values() for name in self._names(data)]
        self.assertEqual(sorted(listed), sorted(self.emp))

    def test_row_carries_the_whole_month_from_every_site(self):
        salary = self._salary()
        self.assertEqual(self._days(salary['B'], 'Dana'), {1: 8.0, 2: 8.0, 3: 8.0, 4: 9.0, 5: 9.0})
        # Days at a real site and at "ללא אתר" alike.
        self.assertEqual(self._days(salary['B'], 'Eli'), {2: 7.0, 10: 7.0, 12: 7.0})
        self.assertEqual(self._days(salary['C'], 'Ido'), {6: 5.0, 7: 5.0})
        self.assertEqual(self._days(salary['A'], 'Hen'), {})

    def test_current_site_wins_over_where_the_days_were_worked(self):
        # Dana worked mostly at A, but she belongs to B.
        salary = self._salary()
        self.assertNotIn('Dana', self._names(salary['A']))
        self.assertIn('Dana', self._names(salary['B']))

    def test_without_site_employee_goes_to_the_latest_real_site(self):
        salary = self._salary()
        # Eli: day 12 is later but sits under "ללא אתר", so day 10 (B) decides.
        self.assertIn('Eli', self._names(salary['B']))
        # Kim: a status day counts (sick on the 20th at A beats hours on the 5th
        # at B); day 30 does not exist in February and is ignored.
        self.assertIn('Kim', self._names(salary['A']))
        self.assertEqual(self._days(salary['A'], 'Kim')[20], 'SICK')

    def test_without_site_employee_with_no_real_site_day_stays_there(self):
        salary = self._salary()
        self.assertEqual(self._names(salary['N']), ['Fay', 'Gil'])
        self.assertEqual(self._days(salary['N'], 'Fay'), {3: 6.0})
        self.assertEqual(self._days(salary['N'], 'Gil'), {})

    def test_asking_for_one_site_gives_the_same_rows_as_asking_for_all(self):
        everything = self._salary()
        for key in 'ABCN':
            alone = self._salary(key)[key]
            self.assertEqual(self._names(alone), self._names(everything[key]), key)
            self.assertEqual(alone['matrix'], everything[key]['matrix'], key)
            self.assertEqual(alone['status_matrix'], everything[key]['status_matrix'], key)

    def test_inactive_employee_follows_the_include_inactive_option(self):
        self.emp['Dana'].is_active = False
        db.session.commit()
        self.assertNotIn('Dana', self._names(self._salary('B', include_inactive=False)['B']))
        self.assertIn('Dana', self._names(self._salary('B', include_inactive=True)['B']))

    def test_inactive_employee_with_nothing_reported_is_left_out(self):
        # Gil has no card; Lea's only card is not approved.
        self.emp['Gil'].is_active = False
        self.emp['Lea'].is_active = False
        db.session.commit()
        self.assertNotIn('Gil', self._names(self._salary(include_inactive=True)['N']))
        self.assertIn('Lea', self._names(self._salary(include_inactive=True)['B']))
        approved = self._salary(approved_only=True, include_inactive=True)
        self.assertNotIn('Lea', self._names(approved['N']) + self._names(approved['B']))

    def test_inactive_employee_with_only_a_blank_card_is_left_out(self):
        self.emp['Hen'].is_active = False
        card = WorkCard(business_id=self.business_id, site_id=self.a.id, employee_id=self.emp['Hen'].id,
                        processing_month=MONTH_DATE, source='ADMIN_SINGLE', review_status='APPROVED')
        db.session.add(card)
        db.session.flush()
        db.session.add(WorkCardDayEntry(work_card_id=card.id, day_of_month=4, source='EXTRACTED', is_valid=True))
        db.session.commit()
        self.assertNotIn('Hen', self._names(self._salary(include_inactive=True)['A']))

    def test_approved_only_reads_approved_cards_only(self):
        salary = self._salary(approved_only=True)
        # Lea's only card is not approved: without it she has no real-site day.
        self.assertIn('Lea', self._names(salary['N']))
        self.assertEqual(self._days(salary['N'], 'Lea'), {})

    def test_other_business_without_site_is_not_mixed_in(self):
        other = Business(name=f'Other {self.suffix}', code=f'salary-other-{self.suffix}', is_active=True)
        db.session.add(other)
        db.session.flush()
        other_id = other.id
        try:
            other_n = Site(business_id=other_id, site_name=WITHOUT_SITE_NAME, is_active=True)
            db.session.add(other_n)
            db.session.flush()
            db.session.add(Employee(business_id=other_id, site_id=other_n.id, full_name='Stranger',
                                    passport_id=f'X{self.suffix}', is_active=True))
            db.session.commit()
            self.assertEqual(R.without_site_ids(self.business_id), {self.site_ids['N']})
            listed = [name for data in self._salary().values() for name in self._names(data)]
            self.assertNotIn('Stranger', listed)
        finally:
            db.session.rollback()
            BusinessRepository().hard_delete(other_id)

    # --- the Summary report is unchanged ---

    def test_summary_still_splits_days_between_sites(self):
        summary = self._summary()
        self.assertEqual(self._days(summary['A'], 'Dana'), {1: 8.0, 2: 8.0, 3: 8.0})
        self.assertEqual(self._days(summary['B'], 'Dana'), {4: 9.0, 5: 9.0})
        self.assertEqual(self._days(summary['A'], 'Eli'), {2: 7.0})
        self.assertEqual(self._days(summary['B'], 'Eli'), {10: 7.0})
        self.assertEqual(self._days(summary['N'], 'Eli'), {12: 7.0})
        # Days elsewhere are still marked on the Summary report.
        self.assertEqual(summary['B']['other_site_days'][str(self.emp['Dana'].id)], [1, 2, 3])
        self.assertEqual(summary['A']['other_site_days'][str(self.emp['Dana'].id)], [4, 5])

    def test_summary_export_still_splits_and_marks_other_site_days(self):
        at_a = self._summary_column('A', 'Dana')
        at_b = self._summary_column('B', 'Dana')
        self.assertEqual({d: at_a[d] for d in (1, 2, 3)}, {1: 8, 2: 8, 3: 8})
        self.assertEqual({d: at_a[d] for d in (4, 5)}, {4: R.OTHER_SITE_LABEL, 5: R.OTHER_SITE_LABEL})
        self.assertEqual({d: at_b[d] for d in (4, 5)}, {4: 9, 5: 9})
        self.assertEqual({d: at_b[d] for d in (1, 2, 3)}, {d: R.OTHER_SITE_LABEL for d in (1, 2, 3)})

    def test_summary_preview_is_the_same_with_and_without_the_salary_report(self):
        before = self._report('B', 'summary')
        self._report('B', 'salary')
        self.assertEqual(self._report('B', 'summary'), before)
        self.assertTrue(before['has_other_site_days'])
        self.assertEqual(
            [(d['day'], d['site_name']) for d in before['days_at_other_sites']
             if d['employee_id'] == str(self.emp['Dana'].id)],
            [(1, self.a.site_name), (2, self.a.site_name), (3, self.a.site_name)],
        )

    # --- downloads ---

    def test_single_site_salary_download(self):
        at_b = self._salary_export('B')
        self.assertEqual(sorted(at_b), sorted(self.passport[n] for n in ('Dana', 'Eli', 'Lea')))
        self.assertEqual(at_b[self.passport['Dana']], {1: 8, 2: 8, 3: 8, 4: 9, 5: 9})
        at_a = self._salary_export('A')
        self.assertEqual(sorted(at_a), sorted(self.passport[n] for n in ('Hen', 'Kim')))
        self.assertEqual(at_a[self.passport['Kim']], {5: 4, 20: SICK})

    def test_all_sites_salary_download_lists_each_employee_once(self):
        workbook = self._workbook(f'/api/sites/salary-template/export-batch?processing_month={MONTH}')
        sheets = {ws.title: self._salary_rows(ws) for ws in workbook.worksheets}
        seen = [passport for rows in sheets.values() for passport in rows]
        self.assertEqual(sorted(seen), sorted(self.passport.values()))
        self.assertEqual(sheets[self.b.site_name][self.passport['Dana']], {1: 8, 2: 8, 3: 8, 4: 9, 5: 9})
        # C is inactive, but it is the only sheet Ido's hours can appear in.
        self.assertEqual(sheets[self.c.site_name], {self.passport['Ido']: {6: 5, 7: 5}})

    def test_all_sites_download_still_skips_an_inactive_site_without_hours(self):
        idle = Site(business_id=self.business_id, site_name=f'Idle {self.suffix}', is_active=False)
        db.session.add(idle)
        db.session.flush()
        db.session.add(Employee(business_id=self.business_id, site_id=idle.id, full_name='Zed',
                                passport_id=f'Zed{self.suffix}', is_active=True))
        db.session.commit()
        workbook = self._workbook(f'/api/sites/salary-template/export-batch?processing_month={MONTH}')
        self.assertNotIn(idle.site_name, workbook.sheetnames)
        with_inactive = self._workbook(
            f'/api/sites/salary-template/export-batch?processing_month={MONTH}&include_inactive_sites=true')
        self.assertIn(idle.site_name, with_inactive.sheetnames)

    def test_drive_salary_report_matches_the_download(self):
        content, _ = drive_service.build_report(self.business_id, self.site_ids['B'], MONTH_DATE, 'salary')
        rows = self._salary_rows(load_workbook(BytesIO(content)).worksheets[0])
        self.assertEqual(rows, self._salary_export('B'))

    # --- the report editor ---

    def test_salary_preview_shows_the_whole_month_and_locks_nothing(self):
        payload = self._report('B', 'salary')
        self.assertEqual([e['full_name'] for e in payload['model']['employees']], ['Dana', 'Eli', 'Lea'])
        self.assertEqual(payload['days_at_other_sites'], [])
        self.assertFalse(payload['has_other_site_days'])
        dana = str(self.emp['Dana'].id)
        values = {
            cell['day']: cell['value'] for cell in payload['model']['cells']
            if cell.get('employee_id') == dana and cell.get('kind') == 'input' and cell['value'] not in (None, 'שבת')
        }
        self.assertEqual(values, {1: 8, 2: 8, 3: 8, 4: 9, 5: 9})

    def test_salary_edit_of_another_sites_day_keeps_it_at_that_site(self):
        dana = str(self.emp['Dana'].id)
        response = self._put('B', 'salary', 0, cells=[{'employee_id': dana, 'day': 1, 'value': 6}])
        self.assertEqual(response.status_code, 200, response.data[:300])
        entry = self._entry(self.dana_card, 1)
        self.assertEqual(float(entry.total_hours), 6.0)
        self.assertEqual(entry.attributed_site_id, self.site_ids['A'])
        self.assertEqual(entry.source, 'MANUAL')
        # Both reports show the new value, each where the day belongs.
        self.assertEqual(self._days(self._summary('A')['A'], 'Dana')[1], 6.0)
        self.assertNotIn(1, self._days(self._summary('B')['B'], 'Dana'))
        self.assertEqual(self._salary_export('B')[self.passport['Dana']][1], 6)
        # A's open editors are told their report changed.
        self.assertEqual(self._revision('B'), 1)
        self.assertEqual(self._revision('A'), 1)

    def test_salary_edit_of_an_empty_day_lands_at_the_report_site(self):
        dana = str(self.emp['Dana'].id)
        response = self._put('B', 'salary', 0, cells=[{'employee_id': dana, 'day': 9, 'value': 5}])
        self.assertEqual(response.status_code, 200, response.data[:300])
        self.assertIsNone(self._entry(self.dana_card, 9).attributed_site_id)  # the card's site: B
        self.assertEqual(self._days(self._summary('B')['B'], 'Dana')[9], 5.0)
        self.assertEqual(self._revision('A'), 0)

    def test_salary_note_on_another_sites_day(self):
        dana = str(self.emp['Dana'].id)
        response = self._put('B', 'salary', 0, notes=[{'employee_id': dana, 'day': 2, 'text': 'בדיקה'}])
        self.assertEqual(response.status_code, 200, response.data[:300])
        entry = self._entry(self.dana_card, 2)
        self.assertEqual(entry.comment, 'בדיקה')
        self.assertEqual(entry.attributed_site_id, self.site_ids['A'])
        self.assertEqual(float(entry.total_hours), 8.0)

    def test_summary_edit_of_another_sites_day_is_still_refused(self):
        dana = str(self.emp['Dana'].id)
        response = self._put('B', 'summary', 0, cells=[{'employee_id': dana, 'day': 1, 'value': 6}])
        self.assertEqual(response.status_code, 422)
        self.assertEqual(float(self._entry(self.dana_card, 1).total_hours), 8.0)
        response = self._put('B', 'summary', 0, notes=[{'employee_id': dana, 'day': 1, 'text': 'x'}])
        self.assertEqual(response.status_code, 422)
        self.assertIsNone(self._entry(self.dana_card, 1).comment)

    def test_salary_save_refuses_an_employee_of_another_salary_report(self):
        # Dana is in B's salary report only, although she has days at A.
        dana = str(self.emp['Dana'].id)
        response = self._put('A', 'salary', 0, cells=[{'employee_id': dana, 'day': 1, 'value': 6}])
        self.assertEqual(response.status_code, 422)
        self.assertEqual(float(self._entry(self.dana_card, 1).total_hours), 8.0)

    def test_approve_from_the_salary_report(self):
        response = self.client.post(
            f"/api/sites/{self.site_ids['B']}/reports/salary/approve-employee", headers=self.headers,
            json={'processing_month': MONTH, 'base_revision': 0, 'employee_id': str(self.emp['Lea'].id)})
        self.assertEqual(response.status_code, 200, response.data[:300])
        db.session.expire_all()
        self.assertEqual(db.session.get(WorkCard, self.lea_card.id).review_status, 'APPROVED')
        self.assertEqual(self._salary_export('B')[self.passport['Lea']], {8: 3, 9: 3})


    # --- edits saved by the first editor (legacy overlays) ---

    def _legacy(self, site_key, day, hours, base=None):
        db.session.add(ReportAdjustment(
            business_id=self.business_id, site_id=self.site_ids[site_key], employee_id=self.emp['Dana'].id,
            processing_month=MONTH_DATE, day_of_month=day, hours=hours,
            base_value={'hours': base, 'status': None}, updated_by_user_id=self.admin.id,
        ))
        db.session.commit()

    def test_legacy_edit_saved_at_another_site_follows_the_employee(self):
        # Saved at A (where Dana worked), on a day of A and on an empty day.
        self._legacy('A', 1, 6.5, base=8)
        self._legacy('A', 11, 4)
        dana = self.passport['Dana']
        self.assertEqual(self._summary_column('A', 'Dana')[1], 6.5)
        self.assertEqual(self._summary_column('A', 'Dana')[11], 4)
        salary = self._salary_export('B')[dana]
        self.assertEqual((salary[1], salary[11]), (6.5, 4))
        batch = self._workbook(f'/api/sites/salary-template/export-batch?processing_month={MONTH}')
        self.assertEqual(self._salary_rows(batch[self.b.site_name[:31]])[dana][1], 6.5)

    def test_legacy_edit_is_not_shown_on_a_day_of_another_site(self):
        # Saved at A for a day that counts toward B: A's summary shows it, but
        # the day's real value is B's, and that is what payroll gets.
        self._legacy('A', 4, 2)
        self.assertEqual(self._salary_export('B')[self.passport['Dana']][4], 9)

    def test_legacy_note_follows_the_employee(self):
        db.session.add(ReportNote(
            business_id=self.business_id, site_id=self.site_ids['A'], employee_id=self.emp['Dana'].id,
            processing_month=MONTH_DATE, day_of_month=1, report_type='salary', text='legacy note',
            updated_by_user_id=self.admin.id,
        ))
        db.session.commit()
        notes = {(n['employee_id'], n['day']): n['text'] for n in self._report('B', 'salary')['notes']}
        self.assertEqual(notes[(str(self.emp['Dana'].id), 1)], 'legacy note')

    def test_salary_edit_replaces_a_legacy_edit_saved_at_another_site(self):
        self._legacy('A', 11, 4)
        dana = str(self.emp['Dana'].id)
        response = self._put('B', 'salary', 0, cells=[{'employee_id': dana, 'day': 11, 'value': 7}])
        self.assertEqual(response.status_code, 200, response.data[:300])
        self.assertEqual(self._salary_export('B')[self.passport['Dana']][11], 7)
        self.assertEqual(ReportAdjustment.query.filter_by(employee_id=self.emp['Dana'].id).count(), 0)


if __name__ == '__main__':
    unittest.main()
