"""The day-status labels shown to users, and what is accepted back as input.

A label may be renamed; the stored value is the status code, so existing days
follow the new wording on their own. The only thing a rename can break is the
reverse direction — a sheet exported (or a cell typed) with the old wording —
so every label we have ever written must still map back to its status.
"""
import unittest

from backend.app.api.site_hours_import import LABEL_TO_STATUS
from backend.app.services.sites import report_export as R
from backend.app.services.sites.report_adjustments_service import parse_cell_value


class DayStatusLabelTests(unittest.TestCase):
    def test_work_accident_is_shown_as_accident(self):
        self.assertEqual(R.STATUS_DAY_LABELS['WORK_ACCIDENT'], 'תאונה')

    def test_every_current_label_maps_back_to_its_status(self):
        for code, label in R.STATUS_DAY_LABELS.items():
            self.assertEqual(R.STATUS_BY_DAY_LABEL[label], code)
            self.assertEqual(LABEL_TO_STATUS[label], code)

    def test_the_previous_wording_is_still_read_as_the_same_status(self):
        for label, code in R.LEGACY_STATUS_DAY_LABELS.items():
            self.assertNotIn(label, R.STATUS_DAY_LABELS.values())  # no longer written
            self.assertEqual(R.STATUS_BY_DAY_LABEL[label], code)   # still read
            self.assertEqual(LABEL_TO_STATUS[label], code)

    def test_report_editor_accepts_both_wordings(self):
        self.assertEqual(parse_cell_value('תאונה'), {'hours': None, 'status': 'WORK_ACCIDENT'})
        self.assertEqual(parse_cell_value('תאונת עבודה'), {'hours': None, 'status': 'WORK_ACCIDENT'})


if __name__ == '__main__':
    unittest.main()
