from pathlib import Path
import json
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import publisher_recovery
import test_four_publishers_recovery


class PublisherRecoveryTests(unittest.TestCase):
    def test_site_rate_limit_is_preserved_for_the_cycle_backoff(self):
        import requests
        loader = test_four_publishers_recovery.RecoveryTests()
        for folder in ('publisher_business', 'publisher_entertainment', 'publisher_health'):
            bot = loader.module(folder)
            response = requests.Response()
            response.status_code = 429
            response.url = 'https://site.test/api/v1/posts'
            session = Mock()
            session.post.return_value = response
            draft = dict(title='Verified English headline', title_2='English headline',
                         subtitle='A verified summary.', content_html='<p>Original English information.</p>')
            with self.subTest(folder=folder), patch.object(bot, 'validate_draft'), \
                 patch.object(bot, 'prepare_image', return_value=b'clean-image'), \
                 patch.object(bot, 'upload_image', return_value='/static/media/clean.jpg'), \
                 patch.object(bot, 'publisher_session', return_value=session):
                with self.assertRaises(requests.HTTPError) as error:
                    bot.publish_article('https://site.test', Path('unused'), draft, 'news',
                                        'https://source.test/photo', {})
                self.assertEqual(error.exception.response.status_code, 429)
                session.post.assert_called_once()

    def test_confirmed_exact_source_is_found_and_blocked_records_are_excluded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ledger.db'
            with sqlite3.connect(path) as db:
                db.executescript('CREATE TABLE articles(id INTEGER,content TEXT); CREATE TABLE blocked(id INTEGER);')
                db.executemany('INSERT INTO articles VALUES (?,?)', [
                    (7, '<a href="https://source.test/story">Source</a>'),
                    (8, '<a href="https://source.test/blocked">Source</a>')])
                db.execute('INSERT INTO blocked VALUES (8)')
            with patch.object(publisher_recovery, 'DATABASE', path):
                self.assertEqual(publisher_recovery.reviewed_source_id('https://source.test/story'), 7)
                self.assertIsNone(publisher_recovery.reviewed_source_id('https://source.test/story-other'))
                self.assertIsNone(publisher_recovery.reviewed_source_id('https://source.test/blocked'))

    def test_missing_ledger_is_never_treated_as_a_confirmed_article(self):
        with patch.object(publisher_recovery, 'DATABASE', Path('/nonexistent/ledger.db')):
            self.assertIsNone(publisher_recovery.reviewed_source_id('https://source.test/story'))

    def test_truncated_slugs_are_valid_for_active_publishers(self):
        loader = test_four_publishers_recovery.RecoveryTests()
        for folder in ('publisher_business', 'publisher_entertainment', 'publisher_health', 'publisher_Library'):
            with self.subTest(folder=folder):
                bot = loader.module(folder)
                self.assertRegex(bot.slugify('a' * 89 + ' b'), r'^[a-z0-9]+(?:-[a-z0-9]+)*$')

    def test_failed_send_reuses_saved_draft_and_confirmed_source_skips_generation(self):
        import copyright_guard
        loader = test_four_publishers_recovery.RecoveryTests()
        for folder in ('publisher_business', 'publisher_entertainment', 'publisher_health'):
            bot = loader.module(folder)
            with self.subTest(folder=folder), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                trend = dict(query='Verified news', links={'article': 'https://source.test/story'},
                             source_record=dict(url='https://source.test/story', image_url='https://source.test/photo'))
                draft = dict(title='Verified English headline', content_html='<p>Original English text.</p>')
                argv = ['article_creator.py', '--watch', '--publish', '--publisher-account', 'unused',
                        '--state', str(root/'state.json'), '--output', str(root/'drafts')]
                with patch.object(sys, 'argv', argv), patch.object(copyright_guard, 'require_runtime_clearance'), \
                     patch.object(bot, 'load_dotenv'), patch.object(bot, 'fetch_trends', return_value=[trend]), \
                     patch.object(publisher_recovery, 'reviewed_source_id', return_value=None) as known, \
                     patch.object(bot, 'make_draft', return_value=draft) as generate, \
                     patch.object(bot, 'publish_article', side_effect=RuntimeError('Connection lost')) as send, \
                     patch.object(bot.time, 'sleep', side_effect=SystemExit):
                    for _ in range(2):
                        with self.assertRaises(SystemExit):
                            bot.main()
                    generate.assert_called_once()
                    self.assertEqual(send.call_count, 2)
                    self.assertEqual(send.call_args_list[0].args[2], send.call_args_list[1].args[2])
                    if (root/'state.json').exists():
                        self.assertEqual(json.loads((root/'state.json').read_text())['processed_trends'], [])
                    generate.reset_mock()
                    send.reset_mock()
                    known.return_value = 42
                    with self.assertRaises(SystemExit):
                        bot.main()
                    generate.assert_not_called()
                    send.assert_not_called()
                    state = json.loads((root/'state.json').read_text())
                    self.assertEqual(len(state['processed_trends']), 1)
