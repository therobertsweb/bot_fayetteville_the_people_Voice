"""Regression checks for continuous limits and RSS lead-photo recovery."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

PANEL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PANEL))
sys.path.insert(0, str(PANEL.parent))
import copyright_guard
import news_images


class RecoveryTests(unittest.TestCase):
    def module(self, folder):
        spec = importlib.util.spec_from_file_location(folder, PANEL.parent / folder / 'article_creator.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def run_cycle(self, folder, watch=True, fail_fetch=False):
        module = self.module(folder)
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / 'state.json'
            processed = 'already handled|https://example.invalid/old'
            state_path.write_text(json.dumps(dict(date=datetime.now(timezone.utc).date().isoformat(),
                                                created=1, processed_trends=[processed])))
            trend = dict(query='New report', links={'article': 'https://example.invalid/new'},
                         source_record=dict(url='https://example.invalid/new', title='New report',
                                            text='Verified summary', image_url=''))
            draft = dict(title='New report', title_2='Report', subtitle='Summary', tag_1='News',
                         tag_2='Report', content_html='<p>Verified summary.</p>', fact_check_notes='Source')
            argv = ['article_creator.py', '--limit', '2', '--daily-limit', '1', '--publish',
                    '--publisher-account', 'unused', '--state', str(state_path),
                    '--output', str(Path(directory) / 'drafts')]
            if watch:
                argv.append('--watch')
            with patch.object(sys, 'argv', argv), \
                 patch.object(copyright_guard, 'require_runtime_clearance'), \
                 patch.object(module, 'load_dotenv'), \
                 patch.object(module, 'fetch_trends', **({'side_effect': RuntimeError('Empty feed')} if fail_fetch else {'return_value': [trend]})), \
                 patch.object(module, 'make_draft', return_value=draft) as generate, \
                 patch.object(module, 'publish_article', return_value=123) as publish, \
                 patch.object(news_images, 'source_article_image', return_value='news-image:verified') as image, \
                 patch.object(module.time, 'sleep', side_effect=SystemExit('cycle complete')):
                if watch:
                    with self.assertRaises(SystemExit):
                        module.main()
                else:
                    self.assertEqual(module.main(), 1)
            state = json.loads(state_path.read_text())
            if watch and not fail_fetch:
                publish.assert_called_once()
                self.assertEqual(publish.call_args.args[4], 'news-image:verified')
                image.assert_called_once_with('https://example.invalid/new')
                self.assertEqual(state['created'], 2)
                self.assertIn(processed, state['processed_trends'])
                self.assertEqual(len(state['processed_trends']), 2)
            else:
                generate.assert_not_called()
                publish.assert_not_called()
                self.assertEqual(state['created'], 1)

    def test_watch_continues_after_daily_limit_and_resolves_rss_image(self):
        for folder in ('publisher_business', 'publisher_entertainment', 'publisher_health'):
            with self.subTest(folder=folder):
                self.run_cycle(folder)

    def test_single_run_keeps_daily_limit(self):
        for folder in ('publisher_business', 'publisher_entertainment', 'publisher_health'):
            with self.subTest(folder=folder):
                self.run_cycle(folder, watch=False)

    def test_reuses_login_until_session_expires(self):
        for folder in ('publisher_business', 'publisher_entertainment', 'publisher_health', 'publisher_localnews'):
            with self.subTest(folder=folder):
                module = self.module(folder)
                session = Mock()
                session.post.return_value.json.return_value = {'access_token': 'test'}
                with patch.object(module, 'read_account', return_value=('test@example.invalid', 'test')), \
                     patch.object(module.requests, 'Session', return_value=session), \
                     patch.object(module.time, 'monotonic', return_value=100) as now:
                    self.assertIs(module.publisher_session('https://example.invalid', Path('unused')), session)
                    self.assertIs(module.publisher_session('https://example.invalid', Path('unused')), session)
                    session.post.assert_called_once()
                    now.return_value = 2000
                    module.publisher_session('https://example.invalid', Path('unused'))
                    self.assertEqual(session.post.call_count, 2)

    def test_empty_fallback_retries_in_watch(self):
        for folder in ('publisher_business', 'publisher_entertainment', 'publisher_health'):
            with self.subTest(folder=folder):
                self.run_cycle(folder, fail_fetch=True)


if __name__ == '__main__':
    unittest.main()
