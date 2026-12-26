"""Check-ins: the Live hours page — cell states against the reports, alerts,
who may see what, and setting a day by hand."""
import os
import unittest
import uuid
from datetime import date, datetime, time
from unittest.mock import patch

from dotenv import load_dotenv

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.business import Business
from backend.app.models.checkins import (
    CheckinDayReport, CheckinEmployeeState, CheckinMessage, CheckinPrompt, CheckinSettings, CheckinSiteSettings,
)
from backend.app.models.sites import Employee, Site
from backend.app.models.users import User
from backend.app.models.work_cards import WorkCard, WorkCardDayEntry
from backend.app.repositories.business_repository import BusinessRepository
from backend.app.services.missing_cards_service import _LOCAL_TZ

MONTH = date(2026, 12, 1)
TODAY = datetime(2026, 12, 22, 20, 0, tzinfo=_LOCAL_TZ)


class LiveViewTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'CHECKINS_ENABLED': 'true'})
        self.env.start()
        self.now = patch('backend.app.services.checkins.scheduler.local_now', return_value=TODAY)
        self.now.start()
        self.app = create_app()
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()
        suffix = uuid.uuid4().hex[:8]
        self.business = Business(name=f'Live {suffix}', code=f'live-{suffix}', is_active=True)
        db.session.add(self.business)
        db.session.flush()

        def user(role):
            return User(business_id=self.business.id, full_name=role, role=role, password_hash='n/a',
                        email=f'{role.lower()}-{suffix}@example.com', is_active=True)

        self.admin, self.operator, self.field = user('ADMIN'), user('OPERATOR_MANAGER'), user('FIELD_MANAGER')
        self.north = Site(business_id=self.business.id, site_name=f'North {suffix}', is_active=True)
        self.south = Site(business_id=self.business.id, site_name=f'South {suffix}', is_active=True)
        db.session.add_all([self.admin, self.operator, self.field, self.north, self.south])
        db.session.flush()

        def employee(name, site):
            return Employee(business_id=self.business.id, site_id=site.id, full_name=name,
                            passport_id=f'{name}{suffix}', phone_number=None, is_active=True)

        self.alice, self.bob, self.fay = employee('Alice', self.north), employee('Bob', self.north), employee('Fay', self.south)
        db.session.add_all([self.alice, self.bob, self.fay])
        db.session.add(CheckinSettings(business_id=self.business.id, mode='SELECTED_SITES', dry_run=False,
                                       missing_days_threshold=2, daily_hours_threshold=12, monthly_hours_threshold=30))
        db.session.add(CheckinSiteSettings(business_id=self.business.id, site_id=self.north.id, enabled=True))
        db.session.flush()

        message = CheckinMessage(business_id=self.business.id, employee_id=self.alice.id,
                                 provider_message_id=f'M{suffix}', text='7 to 4')
        db.session.add(message)
        db.session.flush()
        # Alice: answers for days 1-6; the card (reports) has days 2-5 and 8.
        self._self(self.alice, 1, 7, 16, source=message)        # SELF
        self._self(self.alice, 2, 7, 16)                        # MATCH (card 9)
        self._self(self.alice, 3, 7, 16)                        # MATCH within half an hour (card 8.5)
        self._self(self.alice, 4, 7, 16)                        # DIFFERENT (card 7)
        self._self(self.alice, 5, status='SICK')                # MATCH (card SICK)
        self._self(self.alice, 6, 6, 20)                        # SELF, a long day (14h)
        self._self(self.alice, 7, state='NEEDS_REVIEW', source=message)
        card = WorkCard(business_id=self.business.id, site_id=self.north.id, employee_id=self.alice.id,
                        processing_month=MONTH, source='ADMIN_SINGLE', review_status='APPROVED')
        db.session.add(card)
        db.session.flush()
        db.session.add_all([
            WorkCardDayEntry(work_card_id=card.id, day_of_month=2, total_hours=9, source='EXTRACTED', is_valid=True),
            WorkCardDayEntry(work_card_id=card.id, day_of_month=3, total_hours=8.5, source='EXTRACTED', is_valid=True),
            WorkCardDayEntry(work_card_id=card.id, day_of_month=4, total_hours=7, source='EXTRACTED', is_valid=True),
            WorkCardDayEntry(work_card_id=card.id, day_of_month=5, day_status='SICK', source='MANUAL', is_valid=True),
            WorkCardDayEntry(work_card_id=card.id, day_of_month=8, total_hours=9, source='EXTRACTED', is_valid=True),
        ])
        # Bob: never answered on 1 and 2, said he did not work on 3, today's question is open.
        self._prompt(self.bob, 1, 'NO_REPLY')
        self._prompt(self.bob, 2, 'NO_REPLY')
        self._self(self.bob, 3, status='NOT_WORKED')
        self._prompt(self.bob, 22, 'SENT')
        self._prompt(self.alice, 22, 'ANSWERED')
        self._prompt(self.bob, 21, 'PLANNED', dry_run=True)      # a dry run shows nothing
        db.session.add(CheckinEmployeeState(business_id=self.business.id, employee_id=self.bob.id,
                                            paused_at=TODAY, paused_reason='NO_REPLY'))
        db.session.commit()
        self.business_id = self.business.id
        self.headers = {name: {'Authorization': f'Bearer {encode_auth_token(u.id)}'}
                        for name, u in (('admin', self.admin), ('operator', self.operator), ('field', self.field))}

    def tearDown(self):
        db.session.rollback()
        try:
            BusinessRepository().hard_delete(self.business_id)
        finally:
            self.ctx.pop()
            self.now.stop()
            self.env.stop()

    # --- helpers ---
    def _self(self, employee, day, start=None, end=None, status=None, state='CONFIRMED', source=None, site=None):
        hours = None if start is None else (end - start)
        db.session.add(CheckinDayReport(
            business_id=self.business.id, employee_id=employee.id, site_id=(site or self.north).id,
            processing_month=MONTH, day_of_month=day, from_time=time(start) if start is not None else None,
            to_time=time(end) if end is not None else None, total_hours=hours, day_status=status, state=state,
            source_message_id=source.id if source else None))

    def _prompt(self, employee, day, status, dry_run=False):
        db.session.add(CheckinPrompt(business_id=self.business.id, employee_id=employee.id, site_id=self.north.id,
                                     work_date=date(2026, 12, day), status=status, dry_run=dry_run))

    def _live(self, who='admin', site=None, month='2026-12'):
        return self.client.get('/api/checkins/live', headers=self.headers[who],
                               query_string={'site_id': str((site or self.north).id), 'month': month})

    def _row(self, payload, employee):
        row = next(r for r in payload['employees'] if r['employee_id'] == str(employee.id))
        return row, {cell['day']: cell for cell in row['cells']}

    def _put(self, body, who='admin'):
        body = {'site_id': str(self.north.id), **body}
        return self.client.put('/api/checkins/live/day', json=body, headers=self.headers[who])

    # --- tests ---
    def test_cell_states_against_the_reports(self):
        payload = self._live().get_json()['data']
        row, cells = self._row(payload, self.alice)
        self.assertEqual({day: cell['state'] for day, cell in cells.items()}, {
            1: 'SELF', 2: 'MATCH', 3: 'MATCH', 4: 'DIFFERENT', 5: 'MATCH', 6: 'SELF', 7: 'NEEDS_REVIEW',
            8: 'REPORT_ONLY',
            22: 'WAITING',   # answered, but nothing readable was recorded yet
        })
        self.assertEqual((cells[1]['self']['from_time'], cells[1]['self']['to_time'], cells[1]['self']['text']),
                         ('07:00', '16:00', '7 to 4'))
        self.assertEqual((cells[4]['self']['hours'], cells[4]['report']['hours']), (9.0, 7.0))
        self.assertEqual(cells[5]['report']['status'], 'SICK')
        self.assertEqual((row['self_hours'], row['report_hours']), (50.0, 33.5))
        _, bob = self._row(payload, self.bob)
        self.assertEqual({day: cell['state'] for day, cell in bob.items()},
                         {1: 'NO_ANSWER', 2: 'NO_ANSWER', 3: 'SELF', 22: 'WAITING'})
        self.assertEqual(payload['days_in_month'], 31)
        self.assertTrue(payload['can_edit'])
        self.assertTrue(payload['reports_available'])

    def test_tiles_alerts_and_review_queue(self):
        payload = self._live().get_json()['data']
        self.assertEqual(payload['tiles'], {
            'asked_today': 2, 'answered_today': 1, 'self_hours': 50.0, 'employees_with_alerts': 2, 'to_decide': 2,
        })
        alerts = {(a['full_name'], a['kind']): a for a in payload['alerts']}
        self.assertEqual(set(alerts), {('Alice', 'LONG_DAY'), ('Alice', 'MONTH_HOURS'),
                                       ('Bob', 'MISSING_DAYS'), ('Bob', 'NOT_ANSWERING')})
        self.assertEqual(alerts[('Alice', 'LONG_DAY')]['days'], [6])
        self.assertEqual(alerts[('Bob', 'MISSING_DAYS')]['days'], [1, 2, 3])
        self.assertEqual([(r['full_name'], r['day'], r['text']) for r in payload['review']], [('Alice', 7, '7 to 4')])

    def test_month_hours_alert_counts_every_site(self):
        # Bob reports nothing here, but 30 hours at the South site: over the 30-hour limit.
        for day in (10, 11, 12):
            self._self(self.bob, day, 7, 17, site=self.south)
        self._self(self.bob, 13, 7, 17, site=self.south, state='NEEDS_REVIEW')  # not settled: not counted
        db.session.commit()
        alerts = {(a['full_name'], a['kind']): a for a in self._live().get_json()['data']['alerts']}
        self.assertEqual(alerts[('Bob', 'MONTH_HOURS')]['hours'], 30.0)
        self.assertEqual(alerts[('Bob', 'MONTH_HOURS')]['site_hours'], 0.0)
        # Alice reported only here: no split shown.
        self.assertNotIn('site_hours', alerts[('Alice', 'MONTH_HOURS')])

    def test_rows_carry_the_hours_at_every_site(self):
        card = WorkCard(business_id=self.business.id, site_id=self.north.id, employee_id=self.bob.id,
                        processing_month=MONTH, source='ADMIN_SINGLE', review_status='APPROVED')
        db.session.add(card)
        db.session.flush()
        db.session.add_all([
            WorkCardDayEntry(work_card_id=card.id, day_of_month=9, total_hours=8, source='MANUAL', is_valid=True),
            WorkCardDayEntry(work_card_id=card.id, day_of_month=10, total_hours=6, source='MANUAL', is_valid=True,
                             attributed_site_id=self.south.id),
        ])
        db.session.commit()
        payload = self._live().get_json()['data']
        bob, _ = self._row(payload, self.bob)
        self.assertEqual(bob['multi_site_hours']['total'], 14.0)
        self.assertEqual([(s['site_id'], s['hours']) for s in bob['multi_site_hours']['sites']],
                         [(str(self.north.id), 8.0), (str(self.south.id), 6.0)])
        alice, _ = self._row(payload, self.alice)
        self.assertIsNone(alice['multi_site_hours'])

    def test_only_enabled_sites_and_only_the_right_roles(self):
        sites = self.client.get('/api/checkins/live/sites', headers=self.headers['admin']).get_json()['data']['sites']
        self.assertEqual([s['id'] for s in sites], [str(self.north.id)])
        self.assertEqual(self._live(site=self.south).status_code, 403)
        self.assertEqual(self._live(who='field').status_code, 403)
        operator = self._live(who='operator')
        self.assertEqual(operator.status_code, 200)
        self.assertFalse(operator.get_json()['data']['can_edit'])
        self.assertEqual(self._put({'employee_id': str(self.alice.id), 'date': '2026-12-01', 'clear': True},
                                   who='operator').status_code, 403)
        self.assertEqual(self._live(month='2026-13').status_code, 400)
        with patch.dict(os.environ, {'CHECKINS_ENABLED': 'false'}):
            self.assertEqual(self._live().status_code, 404)

    def test_an_admin_settles_corrects_and_clears_days(self):
        alice = str(self.alice.id)
        # Settling the "needs review" day.
        done = self._put({'employee_id': alice, 'date': '2026-12-07', 'from_time': '22:00', 'to_time': '06:00'})
        self.assertEqual(done.status_code, 200)
        _, cells = self._row(done.get_json()['data'], self.alice)
        self.assertEqual((cells[7]['state'], cells[7]['self']['hours'], cells[7]['self']['edited_by_admin']),
                         ('SELF', 8.0, True))
        self.assertEqual(done.get_json()['data']['review'], [])
        # A day nobody reported, as a status.
        made = self._put({'employee_id': str(self.bob.id), 'date': '2026-12-02', 'day_status': 'SICK'})
        _, bob = self._row(made.get_json()['data'], self.bob)
        self.assertEqual((bob[2]['state'], bob[2]['self']['status']), ('SELF', 'SICK'))
        # Clearing.
        cleared = self._put({'employee_id': alice, 'date': '2026-12-01', 'clear': True})
        self.assertNotIn(1, self._row(cleared.get_json()['data'], self.alice)[1])
        # Refused: a future day, bad times, an approved day, another site's site id.
        self.assertEqual(self._put({'employee_id': alice, 'date': '2026-12-25', 'day_status': 'SICK'}).status_code, 400)
        self.assertEqual(self._put({'employee_id': alice, 'date': '2026-12-10', 'from_time': '7', 'to_time': 'x'}).status_code, 400)
        self.assertEqual(self._put({'employee_id': alice, 'date': '2026-12-10', 'from_time': '07:00', 'to_time': '07:00'}).status_code, 400)
        CheckinDayReport.query.filter_by(employee_id=self.alice.id, day_of_month=2).update({'state': 'APPROVED'})
        db.session.commit()
        self.assertEqual(self._put({'employee_id': alice, 'date': '2026-12-02', 'clear': True}).status_code, 400)
        self.assertEqual(self._put({'site_id': str(self.south.id), 'employee_id': alice, 'date': '2026-12-10',
                                    'day_status': 'SICK'}).status_code, 403)
        _, cells = self._row(self._live().get_json()['data'], self.alice)
        self.assertEqual(cells[2]['state'], 'APPROVED')


if __name__ == '__main__':
    unittest.main()
