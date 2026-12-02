"""Contrato de envío de los publicadores reales, con HTTP simulado."""
import importlib.util
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import catalog
import bot_image_guard
from PIL import Image


class PublisherTests(unittest.TestCase):
    def test_publishers_limit_headlines_and_keep_category_and_image(self):
        root = Path(os.environ.get('PUBLISHER_STAGE_ROOT', catalog.DESKTOP))
        files = [root / folder / 'article_creator.py'
                 for folder in ('publisher_localnews', 'publisher_business', 'publisher_entertainment', 'publisher_health', 'publisher_Library',
                                'publisher_Events', 'publisher_heallth', 'bot_eventsfayetteville/publisher_Library', 'conspiration_bot/publisher_entertainment')]
        files.append(root / 'conspiration_bot/publisher_conspiration/publisher_core.py')
        photo = io.BytesIO()
        Image.new('RGB', (32, 32), 'blue').save(photo, format='PNG')
        for index, path in enumerate(files):
            with self.subTest(publisher=path.parent.name):
                if not path.is_file():
                    continue
                spec = importlib.util.spec_from_file_location('publisher_test_' + str(index), path)
                module = importlib.util.module_from_spec(spec)
                dependencies = catalog.DESKTOP / path.parent.relative_to(root)
                with patch.object(sys, 'path', [str(dependencies), *sys.path]):
                    spec.loader.exec_module(module)
                session = Mock()
                session.hooks = {'response': []}
                session.post.side_effect = [
                    Mock(json=lambda: {'access_token': 'test-token'}),
                    Mock(status_code=201, json=lambda: {'data': {'url': '/static/media/clean.webp'}}),
                    Mock(status_code=200, json=lambda: {'data': {'id': 123, 'published': False}}),
                ]
                draft = dict(title='A lengthy headline ' * 10, title_2='A concise headline', subtitle='Summary',
                             content_html='<p>Verified information.</p>', tag_1='#News', tag_2='#Community')
                with patch.object(module, 'read_account', return_value=('test@example.invalid', 'test')), \
                        patch.object(module.requests, 'Session', return_value=session), \
                        patch.object(bot_image_guard, 'download_image', return_value=(photo.getvalue(), 'image/png')):
                    self.assertEqual(module.publish_article('https://example.invalid', Path('account'), draft,
                                                            'local-news', 'https://example.invalid/photo.jpg', {}), 123)
                payload = session.post.call_args.kwargs['json']
                self.assertLessEqual(len(payload['title']), 100)
                self.assertEqual(payload['categories'], 'local-news')
                self.assertEqual(payload['photo_link'], '/static/media/clean.webp')
                self.assertEqual(session.post.call_count, 3)
                filename, clean, mime = session.post.call_args_list[1].kwargs['files']['image']
                self.assertEqual(mime, 'image/jpeg')
                self.assertTrue(clean.startswith(b'\xff\xd8\xff'))
                session.reset_mock()
                if hasattr(module, '_publisher_sessions'):
                    module._publisher_sessions.clear()
                with patch.object(module, 'prepare_image', side_effect=bot_image_guard.ImageRejected('rechazada')), \
                        patch.object(module.requests, 'Session', return_value=session):
                    with self.assertRaises(bot_image_guard.ImageRejected):
                        module.publish_article('https://example.invalid', Path('account'), draft, 'local-news', 'https://example.invalid/photo.jpg', {})
                session.post.assert_not_called()
                session.reset_mock()
                if hasattr(module, '_publisher_sessions'):
                    module._publisher_sessions.clear()
                session.post.side_effect = [Mock(json=lambda: {'access_token': 'test-token'}), Mock(status_code=415)]
                with patch.object(module, 'read_account', return_value=('test@example.invalid', 'test')), \
                        patch.object(module.requests, 'Session', return_value=session), \
                        patch.object(bot_image_guard, 'download_image', return_value=(photo.getvalue(), 'image/png')):
                    with self.assertRaises(bot_image_guard.ImageRejected):
                        module.publish_article('https://example.invalid', Path('account'), draft, 'local-news', 'https://example.invalid/photo.jpg', {})
                self.assertEqual(session.post.call_count, 2)
                self.assertTrue(session.post.call_args.args[0].endswith('/media/images'))

    def test_experience_also_uploads_clean_image_before_article(self):
        root = Path(os.environ.get('PUBLISHER_STAGE_ROOT', catalog.DESKTOP))
        path = root / 'bot_eventsfayetteville/publisher_Experience/event_bot.py'
        spec = importlib.util.spec_from_file_location('experience_image_test', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        client = module.DraftClient(Path('unused'))
        client.client = Mock()
        client.client.hooks = {'response': []}
        client.client.post.side_effect = [Mock(status_code=201, json=lambda: {'data': {'url': '/static/media/clean.webp'}}),
                                        Mock(status_code=201, json=lambda: {'data': {'id': 99, 'published': False}})]
        photo = io.BytesIO()
        Image.new('RGB', (32, 32), 'blue').save(photo, format='PNG')
        draft = dict(title='News', title_2='News', subtitle='Summary', tag_1='News', tag_2='Event', content_html='<p>Event.</p>')
        with patch.object(bot_image_guard, 'download_image', return_value=(photo.getvalue(), 'image/png')):
            result = client.send({'key': 'event-test', 'image_url': 'https://example.invalid/photo.png'}, draft)
        self.assertEqual(result['id'], 99)
        self.assertEqual(client.client.post.call_args.kwargs['json']['photo_link'], '/static/media/clean.webp')
        self.assertEqual(client.client.post.call_args_list[0].args[0], module.SITE + '/api/v1/media/images')


if __name__ == '__main__':
    unittest.main()
