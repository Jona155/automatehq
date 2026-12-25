"""WhatsApp intake for apartments: feed -> reading -> matching -> drive folder.

The listener and the model are replaced by scripted ones; everything between
them is real.
"""
import io
import os
import unittest
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from dotenv import load_dotenv

load_dotenv()

from openpyxl import load_workbook

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.apartments import (
    Apartment, ApartmentGroup, ApartmentItem, ApartmentResident, ApartmentSite,
)
from backend.app.models.business import Business
from backend.app.models.drive import DriveFile
from backend.app.models.sites import Employee, Site
from backend.app.models.users import User
from backend.app.models.whatsapp import WhatsAppGroupConfig
from backend.app.repositories.business_repository import BusinessRepository
from backend.app.services.apartment_intake import feed, items, matcher
from backend.app.services.apartment_intake.reader import ModelReading, build_messages, Message
from backend.app.services.whatsapp_listener_client import WhatsAppNotConnectedError, WhatsAppNumberNotRegisteredError

MANAGER, WORKER, LANDLORD = '972501110001', '972501110002', '972501110003'
START = datetime(2026, 11, 20, 8, 0, tzinfo=timezone.utc)


def reading(category='UPDATE', **values):
    return ModelReading(**{'category': category, 'category_confidence': 0.95, 'apartment_confidence': 0,
                           'summary': 'תקציר', **values})


class FakeListener:
    def __init__(self):
        self.entries, self.media, self.registered = [], {}, []
        self.groups = {}

    def list_groups(self):
        return self.groups

    def register_group_feed(self, chat_id):
        self.registered.append(chat_id)
        return len(self.entries)

    def unregister_group_feed(self, chat_id):
        self.registered.remove(chat_id)

    def fetch_group_feed(self, chat_id, after, limit=50):
        return [e for e in self.entries if e['chatId'] == chat_id and e['cursor'] > after][:limit]

    def fetch_media(self, media_id):
        if media_id not in self.media:
            raise WhatsAppNumberNotRegisteredError('gone')
        return self.media[media_id]


