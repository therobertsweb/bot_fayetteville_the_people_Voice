import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
from unittest.mock import Mock

from bs4 import BeautifulSoup
from requests.cookies import RequestsCookieJar
from requests import HTTPError, Response

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import bot_accounts
import catalog


class AccountTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / 'accounts.txt'
        self.path.write_text('first@example.com|first-private-password\nsecond@example.com|second-private-password\n')
        self.entry = dict(cwd=str(self.root), argv=[sys.executable, 'negative_bot.py', '--accounts', 'accounts.txt'], env={})
        self.registry = {'bot_negativos': self.entry}
        for replacement in (
                patch.object(catalog.monitor, 'REGISTRY', self.root / 'bots.json'),
                patch.object(catalog.monitor, 'registry_read', return_value=self.registry),
                patch.object(catalog, 'VERIFICATION', self.root / 'verification.json'),
                patch.object(catalog, 'running', return_value=[]),
                patch.object(catalog, 'write_registry')):
            replacement.start()
            self.addCleanup(replacement.stop)

    def payload(self, name='bot_negativos'):
        data = bot_accounts.view(name, 'test-secret')
        return dict(version=data['version'], accounts=[dict(id=row['id'], email=row['email'], password='') for row in data['accounts']])

    def test_view_never_returns_saved_passwords(self):
        data = bot_accounts.view('bot_negativos', 'test-secret')
        self.assertNotIn('first-private-password', json.dumps(data))
        self.assertNotIn('second-private-password', json.dumps(data))
        self.assertEqual(data['accounts'][0]['email'], 'first@example.com')
        self.assertTrue(data['accounts'][0]['has_password'])

    def test_change_email_keep_password_replace_password_and_add_account(self):
        payload = self.payload()
        payload['accounts'][0]['email'] = 'renamed@example.com'
        payload['accounts'][1]['password'] = 'replacement'
        payload['accounts'].append(dict(id=None, email='new@example.com', password='new-secret'))
        bot_accounts.save('bot_negativos', payload, 'test-secret')
        self.assertEqual(self.path.read_text(), 'renamed@example.com|first-private-password\nsecond@example.com|replacement\nnew@example.com|new-secret\n')
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertTrue(self.entry['panel_visible'])
        self.assertFalse(json.loads(catalog.VERIFICATION.read_text())['bots']['bot_negativos']['ok'])

    def test_remove_account(self):
        payload = self.payload()
        payload['accounts'].pop()
        bot_accounts.save('bot_negativos', payload, 'test-secret')
        self.assertEqual(self.path.read_text(), 'first@example.com|first-private-password\n')

    def test_stale_edit_and_running_bot_cannot_overwrite_credentials(self):
        payload = self.payload()
        self.path.write_text('updated@example.com|updated-secret\n')
        with self.assertRaisesRegex(ValueError, 'cuentas cambiaron'):
            bot_accounts.save('bot_negativos', payload, 'test-secret')
        payload = self.payload()
        with patch.object(catalog, 'running', return_value=[42]), self.assertRaisesRegex(ValueError, 'Detén'):
            bot_accounts.save('bot_negativos', payload, 'test-secret')
        self.assertEqual(self.path.read_text(), 'updated@example.com|updated-secret\n')

    def test_duplicate_email_new_account_without_password_and_newline_are_rejected(self):
        for change in (
                lambda rows: rows[1].update(email=rows[0]['email']),
                lambda rows: rows.append(dict(id=None, email='new@example.com', password='')),
                lambda rows: rows[0].update(password='line\nbreak')):
            payload = self.payload()
            change(payload['accounts'])
            with self.assertRaises(ValueError):
                bot_accounts.save('bot_negativos', payload, 'test-secret')
        self.assertIn('first-private-password', self.path.read_text())

    def test_shared_accounts_require_stopping_all_consumers(self):
        self.registry['publisher_business'] = self.entry.copy()
        payload = self.payload()
        with patch.object(catalog, 'running', side_effect=lambda entry: [42] if entry is self.registry['publisher_business'] else []), \
                self.assertRaisesRegex(ValueError, 'comparte estas cuentas'):
            bot_accounts.save('bot_negativos', payload, 'test-secret')

    def test_admin_login_failure_keeps_previous_session(self):
        self.registry['bot_publica_10min'] = dict(cwd=str(self.root), argv=[sys.executable, 'bot.py', '--run'], env={})
        folder = self.root / '.private'
        folder.mkdir()
        path = folder / 'session.cookies'
        path.write_text('previous session')
        payload = self.payload('bot_publica_10min')
        payload['accounts'][0].update(email='admin@example.com', password='new-admin-secret')
        with patch.object(bot_accounts, '_admin_session', side_effect=ValueError('Acceso no confirmado')):
            with self.assertRaises(ValueError):
                bot_accounts.save('bot_publica_10min', payload, 'test-secret')
        self.assertEqual(path.read_text(), 'previous session')

    def test_admin_session_and_private_account_are_saved_without_exposing_password(self):
        self.registry['bot_publica_10min'] = dict(cwd=str(self.root), argv=[sys.executable, 'bot.py', '--run'], env={})
        payload = self.payload('bot_publica_10min')
        payload['accounts'][0].update(email='admin@example.com', password='new-admin-secret')
        cookie = '# Netscape HTTP Cookie File\nexample.com\tFALSE\t/\tTRUE\t\tsession\tsample-token\n'
        with patch.object(bot_accounts, '_admin_session', return_value=cookie):
            bot_accounts.save('bot_publica_10min', payload, 'test-secret')
        self.assertIn('\t0\tsession\t', (self.root / '.private/bot.cookies').read_text())
        self.assertEqual(self.registry['bot_publica_10min']['admin_email'], 'admin@example.com')
        self.assertNotIn('new-admin-secret', json.dumps(self.registry))
        self.assertNotIn('new-admin-secret', (self.root / '.private/session.cookies').read_text())
        self.assertEqual((self.root / 'account.txt').read_text(), 'admin@example.com|new-admin-secret\n')
        self.assertEqual(stat.S_IMODE((self.root / 'account.txt').stat().st_mode), 0o600)
        view = bot_accounts.view('bot_publica_10min', 'test-secret')
        self.assertTrue(view['persistent'])
        self.assertTrue(view['accounts'][0]['has_password'])
        self.assertNotIn('new-admin-secret', json.dumps(view))
        self.assertTrue(json.loads(catalog.VERIFICATION.read_text())['bots']['bot_publica_10min']['ok'])

    def test_admin_session_requires_confirmed_role_and_serializes_only_cookies(self):
        client = Mock()
        client.session.cookies = RequestsCookieJar()
        client.session.cookies.set('session', 'sample-session', domain='example.com', path='/')
        for role in ('publisher', 'admin'):
            client.page.return_value = BeautifulSoup(
                f'<a href="/auth/profile/1">Profile</a><div class="user-card"><a href="/admin/users/1/posts">Posts</a><span class="user-role">{role}</span></div>', 'html.parser')
            with patch.object(bot_accounts.responses, 'Moderation', return_value=client):
                if role == 'publisher':
                    with self.assertRaisesRegex(ValueError, 'acceso administrador'):
                        bot_accounts._admin_session('admin@example.com', 'never-store-this-password')
                else:
                    cookies = bot_accounts._admin_session('admin@example.com', 'never-store-this-password')
                    self.assertIn('sample-session', cookies)
                    self.assertNotIn('never-store-this-password', cookies)
        self.assertEqual(client.session.close.call_count, 2)

    def test_login_rate_limit_is_not_reported_as_bad_credentials(self):
        client = Mock()
        response = Response()
        response.status_code = 429
        client.login.side_effect = HTTPError(response=response)
        with patch.object(bot_accounts.responses, 'Moderation', return_value=client):
            with self.assertRaisesRegex(ValueError, 'HTTP 429.*no se guardó'):
                bot_accounts._admin_session('admin@example.com', 'never-log-this')
        client.session.close.assert_called_once()

    def test_api_requires_authentication_and_never_returns_passwords(self):
        with patch.object(app, 'settings', return_value={'secret': 'test-secret'}):
            client = app.create_app({'TESTING': True}).test_client()
            self.assertEqual(client.get('/api/bots/bot_negativos/accounts').status_code, 401)
            with client.session_transaction() as session:
                session.update(authenticated=True, csrf='csrf')
            response = client.get('/api/bots/bot_negativos/accounts')
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('first-private-password', response.text)
            self.assertEqual(client.post('/api/bots/bot_negativos/accounts', json={}).status_code, 403)


if __name__ == '__main__':
    unittest.main()
