"""Check-ins: a morning and an evening question, reminders, the sick-day
question and the language of the messages — planned, sent and read end to end
with a fake listener and a fake model."""
import os
import unittest
import uuid
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import patch

from dotenv import load_dotenv

load_dotenv()

from backend.app import create_app, db
from backend.app.auth_utils import encode_auth_token
from backend.app.models.business import Business
from backend.app.models.checkins import (
    LANGUAGES, CheckinChannelState, CheckinDayReport, CheckinEmployeeState, CheckinMessage, CheckinPrompt,
    CheckinSettings,
)
from backend.app.models.sites import Employee, Site
from backend.app.models.users import User
from backend.app.repositories.business_repository import BusinessRepository
from backend.app.services.checkins import inbox, interpreter, live_view, scheduler, sender, texts, time_parser as tp
from backend.app.services.checkins.interpreter import CLARIFY, DECLINE, RECORD, Context, ModelReading
from backend.app.services.missing_cards_service import _LOCAL_TZ
from backend.app.services.whatsapp_listener_client import WhatsAppNotConnectedError, WhatsAppSendUncertainError

DAY = date(2026, 12, 22)   # a Tuesday


def at(hour, minute=0, day=DAY):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=_LOCAL_TZ)


def model(intent, start=None, end=None, confidence=0.95, reason='test'):
    return ModelReading(intent=intent, start=start, end=end, confidence=confidence, reason=reason)


class SingleTimeDecisionTests(unittest.TestCase):
    def decide(self, text, reading, asked, sent_at, known_start=None, recent=(), sick_asked=False):
        ctx = Context(text=text, work_date=DAY, sent_at=sent_at, recent_days=list(recent), asked=asked,
                      known_start=known_start, sick_asked=sick_asked)
        code = tp.read_reply(text, work_date=DAY, sent_at=sent_at.replace(tzinfo=None))
        return interpreter.decide(reading, code, ctx)

    def test_a_start_time_alone(self):
        got = self.decide('7', model('WORKED', '07:00'), 'START', at(7, 10))
        self.assertEqual((got.action, got.part, got.start, got.end, got.hours), (RECORD, 'START', time(7), None, None))
        # Not started yet when answering: still what they wrote.
        self.assertEqual(self.decide('8', model('WORKED', '08:00'), 'START', at(7, 10)).start, time(8))
        # Sinhala around the digits changes nothing, and words alone are the model's to read.
        self.assertEqual(self.decide('මම 7.30 ට පටන් ගත්තා', model('WORKED', '07:30'), 'START', at(7, 40)).start, time(7, 30))
        self.assertEqual(self.decide('seven', model('WORKED', '07:00'), 'START', at(7, 10)).action, RECORD)
        self.assertEqual(self.decide('seven', model('WORKED', '07:00', confidence=0.5), 'START', at(7, 10)).action, CLARIFY)
        # A time that is not in the reply is refused, as for a whole day.
        self.assertEqual(self.decide('7', model('WORKED', '08:00'), 'START', at(7, 10)).action, CLARIFY)
        # The evening reading of a morning answer needs an earlier day to go by.
        self.assertEqual(self.decide('7', model('WORKED', '19:00'), 'START', at(7, 10)).action, CLARIFY)
        nights = [(date(2026, 12, 21), '19:00-07:00')]
        self.assertEqual(self.decide('7', model('WORKED', '19:00'), 'START', at(7, 10), recent=nights).start, time(19))
        # Answered late, both readings have passed: asked, with both offered.
        late = self.decide('7', model('WORKED', '07:00'), 'START', at(20, 0))
        self.assertEqual((late.action, late.options), (CLARIFY, ((time(7), None), (time(19), None))))

    def test_a_finish_time_alone_is_read_against_the_start(self):
        got = self.decide('5', model('WORKED', None, '17:00'), 'END', at(19, 5), known_start=time(7))
        self.assertEqual((got.action, got.part, got.start, got.end, got.hours), (RECORD, 'END', None, time(17), 10.0))
        # The model may repeat the start it was told about.
        self.assertEqual(self.decide('5', model('WORKED', '07:00', '17:00'), 'END', at(19, 5), known_start=time(7)).part, 'END')
        # 05:00 would be a 22-hour day: not what "5" means after a 07:00 start.
        self.assertEqual(self.decide('5', model('WORKED', None, '05:00'), 'END', at(19, 5), known_start=time(7)).action, CLARIFY)
        # Both times given anyway: the whole day, checked as always.
        whole = self.decide('7 to 5', model('WORKED', '07:00', '17:00'), 'END', at(19, 5), known_start=time(8))
        self.assertEqual((whole.part, whole.start, whole.end, whole.hours), (None, time(7), time(17), 10.0))

    def test_one_time_is_not_a_day_when_both_were_asked(self):
        self.assertEqual(self.decide('7', model('WORKED', '07:00'), 'BOTH', at(19, 5)).action, CLARIFY)
        self.assertEqual(self.decide('5', model('WORKED', None, '17:00'), 'BOTH', at(19, 5)).action, CLARIFY)

    def test_no_means_something_only_after_the_sick_day_question(self):
        self.assertEqual(self.decide('no', model('NO'), 'START', at(8, 20), sick_asked=True).action, DECLINE)
        self.assertEqual(self.decide('no', model('NO'), 'START', at(8, 20)).action, CLARIFY)
        self.assertEqual(self.decide('ඔව්', model('SICK'), 'START', at(8, 20), sick_asked=True).kind, tp.SICK)

    def test_the_model_is_told_what_was_asked(self):
        ctx = Context(text='5', work_date=DAY, sent_at=at(19, 5), asked='END', known_start=time(7),
                      question=texts.for_model('END', True, False))
        content = interpreter.build_messages(ctx)[1]['content']
        self.assertIn('Asked for: the finish time only (start already recorded: 07:00)', content)
        sick = Context(text='yes', work_date=DAY, sent_at=at(8, 20), asked='START', sick_asked=True,
                       question=texts.for_model('START', False, True))
        self.assertIn('Would you like to report a sick day', interpreter.build_messages(sick)[1]['content'])


