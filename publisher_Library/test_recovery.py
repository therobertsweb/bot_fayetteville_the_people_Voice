import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import article_creator as bot

class RecoveryTests(unittest.TestCase):
    @patch.object(bot, "prepare_image", return_value=b"clean-image")
    @patch.object(bot, "upload_image", return_value="/static/media/clean.webp")
    def test_payload_limits_and_stable_slug(self, upload, prepare):
        session = Mock()
        session.post.side_effect = [Mock(json=lambda: {"access_token": "test"}), Mock(status_code=200, json=lambda: {"data": {"id": 1}})]
        draft = {"title": "x"*130, "subtitle": "s"*2100, "title_2": "t"*1200, "tag_1": "a"*250, "content_html": "text", "_url": "faylib-event-123"}
        with patch.object(bot, "read_account", return_value=("a", "p")), patch.object(bot.requests, "Session", return_value=session):
            self.assertEqual(bot.publish_article("https://test", Path("account"), draft, "community", "https://test/image", {}), 1)
        data = session.post.call_args.kwargs["json"]
        self.assertEqual(len(data["title"]), 100)
        self.assertEqual(len(data["subtitle"]), 2000)
        self.assertEqual(len(data["title_2"]), 1000)
        self.assertEqual(data["url"], "faylib-event-123")

if __name__ == "__main__":
    unittest.main()
