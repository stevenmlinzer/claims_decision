"""Offline tests for inclusive coverage calendar dates."""
import unittest
from datetime import date, datetime
from coverage_dates import CoverageDateResult as Result, check_coverage_dates


class CoverageDateTests(unittest.TestCase):
    def test_inclusive_boundaries_and_interior(self):
        for day in (date(2025, 3, 1), date(2025, 6, 15), date(2025, 12, 31)):
            with self.subTest(day=day):
                self.assertEqual(check_coverage_dates(date(2025, 3, 1), date(2025, 12, 31), day), Result.WITHIN_PERIOD)

    def test_outside_period(self):
        for day in (date(2025, 2, 28), date(2026, 1, 1)):
            with self.subTest(day=day):
                self.assertEqual(check_coverage_dates(date(2025, 3, 1), date(2025, 12, 31), day), Result.OUTSIDE_PERIOD)

    def test_single_day_policy(self):
        day=date(2025, 6, 15)
        self.assertEqual(check_coverage_dates(day, day, day), Result.WITHIN_PERIOD)

    def test_either_missing_coverage_date_flags_missing_dates(self):
        for start,end in ((None,date(2025,12,31)),(date(2025,3,1),None),(None,None)):
            with self.subTest(start=start,end=end):
                self.assertEqual(check_coverage_dates(start,end,date(2025,6,15)), Result.MISSING_COVERAGE_DATES)

    def test_missing_incident_or_invalid_period(self):
        self.assertEqual(check_coverage_dates(date(2025,1,1),date(2025,12,31),None),Result.MISSING_INCIDENT_DATE)
        self.assertEqual(check_coverage_dates(date(2025,12,31),date(2025,1,1),date(2025,6,15)),Result.INVALID_PERIOD)

    def test_timestamps_are_not_silently_converted(self):
        with self.assertRaises(TypeError):
            check_coverage_dates(date(2025,1,1),date(2025,12,31),datetime(2025,6,15))


if __name__ == '__main__':
    unittest.main()
