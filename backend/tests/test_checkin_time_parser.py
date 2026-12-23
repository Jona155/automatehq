"""Check-ins: reading a reply by code — clock times and AM/PM."""
import unittest
from datetime import date, datetime, time

from backend.app.services.checkins import time_parser as tp

DAY = date(2026, 12, 22)
EVENING = datetime(2026, 12, 22, 18, 30)
NEXT_MORNING = datetime(2026, 12, 23, 8, 0)


def read(text, sent_at=EVENING):
    return tp.read_reply(text, work_date=DAY, sent_at=sent_at)


class TimeParserTests(unittest.TestCase):
    def assertWorked(self, reading, start, end, hours):
        self.assertEqual(reading.kind, tp.WORKED, reading)
        self.assertEqual((reading.start, reading.end, reading.hours), (start, end, hours))

    def test_bare_hours_take_the_only_sensible_reading(self):
        for text in ('7 to 4', '7-4', 'from 7 till 4', 'Started 7, finished 4', '7:00 - 4:00'):
            self.assertWorked(read(text), time(7, 0), time(16, 0), 9.0)

    def test_24_hour_and_explicit_meridiem(self):
        self.assertWorked(read('07:00-16:00'), time(7, 0), time(16, 0), 9.0)
        self.assertWorked(read('7-16'), time(7, 0), time(16, 0), 9.0)
        self.assertWorked(read('7am to 4pm'), time(7, 0), time(16, 0), 9.0)
        self.assertWorked(read('6:30 a.m. - 3.15 p.m.'), time(6, 30), time(15, 15), 8.75)
        self.assertWorked(read('0700 1630'), time(7, 0), time(16, 30), 9.5)

    def test_reply_time_rules_out_a_future_end(self):
        # "8 to 8" answered at 18:30: 20:00 has not come yet, so nothing is possible.
        nothing = read('8 to 8')
        self.assertEqual((nothing.kind, nothing.options), (tp.AMBIGUOUS, ()))
        # Answered the next morning both the day and the night reading are possible.
        both = read('8 to 8', sent_at=NEXT_MORNING)
        self.assertEqual(both.kind, tp.AMBIGUOUS)
        self.assertEqual(both.options, ((time(8, 0), time(20, 0)), (time(20, 0), time(8, 0))))

    def test_several_possible_readings_are_left_to_the_model(self):
        late = datetime(2026, 12, 22, 23, 30)
        both = read('2 to 10', sent_at=late)
        self.assertEqual(both.kind, tp.AMBIGUOUS)
        self.assertEqual(both.options, ((time(2, 0), time(10, 0)), (time(14, 0), time(22, 0))))
        self.assertTrue(tp.allows(both, time(14, 0), time(22, 0)))
        self.assertFalse(tp.allows(both, time(14, 0), time(10, 0)))
        # Written without doubt, one reading is left.
        self.assertWorked(read('02:00 to 10', sent_at=late), time(2, 0), time(10, 0), 8.0)
        self.assertWorked(read('4am-12pm', sent_at=late), time(4, 0), time(12, 0), 8.0)
        self.assertTrue(tp.allows(read('7 to 4'), time(7, 0), time(16, 0)))
        self.assertFalse(tp.allows(read('7 to 4'), time(19, 0), time(4, 0)))

    def test_night_shifts_need_no_setting(self):
        reading = read('19-7', sent_at=NEXT_MORNING)
        self.assertWorked(reading, time(19, 0), time(7, 0), 12.0)
        self.assertTrue(reading.overnight)
        # The same evening that shift has not started.
        self.assertEqual(read('19-7').options, ())

    def test_statuses(self):
        self.assertEqual(read('I was sick today').kind, tp.SICK)
        self.assertEqual(read('on vacation').kind, tp.VACATION)
        self.assertEqual(read("didn't work").kind, tp.NOT_WORKED)
        self.assertEqual(read('day off').kind, tp.NOT_WORKED)

    def test_what_the_code_will_not_guess(self):
        for text in ('worked 8 hours', '7 to 4, 30 min break', 'started at seven', 'hello', '',
                     '7', '7 to 4 and then 6 to 8', '25:00 to 4', '22/12 7-16'):
            self.assertEqual(read(text).kind, tp.UNREADABLE, text)

    def test_impossible_lengths_are_not_recorded(self):
        self.assertEqual(read('7 to 7:20').kind, tp.AMBIGUOUS)      # 20 minutes or 12h20 in the future
        self.assertEqual(read('05:00-23:00').kind, tp.AMBIGUOUS)    # 18 hours


if __name__ == '__main__':
    unittest.main()
