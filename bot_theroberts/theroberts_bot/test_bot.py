import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import bot


class BotTests(unittest.TestCase):
    def test_deployment_survives_replacement_of_env_settings_without_touching_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deployment.json"
            path.write_text(json.dumps({"THEROBERTS_AUTH": "dashboard", "THEROBERTS_PUBLISH_PATH": "/dashboard/articles/new", "BUFFER_CHANNEL_IDS": "a,b,c"}))
            with patch.dict(os.environ, {"THEROBERTS_AUTH": "bearer", "THEROBERTS_PUBLISH_PATH": "", "BUFFER_CHANNEL_IDS": "", "OPENAI_API_KEY": "secret"}, clear=True):
                bot.load_deployment_settings(path)
                self.assertEqual(os.environ["THEROBERTS_AUTH"], "dashboard")
                self.assertEqual(os.environ["BUFFER_CHANNEL_IDS"], "a,b,c")
                self.assertEqual(os.environ["OPENAI_API_KEY"], "secret")

    def test_deployment_rejects_credentials_in_nonsecret_config(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deployment.json"
            path.write_text(json.dumps({"OPENAI_API_KEY": "secret"}))
            with self.assertRaises(ValueError):
                bot.load_deployment_settings(path)

    def test_recent_controversy_is_ranked_old_and_undated_are_excluded(self):
        feed = b'''<rss><channel>
        <item><title>Google privacy lawsuit threatens advertising</title><link>https://example.org/new</link><pubDate>Mon, 12 Oct 2026 08:00:00 GMT</pubDate></item>
        <item><title>Google privacy lawsuit</title><link>https://example.org/old</link><pubDate>Mon, 12 Oct 2025 08:00:00 GMT</pubDate></item>
        <item><title>Privacy lawsuit</title><link>https://example.org/no-date</link></item>
        </channel></rss>'''
        items = bot.parse_feed(feed, {"name": "Test", "topic": "marketing"}, datetime(2026, 10, 12, 12, tzinfo=timezone.utc), 7)
        self.assertEqual(len(items), 1)
        self.assertGreater(items[0]["score"], 20)

    def test_atom_feed(self):
        feed = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>AI privacy backlash</title><link href="https://example.org/story"/><updated>2026-10-12T08:00:00Z</updated></entry></feed>'''
        self.assertEqual(len(bot.parse_feed(feed, {"name": "Test", "topic": "technology"}, datetime(2026, 10, 12, 12, tzinfo=timezone.utc), 7)), 1)

    def test_neutral_reports_are_retained_for_corroboration(self):
        feed = b'''<rss><channel><item><title>Vendor releases software update</title><link>https://example.org/update</link><pubDate>Mon, 12 Oct 2026 08:00:00 GMT</pubDate></item></channel></rss>'''
        source = {"name": "Media", "topic": "cybersecurity"}
        now = datetime(2026, 10, 12, 12, tzinfo=timezone.utc)
        self.assertEqual(bot.parse_feed(feed, source, now, 7), [])
        items = bot.parse_feed(feed, source, now, 7, include_supporting=True)
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0]["editorial_eligible"])

    def test_cve_identifies_reports_with_different_headlines(self):
        seed = {"title": "Critical flaw in appliance", "summary": "Vendor fixed CVE-2026-12345", "topic": "cybersecurity", "url": "https://a.org/report"}
        other = {"title": "October product update", "summary": "Patch for CVE-2026-12345 is available", "topic": "cybersecurity", "url": "https://b.org/update"}
        self.assertTrue(bot.related(seed, other))
        self.assertFalse(bot.related(seed, {**other, "summary": "Patch for CVE-2026-99999 is available"}))

    def test_only_primary_source_can_generate_without_a_second_report(self):
        for primary in (True, False):
            with self.subTest(primary=primary), tempfile.TemporaryDirectory() as directory:
                args = Mock(publish=False, output=Path(directory), discover_only=False, daily_limit=3, limit=1, min_sources=2, language="English")
                db = bot.database(Path(directory) / "state.sqlite3")
                seed = {"title": "Vendor vulnerability research", "url": "https://example.org/research", "topic": "cybersecurity", "primary": primary}
                draft = {"title": "Analysis", "subtitle": "Summary", "content_html": "<p>Evidence</p>", "created_at": datetime.now(timezone.utc).isoformat(), "sources": [{"url": seed["url"]}]}
                with patch.object(bot, "discover", return_value=[seed]), patch.object(bot, "read_source", return_value={**seed, "text": "verified " * 150}), patch.object(bot, "generate", return_value=draft) as generate:
                    bot.run(args, db)
                    self.assertEqual(generate.call_count, int(primary))
                db.close()

    def test_web_design_accepts_recent_noncontroversial_news_only(self):
        feed = b'''<rss><channel>
        <item><title>New accessible CSS layouts</title><link>https://example.org/design</link><pubDate>Mon, 12 Oct 2026 08:00:00 GMT</pubDate></item>
        <item><title>Older CSS layouts</title><link>https://example.org/old</link><pubDate>Mon, 12 Oct 2025 08:00:00 GMT</pubDate></item>
        <item><title>Undated CSS layouts</title><link>https://example.org/undated</link></item>
        </channel></rss>'''
        source = {"name": "Design", "topic": "web_design"}
        now = datetime(2026, 10, 12, 12, tzinfo=timezone.utc)
        items = bot.parse_feed(feed, source, now, 7)
        self.assertEqual([item["url"] for item in items], ["https://example.org/design"])
        self.assertEqual(items[0]["controversy_score"], 0)
        self.assertEqual(bot.parse_feed(feed, {**source, "topic": "marketing"}, now, 7), [])

    def test_rdf_design_feed_uses_dublin_core_date(self):
        feed = b'''<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
        <item><title>Accessible web typography</title><link>https://example.org/typography</link><dc:date>2026-10-12T08:00:00Z</dc:date></item></rdf:RDF>'''
        items = bot.parse_feed(feed, {"name": "Design", "topic": "web_design"}, datetime(2026, 10, 12, 12, tzinfo=timezone.utc), 7)
        self.assertEqual(len(items), 1)

    def test_official_vulnerability_notice_is_eligible(self):
        feed = b'''<rss><channel><item><title>Multiple vulnerabilities in Thelia</title><link>https://example.org/advisory</link><pubDate>Mon, 12 Oct 2026 08:00:00 GMT</pubDate></item></channel></rss>'''
        self.assertEqual(len(bot.parse_feed(feed, {"name": "CERT", "topic": "cybersecurity"}, datetime(2026, 10, 12, 12, tzinfo=timezone.utc), 7)), 1)

    def test_related_requires_shared_topic_and_specific_words(self):
        seed = {"topic": "marketing", "title": "Google advertising privacy lawsuit challenges consent", "url": "https://a.org/1"}
        other = {"topic": "marketing", "title": "Privacy lawsuit challenges Google advertising consent rules", "url": "https://b.org/2"}
        self.assertTrue(bot.related(seed, other))
        self.assertFalse(bot.related(seed, {**other, "title": "Google launches new campaign tools"}))

    def test_html_strips_active_content(self):
        result = bot.clean_html('<p onclick="bad()">Text</p><script>bad()</script><img src=x><a href="javascript:bad()">X</a>')
        self.assertNotIn("script", result)
        self.assertNotIn("onclick", result)
        self.assertNotIn("javascript", result)
        self.assertNotIn("bad()", result)

    def test_related_uses_summary_to_match_different_headlines(self):
        seed = {"topic": "cybersecurity", "title": "Bricksforge WordPress Plugin Vulnerability Exploited in the Wild", "url": "https://a.org/1", "summary": "Bricksforge WordPress unauthenticated remote code execution allows attackers to compromise servers"}
        other = {"topic": "cybersecurity", "title": "Bricksforge WordPress Flaw Enables Unauthenticated RCE", "url": "https://b.org/2", "summary": "Attackers compromise servers through unauthenticated remote code execution in Bricksforge WordPress"}
        self.assertTrue(bot.related(seed, other))
        self.assertFalse(bot.related(seed, {**other, "summary": "Unrelated plugin updates for designers and website administrators"}))

    def test_related_ignores_shared_feed_bylines(self):
        seed = {"topic": "marketing", "title": "Google privacy rules via @sejournal, @MattGSouthern", "url": "https://a.org/1"}
        other = {"topic": "marketing", "title": "Claude fake sources via @sejournal, @MattGSouthern", "url": "https://b.org/2"}
        self.assertFalse(bot.related(seed, other))

    def test_reads_story_body_instead_of_recommended_article_card(self):
        response = Mock()
        response.headers = {"Content-Type": "text/html"}
        response.text = '<main><div class="articlebody"><p>' + "verified evidence " * 70 + '</p></div><article><p>Recommended headline</p></article></main>'
        session = Mock()
        session.get.return_value = response
        result = bot.read_source(session, {"url": "https://example.org/story"})
        self.assertIn("verified evidence", result["text"])
        self.assertNotIn("Recommended", result["text"])

    def test_short_story_body_is_rejected_even_with_large_page_navigation(self):
        response = Mock()
        response.headers = {"Content-Type": "text/html"}
        response.text = '<main><p>' + "unrelated navigation " * 150 + '</p><div class="articlebody"><p>Short teaser</p></div></main>'
        session = Mock()
        session.get.return_value = response
        with self.assertRaisesRegex(ValueError, "Fuente incompleta"):
            bot.read_source(session, {"url": "https://example.org/story"})

    def test_no_publication_route_is_invented(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                bot.publication_config()

    def test_automatic_mode_generates_drafts_until_write_api_is_configured(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(bot.automatic_publication())

    def test_automatic_mode_publishes_when_credentials_are_configured(self):
        with patch.dict(os.environ, {"THEROBERTS_PUBLISH_PATH": "/confirmed/articles", "THEROBERTS_API_TOKEN": "test"}, clear=True):
            self.assertTrue(bot.automatic_publication())

    def test_automatic_mode_rejects_incomplete_publication_credentials(self):
        with patch.dict(os.environ, {"THEROBERTS_PUBLISH_PATH": "/confirmed/articles"}, clear=True):
            with self.assertRaises(ValueError):
                bot.automatic_publication()

    def test_generation_requires_inline_source_citations_after_review(self):
        sources = [{"url": "https://example.org/story", "topic": "marketing", "title": "Privacy debate", "publisher": "Test", "published_at": "2026-10-12", "text": "Evidence"}]
        draft = {f: "value" for f in bot.FIELDS}
        draft["content_html"] = "<p>" + "analysis " * 220 + "</p>"
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test"}), patch.object(bot, "model_article", return_value=draft) as generate:
            with self.assertRaisesRegex(ValueError, "Faltan citas"):
                bot.generate(Mock(), sources, "English")
            self.assertEqual(generate.call_count, 2)

    def test_generation_trims_display_fields_and_requires_single_source_attribution(self):
        source = {"url": "https://example.org/research", "topic": "cybersecurity", "title": "Research", "publisher": "Vendor", "published_at": "2026-10-13", "text": "Evidence", "primary": True}
        draft = {f: "value" for f in bot.FIELDS}
        draft.update(title_2="Long headline " * 20, subtitle="Long summary " * 30, meta_description="Long description " * 30)
        draft["content_html"] = '<p><a href="https://example.org/research">Evidence</a> ' + "analysis " * 220 + "</p>"
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test"}), patch.object(bot, "model_article", return_value=draft) as model:
            result = bot.generate(Mock(), [source], "English")
            for field, limit in (("title_2", 90), ("subtitle", 220), ("meta_description", 160)):
                self.assertLessEqual(len(result[field]), limit)
            for call in model.call_args_list:
                self.assertIn("do not claim independent confirmation", call.args[2])

    def test_generation_decodes_titles_before_applying_character_limits(self):
        source = {"url": "https://example.org/research", "topic": "cybersecurity", "title": "Research", "publisher": "Vendor", "published_at": "2026-10-13"}
        draft = {f: "value" for f in bot.FIELDS}
        draft.update(title="Microsoft&amp;amp;#39;s Takedown", title_2="&amp;amp;#39;" * 90,
                     content_html='<p><a href="https://example.org/research">Evidence</a> ' + "analysis " * 220 + "</p>")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test"}), patch.object(bot, "model_article", return_value=draft):
            result = bot.generate(Mock(), [source], "English")
        self.assertEqual(result["title"], "Microsoft's Takedown")
        self.assertEqual(result["title_2"], "'" * 90)

    def test_generation_rejects_invented_links(self):
        sources = [{"url": "https://example.org/story", "topic": "marketing", "title": "Privacy debate", "publisher": "Test", "published_at": "2026-10-12", "text": "Evidence"}]
        draft = {f: "value" for f in bot.FIELDS}
        draft["content_html"] = '<p><a href="https://invented.org/fact">Claim</a>' + "analysis " * 220 + "</p>"
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test"}), patch.object(bot, "model_article", return_value=draft):
            with self.assertRaisesRegex(ValueError, "enlace sin evidencia"):
                bot.generate(Mock(), sources, "English")

    def test_rejects_cross_site_publication_path(self):
        with patch.dict(os.environ, {"THEROBERTS_PUBLISH_PATH": "//other.org/posts", "THEROBERTS_API_TOKEN": "test"}, clear=True):
            with self.assertRaises(ValueError):
                bot.publication_config()

    def test_browser_session_loads_cookies_and_csrf_without_resending_password(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.json"
            path.write_text(json.dumps({"base_url": "https://theroberts.io", "dashboard_path": "/dashboard/articles", "cookies": [{"name": "session", "value": "private", "domain": "theroberts.io", "path": "/", "expires": -1, "secure": True}]}))
            session = Mock()
            session.headers = {}
            session.cookies = bot.requests.cookies.RequestsCookieJar()
            session.get.return_value.status_code = 200
            session.get.return_value.text = '<input name="_csrf_token" value="csrf">'
            with patch.dict(os.environ, {"THEROBERTS_SESSION_PATH": str(path)}, clear=True):
                bot.apply_browser_session(session, "https://theroberts.io")
            session.post.assert_not_called()
            self.assertEqual(session.cookies.get("session"), "private")
            self.assertEqual(session.headers["X-CSRFToken"], "csrf")

    def test_browser_session_rejects_another_site_and_expired_cookies(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.json"
            data = {"base_url": "https://theroberts.io", "cookies": [{"name": "session", "value": "private", "domain": "other.org", "expires": -1}]}
            path.write_text(json.dumps(data))
            with patch.dict(os.environ, {"THEROBERTS_SESSION_PATH": str(path)}, clear=True):
                with self.assertRaisesRegex(ValueError, "fuera del sitio"):
                    bot.apply_browser_session(Mock(), "https://theroberts.io")
                data["cookies"][0].update(domain="theroberts.io", expires=1)
                path.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "expiró"):
                    bot.apply_browser_session(Mock(), "https://theroberts.io")

    def test_browser_session_rejects_redirect_to_login(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.json"
            path.write_text(json.dumps({"base_url": "https://theroberts.io", "cookies": [{"name": "session", "value": "private", "domain": "theroberts.io", "expires": -1}]}))
            session = Mock()
            session.cookies = bot.requests.cookies.RequestsCookieJar()
            session.get.return_value.status_code = 302
            with patch.dict(os.environ, {"THEROBERTS_SESSION_PATH": str(path)}, clear=True):
                with self.assertRaisesRegex(ValueError, "ya no permite entrar"):
                    bot.apply_browser_session(session, "https://theroberts.io")

    def test_publication_uses_configured_fields_and_confirms_id(self):
        draft = {f: "value" for f in bot.FIELDS}
        draft.update(category="Technology", language="English", title="Microsoft&amp;amp;#39;s Takedown")
        session = Mock()
        session.headers = {}
        session.post.return_value.status_code = 201
        session.post.return_value.json.return_value = {"data": {"id": 123}}
        with patch.dict(os.environ, {"THEROBERTS_PUBLISH_PATH": "/confirmed/articles", "THEROBERTS_API_TOKEN": "test", "THEROBERTS_FIELD_MAP": '{"content_html":"content"}'}, clear=True), patch.object(bot.requests, "Session") as factory:
            factory.return_value.__enter__.return_value = session
            self.assertEqual(bot.publish(draft, "unique"), {"id": 123})
        payload = session.post.call_args.kwargs["json"]
        self.assertEqual(payload["title"], "Microsoft’s Takedown")
        self.assertTrue(payload["slug"].startswith("microsoft-s-takedown-"))
        self.assertIn("content", payload)
        self.assertNotIn("content_html", payload)
        self.assertNotIn("fact_check_notes", payload)

    def test_redirect_is_not_publication_success(self):
        session = Mock()
        session.headers = {}
        session.post.return_value.status_code = 302
        with patch.dict(os.environ, {"THEROBERTS_PUBLISH_PATH": "/articles", "THEROBERTS_API_TOKEN": "test"}, clear=True), patch.object(bot.requests, "Session") as factory:
            factory.return_value.__enter__.return_value = session
            with self.assertRaises(ValueError):
                bot.publish({**{f: "value" for f in bot.FIELDS}, "category": "Technology", "language": "English"}, "unique")

    def test_real_dashboard_form_uploads_source_photo_and_confirms_public_article(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "cover.png"
            image.write_bytes(b"test-image")
            draft = {"title": "Privacy and Brand Trust&amp;amp;#39;s", "subtitle": "A summary", "category": "Technology & Development Trends", "topic": "cybersecurity", "content_html": "<p>Analysis</p>"}
            page = Mock(status_code=200, text='<form method="post"><input name="_csrf_token" value="csrf"><input name="title"><textarea name="content"></textarea><select name="category"><option value="Cyber Security">Cyber Security</option></select></form>')
            preview = Mock()
            url = "https://theroberts.io/Blog/new_blog/privacy-and-brand-trust-s-unique.html"
            preview.json.return_value = {"data": [{"title": "Privacy and Brand Trust’s", "id": "created", "url": url}]}
            public = Mock(status_code=200, text="<h1>Privacy and Brand Trust’s</h1>")
            session = Mock()
            session.headers = {}
            session.get.side_effect = [page, preview, public]
            session.post.return_value.status_code = 302
            session.post.return_value.headers = {"Location": "/dashboard/articles"}
            photo = {"path": str(image), "mime": "image/png", "source_url": "https://example.org/original", "publisher": "Original publisher"}
            with patch.object(bot, "download_source_photo", return_value=photo):
                self.assertEqual(bot.publish_form(session, "https://theroberts.io", "/dashboard/articles/new", draft, "unique"), {"id": "created", "url": url})
            sent = session.post.call_args.kwargs
            self.assertEqual(sent["data"]["category"], "Cyber Security")
            self.assertEqual(sent["data"]["excerpt"], "A summary")
            self.assertEqual(sent["data"]["_csrf_token"], "csrf")
            self.assertEqual(sent["files"]["hero_upload"][2], "image/png")
            self.assertIn('href="https://example.org/original"', sent["data"]["content"])
            self.assertIn("Original publisher", sent["data"]["content"])

    def test_form_redirect_without_public_article_is_not_confirmed(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "cover.png"
            image.write_bytes(b"image")
            session = Mock()
            session.headers = {}
            preview = Mock()
            preview.json.return_value = {"data": []}
            session.get.side_effect = [Mock(status_code=200, text='<form method="post"><input name="_csrf_token" value="csrf"><input name="title"><textarea name="content"></textarea></form>'), preview]
            session.post.return_value.status_code = 302
            session.post.return_value.headers = {"Location": "/dashboard/articles"}
            photo = {"path": str(image), "mime": "image/png", "source_url": "https://example.org/original", "publisher": "Original publisher"}
            with patch.object(bot, "download_source_photo", return_value=photo):
                with self.assertRaisesRegex(ValueError, "falta confirmar"):
                    bot.publish_form(session, "https://theroberts.io", "/dashboard/articles/new", {"title": "Title", "subtitle": "Summary", "content_html": "<p>Analysis</p>", "category": "Cyber Security"}, "unique")

    def test_missing_source_photo_preserves_retryable_draft_without_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            db = bot.database(Path(directory) / "state.sqlite3")
            draft = Path(directory) / "draft.json"
            draft.write_text(json.dumps({"title": "News"}))
            db.execute("INSERT INTO articles VALUES ('key','News',?,'draft','2026-10-12',NULL)", (str(draft),))
            db.commit()
            with patch.dict(os.environ, {"THEROBERTS_PUBLISH_FORMAT": "form"}), patch.object(bot, "download_source_photo", side_effect=ValueError("Missing photo")), patch.object(bot, "publish") as publish:
                self.assertFalse(bot.send_saved(db, "key", draft))
                publish.assert_not_called()
            self.assertEqual(db.execute("SELECT status FROM articles").fetchone()[0], "draft")
            db.close()

    def test_uncertain_publication_is_not_automatically_retried(self):
        with tempfile.TemporaryDirectory() as d:
            db = bot.database(Path(d) / "state.sqlite3")
            draft = Path(d) / "draft.json"
            draft.write_text(json.dumps({"title": "test"}))
            db.execute("INSERT INTO articles VALUES ('key','test',?,'draft','2026-10-12',NULL)", (str(draft),))
            db.commit()
            with patch.object(bot, "publish", side_effect=TimeoutError):
                with self.assertRaises(TimeoutError):
                    bot.send_saved(db, "key", draft)
            self.assertEqual(db.execute("SELECT status FROM articles").fetchone()[0], "publication_unknown")
            db.close()

    def test_watch_honors_daily_limit(self):
        with tempfile.TemporaryDirectory() as d:
            args = Mock(publish=False, output=Path(d), discover_only=False, daily_limit=1, limit=1)
            db = bot.database(Path(d) / "state.sqlite3")
            db.execute("INSERT INTO articles VALUES ('key','test','file','draft',?,NULL)", (datetime.now(timezone.utc).isoformat(),))
            db.commit()
            with patch.object(bot, "discover", return_value=[]), patch.object(bot, "generate") as generate:
                self.assertEqual(bot.run(args, db), 0)
                generate.assert_not_called()
            db.close()

    def test_invalid_openai_credentials_stop_cycle_instead_of_retrying_every_topic(self):
        with tempfile.TemporaryDirectory() as directory:
            args = Mock(publish=False, output=Path(directory), discover_only=False, daily_limit=3, limit=1, min_sources=1, language="English")
            db = bot.database(Path(directory) / "state.sqlite3")
            items = [{"title": "Privacy lawsuit", "url": "https://example.org/story", "topic": "marketing"},
                     {"title": "Advertising fraud", "url": "https://example.org/other", "topic": "marketing"}]
            response = bot.requests.Response()
            response.status_code = 401
            error = bot.requests.HTTPError(response=response)
            with patch.object(bot, "discover", return_value=items), patch.object(bot, "read_source", side_effect=lambda session, item: item), patch.object(bot, "generate", side_effect=error) as generate:
                with self.assertRaisesRegex(ValueError, "HTTP 401"):
                    bot.run(args, db)
                self.assertEqual(generate.call_count, 1)
            db.close()

    def test_source_already_used_as_evidence_is_not_generated_as_a_new_story(self):
        with tempfile.TemporaryDirectory() as directory:
            args = Mock(publish=False, output=Path(directory), discover_only=False, daily_limit=3, limit=1, min_sources=2)
            db = bot.database(Path(directory) / "state.sqlite3")
            draft = Path(directory) / "saved.json"
            draft.write_text(json.dumps({"sources": [{"url": "https://example.org/second-source"}]}))
            db.execute("INSERT INTO articles VALUES ('key','Different headline',?,'published',?,NULL)", (str(draft), datetime.now(timezone.utc).isoformat()))
            db.commit()
            items = [{"title": "An alternative headline", "url": "https://example.org/second-source?tracking=1", "topic": "marketing"}]
            with patch.object(bot, "discover", return_value=items), patch.object(bot, "read_source") as read, patch.object(bot, "generate") as generate:
                self.assertEqual(bot.run(args, db), 1)
                read.assert_not_called()
                generate.assert_not_called()
            db.close()


if __name__ == "__main__":
    unittest.main()