class TextsTests(unittest.TestCase):
    def test_every_text_exists_in_every_language(self):
        for key in texts.KEYS:
            for lang in LANGUAGES:
                self.assertTrue(texts._TEXTS[key].get(lang), (key, lang))

    def test_every_message_can_be_built(self):
        for lang in LANGUAGES:
            for kind in ('DAY', 'START', 'END'):
                for known in (False, True):
                    question = texts.question_text(lang, kind, 'Nimal Perera', 'Acme', DAY, known)
                    self.assertIn('Nimal', question)
                    self.assertNotIn('{', question)
                    self.assertTrue(texts.reminder_text(lang, kind, known))
            self.assertNotIn(' ,', texts.question_text(lang, 'START', '', 'Acme', DAY))
            for kind, start, end, hours in ((tp.WORKED, time(7), time(16), 9.0), (tp.WORKED, time(7), None, None),
                                            (tp.WORKED, None, time(16), None), (tp.SICK, None, None, None),
                                            (tp.VACATION, None, None, None), (tp.NOT_WORKED, None, None, None)):
                self.assertNotIn('{', texts.echo_text(lang, DAY, kind, start, end, hours))
            for asked in ('BOTH', 'START', 'END'):
                self.assertNotIn('{', texts.clarify_text(lang, DAY, asked))
            self.assertIn('07:00', texts.clarify_text(lang, DAY, 'START', ((time(7), None), (time(19), None))))
            self.assertIn('02:00–10:00', texts.clarify_text(lang, DAY, 'BOTH', ((time(2), time(10)), (time(14), time(22)))))
        self.assertIn('07:00–16:00 (පැය 9)', texts.echo_text('si', DAY, tp.WORKED, time(7), time(16), 9.0))
        # An unknown language falls back to English instead of failing a send.
        self.assertEqual(texts.text('handed_over', 'xx'), texts.text('handed_over', 'en'))


class Listener:
    def __init__(self):
        self.feed, self.sent, self.error = [], [], None

    def send(self, chat_id, text):
        if self.error:
            raise self.error
        self.sent.append((chat_id, text))
        return f'OUT{uuid.uuid4().hex[:6]}{len(self.sent)}'

    def fetch_direct(self, after=None, limit=100):
        return [e for e in self.feed if after is None or e['cursor'] > after][:limit]

    def to(self, chat_id):
        return [text for chat, text in self.sent if chat == chat_id]


