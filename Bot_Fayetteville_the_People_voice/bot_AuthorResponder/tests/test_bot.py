import unittest
import tempfile
import io
from contextlib import redirect_stdout
from unittest.mock import Mock, patch
from pathlib import Path
from bs4 import BeautifulSoup
from bot import LABEL, Site, choose, comments, open_database, publish, read_accounts, reply_form, run, same_site


URL = "https://example.com/blog/one"
HTML = '''<div class="comments-container"><div class="comment-thread">
<div class="comment-box"><div class="user-info"><h4>Reader</h4></div>
<div class="comment-body">A reader comment</div></div>
<div class="reply-form-wrapper" id="reply-form-42">
<form method="post" action="/reply/42"><input type="hidden" name="csrf_token" value="token">
<input type="hidden" name="parent_id" value="42">
<textarea name="body"></textarea></form></div>REPLY</div></div>'''


class FakeSite:
    base = "https://example.com/"

    def __init__(self, fail=False, visible=True):
        self.fail, self.visible = fail, visible
        self.posts = []

    def request(self, method, url, **kwargs):
        if method == "POST":
            self.posts.append(kwargs["data"])
            if self.fail:
                raise RuntimeError("Connection interrupted")
        reply = self.posts[0]["body"] if self.posts and self.visible else ""
        return BeautifulSoup(HTML.replace("REPLY", reply), "html.parser")


class BotTests(unittest.TestCase):
    def setUp(self):
        self.db = open_database(":memory:")
        self.account = {"email": "one@example.com", "display_name": "BotOne"}
        self.candidate = comments(BeautifulSoup(HTML, "html.parser"), URL, set())[0]

    def tearDown(self):
        self.db.close()

    def test_rotation_and_pending_deduplication(self):
        self.db.execute("INSERT INTO replies VALUES ('old', ?, ?, 'text', 'pending', 1)", (URL, self.account["email"]))
        other = dict(self.candidate, key="other", url="https://example.com/blog/two")
        second = {"email": "two@example.com"}
        selected = choose([self.candidate, other], [self.account, second], self.db)
        self.assertEqual(selected, (other, second))
        self.assertIsNone(choose([self.candidate], [self.account, second], self.db))

    def test_excludes_bot_accounts(self):
        self.assertEqual(comments(BeautifulSoup(HTML, "html.parser"), URL, {"reader"}), [])

    def test_rejects_external_url(self):
        for url in ("https://evil.example/", "//evil.example/", "http://example.com/"):
            with self.assertRaises(ValueError):
                same_site(URL, url)

    def test_missing_reply_form_fails_closed(self):
        page = BeautifulSoup(HTML, "html.parser")
        page.form.decompose()
        candidate = comments(page, URL, set())[0]
        with self.assertRaises(RuntimeError):
            reply_form(candidate)

    def test_parent_mismatch_fails_closed(self):
        self.candidate['thread'].select_one('input[name="parent_id"]')['value'] = '99'
        with self.assertRaises(RuntimeError):
            reply_form(self.candidate)

    def test_account_file_and_redacted_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'accounts.txt'
            path.write_text('one@example.com|test|password   \n\ntwo@example.com|second\n')
            accounts = read_accounts(path)
            self.assertEqual(len(accounts), 2)
            self.assertEqual(accounts[0]['_password'], 'test|password')
            path.write_text('do-not-disclose-this-value')
            with self.assertRaises(ValueError) as error:
                read_accounts(path)
            self.assertNotIn('do-not-disclose', str(error.exception))

    def test_profile_name(self):
        site = Site('https://example.com')
        site.request = lambda *args: BeautifulSoup('<input name="username" value="TestBot">', 'html.parser')
        try:
            name = site.account_name(BeautifulSoup('<a href="/auth/profile/1">Profile</a>', 'html.parser'))
            self.assertEqual(name, 'TestBot')
        finally:
            site.session.close()

    def test_success_uses_csrf_and_confirms(self):
        site = FakeSite()
        publish(site, self.candidate, self.account, "Hello", self.db, set())
        self.assertEqual(site.posts[0]["csrf_token"], "token")
        self.assertEqual(site.posts[0]["parent_id"], "42")
        self.assertEqual(self.db.execute("SELECT status FROM replies").fetchone()[0], "confirmed")

    def test_uncertain_post_is_never_retried(self):
        for site in (FakeSite(fail=True), FakeSite(visible=False)):
            self.db.execute("DELETE FROM replies")
            with self.assertRaises(RuntimeError):
                publish(site, self.candidate, self.account, "Hello", self.db, set())
            self.assertEqual(self.db.execute("SELECT status FROM replies").fetchone()[0], "pending")
            self.assertIsNone(choose([self.candidate], [self.account], self.db))
            self.assertEqual(len(site.posts), 1)

    def test_live_logs_in_only_selected_account(self):
        public, selected = Mock(), Mock()
        public.articles.return_value = [URL]
        public.request.return_value = BeautifulSoup(HTML, 'html.parser')
        selected.account_name.return_value = 'SelectedBot'
        config = {'base_url': 'https://example.com', 'database': ':memory:',
                  'accounts': [dict(email=f'{i}@example.com', display_name=f'Bot{i}') for i in range(8)],
                  'max_replies_per_run': 1, 'reply_templates': ['Hello']}
        with patch('bot.Site', side_effect=[public, selected]), patch('bot.publish') as send, redirect_stdout(io.StringIO()):
            run(config, live=True)
        selected.login.assert_called_once()
        public.login.assert_not_called()
        send.assert_called_once()

    def test_preview_never_logs_in_or_publishes(self):
        public = Mock()
        public.articles.return_value = [URL]
        public.request.return_value = BeautifulSoup(HTML, 'html.parser')
        config = {'base_url': 'https://example.com', 'database': ':memory:',
                  'accounts': [self.account], 'reply_templates': ['Hello']}
        with patch('bot.Site', return_value=public), patch('bot.publish') as send, redirect_stdout(io.StringIO()):
            run(config, live=False)
        public.login.assert_not_called()
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
