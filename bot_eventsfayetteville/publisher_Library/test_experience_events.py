import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch
from experience_events import LOCAL, normalize_event, fetch_experience_events


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 9, 26, 12, tzinfo=LOCAL)
        self.until = self.now + timedelta(days=90)
        self.feature = {'id': 'one', 'properties': {
            'name': 'Local event', 'is_approved': True, 'event_status': 'SCHEDULED',
            'tags': ['Fayetteville'], 'start_date': '2026-09-27T17:00:00',
            'end_date': '2026-09-27T18:00:00', 'vibemap_images': []}}

    def test_occurrences_have_distinct_ids(self):
        first = normalize_event(self.feature, self.now, self.until)
        self.feature['properties']['start_date'] = '2026-09-28T17:00:00'
        self.feature['properties']['end_date'] = '2026-09-28T18:00:00'
        second = normalize_event(self.feature, self.now, self.until)
        self.assertNotEqual(first['id'], second['id'])
        self.assertIn('-05:00', first['event_start'])

    def test_filters(self):
        for field, value in [('end_date', '2026-09-25T18:00:00'),
                             ('start_date', '2027-09-27T17:00:00'),
                             ('event_status', 'CANCELLED'), ('is_approved', False),
                             ('tags', ['Other city']), ('start_date', 'invalid')]:
            with self.subTest(field=field, value=value):
                old = self.feature['properties'][field]
                self.feature['properties'][field] = value
                self.assertIsNone(normalize_event(self.feature, self.now, self.until))
                self.feature['properties'][field] = old

    @patch('experience_events.requests.get')
    def test_pagination_and_deduplication(self, get):
        responses = []
        for following in ['https://api.vibemap.com/v0.3/search/events?page=2', None]:
            r = Mock()
            r.json.return_value = {'results': {'features': [self.feature]}, 'next': following}
            responses.append(r)
        get.side_effect = responses
        with patch('experience_events.datetime') as date:
            date.now.return_value = self.now
            date.fromisoformat.side_effect = datetime.fromisoformat
            events = fetch_experience_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(get.call_count, 2)


if __name__ == '__main__':
    unittest.main()
