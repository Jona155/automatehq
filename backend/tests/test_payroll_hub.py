"""Payroll hub: releasing site-months to payroll, the accountant's read-only
access, notes, the work card folders, ZIP download and sending reports."""
import os
import unittest
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import MagicMock, patch

from dotenv import load_dotenv
from openpyxl import load_workbook

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.business import Business
from backend.app.models.contractors import Contractor
from backend.app.models.payroll_hub import PayrollFile, PayrollMessage, PayrollRelease
from backend.app.models.sites import Employee, Site
from backend.app.models.users import User
from backend.app.models.work_cards import WorkCard, WorkCardDayEntry, WorkCardFile
from backend.app.repositories.business_repository import BusinessRepository

MONTH = '2026-02-01'
PNG = b'\x89PNG\r\n\x1a\nfake-image-bytes'


class PayrollHubTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'PAYROLL_HUB_ENABLED': 'true', 'REPORT_EDITOR_ENABLED': 'true'})
        self.env.start()
        self.app = create_app()
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()

        suffix = uuid.uuid4().hex[:8]
        self.business = Business(name=f'Hub {suffix}', code=f'hub-{suffix}', is_active=True)
        self.other_business = Business(name=f'Hub Other {suffix}', code=f'hub-other-{suffix}', is_active=True)
        db.session.add_all([self.business, self.other_business])
        db.session.flush()

        def user(role, name):
            return User(business_id=self.business.id, full_name=name, role=role, password_hash='n/a',
                        email=f'{name.lower().replace(" ", "-")}-{suffix}@example.com', is_active=True)

        self.admin = user('ADMIN', 'Hub Admin')
        self.accountant = user('ACCOUNTANT', 'Hub Accountant')
        self.field_manager = user('FIELD_MANAGER', 'Hub Field')
        self.contractor = Contractor(business_id=self.business.id, name=f'Contractor {suffix}',
                                     phone_number='972501234567', email='contractor@example.com')
        db.session.add_all([self.admin, self.accountant, self.field_manager, self.contractor])
        db.session.flush()

        self.site = Site(business_id=self.business.id, site_name=f'Hub Site {suffix}', is_active=True,
                         hourly_tariff=50, contractor_id=self.contractor.id)
        self.site_b = Site(business_id=self.business.id, site_name=f'Hub Site B {suffix}', is_active=True)
        self.foreign_site = Site(business_id=self.other_business.id, site_name=f'Foreign {suffix}', is_active=True)
        db.session.add_all([self.site, self.site_b, self.foreign_site])
        db.session.flush()

        self.alice = Employee(business_id=self.business.id, site_id=self.site.id, full_name='Alice A',
                              passport_id=f'A{suffix}', is_active=True)
        db.session.add(self.alice)
        db.session.flush()

        self.card = WorkCard(business_id=self.business.id, site_id=self.site.id, employee_id=self.alice.id,
                             processing_month=date(2026, 2, 1), source='ADMIN_SINGLE', review_status='APPROVED',
                             original_filename='alice.png')
        self.rejected = WorkCard(business_id=self.business.id, site_id=self.site.id, employee_id=self.alice.id,
                                 processing_month=date(2026, 2, 1), source='ADMIN_SINGLE', review_status='REJECTED')
        db.session.add_all([self.card, self.rejected])
        db.session.flush()
        db.session.add_all([
            WorkCardFile(work_card_id=self.card.id, content_type='image/png', file_name='alice.png',
                         file_size_bytes=len(PNG), image_bytes=PNG),
            WorkCardFile(work_card_id=self.rejected.id, content_type='image/png', file_name='rejected.png',
                         file_size_bytes=len(PNG), image_bytes=PNG),
            WorkCardDayEntry(work_card_id=self.card.id, day_of_month=2, total_hours=8, source='EXTRACTED', is_valid=True),
            WorkCardDayEntry(work_card_id=self.card.id, day_of_month=3, total_hours=9, source='EXTRACTED', is_valid=True),
        ])
        db.session.commit()

        self.business_id = self.business.id
        self.other_business_id = self.other_business.id
        self.site_id = str(self.site.id)
        self.site_b_id = str(self.site_b.id)
        self.card_id = str(self.card.id)
        self.rejected_id = str(self.rejected.id)
        self.alice_id = str(self.alice.id)
        self.admin_headers = {'Authorization': f'Bearer {encode_auth_token(self.admin.id)}'}
        self.accountant_headers = {'Authorization': f'Bearer {encode_auth_token(self.accountant.id)}'}
        self.field_headers = {'Authorization': f'Bearer {encode_auth_token(self.field_manager.id)}'}

    def tearDown(self):
        db.session.rollback()
        try:
            BusinessRepository().hard_delete(self.business_id)
            BusinessRepository().hard_delete(self.other_business_id)
        finally:
            self.ctx.pop()
            self.env.stop()

    # --- helpers ---

    def _get(self, path, headers, **params):
        query = '&'.join(f'{k}={v}' for k, v in {'processing_month': MONTH, **params}.items())
        return self.client.get(f'/api/payroll-hub{path}?{query}', headers=headers)

    def _post(self, path, headers, **body):
        return self.client.post(f'/api/payroll-hub{path}', headers=headers, json={'processing_month': MONTH, **body})

    def _release(self, note=None):
        response = self._post(f'/sites/{self.site_id}/release', self.admin_headers, note=note)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()['data']

    # --- access ---

    def test_accountant_reaches_only_the_hub_and_auth(self):
        self.assertEqual(self.client.get('/api/auth/me', headers=self.accountant_headers).status_code, 200)
        self.assertEqual(self.client.get('/api/sites', headers=self.accountant_headers).status_code, 403)
        self.assertEqual(self.client.get('/api/employees', headers=self.accountant_headers).status_code, 403)
        self.assertEqual(
            self.client.get(f'/api/work_cards/{self.card_id}/file', headers=self.accountant_headers).status_code, 403,
        )
        self.assertEqual(self._get('/overview', self.accountant_headers).status_code, 200)

    def test_other_roles_are_kept_out(self):
        self.assertEqual(self._get('/overview', self.field_headers).status_code, 403)
        status = self.client.get('/api/payroll-hub/status', headers=self.field_headers).get_json()['data']
        self.assertFalse(status['can_view'])

    def test_disabled_flag_hides_the_hub(self):
        with patch.dict(os.environ, {'PAYROLL_HUB_ENABLED': 'false'}):
            self.assertEqual(self._get('/overview', self.admin_headers).status_code, 404)

    def test_accountant_sees_only_released_site_months(self):
        overview = self._get('/overview', self.accountant_headers).get_json()['data']
        self.assertEqual(overview['sites'], [])
        self.assertEqual(self._get(f'/sites/{self.site_id}', self.accountant_headers).status_code, 404)
        self.assertEqual(self._get(f'/sites/{self.site_id}/reports/summary', self.accountant_headers).status_code, 404)

        admin_view = self._get('/overview', self.admin_headers).get_json()['data']
        self.assertEqual({s['id'] for s in admin_view['sites']}, {self.site_id, self.site_b_id})

        self._release()
        overview = self._get('/overview', self.accountant_headers).get_json()['data']
        self.assertEqual([s['id'] for s in overview['sites']], [self.site_id])
        self.assertEqual(overview['sites'][0]['release']['version'], 1)
        self.assertEqual(overview['sites'][0]['card_count'], 1)  # the rejected card is left out

    def test_tenant_isolation(self):
        response = self._post(f'/sites/{self.foreign_site.id}/release', self.admin_headers)
        self.assertEqual(response.status_code, 404)

    # --- release ---

    def test_release_freezes_both_reports(self):
        data = self._release(note='ready')
        self.assertEqual(data['release']['version'], 1)
        self.assertFalse(data['is_stale'])
        self.assertEqual(data['release']['note'], 'ready')

        report = self._get(f'/sites/{self.site_id}/reports/summary', self.accountant_headers)
        self.assertEqual(report.status_code, 200)
        model = report.get_json()['data']['model']
        self.assertEqual([e['id'] for e in model['employees']], [self.alice_id])
        day2 = next(c for c in model['cells'] if c.get('employee_id') == self.alice_id and c.get('day') == 2)
        self.assertEqual(day2['value'], 8)

        download = self._get(f'/sites/{self.site_id}/reports/summary/download', self.accountant_headers)
        self.assertEqual(download.status_code, 200)
        load_workbook(BytesIO(download.data))  # a real workbook

        salary = self._get(f'/sites/{self.site_id}/reports/salary', self.accountant_headers)
        release = PayrollRelease.query.filter_by(site_id=self.site.id).one()
        if release.salary_error:
            self.assertEqual(salary.status_code, 404)
        else:
            self.assertEqual(salary.status_code, 200)

    def test_release_is_frozen_and_staleness_is_reported(self):
        self._release()
        entry = WorkCardDayEntry.query.filter_by(work_card_id=self.card.id, day_of_month=2).one()
        entry.total_hours = 5
        db.session.commit()

        status = self._get(f'/sites/{self.site_id}/release-status', self.admin_headers).get_json()['data']
        self.assertTrue(status['is_stale'])

        # The accountant still reads the released numbers.
        model = self._get(f'/sites/{self.site_id}/reports/summary', self.accountant_headers).get_json()['data']['model']
        day2 = next(c for c in model['cells'] if c.get('employee_id') == self.alice_id and c.get('day') == 2)
        self.assertEqual(day2['value'], 8)

        data = self._release()
        self.assertEqual(data['release']['version'], 2)
        self.assertFalse(data['is_stale'])
        model = self._get(f'/sites/{self.site_id}/reports/summary', self.accountant_headers).get_json()['data']['model']
        day2 = next(c for c in model['cells'] if c.get('employee_id') == self.alice_id and c.get('day') == 2)
        self.assertEqual(day2['value'], 5)

        # An older version stays readable by number.
        old = self._get(f'/sites/{self.site_id}/reports/summary', self.accountant_headers, version=1)
        self.assertEqual(old.status_code, 200)
        detail = self._get(f'/sites/{self.site_id}', self.accountant_headers).get_json()['data']
        self.assertEqual([h['version'] for h in detail['history']], [2, 1])

    def test_withdraw_hides_the_site_month_again(self):
        self._release()
        response = self._post(f'/sites/{self.site_id}/withdraw', self.admin_headers)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()['data']['release'])
        self.assertEqual(self._get(f'/sites/{self.site_id}', self.accountant_headers).status_code, 404)
        self.assertEqual(self._get('/overview', self.accountant_headers).get_json()['data']['sites'], [])

    def test_only_admin_releases(self):
        response = self._post(f'/sites/{self.site_id}/release', self.accountant_headers)
        self.assertEqual(response.status_code, 403)

    # --- notes ---

    def test_notes_thread_between_admin_and_accountant(self):
        response = self._post(f'/sites/{self.site_id}/notes', self.admin_headers,
                              body='Alice left on the 20th', employee_id=self.alice_id)
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        # Before release the accountant cannot read or write them.
        self.assertEqual(self._get(f'/sites/{self.site_id}/notes', self.accountant_headers).status_code, 404)

        self._release()
        notes = self._get(f'/sites/{self.site_id}/notes', self.accountant_headers).get_json()['data']
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]['employee_name'], 'Alice A')
        self.assertEqual(notes[0]['author_role'], 'ADMIN')
        self.assertFalse(notes[0]['is_mine'])

        reply = self._post(f'/sites/{self.site_id}/notes', self.accountant_headers, body='Thanks, noted')
        self.assertEqual(reply.status_code, 201)
        notes = reply.get_json()['data']
        self.assertEqual([n['body'] for n in notes], ['Alice left on the 20th', 'Thanks, noted'])

        # The accountant cannot delete the admin's note, but can delete her own.
        admin_note, own_note = notes
        self.assertEqual(
            self.client.delete(f"/api/payroll-hub/notes/{admin_note['id']}", headers=self.accountant_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f"/api/payroll-hub/notes/{own_note['id']}", headers=self.accountant_headers).status_code,
            200,
        )

    def test_empty_note_is_refused(self):
        response = self._post(f'/sites/{self.site_id}/notes', self.admin_headers, body='   ')
        self.assertEqual(response.status_code, 400)

    # --- cards & download ---

    def test_card_tree_and_files(self):
        self._release()
        detail = self._get(f'/sites/{self.site_id}', self.accountant_headers).get_json()['data']
        self.assertEqual(len(detail['cards']), 1)
        self.assertEqual([c['id'] for c in detail['cards'][0]['cards']], [self.card_id])
        self.assertEqual(detail['contacts']['phone'], '972501234567')
        self.assertEqual(detail['contacts']['emails'], ['contractor@example.com'])

        file_response = self.client.get(f'/api/payroll-hub/cards/{self.card_id}/file', headers=self.accountant_headers)
        self.assertEqual(file_response.status_code, 200)
        self.assertEqual(file_response.data, PNG)
        rejected = self.client.get(f'/api/payroll-hub/cards/{self.rejected_id}/file', headers=self.accountant_headers)
        self.assertEqual(rejected.status_code, 404)

    def test_card_of_unreleased_site_is_hidden_from_accountant(self):
        response = self.client.get(f'/api/payroll-hub/cards/{self.card_id}/file', headers=self.accountant_headers)
        self.assertEqual(response.status_code, 404)
        admin = self.client.get(f'/api/payroll-hub/cards/{self.card_id}/file', headers=self.admin_headers)
        self.assertEqual(admin.status_code, 200)

    def test_zip_holds_reports_and_cards_of_released_sites(self):
        self.assertEqual(self._get('/download', self.accountant_headers).status_code, 404)
        self._release()
        response = self._get('/download', self.accountant_headers)
        self.assertEqual(response.status_code, 200)
        names = zipfile.ZipFile(BytesIO(response.data)).namelist()
        self.assertTrue(any('/reports/summary_' in n for n in names), names)
        cards = [n for n in names if '/work_cards/' in n]
        self.assertEqual(len(cards), 1, names)
        self.assertTrue(all(n.startswith('2026-02/') for n in names))

    # --- sending ---

    def test_send_whatsapp_logs_the_message(self):
        self._release()
        client = MagicMock()
        with patch('backend.app.api.payroll_hub.WhatsAppListenerClient.from_env', return_value=client):
            response = self._post(f'/sites/{self.site_id}/send', self.accountant_headers,
                                  channel='whatsapp', report_types=['summary'], body='hello')
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        client.send.assert_called_once_with(chat_id='972501234567@s.whatsapp.net', text='hello')
        self.assertEqual(client.send_document.call_count, 1)
        messages = response.get_json()['data']
        self.assertEqual(messages[0]['status'], 'SENT')
        self.assertEqual(messages[0]['channel'], 'WHATSAPP')
        self.assertEqual(len(messages[0]['attachments']), 1)

    def test_failed_send_is_logged(self):
        self._release()
        client = MagicMock()
        client.send.side_effect = RuntimeError('listener down')
        with patch('backend.app.api.payroll_hub.WhatsAppListenerClient.from_env', return_value=client):
            response = self._post(f'/sites/{self.site_id}/send', self.admin_headers,
                                  channel='WHATSAPP', report_types=['summary'])
        self.assertEqual(response.status_code, 502)
        message = PayrollMessage.query.filter_by(site_id=self.site.id).one()
        self.assertEqual(message.status, 'FAILED')

    def test_send_needs_a_release(self):
        response = self._post(f'/sites/{self.site_id}/send', self.admin_headers,
                              channel='EMAIL', report_types=['summary'])
        self.assertEqual(response.status_code, 409)

    def test_send_email_with_both_attachments(self):
        self._release()
        release = PayrollRelease.query.filter_by(site_id=self.site.id).one()
        types = ['summary'] if release.salary_error else ['summary', 'salary']
        with patch('backend.app.api.payroll_hub.send_email_with_attachments') as sender:
            response = self._post(f'/sites/{self.site_id}/send', self.admin_headers,
                                  channel='EMAIL', report_types=types)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        kwargs = sender.call_args.kwargs
        self.assertEqual(kwargs['to'], ['contractor@example.com'])
        self.assertEqual(len(kwargs['attachments']), len(types))


    # --- contractor replies ---

    def _send_whatsapp(self, site_id=None, client=None):
        client = client or MagicMock()
        client.get_listen_list.return_value = []
        with patch('backend.app.api.payroll_hub.WhatsAppListenerClient.from_env', return_value=client):
            response = self._post(f'/sites/{site_id or self.site_id}/send', self.admin_headers,
                                  channel='WHATSAPP', report_types=['summary'])
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return client

    @staticmethod
    def _ts(delta_seconds):
        return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).isoformat().replace('+00:00', 'Z')

    def test_send_follows_the_contractor_chat(self):
        self._release()
        client = self._send_whatsapp()
        client.register.assert_called_once_with('972501234567@s.whatsapp.net')

    def test_replies_are_read_back_and_filed_under_the_send(self):
        self._release()
        self._send_whatsapp()
        listener = MagicMock()
        listener.fetch_messages.return_value = [
            {'messageId': 'r1', 'timestamp': self._ts(60), 'sender': '972501234567', 'pushName': 'Kablan',
             'text': 'Got it, Alice is missing day 5', 'isGroup': False},
            {'messageId': 'r2', 'timestamp': self._ts(90), 'sender': '972501234567', 'text': None,
             'mediaType': 'image', 'isGroup': False},
            {'messageId': 'old', 'timestamp': self._ts(-3600), 'sender': '972501234567', 'text': 'before send'},
            {'messageId': 'other', 'timestamp': self._ts(60), 'sender': '972599999999', 'text': 'not the contractor'},
        ]
        with patch('backend.app.api.payroll_hub.WhatsAppListenerClient.from_env', return_value=listener):
            detail = self._get(f'/sites/{self.site_id}', self.accountant_headers).get_json()['data']
            # Reading again adds nothing twice.
            self._get(f'/sites/{self.site_id}', self.accountant_headers)
        replies = [m for m in detail['messages'] if m['direction'] == 'IN']
        self.assertEqual([r['body'] for r in replies], ['Got it, Alice is missing day 5', None])
        self.assertEqual(replies[0]['sender_name'], 'Kablan')
        self.assertEqual(replies[1]['attachments'], ['[image]'])
        sent = next(m for m in detail['messages'] if m['direction'] == 'OUT')
        self.assertEqual(replies[0]['reply_to_id'], sent['id'])
        self.assertEqual(PayrollMessage.query.filter_by(site_id=self.site.id, direction='IN').count(), 2)
        overview = self._get('/overview', self.accountant_headers).get_json()['data']
        self.assertEqual(overview['sites'][0]['reply_count'], 2)

    def test_reply_goes_to_the_latest_send_of_a_shared_contractor(self):
        self.site_b.contractor_id = self.contractor.id
        db.session.commit()
        self._release()
        self._post(f'/sites/{self.site_b_id}/release', self.admin_headers)
        self._send_whatsapp(self.site_id)
        latest = self._send_whatsapp(self.site_b_id)
        self.assertIsNotNone(latest)
        listener = MagicMock()
        listener.fetch_messages.return_value = [
            {'messageId': 'r9', 'timestamp': self._ts(30), 'sender': '972501234567', 'text': 'about site B'},
        ]
        with patch('backend.app.api.payroll_hub.WhatsAppListenerClient.from_env', return_value=listener):
            response = self._post(f'/sites/{self.site_id}/messages/sync', self.admin_headers)
        self.assertEqual(response.get_json()['data']['added'], 1)
        reply = PayrollMessage.query.filter_by(external_id='r9').one()
        self.assertEqual(str(reply.site_id), self.site_b_id)

    def test_listener_down_does_not_break_the_page(self):
        self._release()
        self._send_whatsapp()
        listener = MagicMock()
        listener.fetch_messages.side_effect = RuntimeError('down')
        with patch('backend.app.api.payroll_hub.WhatsAppListenerClient.from_env', return_value=listener):
            response = self._get(f'/sites/{self.site_id}', self.accountant_headers)
        self.assertEqual(response.status_code, 200)

    # --- files ---

    def _upload(self, headers, name='hours.xlsx', data=b'xlsx-bytes', site_id=None):
        form = {'processing_month': MONTH, 'file': (BytesIO(data), name)}
        if site_id:
            form['site_id'] = site_id
        return self.client.post('/api/payroll-hub/files', headers=headers, data=form, content_type='multipart/form-data')

    def test_month_folder_files(self):
        response = self._upload(self.accountant_headers)
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        files = response.get_json()['data']
        self.assertEqual(files[0]['file_name'], 'hours.xlsx')
        self.assertTrue(files[0]['can_delete'])
        months = self.client.get('/api/payroll-hub/months', headers=self.accountant_headers).get_json()['data']
        self.assertEqual(months[0]['file_count'], 1)

        download = self.client.get(f"/api/payroll-hub/files/{files[0]['id']}/download", headers=self.admin_headers)
        self.assertEqual(download.data, b'xlsx-bytes')

        admin_view = self._get('/files', self.admin_headers).get_json()['data']
        self.assertTrue(admin_view[0]['can_delete'])
        self.assertEqual(
            self.client.delete(f"/api/payroll-hub/files/{files[0]['id']}", headers=self.admin_headers).status_code, 200,
        )
        self.assertEqual(PayrollFile.query.filter_by(business_id=self.business_id).count(), 0)

    def test_accountant_cannot_delete_someone_elses_file(self):
        file_id = self._upload(self.admin_headers).get_json()['data'][0]['id']
        response = self.client.delete(f'/api/payroll-hub/files/{file_id}', headers=self.accountant_headers)
        self.assertEqual(response.status_code, 403)

    def test_file_type_is_checked(self):
        self.assertEqual(self._upload(self.admin_headers, name='run.exe').status_code, 400)
        self.assertEqual(self._upload(self.admin_headers, data=b'').status_code, 400)

    def test_site_folder_files_follow_the_release(self):
        self.assertEqual(self._upload(self.accountant_headers, site_id=self.site_id).status_code, 404)
        self._upload(self.admin_headers, name='site-notes.pdf', site_id=self.site_id)
        self._release()
        detail = self._get(f'/sites/{self.site_id}', self.accountant_headers).get_json()['data']
        self.assertEqual([f['file_name'] for f in detail['files']], ['site-notes.pdf'])
        self._upload(self.accountant_headers, name='month.csv')
        names = zipfile.ZipFile(BytesIO(self._get('/download', self.accountant_headers).data)).namelist()
        self.assertTrue(any(n.endswith('/files/site-notes.pdf') for n in names), names)
        self.assertIn('2026-02/files/month.csv', names)

if __name__ == '__main__':
    unittest.main()
