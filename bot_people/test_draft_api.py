import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import bot
from draft_api import DraftAPI, download_image, payload_for, send_draft
from publisher import SiteError
from test_bot import fixture


class DraftAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.connection = bot.db(Path(self.temp.name) / 'db.sqlite3')
        self.addCleanup(self.connection.close)
        self.article = fixture()
        self.draft_id = bot.save_articles(self.connection, [self.article], 'test')[0]
        self.config = json.loads((bot.ROOT / 'config.json').read_text())
        key, date = self.connection.execute(
            'SELECT case_key, created_at FROM drafts WHERE id=?', (self.draft_id,)).fetchone()
        self.payload = payload_for(self.article, key, date, self.config['draft_photo_link'])
        self.remote = dict(self.payload, id=42, published=False, author={'id': 6})
        self.client = Mock(user_id=6)
        self.client.request.return_value = {'data': self.remote}

    def send(self):
        return send_draft(self.connection, self.draft_id, self.config, self.client)

    def test_send_and_verify_draft_only(self):
        result = self.send()
        self.assertFalse(result['published'])
        self.assertEqual(result['remote_id'], 42)
        calls = self.client.request.call_args_list
        self.assertEqual(calls[0].args, ('/posts', self.payload))
        self.assertEqual(calls[1].args, ('/posts/42',))
        self.assertNotIn('published', self.payload)  # API forces unpublished; unknown fields rejected.
        count = len(calls)
        self.assertEqual(self.send()['status'], 'already_sent')
        self.assertEqual(self.client.request.call_count, count)

    def test_reject_publish_and_admin_write_routes(self):
        client = DraftAPI()
        for path in ['/posts/42/publish', '/admin/posts/42', '/post/create']:
            with self.assertRaises(SiteError):
                client.request(path, {})

    def test_response_must_confirm_unpublished(self):
        self.remote['published'] = True
        with self.assertRaises(SiteError):
            self.send()
        self.assertEqual(self.connection.execute('SELECT state FROM draft_deliveries').fetchone()[0], 'pending')

    def test_response_must_confirm_photo_link(self):
        self.remote['photo_link'] = '/static/other-image.jpg'
        with self.assertRaisesRegex(SiteError, 'contenido remoto'):
            self.send()
        self.assertEqual(self.connection.execute(
            'SELECT remote_id, state FROM draft_deliveries').fetchone(), (42, 'pending'))

    def test_payload_includes_server_link_policy(self):
        self.assertIn(' rel="nofollow">Source 1</a>', self.payload['content'])

    def test_content_mismatch_keeps_id_and_recovers_without_post(self):
        self.remote['content'] += 'Unexpected change'
        with self.assertRaises(SiteError):
            self.send()
        self.assertEqual(self.connection.execute(
            'SELECT remote_id, state FROM draft_deliveries').fetchone(), (42, 'pending'))
        self.remote['content'] = self.payload['content']
        before = self.client.request.call_count
        self.assertEqual(self.send()['status'], 'draft_sent')
        self.assertEqual(self.client.request.call_count, before + 1)
        self.assertEqual(self.client.request.call_args.args, ('/posts/42',))
        self.client.find_draft.assert_not_called()

    def test_lost_response_recovers_without_another_post(self):
        self.client.request.side_effect = SiteError('Timeout')
        with self.assertRaises(SiteError):
            self.send()
        self.client.request.side_effect = None
        self.client.find_draft.return_value = self.remote
        count = self.client.request.call_count
        self.assertEqual(self.send()['remote_id'], 42)
        self.assertEqual(self.client.request.call_count, count)

    def test_new_version_does_not_duplicate_case(self):
        self.send()
        self.article['title'] = 'Revised title'
        self.draft_id = bot.save_articles(self.connection, [self.article], 'test2')[0]
        with self.assertRaises(SiteError):
            self.send()
        self.assertEqual(self.client.request.call_count, 2)

    def test_missing_remote_does_not_retry_post(self):
        self.client.request.side_effect = SiteError('Timeout')
        with self.assertRaises(SiteError):
            self.send()
        self.client.find_draft.return_value = None
        with self.assertRaises(SiteError):
            self.send()
        self.assertEqual(self.client.request.call_count, 1)

    def test_historical_case_never_reaches_api(self):
        self.article['last_seen_date'] = '2006-11-18'
        self.draft_id = bot.save_articles(self.connection, [self.article], 'old')[0]
        with self.assertRaisesRegex(SiteError, 'Caso excluido'):
            self.send()
        self.client.login.assert_not_called()

    def test_official_image_is_uploaded_and_used_by_draft(self):
        self.article['image_url'] = 'https://neverforgotten.ar.gov/images/person.jpg'
        self.draft_id = bot.save_articles(self.connection, [self.article], 'image')[0]
        uploaded = '/static/media/missing-person.webp'
        self.client.upload_image.return_value = uploaded
        def request(path, payload=None):
            if path == '/posts':
                self.client.remote = dict(payload, id=42, published=False, author={'id': 6})
            return {'data': self.client.remote}
        self.client.request.side_effect = request
        with patch('draft_api.download_image',
                   return_value=('missing-person.jpg', 'image/jpeg', b'\xff\xd8\xffdata')):
            result = self.send()
        self.assertEqual(result['status'], 'draft_sent')
        self.client.upload_image.assert_called_once_with(
            'missing-person.jpg', 'image/jpeg', b'\xff\xd8\xffdata')
        self.assertEqual(self.client.request.call_args_list[0].args[1]['photo_link'], uploaded)

    def test_embedded_official_photo_is_uploaded_before_draft_creation(self):
        self.article['source_urls'] = [
            'https://www.neverforgotten.ar.gov/MissingPersons/MissingPersonDetail/147']
        self.draft_id = bot.save_articles(self.connection, [self.article], 'official-photo')[0]
        uploaded = '/static/media/missing-person.jpg'
        self.client.upload_image.return_value = uploaded
        def request(path, payload=None):
            if path == '/posts':
                self.client.remote = dict(payload, id=42, published=False, author={'id': 6})
            return {'data': self.client.remote}
        self.client.request.side_effect = request
        with patch('official_sources.official_photo', return_value=(
                'missing-person.jpg', 'image/jpeg', b'\xff\xd8\xffdata')):
            self.assertEqual(self.send()['status'], 'draft_sent')
        self.assertEqual(self.client.request.call_args_list[0].args[1]['photo_link'], uploaded)
        self.client.upload_image.assert_called_once()

    def test_unverified_official_photo_prevents_draft_creation(self):
        self.article['source_urls'] = [
            'https://www.neverforgotten.ar.gov/MissingPersons/MissingPersonDetail/147']
        self.draft_id = bot.save_articles(self.connection, [self.article], 'bad-photo')[0]
        with patch('official_sources.official_photo', side_effect=ValueError('mismatch')):
            with self.assertRaisesRegex(SiteError, 'fotografía'):
                self.send()
        self.client.request.assert_not_called()

    def test_image_download_rejects_untrusted_domain(self):
        with self.assertRaises(SiteError):
            download_image('https://example.test/person.jpg', self.config['domains'])


if __name__ == '__main__':
    unittest.main()
