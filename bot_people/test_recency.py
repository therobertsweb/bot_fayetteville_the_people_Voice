from datetime import date
import unittest
from recency import exclusion_reason


class RecencyTests(unittest.TestCase):
    def test_recent_boundary_and_old_case(self):
        today = date(2026, 11, 22)
        for value in ['2026-11-22', '2026-10-23']:
            self.assertIsNone(exclusion_reason({'last_seen_date': value}, {}, today))
        for value in ['2006-11-18', '2026-10-22', '', 'unknown', '2026-11-23']:
            self.assertIsNotNone(exclusion_reason({'last_seen_date': value}, {}, today))
