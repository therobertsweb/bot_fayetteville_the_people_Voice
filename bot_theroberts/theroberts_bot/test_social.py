import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import bot
import social


ARTICLE = {"title": "Privacy and Brand Trust", "url": "https://theroberts.io/blog/privacy.html", "image_url": "https://theroberts.io/assets/privacy.jpg"}
SETTINGS = ("test-secret", ["channel-1", "channel-2"], "shareNow")


class BufferCooldownTests(unittest.TestCase):
    def test_rate_limit_is_shared_between_articles_without_write_retries(self):
        import tempfile
        from pathlib import Path
        import requests
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'cooldown.json'
            response = requests.Response()
            response.status_code = 429
            response.headers['Retry-After'] = '900'
            session = Mock()
            session.post.return_value = response
            with patch.object(social, 'BUFFER_COOLDOWN', path), patch.object(social.time, 'time', return_value=100):
                with self.assertRaises(social.BufferRejected):
                    social.buffer_request(session, social.BUFFER_API)
                session.post.assert_called_once()
                session.post.reset_mock()
                with self.assertRaisesRegex(social.BufferRejected, 'en espera'):
                    social.buffer_request(session, social.BUFFER_API)
                session.post.assert_not_called()
                self.assertEqual(json.loads(path.read_text())['until'], 1000)


class SocialTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        cooldown = patch.object(social, "BUFFER_COOLDOWN", Path(directory.name) / "cooldown.json")
        cooldown.start()
        self.addCleanup(cooldown.stop)
        posts = patch.object(social, "recent_posts", return_value=[])
        self.mock_posts = posts.start()
        self.addCleanup(posts.stop)
        channels = patch.object(social, "list_channels", return_value=[{"id": "channel-1", "service": "linkedin"}, {"id": "channel-2", "service": "twitter"}])
        channels.start()
        self.addCleanup(channels.stop)

    def test_payload_is_main_image_title_and_article_url(self):
        session = Mock()
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value = {"data": {"createPost": {"__typename": "PostActionSuccess", "post": {"id": "post-1", "status": "pending"}}}}
        self.assertEqual(social.create_post(session, "secret", "channel-1", "shareNow", ARTICLE), "post-1")
        payload = session.post.call_args.kwargs["json"]["variables"]["input"]
        self.assertEqual(payload["text"], ARTICLE["title"] + "\n\n" + ARTICLE["url"])
        self.assertEqual(payload["assets"], [{"image": {"url": ARTICLE["image_url"]}}])
        self.assertEqual(payload["mode"], "shareNow")
        self.assertEqual(payload["schedulingType"], "automatic")
        self.assertFalse(payload["needsApproval"])

    def test_typed_rejection_is_not_a_success(self):
        session = Mock()
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value = {"data": {"createPost": {"__typename": "PostInvalidInputError", "message": "invalid"}}}
        with self.assertRaises(social.BufferRejected):
            social.create_post(session, "secret", "channel-1", "shareNow", ARTICLE)

    def test_facebook_requires_explicit_post_type(self):
        session = Mock()
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value = {"data": {"createPost": {"__typename": "PostActionSuccess", "post": {"id": "post"}}}}
        social.create_post(session, "secret", "channel-1", "shareNow", ARTICLE, service="facebook")
        self.assertEqual(session.post.call_args.kwargs["json"]["variables"]["input"]["metadata"], {"facebook": {"type": "post"}})

    def test_remote_sent_post_is_reconciled_without_new_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            db = bot.database(Path(directory) / "state.sqlite3")
            self.mock_posts.return_value = [{"id": "remote", "channelId": "channel-1", "text": ARTICLE["title"] + "\n\n" + ARTICLE["url"], "status": "sent", "assets": [{"mimeType": "image/png"}]}]
            with patch.object(social, "metadata", return_value=ARTICLE), patch.object(social, "create_post") as send:
                social.share_article(db, "key", {}, {}, ("secret", ["channel-1"], "shareNow"))
                send.assert_not_called()
            self.assertEqual(db.execute("SELECT status,post_id FROM social_posts").fetchone(), ("accepted", "remote"))
            db.close()

    def test_duplicate_rejection_is_uncertain_and_never_blindly_retried(self):
        session = Mock()
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value = {"data": {"createPost": {"__typename": "PostInvalidInputError", "message": "You've already got this one scheduled or posted"}}}
        with self.assertRaises(ValueError) as error:
            social.create_post(session, "secret", "channel-1", "shareNow", ARTICLE)
        self.assertNotIsInstance(error.exception, social.BufferRejected)

    def test_graphql_errors_are_uncertain(self):
        session = Mock()
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value = {"errors": [{"message": "failure"}]}
        with self.assertRaises(ValueError) as error:
            social.create_post(session, "secret", "channel-1", "shareNow", ARTICLE)
        self.assertNotIsInstance(error.exception, social.BufferRejected)

    def test_metadata_uses_published_page_image_not_source_photo(self):
        session = Mock()
        response = session.get.return_value
        response.url = ARTICLE["url"]
        response.headers = {"Content-Type": "text/html"}
        response.text = '<h1>Privacy and Brand Trust</h1><meta property="og:image" content="/assets/privacy.jpg">'
        with patch.object(social.requests, "get") as image_get:
            image_get.return_value.__enter__.return_value.headers = {"Content-Type": "image/jpeg"}
            result = social.metadata(session, {"title": ARTICLE["title"], "image_url": "https://source.org/photo.jpg"}, {"url": ARTICLE["url"]}, "https://theroberts.io")
        self.assertEqual(result, ARTICLE)

    def test_missing_main_photo_prevents_sharing(self):
        session = Mock()
        response = session.get.return_value
        response.url = ARTICLE["url"]
        response.headers = {"Content-Type": "text/html"}
        response.text = '<h1>Privacy and Brand Trust</h1>'
        with self.assertRaisesRegex(ValueError, "foto principal"):
            social.metadata(session, {"title": ARTICLE["title"]}, {"url": ARTICLE["url"]}, "https://theroberts.io")

    def test_article_id_resolves_url_from_preview_api(self):
        session = Mock()
        preview = Mock()
        preview.json.return_value = {"data": [{"id": 123, "url": "/blog/privacy.html"}]}
        page = Mock(url=ARTICLE["url"], headers={"Content-Type": "text/html"}, text='<h1>Privacy and Brand Trust</h1><meta property="og:image" content="/assets/privacy.jpg">')
        session.get.side_effect = [preview, page]
        with patch.object(social.requests, "get") as image_get:
            image_get.return_value.__enter__.return_value.headers = {"Content-Type": "image/jpeg"}
            self.assertEqual(social.metadata(session, {"title": ARTICLE["title"]}, {"id": 123}, "https://theroberts.io"), ARTICLE)

    def test_generic_landing_page_cannot_be_shared_as_article(self):
        session = Mock()
        response = session.get.return_value
        response.url = ARTICLE["url"]
        response.headers = {"Content-Type": "text/html"}
        response.text = '<h1>TheRoberts Marketing Agency</h1><meta property="og:image" content="/logo.jpg">'
        with self.assertRaisesRegex(ValueError, "no coincide"):
            social.metadata(session, {"title": ARTICLE["title"]}, {"url": ARTICLE["url"]}, "https://theroberts.io")

    def test_channels_are_explicit_and_duplicates_removed(self):
        with patch.dict(os.environ, {"BUFFER_ENABLED": "true", "BUFFER_API_KEY": "secret", "BUFFER_CHANNEL_IDS": "a, a,b"}, clear=True):
            self.assertEqual(social.config(), ("secret", ["a", "b"], "shareNow"))
        with patch.dict(os.environ, {"BUFFER_ENABLED": "true", "BUFFER_API_KEY": "secret"}, clear=True):
            with self.assertRaises(ValueError):
                social.config()

    def test_already_shared_channels_are_never_sent_again(self):
        with tempfile.TemporaryDirectory() as directory:
            db = bot.database(Path(directory) / "state.sqlite3")
            with patch.object(social, "metadata", return_value=ARTICLE), patch.object(social, "create_post", return_value="post-1") as send:
                social.share_article(db, "key", {}, {}, SETTINGS)
                social.share_article(db, "key", {}, {}, SETTINGS)
                self.assertEqual(send.call_count, 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM social_posts WHERE status='accepted'").fetchone()[0], 2)
            db.close()

    def test_timeout_is_not_retried_and_other_channel_continues(self):
        with tempfile.TemporaryDirectory() as directory:
            db = bot.database(Path(directory) / "state.sqlite3")
            with patch.object(social, "metadata", return_value=ARTICLE), patch.object(social, "create_post", side_effect=[bot.requests.Timeout(), "post-2"]) as send:
                social.share_article(db, "key", {}, {}, SETTINGS)
                social.share_article(db, "key", {}, {}, SETTINGS)
                self.assertEqual(send.call_count, 2)
            self.assertEqual(dict(db.execute("SELECT channel,status FROM social_posts")), {"channel-1": "unknown", "channel-2": "accepted"})
            db.close()

    def test_rejected_channel_retries_without_repeating_successful_channel(self):
        with tempfile.TemporaryDirectory() as directory:
            db = bot.database(Path(directory) / "state.sqlite3")
            with patch.object(social, "metadata", return_value=ARTICLE), patch.object(social, "create_post", side_effect=[social.BufferRejected(), "post-2", "post-1"]) as send:
                social.share_article(db, "key", {}, {}, SETTINGS)
                social.share_article(db, "key", {}, {}, SETTINGS)
                self.assertEqual(send.call_count, 3)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM social_posts WHERE status='accepted'").fetchone()[0], 2)
            db.close()

    def test_unpublished_drafts_are_never_shared(self):
        with tempfile.TemporaryDirectory() as directory:
            db = bot.database(Path(directory) / "state.sqlite3")
            db.execute("INSERT INTO articles VALUES ('key','Title','missing','draft','2026-10-12',NULL)")
            with patch.object(social, "config", return_value=SETTINGS), patch.object(social, "share_article") as send:
                social.share_pending(db)
                send.assert_not_called()
            db.close()


if __name__ == "__main__":
    unittest.main()
