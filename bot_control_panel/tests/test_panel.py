import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup
from werkzeug.security import generate_password_hash

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import catalog
import responses


class WebTests(unittest.TestCase):
    def setUp(self):
        self.data = dict(secret='testing', password_hash=generate_password_hash('test-password-123'))
        self.settings = patch.object(app, 'settings', return_value=self.data)
        self.settings.start()
        self.client = app.create_app({'TESTING': True}).test_client()

    def tearDown(self):
        self.settings.stop()

    def login(self):
        self.client.get('/login')
        with self.client.session_transaction() as session:
            token = session['login_csrf']
        return self.client.post('/login', data={'username': 'admin', 'password': 'test-password-123', 'csrf': token})

    def test_login_and_private_routes(self):
        self.assertEqual(self.client.get('/api/bots').status_code, 401)
        self.assertEqual(self.client.get('/').status_code, 302)
        self.assertEqual(self.login().status_code, 302)
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_csrf_and_rebinding_blocked(self):
        self.login()
        self.assertEqual(self.client.post('/api/logout', json={}).status_code, 403)
        self.assertEqual(self.client.get('/api/bots', headers={'Host': 'attacker.example'}).status_code, 403)
        with self.client.session_transaction() as session:
            csrf = session['csrf']
        self.assertEqual(self.client.post('/api/logout', json={}, headers={'X-CSRF-Token': csrf, 'Origin': 'https://attacker.example'}).status_code, 403)
        self.assertEqual(self.client.post('/api/logout', json={}, headers={'X-CSRF-Token': csrf}).status_code, 200)

    def test_settings_never_reveal_credentials(self):
        self.data['moderation'] = dict(email='admin@example.com', password='very-secret-password')
        self.login()
        response = self.client.get('/api/settings')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('very-secret-password', response.get_data(as_text=True))
        self.assertNotIn('password_hash', response.get_data(as_text=True))

    def test_no_deletion_without_server_preview(self):
        self.login()
        with self.client.session_transaction() as session:
            csrf = session['csrf']
        with patch.object(responses.Moderation, 'delete') as delete:
            result = self.client.post('/api/delete', json={'token': 'invented'}, headers={'X-CSRF-Token': csrf})
        self.assertEqual(result.status_code, 400)
        delete.assert_not_called()

    def test_cloudflare_https_login_and_authenticated_post(self):
        self.data['public_urls'] = ['https://panel.example']
        client = app.create_app({'TESTING': True}).test_client()
        headers = {'X-Forwarded-Proto': 'https'}
        environment = {'REMOTE_ADDR': '127.0.0.1'}
        page = client.get('/login', base_url='http://panel.example', headers=headers, environ_overrides=environment)
        self.assertEqual(page.status_code, 200)
        self.assertIn('; Secure;', page.headers['Set-Cookie'])
        token = BeautifulSoup(page.text, 'html.parser').select_one('input[name=csrf]')['value']
        result = client.post('/login', base_url='http://panel.example', headers={**headers, 'Origin': 'https://panel.example'},
                             environ_overrides=environment, data={'username': 'admin', 'password': 'test-password-123', 'csrf': token})
        self.assertEqual(result.status_code, 302)
        home = client.get('/', base_url='http://panel.example', headers=headers, environ_overrides=environment)
        self.assertEqual(home.status_code, 200)
        csrf = BeautifulSoup(home.text, 'html.parser').select_one('meta[name=csrf]')['content']
        logout = client.post('/api/logout', base_url='http://panel.example', json={}, environ_overrides=environment,
                             headers={**headers, 'Origin': 'https://panel.example', 'X-CSRF-Token': csrf})
        self.assertEqual(logout.status_code, 200)

    def test_untrusted_proxy_headers_do_not_bypass_host_or_origin(self):
        spoofed = {'X-Forwarded-Host': 'localhost', 'X-Forwarded-Proto': 'https'}
        result = self.client.get('/login', base_url='http://attacker.example', headers=spoofed, environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
        self.assertEqual(result.status_code, 403)
        self.client.get('/login')
        with self.client.session_transaction() as session:
            token = session['login_csrf']
        result = self.client.post('/login', headers={'X-Forwarded-Proto': 'https', 'Origin': 'https://localhost'},
                                  environ_overrides={'REMOTE_ADDR': '192.0.2.1'},
                                  data={'username': 'admin', 'password': 'test-password-123', 'csrf': token})
        self.assertEqual(result.status_code, 403)

    def test_local_login_cookie_remains_usable_without_https(self):
        page = self.client.get('/login')
        self.assertNotIn('; Secure;', page.headers['Set-Cookie'])

    def test_unix_socket_preserves_cloudflare_https(self):
        self.data['public_urls'] = ['https://socket-panel.example']
        client = app.create_app({'TESTING': True}).test_client()
        page = client.get('/login', base_url='http://socket-panel.example', headers={'X-Forwarded-Proto':'https'},
                          environ_overrides={'REMOTE_ADDR':'<local>', 'werkzeug.socket':SimpleNamespace(family=app.socket.AF_UNIX)})
        self.assertEqual(page.status_code, 200)
        self.assertIn('; Secure;', page.headers['Set-Cookie'])

    def test_saved_tunnel_domain_is_loaded_without_restart(self):
        self.assertEqual(self.client.get('/login', base_url='http://new-tunnel.example').status_code, 403)
        self.data['public_urls'] = ['https://new-tunnel.example']
        self.assertEqual(self.client.get('/login', base_url='http://new-tunnel.example').status_code, 200)


class OptionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.script = self.root / 'bot.py'
        self.script.write_text('''import argparse
p=argparse.ArgumentParser()
p.add_argument('--publish', action='store_true')
p.add_argument('--watch', action='store_true')
p.add_argument('--delay', type=float, default=5)
p.add_argument('--mode', choices=('both','comments','replies'), default='both')
p.add_argument('--accounts')
''')
        self.registry = {'test': dict(cwd=str(self.root), argv=[sys.executable, '-u', 'bot.py', '--publish', '--watch', '--accounts', 'accounts.txt'], socket='/tmp/dummy', env={})}
        self.read = patch.object(catalog.monitor, 'registry_read', return_value=self.registry)
        self.read.start()
        self.running = patch.object(catalog, 'running', return_value=[])
        self.running.start()

    def tearDown(self):
        self.read.stop()
        self.running.stop()
        self.tmp.cleanup()

    def test_observation_removes_write_flags_and_preserves_watch(self):
        with patch.object(catalog, 'write_registry'):
            catalog.save_options('test', {'mode': 'observe', 'values': {'--delay': '15'}})
        argv = self.registry['test']['argv']
        self.assertNotIn('--publish', argv)
        self.assertIn('--watch', argv)
        self.assertIn('15', argv)

    def test_live_mode_and_literal_command_text(self):
        with patch.object(catalog, 'write_registry'):
            catalog.save_options('test', {'mode': 'live', 'values': {'--accounts': 'literal; harmless.txt'}})
        self.assertIn('--publish', self.registry['test']['argv'])
        self.assertIn('literal; harmless.txt', self.registry['test']['argv'])

    def test_invalid_options_paths_and_running_changes_rejected(self):
        for values in ({'--evil': 'x'}, {'--mode': 'not-valid'}, {'--accounts': '/etc/passwd'}):
            with self.assertRaises(ValueError):
                catalog.save_options('test', {'mode': 'observe', 'values': values})
        with patch.object(catalog, 'running', return_value=[42]), self.assertRaises(ValueError):
            catalog.save_options('test', {'mode': 'live'})

    def test_publisher_observation_uses_check_and_once_is_exclusive(self):
        self.script.write_text('''import argparse
p=argparse.ArgumentParser()
p.add_argument('--check',action='store_true')
p.add_argument('--run',action='store_true')
p.add_argument('--once',action='store_true')
''')
        self.registry['test']['argv']=[sys.executable,'bot.py','--run']
        with patch.object(catalog, 'write_registry'):
            catalog.save_options('test', {'mode': 'observe'})
            self.assertEqual(self.registry['test']['argv'][-1], '--check')
            catalog.save_options('test', {'mode': 'live', 'values': {'--once': True}})
            self.assertEqual(self.registry['test']['argv'][-1], '--once')
            self.assertNotIn('--run', self.registry['test']['argv'])


class ModerationTests(unittest.TestCase):
    row = dict(comment_id=1799, post_id=12, author_id=4, text='Same text', article=responses.SITE+'/blog/a')

    def test_only_matching_comment_id_is_selected(self):
        html = '''<div class="comments-container"><div class="comment-box"><div class="comment-body">Same text</div><div class="comment-actions"><form action="/post/comment/delete/1799" method="post"><input type="hidden" name="csrf_token" value="fresh"></form></div></div><div class="comment-box"><div class="comment-body">Same text</div><div class="comment-actions"><form action="/post/comment/delete/1859" method="post"></form></div></div></div>'''
        moderation = responses.Moderation()
        with patch.object(moderation, 'page', return_value=BeautifulSoup(html, 'html.parser')):
            action = moderation.locate(self.row)
        self.assertTrue(action['url'].endswith('/1799'))
        self.assertEqual(action['data']['csrf_token'], 'fresh')

    def test_external_actions_and_missing_permissions_rejected(self):
        with self.assertRaises(ValueError):
            responses.safe_url('https://evil.example/delete/1799')
        moderation = responses.Moderation()
        with patch.object(moderation, 'page', return_value=BeautifulSoup('<p>No permissions</p>', 'html.parser')), self.assertRaises(ValueError):
            moderation.locate(self.row)

    def test_edited_comment_is_not_treated_as_deleted(self):
        moderation = responses.Moderation()
        with patch.object(moderation, 'verify'), patch.object(moderation, 'locate', return_value=dict(url=responses.SITE+'/post/comment/delete/1799',method='POST',data={})), patch.object(moderation, 'page') as page, patch.object(moderation, 'lookup', return_value={'id':1799,'content':'changed'}), self.assertRaises(ValueError):
            moderation.delete(self.row)
        self.assertEqual(page.call_count, 1)

    def test_confirmed_absence_is_success(self):
        moderation = responses.Moderation()
        with patch.object(moderation, 'verify'), patch.object(moderation, 'locate', return_value=dict(url=responses.SITE+'/post/comment/delete/1799',method='POST',data={})), patch.object(moderation, 'page'), patch.object(moderation, 'lookup', return_value=None):
            self.assertIn('eliminado', moderation.delete(self.row))

    def test_analysis_flags_repetition_labels_and_uncertainty(self):
        rows = responses.analyze([{'text':'[Automated bot reply] hi','status':'pending'},{'text':'[Automated bot reply] hi','status':'confirmed'}])
        self.assertEqual(len(rows[0]['flags']), 3)
        self.assertEqual(len(rows[1]['flags']), 2)

    def test_remote_contract_uses_url_and_reads_all_comment_pages(self):
        payloads = [dict(data={'url':'sample-article','title':'Sample'}),
                    dict(data=[{'id':1,'author_id':4,'content':'First','parent_id':None}],pages=2),
                    dict(data=[{'id':2,'author_id':5,'content':'Reply','parent_id':1}],pages=2)]
        with patch.object(responses,'get_json',side_effect=payloads) as read, patch.object(responses,'local_history',return_value=[]), patch.object(responses,'known_ids',return_value=({12},{4})), patch.object(responses.time,'sleep'):
            rows=responses.remote_history('test',12)
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['article'],responses.SITE+'/blog/sample-article')
        self.assertTrue(rows[0]['attributed'])
        self.assertFalse(rows[1]['attributed'])
        self.assertEqual(rows[1]['parent_id'],1)
        self.assertEqual(read.call_args_list[-1].args,('/posts/12/comments',{'page':2}))


if __name__ == '__main__':
    unittest.main()
