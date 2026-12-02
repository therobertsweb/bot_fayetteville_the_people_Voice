import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'bot_control_panel'))
from admin_account import read_account, save_account
import reviewed_adapter as reviewed


def response(status, data=None, text=''):
    value = Mock(status_code=status, text=text)
    value.json.return_value = data or {}
    return value


class AdminAccountTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.private = self.root / '.private'
        self.private.mkdir()
        self.account = self.root / 'account.txt'
        self.settings = self.root / 'settings.json'
        self.settings.write_text(json.dumps({'moderation': {'email': 'old@example.test', 'password': 'old-secret'}}))
        save_account('admin@example.test', 'saved-secret', self.account)
        for replacement in (patch.object(reviewed, 'ACCOUNT', self.account), patch.object(reviewed, 'PRIVATE', self.private),
                            patch.object(reviewed, 'SETTINGS', self.settings)):
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_account_file_is_private_and_supports_pipe_in_password(self):
        save_account('admin@example.test', 'secret|suffix', self.account)
        self.assertEqual(read_account(self.account)['password'], 'secret|suffix')
        self.assertEqual(stat.S_IMODE(self.account.stat().st_mode), 0o600)
        self.account.write_text('first@example.test|one\nsecond@example.test|two\n')
        with self.assertRaises(RuntimeError):
            read_account(self.account)

    def test_account_file_overrides_old_settings(self):
        self.assertEqual(reviewed.Client().credentials(), {'email': 'admin@example.test', 'password': 'saved-secret'})

    def client(self):
        client = reviewed.Client()
        client.session.post = Mock(return_value=response(200, {'access_token': 'sample-token', 'expires_in': 3600, 'user': {'id': 6}}))
        return client

    def test_password_change_is_used_without_restarting_client(self):
        client = self.client()
        client.login()
        save_account('admin@example.test', 'changed-secret', self.account)
        client.login()
        self.assertEqual(client.session.post.call_count, 2)
        self.assertEqual(client.session.post.call_args.kwargs['json']['password'], 'changed-secret')

    def test_expired_get_token_is_renewed_once(self):
        client = self.client()
        client.session.request = Mock(side_effect=[response(401), response(200, {'data': []})])
        self.assertEqual(client.api('GET', '/admin/posts'), {'data': []})
        self.assertEqual(client.session.post.call_count, 2)
        self.assertEqual(client.session.request.call_count, 2)

    def test_writes_are_not_blindly_replayed_after_unauthorized_response(self):
        client = self.client()
        client.session.request = Mock(return_value=response(401))
        with self.assertRaises(reviewed.AdminAccessError):
            client.api('POST', '/admin/posts/7', json={'action': 'publish'})
        client.session.request.assert_called_once()

    def test_expired_browser_session_is_renewed_from_saved_account(self):
        client = self.client()
        client.session.get = Mock(side_effect=[response(302), response(200, text=
            '<div class="user-list"><div class="user-card"><span class="user-role">Admin</span><a href="/admin/users/6/posts">Posts</a></div></div>')])
        cookies = '# Netscape HTTP Cookie File\n.example.test\tTRUE\t/\tTRUE\t0\tsession\tnew-session\n'
        with patch('bot_accounts._admin_session', return_value=cookies) as renew:
            self.assertEqual(client.roles(), {'/admin/users/6/posts': 'admin'})
        renew.assert_called_once_with('admin@example.test', 'saved-secret')
        self.assertEqual((self.private / 'session.cookies').read_text(), cookies)
        self.assertEqual(stat.S_IMODE((self.private / 'session.cookies').stat().st_mode), 0o600)