class TwoQuestionTests(unittest.TestCase):
    def setUp(self):
        sender._retry_not_before = None
        self.patches = [patch.dict(os.environ, {'CHECKINS_ENABLED': 'true'}), patch.object(sender, '_sleep', lambda _: None)]
        for item in self.patches:
            item.start()
        self.app = create_app()
        self.http = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()
        suffix = uuid.uuid4().hex[:8]
        digits = str(int(suffix, 16))[-6:].zfill(6)
        self.suffix, self.channel = suffix, f'TEST-{suffix}'
        self.business = Business(name=f'Two {suffix}', code=f'two-{suffix}', is_active=True)
        db.session.add(self.business)
        db.session.flush()
        self.site = Site(business_id=self.business.id, site_name=f'Yard {suffix}', is_active=True)
        self.admin = User(business_id=self.business.id, full_name='Admin', role='ADMIN', password_hash='n/a',
                          email=f'admin-{suffix}@example.com', is_active=True)
        db.session.add_all([self.site, self.admin])
        db.session.flush()
        self.alice = Employee(business_id=self.business.id, site_id=self.site.id, full_name='Alice Stone',
                              passport_id=f'A{suffix}', phone_number=f'0521{digits}', is_active=True)
        self.bob = Employee(business_id=self.business.id, site_id=self.site.id, full_name='Bob Reed',
                            passport_id=f'B{suffix}', phone_number=f'0522{digits}', is_active=True)
        db.session.add_all([self.alice, self.bob])
        db.session.add(CheckinSettings(
            business_id=self.business.id, mode='ALL_SITES', dry_run=False, morning_enabled=True,
            morning_ask_time=time(7, 0), ask_time=time(19, 0), reminder_minutes=30, sick_question=True, language='si'))
        db.session.commit()
        self.business_id = self.business.id
        self.headers = {'Authorization': f'Bearer {encode_auth_token(self.admin.id)}'}
        self.listener = Listener()
        self.readings, self.calls, self.cursor = [], [], 0

    def tearDown(self):
        db.session.rollback()
        try:
            CheckinChannelState.query.filter_by(channel=self.channel).delete()
            db.session.commit()
            BusinessRepository().hard_delete(self.business_id)
        finally:
            self.ctx.pop()
            for item in self.patches:
                item.stop()

    # --- helpers ---
    def settings(self, **changes):
        row = CheckinSettings.query.filter_by(business_id=self.business_id).one()
        for key, value in changes.items():
            setattr(row, key, value)
        db.session.commit()
        return row

    def tick(self, now):
        """What the worker does every minute."""
        scheduler.plan_due(now, business_id=self.business_id)
        sent = sender.send_due(now, client=self.listener, business_id=self.business_id)
        followed = sender.send_followups(now, client=self.listener, business_id=self.business_id, channel=self.channel)
        return {**sent, **followed}

    def prompt(self, employee, kind):
        db.session.expire_all()
        return CheckinPrompt.query.filter_by(employee_id=employee.id, work_date=DAY, kind=kind).first()

    def chat(self, employee):
        return self.prompt(employee, 'START').chat_id if self.prompt(employee, 'START') else self.prompt(employee, 'END').chat_id

    def reply(self, employee, text, when, reading=None, quoted=None, read=True):
        self.cursor += 1
        entry = {'timestamp': when.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z'),
                 'chatId': self.chat(employee), 'isGroup': False, 'sender': 'x', 'eventType': 'message', 'text': text,
                 'messageId': f'IN{self.suffix}{self.cursor}', 'cursor': self.cursor}
        if quoted:
            entry['quotedMessageId'] = quoted
        self.listener.feed.append(entry)
        if reading is not None:
            self.readings.append(reading)
        return inbox.poll(client=self.listener, reader=self.reader, channel=self.channel) if read else None

    def reader(self, ctx):
        self.calls.append(ctx)
        return self.readings.pop(0), {'model': 'fake', 'prompt_tokens': 10, 'completion_tokens': 5}

    def report(self, employee):
        db.session.expire_all()
        return CheckinDayReport.query.filter_by(employee_id=employee.id).first()

    def last_to(self, employee):
        return self.listener.to(self.chat(employee))[-1]

    # --- the day as the customer described it ---
    def test_morning_start_then_evening_finish(self):
        self.assertEqual(self.tick(at(6, 59))['sent'], 0)
        self.assertEqual(self.tick(at(7, 1))['sent'], 2)
        self.assertEqual(self.tick(at(7, 2))['sent'], 0)          # once
        morning = self.last_to(self.alice)
        self.assertIn('සුබ උදෑසනක් Alice!', morning)
        self.assertIn('වැඩ පටන් ගත්තේ කීයටද', morning)
        self.assertIn(self.business.name, morning)
        self.assertEqual(self.prompt(self.alice, 'START').status, 'SENT')
        self.assertIsNone(self.prompt(self.alice, 'END'))

        self.reply(self.alice, '7', at(7, 10), model('WORKED', '07:00'))
        day = self.report(self.alice)
        self.assertEqual((day.from_time, day.to_time, day.total_hours, day.state), (time(7), None, None, 'CONFIRMED'))
        self.assertIn('වැඩ ආරම්භය 07:00', self.last_to(self.alice))
        self.assertEqual((self.calls[0].asked, self.calls[0].known_start), ('START', None))
        # She answered: no reminder for her. Bob did not: one for him.
        self.assertEqual(self.tick(at(7, 25))['reminder'], 0)
        self.assertEqual(self.tick(at(7, 32))['reminder'], 1)
        self.assertEqual(len(self.listener.to(self.chat(self.alice))), 2)

        # Evening: only the finish is asked of someone whose start is known.
        self.assertEqual(self.tick(at(19, 1))['sent'], 2)
        evening = self.last_to(self.alice)
        self.assertIn('සුබ සන්ධ්‍යාවක් Alice!', evening)
        self.assertIn('අවසන් කළේ කීයටද', evening)
        self.assertNotIn('පටන් ගත්තේ', evening)
        self.assertIn('පටන් ගත්තේ සහ අවසන් කළේ', self.last_to(self.bob))   # Bob is asked for both
        self.reply(self.alice, '5', at(19, 10), model('WORKED', None, '17:00'))
        day = self.report(self.alice)
        self.assertEqual((day.from_time, day.to_time, float(day.total_hours)), (time(7), time(17), 10.0))
        self.assertIn('07:00–17:00 (පැය 10)', self.last_to(self.alice))
        self.assertEqual((self.calls[1].asked, self.calls[1].known_start), ('END', time(7)))
        self.assertEqual({self.prompt(self.alice, k).status for k in ('START', 'END')}, {'ANSWERED'})
        # Bob answers the evening question with the whole day.
        self.reply(self.bob, '7 to 5', at(19, 20), model('WORKED', '07:00', '17:00'))
        self.assertEqual(float(self.report(self.bob).total_hours), 10.0)
        self.assertEqual(self.calls[2].asked, 'BOTH')
        # Each employee counts once however many questions they got.
        data = self.http.get('/api/checkins/settings', headers=self.headers).get_json()['data']
        self.assertEqual(data['usage']['per_employee_per_day'], 5)

    def test_silence_gets_one_reminder_then_the_sick_day_question(self):
        self.tick(at(7, 1))
        self.assertEqual(self.tick(at(7, 20)), {'sent': 0, 'failed': 0, 'skipped': 0, 'reminder': 0, 'sick_question': 0})
        self.assertEqual(self.tick(at(7, 31))['reminder'], 2)
        self.assertIn('මතක් කිරීමක්', self.last_to(self.alice))
        self.assertEqual(self.tick(at(7, 45))['reminder'], 0)                    # one reminder only
        self.assertEqual(self.tick(at(8, 0))['sick_question'], 0)               # half an hour after the reminder
        self.assertEqual(self.tick(at(8, 2))['sick_question'], 2)
        self.assertIn('අසනීප නිවාඩු දිනයක් වාර්තා කිරීමට අවශ්‍යද', self.last_to(self.alice))
        for later in (at(8, 10), at(9, 0)):
            self.assertEqual(self.tick(later), {'sent': 0, 'failed': 0, 'skipped': 0, 'reminder': 0, 'sick_question': 0})
        self.assertEqual(len(self.listener.to(self.chat(self.alice))), 3)
        start = self.prompt(self.alice, 'START')
        self.assertEqual((start.reminders_sent, len(start.followup_message_ids)), (1, 2))
        self.assertEqual(scheduler.messages_used(self.business_id, DAY), 6)

        # Yes: a sick day, and where to turn. The evening question is not sent to her.
        self.reply(self.alice, 'ඔව්', at(8, 30), model('SICK'))
        self.assertTrue(self.calls[0].sick_asked)
        self.assertEqual((self.report(self.alice).day_status, self.report(self.alice).state), ('SICK', 'CONFIRMED'))
        self.assertIn('අසනීප නිවාඩු දිනයක්', self.last_to(self.alice))
        self.assertIn('වෛද්‍යවරයකු', self.last_to(self.alice))
        # No: left for an admin, and the employee is told the manager will call.
        self.reply(self.bob, 'නැහැ', at(8, 31), model('NO'))
        self.assertEqual((self.report(self.bob).state, self.report(self.bob).from_time), ('NEEDS_REVIEW', None))
        self.assertEqual(self.last_to(self.bob), texts.text('sick.declined', 'si'))

        counts = self.tick(at(19, 1))
        self.assertEqual((counts['sent'], counts['skipped']), (1, 1))
        self.assertEqual(self.prompt(self.alice, 'END').skip_reason, 'REPORTED')
        self.assertIn('පටන් ගත්තේ සහ අවසන් කළේ', self.last_to(self.bob))
        self.reply(self.bob, '8 to 5', at(19, 5), model('WORKED', '08:00', '17:00'))
        self.assertEqual((self.report(self.bob).state, float(self.report(self.bob).total_hours)), ('CONFIRMED', 9.0))
        # The evening question has its reminder too, and nothing after it.
        self.settings()
        CheckinDayReport.query.filter_by(employee_id=self.bob.id).delete()
        CheckinPrompt.query.filter_by(employee_id=self.bob.id, kind='END').update({'status': 'SENT'})
        db.session.commit()
        self.assertEqual(self.tick(at(19, 32))['reminder'], 1)
        self.assertIn('මතක් කිරීමක්', self.last_to(self.bob))
        self.assertEqual(self.tick(at(20, 30)), {'sent': 0, 'failed': 0, 'skipped': 0, 'reminder': 0, 'sick_question': 0})

    def test_small_talk_does_not_stop_the_reminder_but_an_answer_does(self):
        self.tick(at(7, 1))
        self.reply(self.alice, 'good morning boss', at(7, 5), model('OTHER'))
        self.assertEqual(self.prompt(self.alice, 'START').status, 'SENT')
        self.reply(self.bob, 'what?', at(7, 6), model('UNCLEAR'))         # gets the one follow-up question instead
        self.assertEqual(self.prompt(self.bob, 'START').status, 'ANSWERED')
        self.assertIn('පැය 24 ක්‍රමයට', self.last_to(self.bob))
        self.assertEqual(self.tick(at(7, 32))['reminder'], 1)
        self.assertIn('මතක් කිරීමක්', self.last_to(self.alice))
        # A day an admin filled in by hand needs no reminder either.
        db.session.add(CheckinDayReport(business_id=self.business_id, employee_id=self.alice.id, site_id=self.site.id,
                                        processing_month=DAY.replace(day=1), day_of_month=DAY.day, from_time=time(7)))
        db.session.commit()
        self.assertEqual(self.tick(at(8, 5))['sick_question'], 0)

    def test_a_plan_in_the_morning_records_only_the_start(self):
        self.tick(at(7, 1))
        self.reply(self.alice, '7 to 4', at(7, 10), model('WORKED', '07:00', '16:00'))
        day = self.report(self.alice)
        self.assertEqual((day.from_time, day.to_time, day.total_hours), (time(7), None, None))
        # The same answer once the day is over is the whole day, and the evening question is not needed.
        self.reply(self.bob, '7 to 4', at(18, 0), model('WORKED', '07:00', '16:00'))
        self.assertEqual(float(self.report(self.bob).total_hours), 9.0)
        counts = self.tick(at(19, 1))
        self.assertEqual((counts['sent'], counts['skipped']), (1, 1))
        self.assertEqual(self.prompt(self.bob, 'END').skip_reason, 'REPORTED')
        # A finish that cannot be read leaves the start in place and flags the day.
        self.reply(self.alice, 'later', at(19, 5), model('UNCLEAR'))
        self.reply(self.alice, 'dunno', at(19, 6), model('UNCLEAR'))
        day = self.report(self.alice)
        self.assertEqual((day.state, day.from_time), ('NEEDS_REVIEW', time(7)))
        self.reply(self.alice, '16:30', at(19, 8), model('WORKED', None, '16:30'))
        day = self.report(self.alice)
        self.assertEqual((day.state, day.to_time, float(day.total_hours)), ('CONFIRMED', time(16, 30), 9.5))

    def test_a_reply_quoting_the_sick_day_question_in_the_evening(self):
        self.tick(at(7, 1))
        self.tick(at(7, 31))
        self.tick(at(8, 2))
        sick_id = self.prompt(self.alice, 'START').followup_message_ids[-1]
        self.tick(at(19, 1))
        self.reply(self.alice, 'yes', at(19, 30), model('SICK'), quoted=sick_id)
        self.assertTrue(self.calls[0].sick_asked)
        self.assertEqual(self.report(self.alice).day_status, 'SICK')
        self.assertEqual(self.prompt(self.alice, 'START').status, 'ANSWERED')

    # --- what must never happen ---
    def test_a_follow_up_is_never_sent_twice_and_survives_a_listener_outage(self):
        self.tick(at(7, 1))
        self.listener.error = WhatsAppNotConnectedError('down')
        self.assertEqual(self.tick(at(7, 31))['reminder'], 0)
        self.assertEqual(self.prompt(self.alice, 'START').reminders_sent, 0)     # nothing went out: not counted
        self.listener.error = None
        self.assertEqual(self.tick(at(7, 33))['reminder'], 0)                    # waiting out the outage
        self.listener.error = WhatsAppSendUncertainError('timed out')
        self.tick(at(7, 37))
        # A timeout may have been delivered: counted, and never repeated.
        self.assertEqual(self.prompt(self.alice, 'START').reminders_sent, 1)
        self.listener.error = None
        self.assertEqual(self.tick(at(7, 45))['reminder'], 0)
        self.assertEqual(len(self.listener.to(self.chat(self.alice))), 1)

    def test_nobody_is_reminded_while_their_reply_waits_to_be_read(self):
        self.tick(at(7, 1))
        # Alice answered at 07:25, but the reader is behind and has not got to it.
        self.reply(self.alice, '7', at(7, 25), model('WORKED', '07:00'), read=False)
        self.assertEqual(self.tick(at(7, 31))['reminder'], 1)                     # Bob only
        self.assertEqual(len(self.listener.to(self.chat(self.alice))), 1)
        inbox.poll(client=self.listener, reader=self.reader, channel=self.channel)
        self.assertEqual(self.report(self.alice).from_time, time(7))
        self.assertEqual(self.tick(at(7, 40))['reminder'], 0)
        # A feed that cannot be read is a reason to wait, not to send.
        with patch.object(self.listener, 'fetch_direct', side_effect=RuntimeError('down')):
            self.assertEqual(self.tick(at(8, 2))['sick_question'], 0)
        self.assertEqual(self.tick(at(8, 3))['sick_question'], 1)

    def test_follow_ups_respect_the_switches_the_cap_and_people_who_ignore_us(self):
        self.tick(at(7, 1))
        # An employee who ignored two whole days gets the question but no follow-ups.
        db.session.add(CheckinEmployeeState(business_id=self.business_id, employee_id=self.alice.id, unanswered_streak=2))
        db.session.commit()
        self.assertEqual(self.tick(at(7, 31))['reminder'], 1)
        self.assertEqual(len(self.listener.to(self.chat(self.alice))), 1)
        # The monthly cap counts follow-ups and stops them.
        self.settings(monthly_message_cap=3)
        self.assertEqual(self.tick(at(8, 2))['sick_question'], 0)
        self.settings(monthly_message_cap=6000, dry_run=True)
        self.assertEqual(self.tick(at(8, 3))['sick_question'], 0)
        self.settings(dry_run=False, sick_question=False)
        self.assertEqual(self.tick(at(8, 4))['sick_question'], 0)
        self.settings(sick_question=True, reminder_minutes=0)
        self.assertEqual(self.tick(at(8, 5))['sick_question'], 0)
        # Too long after the question, or once the evening question is due, the morning is over.
        self.settings(reminder_minutes=30)
        self.assertEqual(self.tick(at(11, 30))['sick_question'], 0)
        self.assertEqual(self.tick(at(8, 6))['sick_question'], 1)

    def test_two_unanswered_questions_are_one_unanswered_day(self):
        self.settings(reminder_minutes=0)
        self.tick(at(7, 1))
        self.tick(at(19, 1))
        self.assertEqual(sender.close_unanswered(at(9, 0, DAY + timedelta(days=2)), business_id=self.business_id), 4)
        state = CheckinEmployeeState.query.filter_by(employee_id=self.alice.id).one()
        self.assertEqual((state.unanswered_streak, state.paused_at), (1, None))

    def test_changing_the_schedule_during_the_day_never_asks_twice(self):
        self.tick(at(7, 1))
        self.settings(morning_enabled=False)                 # back to one question a day
        self.assertEqual(self.tick(at(19, 1))['sent'], 0)
        self.assertEqual(CheckinPrompt.query.filter_by(business_id=self.business_id, kind='DAY').count(), 0)

    def test_one_question_a_day_still_works_and_can_have_a_reminder(self):
        self.settings(morning_enabled=False, sick_question=False, language='en')
        self.assertEqual(self.tick(at(7, 1))['sent'], 0)
        self.assertEqual(self.tick(at(19, 1))['sent'], 2)
        prompt = CheckinPrompt.query.filter_by(employee_id=self.alice.id).one()
        self.assertEqual(prompt.kind, 'DAY')
        self.assertIn('What time did you start and finish work today (Tue 22 Dec)?', self.listener.sent[0][1])
        self.assertEqual(self.tick(at(19, 32))['reminder'], 2)
        self.assertEqual(self.listener.sent[-1][1], 'Reminder: please send the times you started and finished work today.')
        self.assertEqual(self.tick(at(20, 30))['sick_question'], 0)

    # --- settings and the pages ---
    def test_settings_validation_and_preview(self):
        def put(body):
            return self.http.put('/api/checkins/settings', json=body, headers=self.headers)
        for bad in ({'morning_ask_time': '18:00'}, {'reminder_minutes': 5}, {'reminder_minutes': 500},
                    {'language': 'xx'}, {'morning_enabled': 'yes'}, {'ask_time': '08:00'}):
            self.assertEqual(put(bad).status_code, 400, bad)
        data = put({'morning_ask_time': '06:30'}).get_json()['data']
        self.assertEqual((data['settings']['morning_enabled'], data['settings']['morning_ask_time'],
                          data['settings']['reminder_minutes'], data['settings']['sick_question'],
                          data['settings']['language']), (True, '06:30', 30, True, 'si'))
        keys = [row['key'] for row in data['message_preview']]
        self.assertEqual(keys[:5], ['morning', 'morning_reminder', 'sick_question', 'sick_yes', 'sick_no'])
        self.assertIn('evening_no_start', keys)
        # Without a reminder there is no sick-day question to follow it.
        data = put({'reminder_minutes': 0}).get_json()['data']
        self.assertEqual((data['settings']['sick_question'], data['usage']['per_employee_per_day']), (False, 2))
        self.assertEqual([row['key'] for row in put({'morning_enabled': False, 'language': 'en'}).get_json()['data']['message_preview']],
                         ['day', 'recorded'])

    def test_live_hours_shows_half_a_day_as_partial(self):
        self.tick(at(7, 1))
        self.reply(self.alice, '7', at(7, 10), model('WORKED', '07:00'))
        payload = live_view.build(self.business_id, self.site, DAY, DAY)
        rows = {row['full_name']: row for row in payload['employees']}
        cell = rows['Alice Stone']['cells'][0]
        self.assertEqual((cell['state'], cell['self']['from_time'], cell['self']['hours']), ('PARTIAL', '07:00', None))
        self.assertEqual(rows['Bob Reed']['cells'][0]['state'], 'WAITING')
        self.assertEqual((payload['tiles']['asked_today'], payload['tiles']['answered_today']), (2, 1))
        self.tick(at(19, 1))
        payload = live_view.build(self.business_id, self.site, DAY, DAY)
        self.assertEqual((payload['tiles']['asked_today'], payload['tiles']['answered_today']), (2, 1))


if __name__ == '__main__':
    unittest.main()