class ApartmentIntakeTests(unittest.TestCase):
    def setUp(self):
        flags = patch.dict(os.environ, {'APARTMENTS_ENABLED': 'true', 'DRIVE_ENABLED': 'true'})
        flags.start()
        self.addCleanup(flags.stop)
        self.client = create_app().test_client()
        self.ctx = self.client.application.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        code = f'intake-{uuid.uuid4().hex[:8]}'
        self.business = self._add(Business(name=code, code=code)).id
        self.addCleanup(self._wipe)
        self.admin = self._user('ADMIN')
        self.operator = self._user('OPERATOR_MANAGER')
        self.accountant = self._user('ACCOUNTANT')
        self.field_manager = self._user('FIELD_MANAGER')

        self.tower = self._add(Site(business_id=self.business, site_name='מגדלי הים')).id
        self.herzl = self._apartment('הרצל 12', address='הרצל 12, חיפה', landlord_phone='050-1110003')
        self.weizmann = self._apartment('ויצמן 8', address='ויצמן 8, רחובות')
        self._add(ApartmentSite(apartment_id=self.weizmann, site_id=self.tower))
        worker = self._add(Employee(business_id=self.business, full_name='Wei', passport_id=uuid.uuid4().hex,
                                    phone_number=WORKER, site_id=self.tower)).id
        self._add(ApartmentResident(business_id=self.business, apartment_id=self.weizmann, employee_id=worker,
                                    move_in_date=datetime(2026, 1, 1).date()))
        self.chat = f'{uuid.uuid4().hex}@g.us'
        self._add(ApartmentGroup(business_id=self.business, chat_id=self.chat, chat_name='דירות', cursor=0))
        self.listener = FakeListener()
        self.readings = {}
        self.seen = []

    def _wipe(self):
        db.session.rollback()
        BusinessRepository().hard_delete(self.business)

    def _add(self, row):
        db.session.add(row)
        db.session.commit()
        return row

    def _apartment(self, name, **extra):
        return self._add(Apartment(business_id=self.business, name=name, **extra)).id

    def _user(self, role):
        user = self._add(User(business_id=self.business, full_name=role, role=role, password_hash='x',
                              email=f'{uuid.uuid4().hex}@example.com'))
        return {'Authorization': f'Bearer {encode_auth_token(str(user.id))}'}

    def send(self, text=None, read=None, sender=MANAGER, data=None, minutes=0, **entry):
        """One group message; ``read`` is what the model will say about it."""
        message_id = entry.pop('messageId', uuid.uuid4().hex)
        if data is not None:
            media_id = uuid.uuid4().hex
            self.listener.media[media_id] = data
            entry = {'mediaType': 'image', 'mimetype': 'image/jpeg', 'mediaId': media_id, **entry}
        self.listener.entries.append({
            'chatId': self.chat, 'eventType': 'message', 'messageId': message_id, 'sender': sender,
            'timestamp': (START + timedelta(minutes=minutes)).isoformat().replace('+00:00', 'Z'),
            'pushName': 'Someone', 'text': text, 'cursor': len(self.listener.entries) + 1, **entry})
        self.readings[(text, bytes(data) if data else None)] = read
        return message_id

    def read(self, message):
        self.seen.append(message)
        result = self.readings[(message.text, message.data)]
        if isinstance(result, Exception):
            raise result
        return result

    def run_intake(self):
        stored = feed.poll(self.listener, business_id=self.business)
        items.process_new(self.read, transcribe=lambda data, kind: data.decode(), business_id=self.business)
        return stored

    def item(self, message_id):
        return ApartmentItem.query.filter_by(business_id=self.business, message_id=message_id).one()

    def call(self, method, path, body=None, headers=None, status=200):
        response = self.client.open(f'/api{path}', method=method, json=body, headers=headers or self.admin)
        self.assertEqual(response.status_code, status, response.get_data()[:300])
        return response if response.mimetype != 'application/json' else response.get_json().get('data')

    # ----- the receipt's way to the drive -----

    def test_receipt_is_filed_in_the_month_it_is_dated(self):
        sent = self.send('חשמל הרצל 12', reading('EXPENSE', summary='חשבון חשמל', vendor='חברת החשמל', amount=412.5,
                                                 document_date='2026-10-28'), data=b'jpeg')
        self.assertEqual(self.run_intake(), 1)
        item = self.item(sent)
        self.assertEqual((item.state, item.apartment_id, item.matched_by), ('FILED', self.herzl, 'TEXT'))

        months = self.call('GET', f'/drive/apartments/{self.herzl}/months', headers=self.accountant)
        self.assertEqual(months['months'], [{'month': '2026-10', 'files': 1, 'expenses': 412.5}])
        folder = self.call('GET', f'/drive/apartments/{self.herzl}/months/2026-10', headers=self.accountant)
        self.assertEqual([f['title'] for f in folder['folders']], ['קבלות וחשבוניות'])
        file = folder['folders'][0]['files'][0]
        self.assertEqual(file['file_name'], 'קבלה - חברת החשמל - 2026-10-28.jpg')
        self.assertEqual((file['amount'], file['can_delete']), (412.5, False))
        self.assertEqual(self.call('GET', f"/drive/files/{file['id']}/download", headers=self.accountant).data, b'jpeg')
        self.call('DELETE', f"/drive/files/{file['id']}", status=409)

        archive = zipfile.ZipFile(io.BytesIO(self.call('GET', f'/drive/apartments/{self.herzl}/months/2026-10/zip').data))
        self.assertEqual(sorted(archive.namelist()), [
            'הרצל_12_2026-10/הוצאות - הרצל_12 - 2026-10.xlsx',
            'הרצל_12_2026-10/קבלות וחשבוניות/קבלה - חברת החשמל - 2026-10-28.jpg'])

    def test_expenses_sheet_counts_receipts_without_a_file_and_never_runs_formulas(self):
        self.send('שילמתי לאינסטלטור 300 הרצל 12', reading('EXPENSE', vendor='=HYPERLINK("http://x")', amount=300))
        self.send('נייר לויצמן 8', reading('EXPENSE', vendor='סופר', amount=80))
        self.run_intake()
        book = load_workbook(io.BytesIO(self.call('GET', '/drive/apartments/expenses/2026-11').data))
        rows = list(book.active.iter_rows(values_only=True))
        self.assertEqual([(r[0], r[4]) for r in rows[1:]], [('הרצל 12', 300), ('ויצמן 8', 80), ('סה"כ', '=SUM(E2:E3)')])
        vendor = next(row[2] for row in book.active.iter_rows() if row[2].value and 'HYPERLINK' in str(row[2].value))
        self.assertEqual(vendor.data_type, 's')

    def test_who_sees_apartment_folders(self):
        self.send('הרצל 12', reading('DOCUMENT'), data=b'x')
        self.run_intake()
        path = f'/drive/apartments/{self.herzl}/months/2026-11'
        file_id = self.call('GET', path)['folders'][0]['files'][0]['id']
        self.assertTrue(self.call('GET', path, headers=self.operator))
        for blocked in ('/drive/apartments', path, '/drive/apartments/expenses/2026-11', f'/drive/files/{file_id}/download'):
            self.call('GET', blocked, headers=self.field_manager, status=404)
        with patch.dict(os.environ, {'APARTMENTS_ENABLED': 'false'}):
            self.call('GET', '/drive/apartments', status=404)
            self.assertFalse(self.call('GET', '/drive/status')['can_see_apartments'])

    def test_file_waiting_for_review_is_in_no_folder(self):
        sent = self.send(None, reading('EXPENSE', amount=99), data=b'x')
        self.run_intake()
        self.assertEqual(self.item(sent).state, 'REVIEW')
        file = DriveFile.query.filter_by(item_id=self.item(sent).id).one()
        self.call('GET', f'/drive/files/{file.id}/download', status=404)
        self.assertEqual(self.call('GET', f'/apartments/items/{self.item(sent).id}/file').data, b'x')
        self.assertEqual(sum(a['file_count'] for a in self.call('GET', '/drive/apartments')), 0)
        self.call('GET', '/drive/sites')  # files without a site do not disturb the site folders

    def test_files_added_by_hand(self):
        path = f'/api/drive/apartments/{self.herzl}/months/2026-11/files'
        def upload(headers):
            return self.client.post(path, data={'file': (io.BytesIO(b'pdf'), 'חוזה.pdf')}, headers=headers)
        self.assertEqual(upload(self.operator).status_code, 403)
        response = upload(self.admin)
        self.assertEqual(response.status_code, 201)
        file = response.get_json()['data'][0]
        self.assertEqual((file['file_name'], file['can_delete']), ('חוזה.pdf', True))
        self.call('DELETE', f"/drive/files/{file['id']}")

    # ----- which apartment -----

    def test_matching(self):
        def found(**values):
            result = matcher.match(matcher.load_directory(self.business), **values)
            return result.apartment_id, result.by, result.sure
        nothing = (None, None, False)
        self.assertEqual(found(text='יש נזילה בהרצל 12!'), (self.herzl, 'TEXT', True))
        self.assertEqual(found(text='הרצל 120'), nothing)
        self.assertEqual(found(text='הרצל 12 וגם ויצמן 8', model_apartment_id=self.herzl, model_confidence=1), nothing)
        self.assertEqual(found(text='הדוד באתר מגדלי הים'), (self.weizmann, 'SITE', True))
        self.assertEqual(found(text='no water', sender_phone=WORKER, category='ISSUE'), (self.weizmann, 'SENDER', True))
        self.assertEqual(found(text='', sender_phone=WORKER, category='EXPENSE'), (self.weizmann, 'SENDER', False))
        self.assertEqual(found(sender_phone=LANDLORD, category='ISSUE'), (self.herzl, 'SENDER', True))
        self.assertEqual(found(model_apartment_id=self.herzl, model_confidence=0.9), (self.herzl, 'MODEL', True))
        self.assertEqual(found(model_apartment_id=self.herzl, model_confidence=0.5), (self.herzl, 'MODEL', False))
        self.assertEqual(found(text='ויצמן 8', linked=self.herzl, linked_by='QUOTE'), (self.weizmann, 'TEXT', True))
        inner = self._apartment('הרצל 12 דירה 4')
        numbered = self._apartment('7')
        self.assertEqual(found(text='הרצל 12 דירה 4'), (inner, 'TEXT', True))
        self.assertEqual(found(text='שילמנו 7 שקלים'), nothing)
        self.assertEqual(found(text='בדירה 7 אין חשמל'), (numbered, 'TEXT', True))
        db.session.get(Apartment, self.herzl).status = 'CLOSED'
        db.session.commit()
        self.assertEqual(found(text='הרצל 12'), nothing)

    def test_photo_then_text_suggests_the_apartment(self):
        photo = self.send(None, reading('ISSUE'), data=b'x')
        self.run_intake()
        self.assertIsNone(self.item(photo).apartment_id)
        self.send('זה מהרצל 12', reading('UPDATE'), minutes=2)
        late = self.send('עוד משהו', reading('ISSUE'), minutes=30)
        self.run_intake()
        self.assertEqual((self.item(photo).state, self.item(photo).apartment_id), ('REVIEW', self.herzl))
        self.assertIsNone(self.item(late).apartment_id)

    def test_album_shares_its_caption(self):
        first = self.send(None, reading('ISSUE'), data=b'1', albumId='a')
        self.send('ויצמן 8', reading('ISSUE'), data=b'2', albumId='a')
        self.run_intake()
        self.assertEqual((self.item(first).state, self.item(first).apartment_id, self.item(first).matched_by),
                         ('FILED', self.weizmann, 'ALBUM'))
        self.assertEqual(self.call('GET', '/apartments/items')['counts']['issues'], 1)
        self.call('PUT', f'/apartments/items/{self.item(first).id}', {'done': True})
        self.assertEqual(self.call('GET', '/apartments/items')['counts']['issues'], 0)

    def test_answer_follows_the_quoted_message(self):
        issue = self.send('נזילה בהרצל 12', reading('ISSUE'))
        answer = self.send('טופל, עלה 250', reading('EXPENSE', amount=250), quotedMessageId=issue, minutes=600)
        self.run_intake()
        self.assertEqual((self.item(answer).apartment_id, self.item(answer).matched_by), (self.herzl, 'QUOTE'))

    # ----- when it is not simple -----

    def test_what_goes_to_review_and_what_is_ignored(self):
        cases = [
            (self.send('תודה רבה', reading('OTHER')), 'IGNORED', None),
            (self.send('מחר אין עבודה', reading('UPDATE')), 'IGNORED', None),
            (self.send('עובר מהרצל 12 לויצמן 8', reading('UPDATE')), 'REVIEW', 'מוזכרות כמה דירות'),
            (self.send('קבלה הרצל 12', reading('EXPENSE')), 'REVIEW', 'לא זוהה סכום'),
            (self.send('הרצל 12 אולי', reading('ISSUE', category_confidence=0.4)), 'REVIEW', 'לא ברור מה סוג ההודעה'),
            (self.send('הרצל 12 קובץ', reading('EXPENSE', amount=5), mediaType='document', mediaError='too_large'),
             'REVIEW', 'הקובץ לא התקבל, כדאי לבקש לשלוח שוב'),
            (self.send('הרצל 12 מינוס', reading('EXPENSE', amount=-5)), 'REVIEW', 'לא זוהה סכום'),
        ]
        self.run_intake()
        for sent, state, reason in cases:
            self.assertEqual((self.item(sent).state, self.item(sent).review_reason), (state, reason), self.item(sent).text)

    def test_same_bill_twice_is_not_counted_twice(self):
        bill = reading('EXPENSE', amount=412.5, document_date='2026-11-02')
        self.send('מים הרצל 12', bill, data=b'1')
        again = self.send('שוב מים הרצל 12', bill, data=b'2')
        self.run_intake()
        self.assertEqual(self.item(again).state, 'REVIEW')

    def test_dates_that_make_no_sense_are_dropped(self):
        sent = self.send('הרצל 12', reading('EXPENSE', amount=1, document_date='2062-11-02'))
        self.run_intake()
        self.assertIsNone(self.item(sent).document_date)

    def test_voice_note_is_transcribed(self):
        sent = self.send(None, None, data='אין מים חמים בהרצל 12'.encode(), mediaType='voice', mimetype='audio/ogg')
        self.readings[('אין מים חמים בהרצל 12', 'אין מים חמים בהרצל 12'.encode())] = reading('ISSUE')
        self.run_intake()
        self.assertEqual((self.item(sent).apartment_id, self.item(sent).text), (self.herzl, 'אין מים חמים בהרצל 12'))

    def test_model_down_retries_then_asks_a_person(self):
        sent = self.send('נזילה בהרצל 12', RuntimeError('down'))
        self.run_intake()
        self.assertEqual((self.item(sent).state, self.item(sent).attempts), ('NEW', 1))
        with patch.object(items, 'RETRY_AFTER', timedelta(0)):
            self.run_intake()
        item = self.item(sent)
        self.assertEqual((item.state, item.apartment_id, item.attempts), ('REVIEW', self.herzl, 3))

    def test_daily_limit_stops_reading_not_storing(self):
        with patch.object(items, 'MAX_READINGS_PER_DAY', 1):
            self.send('הרצל 12 א', reading('ISSUE'))
            second = self.send('הרצל 12 ב', reading('ISSUE'), minutes=1)
            self.run_intake()
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(self.item(second).state, 'REVIEW')

    def test_edit_and_delete(self):
        sent = self.send('נזילה בהרצל 12', reading('ISSUE'), data=b'x')
        self.run_intake()
        self.send('נזילה בויצמן 8', eventType='edit', targetMessageId=sent)
        self.readings[('נזילה בויצמן 8', b'x')] = reading('ISSUE')
        self.run_intake()
        self.assertEqual(self.item(sent).apartment_id, self.weizmann)
        self.send(eventType='delete', targetMessageId=sent)
        self.run_intake()
        self.assertEqual(self.item(sent).state, 'IGNORED')
        self.assertIsNone(DriveFile.query.filter_by(item_id=self.item(sent).id).one().apartment_id)

    def test_deleting_in_the_group_does_not_undo_a_person(self):
        sent = self.send('קבלה הרצל 12', reading('EXPENSE', amount=5))
        self.run_intake()
        self.call('PUT', f'/apartments/items/{self.item(sent).id}', {'amount': 6})
        self.send(eventType='delete', targetMessageId=sent)
        self.run_intake()
        self.assertEqual(self.item(sent).state, 'FILED')

    def test_feed_repeats_and_outages(self):
        self.send('תודה', reading('OTHER'))
        self.assertEqual(self.run_intake(), 1)
        ApartmentGroup.query.filter_by(chat_id=self.chat).one().cursor = 0
        db.session.commit()
        self.assertEqual(self.run_intake(), 0)
        with patch.object(self.listener, 'fetch_group_feed', side_effect=WhatsAppNotConnectedError('down')):
            self.assertEqual(feed.poll(self.listener, business_id=self.business), 0)
        self.send('לא נשמר', reading('OTHER'), data=b'x')
        self.listener.media.clear()
        self.run_intake()
        self.assertEqual(ApartmentItem.query.filter_by(business_id=self.business, text='לא נשמר').one().media_error, 'expired')

    # ----- a person settles it -----

    def test_review_then_file_and_correct(self):
        sent = self.send(None, reading('EXPENSE', amount=99, vendor='טמבור'), data=b'x')
        self.run_intake()
        path = f'/apartments/items/{self.item(sent).id}'
        listed = self.call('GET', '/apartments/items?view=review')
        self.assertEqual((len(listed['items']), listed['counts']), (1, {'review': 1, 'issues': 0}))
        self.call('PUT', path, {'apartment_id': None}, status=400)
        self.call('PUT', path, {'apartment_id': 'nope'}, status=400)
        self.call('PUT', path, {'apartment_id': str(self.herzl)}, headers=self.operator, status=403)
        saved = self.call('PUT', path, {'apartment_id': str(self.herzl), 'amount': 120, 'document_date': '2026-11-03'})
        self.assertEqual((saved['state'], saved['amount'], saved['apartment_name']), ('FILED', 120, 'הרצל 12'))
        self.call('PUT', path, {'apartment_id': str(self.weizmann)})
        self.assertEqual(self.call('GET', f'/drive/apartments/{self.herzl}/months')['months'], [])
        self.assertEqual(len(self.call('GET', f'/drive/apartments/{self.weizmann}/months')['months']), 1)
        self.call('PUT', path, {'category': 'OTHER'})
        self.assertEqual(self.call('GET', f'/drive/apartments/{self.weizmann}/months')['months'], [])

    def test_issue_is_open_until_done(self):
        sent = self.send('no water', reading('ISSUE'), sender=WORKER)
        self.run_intake()
        apartment = next(a for a in self.call('GET', '/apartments') if a['id'] == str(self.weizmann))
        self.assertEqual(apartment['open_issues'], 1)
        self.call('PUT', f'/apartments/items/{self.item(sent).id}', {'done': True})
        self.assertEqual(self.call('GET', '/apartments/items?view=issues')['items'], [])
        # Closing an issue does not lock it against later edits in the group.
        self.assertIsNone(self.item(sent).reviewed_by_user_id)

    # ----- the groups -----

    def test_linking_groups(self):
        self.listener.groups = {'new@g.us': 'דירות צפון', 'cards@g.us': 'כרטיסים', self.chat: 'דירות'}
        self._add(WhatsAppGroupConfig(business_id=self.business, chat_id='cards@g.us', chat_name='x'))
        with patch.object(feed.WhatsAppListenerClient, 'from_env', return_value=self.listener):
            self.assertEqual(self.call('GET', '/apartments/groups/available'), [{'chat_id': 'new@g.us', 'name': 'דירות צפון'}])
            self.call('POST', '/apartments/groups', {'chat_id': 'cards@g.us'}, status=409)
            self.call('POST', '/apartments/groups', {'chat_id': 'other@g.us'}, status=404)
            self.call('POST', '/apartments/groups', {'chat_id': 'new@g.us'}, headers=self.operator, status=403)
            groups = self.call('POST', '/apartments/groups', {'chat_id': 'new@g.us'}, status=201)
            self.assertEqual([group['name'] for group in groups], ['דירות', 'דירות צפון'])
            self.assertEqual(self.listener.registered, ['new@g.us'])
            self.call('DELETE', f"/apartments/groups/{groups[1]['id']}")
            self.assertEqual(self.listener.registered, [])
            with patch.object(self.listener, 'register_group_feed', side_effect=WhatsAppNumberNotRegisteredError('404')):
                self.call('POST', '/apartments/groups', {'chat_id': 'new@g.us'}, status=502)

    # ----- what the model is given -----

    def test_prompt_is_bounded_and_offers_only_open_apartments(self):
        self.send('א' * 3000 + ' הרצל 12', reading('OTHER'))
        self.readings = {(key[0][:4000], key[1]): value for key, value in self.readings.items()}
        self.run_intake()
        self.assertEqual(self.seen[0].apartments, ['הרצל 12 | address: הרצל 12, חיפה',
                                                   'ויצמן 8 | address: ויצמן 8, רחובות | work sites: מגדלי הים'])
        prompt = build_messages(Message(text='x' * 9000, sent_at=START, apartments=['A']), [b'page'])[1]['content']
        self.assertLess(len(prompt[0]['text']), 1700)
        self.assertEqual(prompt[1]['type'], 'image_url')


if __name__ == '__main__':
    unittest.main()
