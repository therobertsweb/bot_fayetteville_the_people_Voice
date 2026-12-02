import importlib.util
import unittest
import tempfile
import sqlite3
import sys
from unittest.mock import patch
import requests
from pathlib import Path
from bs4 import BeautifulSoup

spec = importlib.util.spec_from_file_location("welcome", Path(__file__).resolve().parents[1] / "bot.py")
welcome = importlib.util.module_from_spec(spec)
spec.loader.exec_module(welcome)


class WelcomeTests(unittest.TestCase):
    def setUp(self):
        self.config = {"role_selector": ".user-info [data-role]", "welcome_template": "Welcome to FTPV, {author}!", "reply_template": "Thanks for sharing: {excerpt}", "excerpt_length": 80}

    def test_watch_recovers_read_failure_only_when_no_send_is_pending(self):
        for pending in (False, True):
            with self.subTest(pending=pending), tempfile.TemporaryDirectory() as directory:
                database = str(Path(directory) / 'welcome.sqlite3')
                with sqlite3.connect(database) as db:
                    db.execute('CREATE TABLE replies(status TEXT)')
                    if pending:
                        db.execute("INSERT INTO replies VALUES('pending')")
                config = dict(database=database, watch_seconds=900)
                with patch.object(sys, 'argv', ['bot.py', '--watch', '--live']), \
                     patch.object(welcome, 'load_config', return_value=config), \
                     patch.object(welcome, 'run', side_effect=[requests.ConnectionError(), KeyboardInterrupt()]) as run, \
                     patch.object(welcome.time, 'sleep') as sleep:
                    if pending:
                        with self.assertRaises(SystemExit):
                            welcome.main()
                        self.assertEqual(run.call_count, 1)
                        sleep.assert_not_called()
                    else:
                        welcome.main()
                        self.assertEqual(run.call_count, 2)
                        sleep.assert_called_once_with(900)

    def test_filter_roles_and_self(self):
        html = '<div class="comments-container">'
        for index, role in enumerate(("admin", "advertiser", "author", "comenter", "commenter", "unknown", "")):
            html += f'<div class="comment-thread"><div class="comment-box"><div class="user-info"><h4>User{index}</h4><span data-role="{role}"></span></div><div class="comment-body">Hello</div></div></div>'
        page = BeautifulSoup(html + "</div>", "html.parser")
        items = welcome.candidates(page, "https://example.com/blog/1", self.config, {"user4"})
        self.assertEqual([item["role"] for item in items], ["author", "comenter"])

    def test_identity_questions_only_welcome(self):
        for text in ("¿Eres un bot?", "Are you automated?", "¿Usas inteligencia artificial?"):
            self.assertEqual(welcome.message({"author": "Ana", "body": text}, self.config), "Welcome to FTPV, Ana!")

    def test_contextual_reply(self):
        self.assertIn("More parks please", welcome.message({"author": "Ana", "body": "More parks please"}, self.config))

    def test_ambiguous_role_fails_closed(self):
        page = BeautifulSoup('<span data-role="admin"></span><span data-role="author"></span>', "html.parser")
        self.assertIsNone(welcome.role_of(page, "[data-role]"))


if __name__ == "__main__":
    unittest.main()
