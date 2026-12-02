import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import article_creator as bot


URL = "https://thepeoplesvoice.tv/example-story/"
STORY = {"title": "Example story", "url": URL, "published_at": "", "categories": ["News"]}
SOURCE = {"title": "Example story", "url": URL, "text": "Source text. " * 30, "image_url": "https://thepeoplesvoice.tv/photo.jpg"}
DRAFT = {
    "title": "A report examines technology", "title_2": "Technology report",
    "subtitle": "The publication discusses a technology proposal.",
    "tag_1": "#Technology", "tag_2": "#News",
    "content_html": "<h2>Proposal</h2><p>The publication reports a proposal.</p>",
    "fact_check_notes": "The source has not been independently verified.",
}
REAL_MAKE_DRAFT = bot.make_draft


class SourceTests(unittest.TestCase):
    def test_rss_deduplicates_and_rejects_external_links(self):
        xml = f'''<rss xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
        <item><title>One</title><link>{URL}#comment</link><category>News</category><dc:creator>Author</dc:creator></item>
        <item><title>Duplicate</title><link>{URL}</link></item>
        <item><title>External</title><link>https://example.com/article/</link></item>
        </channel></rss>'''
        stories = bot.parse_feed(xml.encode())
        self.assertEqual(len(stories), 1)
        self.assertEqual(stories[0]["url"], URL)
        self.assertEqual(stories[0]["author"], "Author")

    def test_article_excludes_sidebar_and_scripts(self):
        html = f'''<meta property="og:image" content="/photo.jpg">
        <article><h1 class="entry-title">Story</h1><div class="entry-content">
        <p>{"Relevant material. " * 20}</p><script>Unwanted code</script>
        <div class="sharedaddy"><p>Social buttons</p></div></div></article>
        <aside><p>Unrelated headline</p></aside>'''
        source = bot.parse_article(html, URL)
        self.assertNotIn("Unrelated", source["text"])
        self.assertNotIn("Unwanted", source["text"])
        self.assertNotIn("Social", source["text"])
        self.assertEqual(source["image_candidates"], [SOURCE["image_url"]])

    def test_missing_article_body_is_rejected(self):
        with self.assertRaises(ValueError):
            bot.parse_article("<h1>Error page</h1><p>Access denied</p>", URL)

    def test_draft_html_rejects_scripts_and_event_attributes(self):
        for html in ("<p>Text</p><script>alert(1)</script>", '<p onclick="alert(1)">Text</p>'):
            with self.subTest(html=html), self.assertRaises(ValueError):
                bot.validate_generated_draft({**DRAFT, "content_html": html})


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.args = argparse.Namespace(
            feed_url=bot.FEED_URL, category="news", publish=False, limit=1,
            daily_limit=0, output=root / "drafts", state=root / "state.json",
            base_url="https://fayettevillethepeoplevoice.com", publisher_account=root / "account.txt",
        )
        self.state = bot.load_state(self.args.state)
        patches = {
            "fetch_stories": [STORY], "article_source": SOURCE,
            "make_draft": DRAFT, "validate_image_candidates": SOURCE["image_url"],
            "publish_article": 123,
        }
        self.mocks = {}
        for name, result in patches.items():
            patcher = patch.object(bot, name, return_value=result)
            self.mocks[name] = patcher.start()
            self.addCleanup(patcher.stop)

    def test_one_shot_does_not_regenerate_previous_draft(self):
        self.assertEqual(bot.run_cycle(self.args, self.state), 1)
        reloaded = bot.load_state(self.args.state)
        self.assertEqual(bot.run_cycle(self.args, reloaded), 0)
        self.mocks["make_draft"].assert_called_once()
        self.mocks["publish_article"].assert_not_called()

    def test_saved_draft_can_be_published_without_regeneration(self):
        bot.run_cycle(self.args, self.state)
        self.args.publish = True
        self.args.category = "other-category"
        self.assertEqual(bot.run_cycle(self.args, self.state), 1)
        self.mocks["make_draft"].assert_called_once()
        self.assertEqual(self.mocks["publish_article"].call_args.args[3], "news")
        state = bot.load_state(self.args.state)
        self.assertEqual(state["articles"][URL]["status"], "published")
        self.assertEqual(bot.run_cycle(self.args, state), 0)
        self.mocks["publish_article"].assert_called_once()
        record = json.loads(Path(state["articles"][URL]["draft_path"]).read_text())
        self.assertEqual(record["article_id"], 123)

    def test_ambiguous_publication_is_not_retried(self):
        self.args.publish = True
        self.mocks["publish_article"].side_effect = requests.Timeout("Connection lost")
        self.assertEqual(bot.run_cycle(self.args, self.state), 0)
        state = bot.load_state(self.args.state)
        self.assertEqual(state["articles"][URL]["status"], "publishing")
        bot.run_cycle(self.args, state)
        self.mocks["publish_article"].assert_called_once()

    def test_explicit_http_rejection_can_be_retried(self):
        self.args.publish = True
        self.mocks["publish_article"].side_effect = RuntimeError("No se pudo publicar el artículo (HTTP 403): Publisher permission is required")
        self.assertEqual(bot.run_cycle(self.args, self.state), 0)
        self.assertEqual(bot.load_state(self.args.state)["articles"][URL]["status"], "draft")
        self.mocks["publish_article"].side_effect = None
        self.assertEqual(bot.run_cycle(self.args, self.state), 1)
        self.mocks["make_draft"].assert_called_once()

    def test_daily_limit_applies_across_cycles(self):
        self.args.daily_limit = 1
        bot.run_cycle(self.args, self.state)
        second = {**STORY, "url": "https://thepeoplesvoice.tv/second-story/"}
        self.mocks["fetch_stories"].return_value = [second]
        self.assertEqual(bot.run_cycle(self.args, self.state), 0)
        self.mocks["make_draft"].assert_called_once()
        self.state["date"] = "2000-01-01"
        self.assertEqual(bot.run_cycle(self.args, self.state), 1)

    def test_missing_image_skips_publication_and_generation(self):
        self.args.publish = True
        self.mocks["article_source"].return_value = {**SOURCE, "image_url": ""}
        self.assertEqual(bot.run_cycle(self.args, self.state), 0)
        self.mocks["make_draft"].assert_not_called()
        self.mocks["publish_article"].assert_not_called()

    def test_list_only_does_not_use_credentials_or_modify_state(self):
        with patch.object(sys, "argv", ["article_creator.py", "--list-only"]), \
                patch.object(bot, "required_env") as required, \
                patch.object(bot, "read_account") as account:
            self.assertEqual(bot.main(), 0)
        required.assert_not_called()
        account.assert_not_called()
        self.mocks["make_draft"].assert_not_called()
        self.assertFalse(self.args.state.exists())

    def test_generation_request_has_source_and_editorial_fields(self):
        # Utiliza la implementación real aunque los ciclos tengan generación simulada.
        response = Mock()
        response.json.return_value = {"choices": [{"message": {"content": json.dumps(DRAFT)}}]}
        with patch.object(bot.requests, "post", return_value=response) as post, \
                patch.object(bot, "required_env", return_value="test-key"):
            draft = REAL_MAKE_DRAFT(STORY, SOURCE, "news")
        self.assertEqual(draft, DRAFT)
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["response_format"], {"type": "json_object"})
        prompt = body["messages"][-1]["content"]
        self.assertIn(URL, prompt)
        self.assertIn("fact_check_notes", prompt)
        self.assertIn("Attribute unverified claims", prompt)


if __name__ == "__main__":
    unittest.main()
