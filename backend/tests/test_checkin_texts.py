"""Check-ins: the messages sent to employees, in every language an account can choose."""
import unittest
from datetime import date, time

from backend.app.models.checkins import LANGUAGES
from backend.app.services.checkins import texts, time_parser as tp

DAY = date(2026, 12, 22)


class TextsTests(unittest.TestCase):
    def test_every_text_exists_in_every_language(self):
        for key in texts.KEYS:
            for lang in LANGUAGES:
                self.assertTrue(texts._TEXTS[key].get(lang), (key, lang))

    def test_every_message_can_be_built(self):
        for lang in LANGUAGES:
            question = texts.question_text(lang, 'Nimal Perera', 'Acme', DAY)
            self.assertIn('Nimal', question)
            self.assertNotIn('Perera', question)
            self.assertIn('Acme', question)
            nameless = texts.question_text(lang, '', 'Acme', DAY)
            for built in (question, nameless, texts.clarify_text(lang, DAY),
                          *(row['text'] for row in texts.preview(lang, 'Acme', DAY))):
                self.assertNotIn('{', built)
                self.assertNotIn('  ', built)
            for kind in (tp.SICK, tp.VACATION, tp.NOT_WORKED):
                self.assertNotIn('{', texts.echo_text(lang, DAY, kind, None, None, None))
            choice = texts.clarify_text(lang, DAY, ((time(2), time(10)), (time(14), time(22))))
            self.assertIn('02:00–10:00', choice)
            self.assertIn('14:00–22:00', choice)

    def test_english_is_what_it_was_and_sinhala_is_sinhala(self):
        self.assertEqual(texts.question_text('en', 'Alice Stone', 'Acme', DAY),
                         'Hi Alice, this is Acme.\n'
                         'What time did you start and finish work today (Tue 22 Dec)?\n'
                         'For example: 7:00 to 16:00. If you did not work today, just tell us.')
        self.assertEqual(texts.question_text('en', None, 'Acme', DAY).split('\n')[0], 'Hi, this is Acme.')
        sinhala = texts.question_text('si', 'Alice Stone', 'Acme', DAY)
        self.assertTrue(sinhala.startswith('ආයුබෝවන් Alice! මෙය Acme '))
        self.assertIn('(22/12)', sinhala)
        self.assertIn('07:00–16:00 (පැය 9)', texts.echo_text('si', DAY, tp.WORKED, time(7), time(16), 9.0))
        # An unknown language falls back to English instead of failing a send.
        self.assertEqual(texts.text('handed_over', 'xx'), texts.text('handed_over', 'en'))


if __name__ == '__main__':
    unittest.main()
