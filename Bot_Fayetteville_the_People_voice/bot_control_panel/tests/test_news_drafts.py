from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import news_collector
import news_drafts

URL = 'https://www.propublica.org/article/example'
DRAFT = dict(title='A reported finding', title_2='A reported finding', subtitle='The evidence',
             tag_1='#News', tag_2='#Report', fact_check_notes='',
             content_html='<p>A reported finding.</p>\n<p><strong>Original source:</strong> <a href="' + URL + '">ProPublica</a>.</p>')


class DraftClientTests(unittest.TestCase):
    def setUp(self):
        self.client = news_drafts.DraftClient(news_drafts.SITE, '/unused')
        self.client.user_id = 16
        self.client.role = 'advertiser'
        self.client.session = Mock()
        from AUDITORIA import editorial
        registry = patch.object(editorial, 'register_image')
        registry.start(); self.addCleanup(registry.stop)
        self.post = dict(id=123, url=news_drafts.source_slug(URL), author={'id': 16},
                         content=DRAFT['content_html'], published=False)

    def test_send_creates_only_an_unpublished_draft_with_stable_slug(self):
        response = Mock(status_code=201)
        response.json.return_value = {'data': self.post}
        self.client.session.post.return_value = response
        with patch.object(news_drafts, 'prepare_image'), patch.object(news_drafts, 'upload_image', return_value='/static/example.webp'):
            result = self.client.send(DRAFT.copy(), 'news', URL, 'https://example.com/photo.jpg')
        self.assertIs(result['published'], False)
        self.client.session.post.assert_called_once()
        args, kwargs = self.client.session.post.call_args
        self.assertEqual(args[0], news_drafts.SITE + '/api/v1/posts')
        self.assertNotIn('published', kwargs['json'])
        self.assertEqual(kwargs['json']['url'], news_drafts.source_slug(URL))
        self.assertIn(URL, kwargs['json']['content'])

    def test_remote_must_confirm_owner_reference_and_draft_status(self):
        for changes in ({'author': {'id': 99}}, {'content': '<p>No citation</p>'},
                        {'published': True}, {'published': None}, {'url': 'wrong'}):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                self.client.validate_remote({**self.post, **changes}, URL)

    def test_cached_illustration_credit_is_sent_and_upload_failure_does_not_generate(self):
        response = Mock(status_code=201)
        response.json.return_value = {'data': self.post}
        self.client.session.post.return_value = response
        with patch.object(news_drafts, 'cached_image', return_value=(b'jpeg', {'origin': 'article', 'url': 'https://example.com/photo.jpg', 'article_url': URL})), \
             patch.object(news_drafts, 'upload_image', return_value='/static/example.jpg') as upload, \
             patch.object(news_drafts, 'resolve_article_image') as resolve:
            self.client.send(DRAFT.copy(), 'news', URL, 'news-image:' + 'a' * 64)
            self.assertIn('original source article', self.client.session.post.call_args.kwargs['json']['content'])
            upload.side_effect = news_drafts.ImageRejected('Upload failed')
            with self.assertRaises(news_drafts.ImageRejected):
                self.client.send(DRAFT.copy(), 'news', URL, 'news-image:' + 'a' * 64)
            resolve.assert_not_called()

    def test_unavailable_source_photo_keeps_draft_pending(self):
        with patch.object(news_drafts, 'prepare_image', side_effect=news_drafts.ImageRejected('404')), \
             patch.object(news_drafts, 'upload_image') as upload:
            with self.assertRaises(news_drafts.ImageRejected):
                self.client.send(DRAFT.copy(), 'news', URL, 'https://example.com/broken.jpg')
            upload.assert_not_called()
        self.client.session.post.assert_not_called()

    def test_lost_response_recovers_even_if_scheduler_already_published(self):
        recovered = self.client.validate_remote({**self.post, 'published': True}, URL, recovering=True)
        with patch.object(self.client, 'find_existing', return_value=recovered), patch.object(news_drafts, 'prepare_image') as image:
            self.assertEqual(self.client.send(DRAFT.copy(), 'news', URL, '', recovering=True), recovered)
            image.assert_not_called()
        self.client.session.post.assert_not_called()

    def test_slug_conflict_is_reconciled_without_a_second_post(self):
        self.client.session.post.return_value = Mock(status_code=409)
        recovered = self.client.validate_remote(self.post, URL, recovering=True)
        with patch.object(self.client, 'find_existing', return_value=recovered), \
             patch.object(news_drafts, 'prepare_image'), patch.object(news_drafts, 'upload_image', return_value='/static/example.webp'):
            self.assertEqual(self.client.send(DRAFT.copy(), 'news', URL, 'https://example.com/photo.jpg'), recovered)
        self.client.session.post.assert_called_once()


class QueueTests(unittest.TestCase):
    def test_saved_drafts_survive_timeouts_without_regeneration_or_feed_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'draft.json'
            legacy = {**DRAFT, 'content_html': DRAFT['content_html'].replace(
                '<strong>Original source:</strong>', 'Fuente original:')}
            path.write_text(json.dumps({'draft': legacy, 'category': 'news'}))
            args = SimpleNamespace(send_drafts=True, state=root/'state.json', output=root/'drafts',
                                   daily_limit=2, limit=1, base_url=news_drafts.SITE,
                                   publisher_account=root/'account', image_url=news_drafts.DEFAULT_IMAGE_URL)
            state = {'date': datetime.now(timezone.utc).date().isoformat(), 'created': 2,
                     'articles': {URL: {'status': 'draft', 'draft_path': str(path)}}}
            def save_json(path, data):
                path.write_text(json.dumps(data))
            provider = SimpleNamespace(save_json=save_json, validate_generated=lambda d: d,
                                       with_reference=lambda d, key: DRAFT.copy(), fetch_stories=Mock(), make_draft=Mock())
            with patch.object(news_collector, 'DraftClient') as factory:
                factory.return_value.send.side_effect = news_drafts.requests.Timeout('response lost')
                self.assertEqual(news_collector.run_cycle(args, state, provider), 0)
                self.assertEqual(state['articles'][URL]['status'], 'sending')
                self.assertEqual(state['queued'], 0)
                state = json.loads(args.state.read_text())
                factory.return_value.send.side_effect = None
                factory.return_value.send.return_value = {'id': 321, 'published': False}
                self.assertEqual(news_collector.run_cycle(args, state, provider), 1)
                self.assertTrue(factory.return_value.send.call_args.kwargs['recovering'])
                self.assertEqual(state['articles'][URL]['status'], 'queued')
                self.assertEqual(state['created'], 2)
                self.assertEqual(state['queued'], 1)
                self.assertEqual(news_collector.run_cycle(args, state, provider), 0)
                self.assertEqual(factory.return_value.send.call_count, 2)
                provider.fetch_stories.assert_not_called()
                provider.make_draft.assert_not_called()


if __name__ == '__main__':
    unittest.main()
