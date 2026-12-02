import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import negative_bot as bot
from bot import Account, Article, AuthenticatedSession


class ExclusionTests(unittest.TestCase):
    def test_generation_quota_aborts_all_remaining_jobs(self):
        session = Mock()
        session.get.return_value.json.return_value = {'data': {'author_id': 8, 'title': 'Article', 'content': 'Text'}}
        args = SimpleNamespace(mode='comments', comment=None, publish=True, delay=0)
        with patch.object(bot, 'make_comment', side_effect=bot.GenerationUnavailable('quota')) as generate, \
             patch.object(bot, 'publish_comment') as publish:
            with self.assertRaises(bot.GenerationUnavailable):
                bot.process(session, 'https://test', [Article(1, 'a', 'a'), Article(2, 'b', 'b')],
                            Account('a@test', 'pw'), {'id': '7'}, args, set())
            generate.assert_called_once()
            publish.assert_not_called()

    def test_expired_token_refreshes_and_retries_once(self):
        session = AuthenticatedSession("https://test", Account("a@test", "pw"))
        session.headers["Authorization"] = "Bearer expired"
        expired = Mock(status_code=401)
        refreshed = Mock(status_code=200)
        with patch("requests.Session.request", side_effect=[expired, refreshed]) as request, patch("bot.login") as login:
            self.assertIs(session.get("https://test/api/v1/posts"), refreshed)
            login.assert_called_once_with(session, "https://test", "a@test", "pw")
            self.assertEqual(request.call_count, 2)
        with patch("requests.Session.request", return_value=expired) as request, patch("bot.login") as login:
            self.assertIs(session.get("https://test/api/v1/posts"), expired)
            self.assertEqual(request.call_count, 2)
            self.assertEqual(login.call_count, 1)
        session.close()

    def test_login_failure_is_not_retried_recursively(self):
        from bot import login, ApiAuthError
        session = AuthenticatedSession("https://test", Account("a@test", "pw"))
        session.headers["Authorization"] = "Bearer expired"
        rejected = Mock(status_code=401)
        rejected.json.return_value = {"error": {"message": "Invalid credentials"}}
        with patch("requests.Session.request", return_value=rejected) as request:
            with self.assertRaises(ApiAuthError):
                login(session, "https://test", "a@test", "pw")
            self.assertEqual(request.call_count, 1)
        session.close()

    def test_reply_creates_draft_with_parent_then_publishes(self):
        session = Mock()
        session.post.return_value.json.return_value = {"data": {"id": 25}}
        bot.publish_reply(session, "https://test", Article(2, "Title", "slug"), 11, "Feedback")
        calls = session.post.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].args[0], "https://test/api/v1/posts/2/comments")
        self.assertEqual(calls[0].kwargs["json"], {"content": "Feedback", "parent_id": 11})
        self.assertEqual(calls[1].args[0], "https://test/api/v1/comments/25/publish")

    def test_preview_does_not_publish_or_save_state(self):
        session = Mock()
        session.get.return_value.json.return_value = {"data": {"author_id": 8, "title": "Article", "content": "Text"}}
        with tempfile.TemporaryDirectory() as folder:
            args = SimpleNamespace(mode="both", comment="Feedback", publish=False,
                                   state=Path(folder) / "state.json", delay=0)
            targets = [{"id": 11, "user_id": 8, "content": "Other comment"}]
            with patch.object(bot, "comments", return_value=iter(targets)):
                self.assertEqual(bot.process(session, "https://test", [Article(2, "Article", "article")],
                                             Account("a@test", "pw"), {"id": "7"}, args, set()), 0)
            session.post.assert_not_called()
            self.assertFalse(args.state.exists())

    def test_identity_is_conservative(self):
        current = {"id": "7", "email": "me@example.com"}
        self.assertTrue(bot.ownership({"author": {"id": 7}}, current))
        self.assertTrue(bot.ownership({"author_email": "ME@example.com"}, current))
        self.assertFalse(bot.ownership({"user_id": 8}, current))
        self.assertIsNone(bot.ownership({"author": {"name": "Me"}}, current))
        self.assertTrue(bot.ownership({"author_id": 7, "author_email": "other@example.com"}, current))

    def test_each_account_excludes_own_articles_and_comments(self):
        articles = [Article(1, "Own", "own"), Article(2, "Other", "other"), Article(3, "Unknown", "unknown")]
        details = {
            1: {"author_id": 7, "title": "Own", "content": "Text"},
            2: {"author_id": 8, "title": "Other", "content": "Text"},
            3: {"title": "Unknown", "content": "Text"},
        }
        session = Mock()
        session.get.side_effect = lambda url, **kw: Mock(json=lambda: {"data": details[int(url.rsplit('/', 1)[1])]})
        targets = [{"id": 10, "user_id": 7, "content": "First"},
                   {"id": 11, "user_id": 8, "content": "Second"},
                   {"id": 12, "content": "Unknown author"}]
        with tempfile.TemporaryDirectory() as folder:
            args = SimpleNamespace(mode="both", comment="Critical feedback", publish=True,
                                   state=Path(folder) / "state.json", delay=0)
            actions = set()
            with patch.object(bot, "comments", return_value=iter(targets)), patch.object(bot, "publish_comment") as publish, patch.object(bot, "publish_reply") as reply:
                self.assertEqual(bot.process(session, "http://test", articles, Account("a@test", "pw"), {"id": "7"}, args, actions), 0)
                self.assertEqual(publish.call_args.args[2].id, 2)
                self.assertEqual(publish.call_count, 1)
                self.assertEqual(reply.call_args.args[3], 11)
                self.assertEqual(reply.call_count, 1)
            with patch.object(bot, "comments", return_value=iter(targets)), patch.object(bot, "publish_comment") as publish, patch.object(bot, "publish_reply") as reply:
                bot.process(session, "http://test", articles, Account("b@test", "pw"), {"id": "8"}, args, actions)
                self.assertEqual(publish.call_args.args[2].id, 1)
                self.assertEqual(reply.call_args.args[3], 10)
            self.assertEqual(len(bot.load_actions(args.state)), 4)
            with patch.object(bot, "comments", return_value=iter(targets)), patch.object(bot, "publish_comment") as publish, patch.object(bot, "publish_reply") as reply:
                bot.process(session, "http://test", articles, Account("a@test", "pw"), {"id": "7"}, args, actions)
                publish.assert_not_called()
                reply.assert_not_called()

    def test_failed_publication_is_not_recorded(self):
        session = Mock()
        session.get.return_value.json.return_value = {"data": {"author_id": 8, "title": "Article", "content": "Text"}}
        with tempfile.TemporaryDirectory() as folder:
            args = SimpleNamespace(mode="comments", comment="Critical feedback", publish=True,
                                   state=Path(folder) / "state.json", delay=0)
            actions = set()
            with patch.object(bot, "publish_comment", side_effect=RuntimeError("Failed")):
                self.assertEqual(bot.process(session, "http://test", [Article(2, "Article", "article")], Account("a@test", "pw"), {"id": "7"}, args, actions), 1)
            self.assertEqual(actions, set())
            self.assertFalse(args.state.exists())


if __name__ == "__main__":
    unittest.main()
