"""Check-ins foundation: settings, per-site rollout, and the dry-run scheduler."""
import os
import unittest
import uuid
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from dotenv import load_dotenv

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.absences import AbsenceEmployeeDaySettings, AbsenceMonthSettings
from backend.app.models.business import Business
from backend.app.models.checkins import CheckinPrompt, CheckinSettings, CheckinSiteSettings
from backend.app.models.sites import Employee, Site
from backend.app.models.users import User
from backend.app.repositories.business_repository import BusinessRepository
from backend.app.services.checkins import scheduler, sender
from backend.app.services.whatsapp_listener_client import (
    WhatsAppNotConnectedError, WhatsAppNumberNotRegisteredError, WhatsAppRateLimitedError,
    WhatsAppSendUncertainError,
)
from backend.app.services.missing_cards_service import _LOCAL_TZ

TUESDAY = date(2026, 12, 22)
SATURDAY = date(2026, 12, 26)


def at(day, hour, minute=0):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=_LOCAL_TZ)


class CheckinFoundationTests(unittest.TestCase):
    def setUp(self):
        sender._retry_not_before = None
        self.env = patch.dict(os.environ, {'CHECKINS_ENABLED': 'true'})
        self.env.start()
        self.app = create_app()
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()

        suffix = uuid.uuid4().hex[:8]
        digits = str(int(suffix, 16))[-6:].zfill(6)
        self.business = Business(name=f'Checkin {suffix}', code=f'checkin-{suffix}', is_active=True)
        db.session.add(self.business)
        db.session.flush()

        def user(role):
            return User(business_id=self.business.id, full_name=f'{role} {suffix}', role=role, password_hash='n/a',
                        email=f'{role.lower()}-{suffix}@example.com', is_active=True)

        self.admin, self.operator, self.field = user('ADMIN'), user('OPERATOR_MANAGER'), user('FIELD_MANAGER')
        self.north = Site(business_id=self.business.id, site_name=f'North {suffix}', is_active=True)
        self.south = Site(business_id=self.business.id, site_name=f'South {suffix}', is_active=True)
        db.session.add_all([self.admin, self.operator, self.field, self.north, self.south])
        db.session.flush()

        def employee(name, site, phone, active=True):
            return Employee(business_id=self.business.id, site_id=site.id, full_name=name,
                            passport_id=f'{name}{suffix}', phone_number=phone, is_active=active)

        self.alice = employee('Alice', self.north, f'0521{digits}')
        self.bob = employee('Bob', self.north, f'0522{digits}')
        self.no_phone = employee('Carl', self.north, None)
        self.twin_a = employee('Dana', self.north, f'0523{digits}')
        self.twin_b = employee('Dave', self.south, f'0523{digits}')
        self.inactive = employee('Eli', self.north, f'0524{digits}', active=False)
        self.southerner = employee('Fay', self.south, f'0525{digits}')
        db.session.add_all([self.alice, self.bob, self.no_phone, self.twin_a, self.twin_b, self.inactive, self.southerner])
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
            self.env.stop()

    # --- helpers ---
    def _put(self, path, body, who='admin'):
        return self.client.put(f'/api/checkins{path}', json=body, headers=self.headers[who])

    def _get(self, path, who='admin', **params):
        return self.client.get(f'/api/checkins{path}', headers=self.headers[who], query_string=params)

    def _settings(self):
        return CheckinSettings.query.filter_by(business_id=self.business_id).one()

    def _turn_on(self, **extra):
        body = {'mode': 'SELECTED_SITES', 'dry_run': True, **extra}
        self.assertEqual(self._put('/settings', body).status_code, 200)
        self.assertEqual(self._put(f'/sites/{self.north.id}', {'enabled': True}).status_code, 200)

    def _plan(self, now):
        # Only this test's account: the local database may hold live check-in settings.
        return scheduler.plan_due(now, business_id=self.business_id)

    def _prompts(self):
        return {p.employee_id: p for p in CheckinPrompt.query.filter_by(business_id=self.business_id)}

    # --- access and the feature flag ---
    def test_flag_off_hides_everything(self):
        with patch.dict(os.environ, {'CHECKINS_ENABLED': 'false'}):
            self.assertEqual(self._get('/settings').status_code, 404)
            status = self._get('/status').get_json()['data']
            self.assertEqual(status, {'enabled': False, 'can_configure': False, 'can_view': False, 'can_edit': False})
            self._turn_on_directly()
            self.assertEqual(self._plan(at(TUESDAY, 18, 5)), {'planned': 0, 'skipped': 0})

    def _turn_on_directly(self):
        from backend.app.services.checkins import settings_service as cfg
        cfg.update_settings(self.business_id, {'mode': 'ALL_SITES'}, self.admin.id)
        db.session.commit()

    def test_only_admins_configure(self):
        for who in ('operator', 'field'):
            self.assertEqual(self._get('/settings', who=who).status_code, 403)
            self.assertEqual(self._put('/settings', {'mode': 'ALL_SITES'}, who=who).status_code, 403)
        self.assertEqual(self._get('/settings').status_code, 200)

    def test_status_follows_enabled_sites(self):
        self.assertFalse(self._get('/status').get_json()['data']['can_view'])  # off by default
        self._turn_on()
        self.assertEqual(self._get('/status').get_json()['data'],
                         {'enabled': True, 'can_configure': True, 'can_view': True, 'can_edit': True})
        self.assertEqual(self._get('/status', who='operator').get_json()['data'],
                         {'enabled': True, 'can_configure': False, 'can_view': True, 'can_edit': False})
        self.assertFalse(self._get('/status', who='field').get_json()['data']['can_view'])

    # --- settings ---
    def test_defaults_and_validation(self):
        data = self._get('/settings').get_json()['data']
        self.assertEqual(data['settings']['mode'], 'OFF')
        self.assertTrue(data['settings']['dry_run'])
        self.assertEqual(data['settings']['ask_time'], '18:00')
        self.assertEqual({s['name'] for s in data['sites']}, {self.north.site_name, self.south.site_name})
        self.assertEqual(data['settings']['language'], 'en')
        self.assertIn('Hi Nimal,', data['message_preview'][0]['text'])
        for bad in ({'mode': 'SOMETIMES'}, {'ask_time': '25:00'}, {'work_weekdays': []}, {'language': 'xx'},
                    {'monthly_message_cap': -1}, {'dry_run': 'yes'}, {'daily_hours_threshold': 30}):
            self.assertEqual(self._put('/settings', bad).status_code, 400, bad)
        self.assertEqual(self._settings().mode, 'OFF')

    def test_site_rollout_modes(self):
        def on():
            return {s['name']: s['on'] for s in self._get('/settings').get_json()['data']['sites']}
        self._turn_on()
        self.assertEqual(on(), {self.north.site_name: True, self.south.site_name: False})
        self._put('/settings', {'mode': 'ALL_SITES'})
        self.assertEqual(on(), {self.north.site_name: True, self.south.site_name: True})
        self._put(f'/sites/{self.south.id}', {'enabled': False})
        self.assertEqual(on(), {self.north.site_name: True, self.south.site_name: False})
        self._put('/settings', {'mode': 'OFF'})
        self.assertEqual(on(), {self.north.site_name: False, self.south.site_name: False})
        self.assertEqual(self._put(f'/sites/{uuid.uuid4()}', {'enabled': True}).status_code, 404)

    # --- the scheduler ---
    def test_dry_run_plans_the_enabled_site_only_and_is_repeatable(self):
        self._turn_on()
        self.assertEqual(self._plan(at(TUESDAY, 17, 59)), {'planned': 0, 'skipped': 0})  # before ask time
        self.assertEqual(self._plan(at(TUESDAY, 18, 1)), {'planned': 2, 'skipped': 2})
        prompts = self._prompts()
        self.assertEqual({prompts[e.id].status for e in (self.alice, self.bob)}, {'PLANNED'})
        self.assertTrue(all(p.dry_run for p in prompts.values()))
        self.assertEqual(prompts[self.no_phone.id].skip_reason, 'NO_PHONE')
        self.assertEqual(prompts[self.twin_a.id].skip_reason, 'SHARED_PHONE')
        for absent in (self.inactive, self.southerner, self.twin_b):
            self.assertNotIn(absent.id, prompts)
        # A second tick, or a restart, adds nothing.
        self.assertEqual(self._plan(at(TUESDAY, 18, 2)), {'planned': 0, 'skipped': 0})
        self.assertEqual(len(self._prompts()), 4)
        # Dry-run prompts are not counted as messages.
        self.assertEqual(self._get('/settings').get_json()['data']['usage']['messages'], 0)

    # --- sending ---
    class _Listener:
        def __init__(self, error=None):
            self.sent, self.error = [], error

        def send(self, chat_id, text):
            if self.error:
                raise self.error
            self.sent.append((chat_id, text))
            return f'OUT{len(self.sent)}'

    def _send(self, now, listener):
        return sender.send_due(now, client=listener, business_id=self.business_id)

    def test_dry_run_sends_nothing(self):
        self._turn_on()
        self._plan(at(TUESDAY, 18, 1))
        listener = self._Listener()
        self.assertEqual(self._send(at(TUESDAY, 18, 2), listener), {'sent': 0, 'failed': 0, 'skipped': 0})
        self.assertEqual(listener.sent, [])

    def test_real_prompts_are_sent_once(self):
        self._turn_on(dry_run=False)
        self._plan(at(TUESDAY, 18, 1))
        listener = self._Listener()
        self.assertEqual(self._send(at(TUESDAY, 18, 2), listener)['sent'], 2)
        self.assertEqual(self._send(at(TUESDAY, 18, 3), listener)['sent'], 0)
        self.assertEqual(len(listener.sent), 2)
        chat_id, text = listener.sent[0]
        self.assertTrue(chat_id.endswith('@s.whatsapp.net'))
        self.assertIn('Hi Alice,', text)
        self.assertIn(self.business.name, text)
        self.assertIn('Tue 22 Dec', text)
        alice = self._prompts()[self.alice.id]
        self.assertEqual((alice.status, alice.chat_id, alice.provider_message_id), ('SENT', chat_id, 'OUT1'))

    def test_questions_go_out_in_the_language_of_the_account(self):
        self._turn_on(dry_run=False, language='si')
        data = self._get('/settings').get_json()['data']
        self.assertEqual(data['settings']['language'], 'si')
        self.assertIn('ආයුබෝවන්', data['message_preview'][0]['text'])
        self._plan(at(TUESDAY, 18, 1))
        listener = self._Listener()
        self.assertEqual(self._send(at(TUESDAY, 18, 2), listener)['sent'], 2)
        text = listener.sent[0][1]
        self.assertIn('ආයුබෝවන් Alice!', text)
        self.assertIn(self.business.name, text)
        self.assertIn('වැඩ පටන් ගත්තේ සහ අවසන් කළේ කීයටද', text)
        self.assertNotIn('What time', text)

    def test_the_messages_name_the_account_by_its_sender_name(self):
        self._turn_on(dry_run=False)
        data = self._get('/settings').get_json()['data']
        self.assertEqual((data['settings']['sender_name'], data['account_name']), ('', self.business.name))
        self.assertIn(f'this is {self.business.name}.', data['message_preview'][0]['text'])
        for bad in ({'sender_name': 'x' * 61}, {'sender_name': 5}):
            self.assertEqual(self._put('/settings', bad).status_code, 400, bad)
        data = self._put('/settings', {'sender_name': '  Golden   Build '}).get_json()['data']
        self.assertEqual(data['settings']['sender_name'], 'Golden Build')
        self.assertIn('this is Golden Build.', data['message_preview'][0]['text'])
        self._plan(at(TUESDAY, 18, 1))
        listener = self._Listener()
        self._send(at(TUESDAY, 18, 2), listener)
        self.assertIn('Hi Alice, this is Golden Build.', listener.sent[0][1])
        self.assertNotIn(self.business.name, listener.sent[0][1])
        # Emptied again: back to the account's own name.
        data = self._put('/settings', {'sender_name': '   '}).get_json()['data']
        self.assertEqual(data['settings']['sender_name'], '')
        self.assertIn(self.business.name, data['message_preview'][0]['text'])

    def test_send_failures(self):
        self._turn_on(dry_run=False)
        self._plan(at(TUESDAY, 18, 1))
        # Not connected: nothing is lost, the next tick tries again.
        self._send(at(TUESDAY, 18, 2), self._Listener(WhatsAppNotConnectedError('not connected')))
        self.assertEqual({p.status for p in self._prompts().values() if not p.skip_reason}, {'PLANNED'})
        # Too many sends waiting: the same.
        # Nothing is tried for the next five minutes, then it is tried again.
        untouched = self._Listener()
        self.assertEqual(self._send(at(TUESDAY, 18, 6), untouched)['sent'], 0)
        self.assertEqual(untouched.sent, [])
        self._send(at(TUESDAY, 18, 8), self._Listener(WhatsAppRateLimitedError('busy', 429, None, 20)))
        self.assertEqual({p.status for p in self._prompts().values() if not p.skip_reason}, {'PLANNED'})
        # A number that is not on WhatsApp is recorded and not retried.
        self.assertEqual(self._send(at(TUESDAY, 18, 14), self._Listener(WhatsAppNumberNotRegisteredError('no')))['failed'], 2)
        self.assertEqual(self._prompts()[self.alice.id].status, 'FAILED')
        self.assertEqual(self._send(at(TUESDAY, 18, 15), self._Listener())['sent'], 0)

    def test_a_listener_that_is_down_is_retried(self):
        """Nothing is listening on the port: the question stays planned and goes
        out once the listener is back."""
        from backend.app.services.whatsapp_listener_client import WhatsAppListenerClient, WhatsAppUnreachableError
        down = WhatsAppListenerClient('http://127.0.0.1:9', 'key', timeout=2)
        with self.assertRaises(WhatsAppUnreachableError):
            down.send('972500000000@s.whatsapp.net', 'hi')
        self._turn_on(dry_run=False)
        self._plan(at(TUESDAY, 18, 1))
        self._send(at(TUESDAY, 18, 2), down)
        self.assertEqual({p.status for p in self._prompts().values() if not p.skip_reason}, {'PLANNED'})
        self.assertEqual(self._send(at(TUESDAY, 18, 5), self._Listener())['sent'], 0)   # too soon
        self.assertGreater(self._send(at(TUESDAY, 18, 8), self._Listener())['sent'], 0)

    def test_a_timed_out_send_is_never_repeated(self):
        self._turn_on(dry_run=False)
        scheduler.plan_due(at(TUESDAY, 18, 1), business_id=self.business_id)
        self._send(at(TUESDAY, 18, 2), self._Listener(WhatsAppSendUncertainError('timed out')))
        alice = self._prompts()[self.alice.id]
        self.assertEqual(alice.status, 'SENT')
        self.assertIn('unconfirmed', alice.last_error)
        self.assertEqual(self._send(at(TUESDAY, 18, 3), self._Listener())['sent'], 0)

    def test_unanswered_questions_close_and_pause_after_five(self):
        self._turn_on(dry_run=False)
        days = [date(2026, 12, d) for d in (13, 14, 15, 16, 17)]
        for index, day in enumerate(days):
            scheduler.plan_due(at(day, 18, 1), business_id=self.business_id)
            self._send(at(day, 18, 2), self._Listener())
            self.assertEqual(sender.close_unanswered(at(day, 23, 0), business_id=self.business_id), 0)  # still open
            closed = sender.close_unanswered(at(date(2026, 12, day.day + 2), 7, 0), business_id=self.business_id)
            self.assertEqual(closed, 2 if index < 5 else 0)
        statuses = {p.status for p in self._prompts().values() if p.employee_id == self.alice.id}
        self.assertEqual(statuses, {'NO_REPLY'})
        paused = self._get('/settings').get_json()['data']['not_reachable']
        self.assertIn('Alice', {row['full_name'] for row in paused})
        # Paused employees are not planned any more.
        self.assertEqual(scheduler.plan_due(at(date(2026, 12, 20), 18, 1), business_id=self.business_id)['planned'], 0)

    def test_nothing_is_sent_late_or_after_switching_off(self):
        self._turn_on(dry_run=False)
        self._plan(at(TUESDAY, 18, 1))
        self.assertEqual(self._put(f'/sites/{self.north.id}', {'enabled': False}).status_code, 200)
        listener = self._Listener()
        self.assertEqual(self._send(at(TUESDAY, 18, 2), listener)['skipped'], 2)
        self.assertEqual(self._prompts()[self.alice.id].skip_reason, 'TURNED_OFF')
        CheckinPrompt.query.filter_by(business_id=self.business_id).delete()
        db.session.commit()
        self.assertEqual(self._put(f'/sites/{self.north.id}', {'enabled': True}).status_code, 200)
        self._plan(at(TUESDAY, 18, 1))
        self.assertEqual(self._send(at(TUESDAY, 21, 30), listener)['skipped'], 2)
        self.assertEqual(self._prompts()[self.alice.id].skip_reason, 'LATE')
        self.assertEqual(listener.sent, [])

    def test_non_working_days_and_late_workers(self):
        self._turn_on()
        self.assertEqual(self._plan(at(SATURDAY, 18, 1))['planned'], 0)
        db.session.add(AbsenceMonthSettings(business_id=self.business_id, processing_month=date(2026, 12, 1),
                                            ignored_days=[22]))
        db.session.add(AbsenceEmployeeDaySettings(business_id=self.business_id, processing_month=date(2026, 12, 1),
                                                  employee_id=self.bob.id, ignored_days=[23]))
        db.session.commit()
        self.assertEqual(self._plan(at(TUESDAY, 18, 1)), {'planned': 0, 'skipped': 0})  # account holiday
        wednesday = date(2026, 12, 23)
        self.assertEqual(self._plan(at(wednesday, 21, 30)), {'planned': 0, 'skipped': 0})  # too late to ask
        self.assertEqual(self._plan(at(wednesday, 18, 30))['planned'], 1)
        self.assertEqual(self._prompts()[self.bob.id].skip_reason, 'NOT_WORKING')

    def test_one_ask_time_pause_and_cap(self):
        self._turn_on(dry_run=False, monthly_message_cap=1, ask_time='16:30')
        # A time stored on the site earlier is ignored: every site follows the account's time.
        row = CheckinSiteSettings.query.filter_by(site_id=self.north.id).one()
        row.ask_time = time(8, 0)
        db.session.commit()
        sites = self._put(f'/sites/{self.north.id}', {'ask_time': '09:00'}).get_json()['data']['sites']
        self.assertFalse(any('ask_time' in site for site in sites))
        self.assertEqual(CheckinSiteSettings.query.filter_by(site_id=self.north.id).one().ask_time, time(8, 0))
        self.assertEqual(self.client.post(f'/api/checkins/employees/{self.alice.id}/pause',
                                          headers=self.headers['admin']).status_code, 200)
        self.assertEqual(self._plan(at(TUESDAY, 16, 35)), {'planned': 1, 'skipped': 3})
        prompts = self._prompts()
        self.assertEqual(prompts[self.alice.id].skip_reason, 'PAUSED')
        self.assertEqual((prompts[self.bob.id].status, prompts[self.bob.id].dry_run), ('PLANNED', False))
        self.assertEqual(scheduler.messages_used(self.business_id, TUESDAY), 1)
        # The cap is reached: the next day's question is skipped, not sent.
        self.client.post(f'/api/checkins/employees/{self.alice.id}/resume', headers=self.headers['admin'])
        counts = self._plan(at(date(2026, 12, 23), 16, 35))
        self.assertEqual(counts['planned'], 0)
        skipped = [p for p in CheckinPrompt.query.filter_by(business_id=self.business_id, work_date=date(2026, 12, 23))]
        self.assertEqual({p.skip_reason for p in skipped if p.employee_id in (self.alice.id, self.bob.id)}, {'CAP'})

    def test_preview_lists_who_would_be_asked_without_writing(self):
        self._turn_on()
        data = self._get('/preview', date='2026-12-22').get_json()['data']
        self.assertTrue(data['working_day'])
        self.assertEqual(data['to_ask'], 2)
        self.assertEqual({e['full_name']: e['action'] for e in data['employees']},
                         {'Alice': 'ASK', 'Bob': 'ASK', 'Carl': 'NO_PHONE', 'Dana': 'SHARED_PHONE'})
        self.assertEqual(self._prompts(), {})
        saturday = self._get('/preview', date='2026-12-26').get_json()['data']
        self.assertEqual((saturday['working_day'], saturday['employees']), (False, []))
        self.assertEqual(self._get('/preview', date='nope').status_code, 400)

    def test_not_reachable_list(self):
        self._turn_on()
        listed = {e['full_name']: e['action'] for e in self._get('/settings').get_json()['data']['not_reachable']}
        self.assertEqual(listed, {'Carl': 'NO_PHONE', 'Dana': 'SHARED_PHONE'})
        north = next(s for s in self._get('/settings').get_json()['data']['sites'] if s['id'] == str(self.north.id))
        self.assertEqual((north['employees'], north['reachable']), (4, 2))

    def test_settings_show_the_day_up_front(self):
        self._turn_on()
        data = self._get('/settings').get_json()['data']
        self.assertEqual(data['today']['employees'], 4)
        self.assertEqual(data['today']['to_ask'], 2 if data['today']['working_day'] else 0)
        self.assertEqual((data['last_day'], data['needs_review']), (None, 0))
        day = scheduler.local_now().date() - timedelta(days=1)
        for employee, status, dry in ((self.alice, 'ANSWERED', False), (self.bob, 'NO_REPLY', False),
                                      (self.twin_a, 'PLANNED', True)):
            db.session.add(CheckinPrompt(business_id=self.business_id, employee_id=employee.id, site_id=self.north.id,
                                         work_date=day, status=status, dry_run=dry))
        db.session.commit()
        data = self._get('/settings').get_json()['data']
        self.assertEqual(data['last_day'], {'date': day.isoformat(), 'asked': 2, 'answered': 1})
        sites = {s['id']: s['last_day'] for s in data['sites']}
        self.assertEqual(sites[str(self.north.id)], {'asked': 2, 'answered': 1})
        self.assertIsNone(sites[str(self.south.id)])


if __name__ == '__main__':
    unittest.main()
