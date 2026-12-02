import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import requests
import bot


class BotTests(unittest.TestCase):
    def run_bot(self, path, comments, publish=True, **kwargs):
        accounts = [bot.Account('a', 'x'), bot.Account('b', 'x')]
        with patch.object(bot, 'login', side_effect=[1, 2]) as login, \
             patch.object(bot, 'article_comment_authors', return_value=set()), \
             patch.object(bot, 'article_content', return_value=('title', 'body')) as content, \
             patch.object(bot, 'make_comment', side_effect=comments), \
             patch.object(bot, 'publish_comment') as send, \
             patch.object(bot.random, 'shuffle', side_effect=lambda items: items.reverse()):
            bot.process_articles(Mock(), 'http://test', [bot.Article(1, 't', 's')],
                                 accounts, publish, None, 0, set(), path, **kwargs)
            return login, content, send

    def test_generation_failure_aborts_without_reserving_comment_or_trying_next_post(self):
        response = requests.Response()
        response.status_code = 429
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'state.json'
            with patch.object(bot, 'article_comment_authors', return_value=set()), \
                 patch.object(bot, 'login', return_value=7), \
                 patch.object(bot, 'article_content', return_value=('Title', 'Body')), \
                 patch.object(bot, 'make_comment', side_effect=bot.GenerationUnavailable('quota', response=response)) as generate, \
                 patch.object(bot, 'publish_comment') as publish:
                with self.assertRaises(bot.GenerationUnavailable):
                    bot.process_articles(Mock(), 'https://test', [bot.Article(1, 'a', 'a'), bot.Article(2, 'b', 'b')],
                                         [bot.Account('a', 'p')], True, None, 0, set(), state)
                generate.assert_called_once()
                publish.assert_not_called()
                self.assertFalse(state.exists())

    def test_unique_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'state.json'
            login, content, send = self.run_bot(path, ['Same text!', ' same TEXT '])
            self.assertEqual(content.call_count, 1)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(json.loads(path.read_text())['reserved_authors']['1'], [2])
            _, _, send = self.run_bot(path, ['SAME TEXT'])
            self.assertEqual(send.call_count, 0)

    def test_preview_does_not_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'state.json'
            _, _, send = self.run_bot(path, ['one', 'two'], publish=False)
            self.assertFalse(path.exists())
            send.assert_not_called()

    def test_cached_logins_and_failed_accounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            login, _, send = self.run_bot(Path(tmp) / 's.json', ['one'],
                account_sessions={0: Mock()}, account_user_ids={0: 1}, failed_accounts={1})
            login.assert_not_called()
            self.assertEqual(send.call_count, 1)

    def test_completed_skipped(self):
        with patch.object(bot, 'article_comment_authors') as read:
            bot.process_articles(Mock(), '', [bot.Article(1, '', '')], [], True,
                                 None, 0, {1}, None)
            read.assert_not_called()

    def test_rate_limit_no_write_retry(self):
        response = requests.Response()
        response.status_code = 429
        response.headers['Retry-After'] = '120'
        with patch.object(requests.Session, 'request', return_value=response) as request, \
             patch.object(bot.time, 'sleep'), patch.object(bot.time, 'monotonic', return_value=10):
            with self.assertRaises(requests.HTTPError):
                bot.PacedSession().post('http://test')
            request.assert_called_once()
            self.assertEqual(bot.PacedSession.next_request, 130)
        bot.PacedSession.next_request = 0

class RecoveryTests(unittest.TestCase):
    def response(self, status, data=None):
        r = Mock(status_code=status, text="error")
        r.json.return_value = data or {}
        return r

    def test_expired_draft_token_refreshes_once(self):
        session = Mock()
        session.post.side_effect = [self.response(401), self.response(200, {"data": {"id": 8}}), self.response(200)]
        refresh = Mock()
        bot.publish_comment(session, "https://test", bot.Article(1, "t", "s"), "hello", refresh)
        refresh.assert_called_once()
        self.assertEqual(session.post.call_count, 3)

    def test_expired_publish_token_reuses_draft(self):
        session = Mock()
        session.post.side_effect = [self.response(200, {"data": {"id": 8}}), self.response(401), self.response(200)]
        bot.publish_comment(session, "https://test", bot.Article(1, "t", "s"), "hello", Mock())
        urls = [call.args[0] for call in session.post.call_args_list]
        self.assertEqual(urls[1], urls[2])
        self.assertEqual(urls.count(urls[0]), 1)

    def test_timeout_never_replays_creation(self):
        session = Mock()
        session.post.side_effect = requests.Timeout()
        refresh = Mock()
        with self.assertRaises(requests.Timeout):
            bot.publish_comment(session, "https://test", bot.Article(1, "t", "s"), "hello", refresh)
        session.post.assert_called_once()
        refresh.assert_not_called()

if __name__ == '__main__':
    unittest.main()
