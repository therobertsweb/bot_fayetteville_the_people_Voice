from copy import deepcopy
import unittest
from ELECCIONES.photographs import Photograph
from ELECCIONES.refresh_photographs import refreshed_payload, verify_update


class RefreshPhotographsTests(unittest.TestCase):
    def setUp(self):
        self.before = {'id': 7, 'url': 'election-story', 'title': 'An election story', 'content': '<p>Verified facts.</p>',
            'photo_link': '/static/old.jpg', 'published': True, 'categories': 'news', 'author': {'id': 18}, 'version': 'before'}
        self.original = {'payload': {k: self.before[k] for k in ('title', 'url', 'content', 'photo_link')}}
        self.prepared = deepcopy(self.original)
        self.prepared['payload']['photo_link'] = '/static/new.jpg'
        self.prepared['payload']['content'] += '<p>New credit.</p>'
        self.photo = Photograph(b'photo', {'subject': 'Arkansas State Capitol', 'author': 'A Photographer',
            'source_url': 'https://commons.wikimedia.org/wiki/File:Photo.jpg', 'license': 'CC BY-SA 4.0',
            'license_url': 'https://creativecommons.org/licenses/by-sa/4.0', 'date': '2023-01-01'})

    def test_replacement_keeps_published_status_title_and_story(self):
        payload = refreshed_payload(self.before, self.prepared, self.photo, self.original)
        self.assertNotIn('published', payload)
        self.assertEqual(payload['title'], self.before['title'])
        self.assertNotIn('version', payload)
        self.assertIn('<p>Verified facts.</p>', payload['content'])
        after = {**self.before, 'photo_link': payload['photo_link'], 'content': payload['content']}
        verify_update(self.before, after, payload)

    def test_draft_is_never_published_by_cover_refresh(self):
        self.before['published'] = False
        payload = refreshed_payload(self.before, self.prepared, self.photo, self.original)
        self.assertNotIn('published', payload)
        after = {**self.before, 'photo_link': payload['photo_link'], 'content': payload['content'], 'published': True}
        with self.assertRaises(RuntimeError):
            verify_update(self.before, after, payload)

    def test_unrelated_editorial_changes_are_not_overwritten(self):
        self.before['content'] = '<p>Changed by the editor.</p>'
        with self.assertRaises(RuntimeError):
            refreshed_payload(self.before, self.prepared, self.photo, self.original)
