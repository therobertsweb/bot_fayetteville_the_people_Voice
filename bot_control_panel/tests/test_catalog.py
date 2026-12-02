from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import catalog
import service_bots


class CatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / 'bot.py').write_text('print("test")')
        self.entry = dict(cwd=str(self.root), argv=[sys.executable, 'bot.py'], socket=str(self.root / 'socket'), env={})
        self.registry = {}
        self.checked = {}
        for replacement in (
                patch.object(catalog, 'DESKTOP', self.root),
                patch.object(catalog.monitor, 'registry_read', return_value=self.registry),
                patch.object(catalog, 'verification', return_value=self.checked),
                patch.object(catalog, 'SYSTEMD_UNITS', {}),
                patch.object(catalog, 'PREFLIGHT', {})):
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_only_verified_primary_bots_are_visible_and_duplicates_are_hidden(self):
        for name in ('publisher_business', 'publisher_health', 'publisher_health_copy', 'comment_v003'):
            self.registry[name] = dict(self.entry)
            self.checked[name] = {'ok': True}
        self.registry['bot_negativos'] = {**self.entry, 'argv': [sys.executable, 'bot.py', '--mode', 'both']}
        self.checked['bot_negativos'] = {'ok': False}
        self.assertEqual(list(catalog.visible_bots()), ['publisher_business'])

    def test_missing_program_interpreter_or_account_is_never_visible(self):
        name = 'bot_negativos'
        self.checked[name] = {'ok': True}
        for argv in ([sys.executable, 'missing.py'], ['missing-python', 'bot.py'],
                     [sys.executable, 'bot.py', '--accounts', 'missing.txt']):
            self.registry[name] = {**self.entry, 'argv': argv}
            self.assertEqual(catalog.visible_bots(), {})

    def test_distinct_categories_remain_visible_and_state_changes_do_not_duplicate(self):
        for name, category in (('publisher_business', 'business'), ('publisher_politics', 'Lifestyle')):
            self.registry[name] = {**self.entry, 'argv': [sys.executable, 'bot.py', '--category', category]}
            self.checked[name] = {'ok': True}
        self.assertEqual(set(catalog.visible_bots()), {'publisher_business', 'publisher_politics'})
        changed = {**self.registry['publisher_politics'], 'argv': self.registry['publisher_politics']['argv'] + ['--state', 'new.json']}
        self.assertEqual(catalog.identity(changed), catalog.identity(self.registry['publisher_politics']))

    def test_bootstrap_repairs_localnews_and_adds_missing_bots_without_resetting_options(self):
        definitions = [row for row in catalog.BOTS if row[0] in ('publicher_localnews', 'bot_negativos', 'publisher_conspiration')]
        for name, folder, script, args in definitions:
            root = self.root / folder
            root.mkdir(parents=True)
            (root / script).write_text('print("test")')
        previous = dict(cwd=str(self.root / 'publicher_localnews'), argv=[sys.executable, 'article_creator.py', '--limit', '3'],
                        socket='/tmp/existing', env={'EXAMPLE': 'saved'})
        self.registry['publicher_localnews'] = previous
        with patch.object(catalog, 'BOTS', definitions), patch.object(catalog, 'preflight', return_value=[]), \
                patch.object(catalog.monitor, 'sockets', return_value=['/tmp/default']), patch.object(catalog, 'write_registry'):
            catalog.bootstrap()
        self.assertEqual(previous['cwd'], str(self.root / 'publisher_localnews'))
        self.assertEqual(previous['argv'][-2:], ['--limit', '3'])
        self.assertEqual(previous['socket'], '/tmp/existing')
        self.assertEqual(previous['env'], {'EXAMPLE': 'saved'})
        self.assertIn('bot_negativos', self.registry)
        self.assertIn('--env-file', self.registry['publisher_conspiration']['argv'])

    def test_unverified_bot_cannot_start_but_can_be_stopped(self):
        self.registry['bot_negativos'] = self.entry
        with patch.object(catalog.monitor, 'control', return_value='stopped') as control:
            with self.assertRaisesRegex(ValueError, 'comprobación válida'):
                catalog.control('start', 'bot_negativos')
            control.assert_not_called()
            self.assertEqual(catalog.control('stop', 'bot_negativos'), 'stopped')

    def test_essential_publisher_keeps_controls_when_access_verification_fails(self):
        name = 'bot_publica_10min'
        self.registry[name] = self.entry
        self.checked[name] = {'ok': False, 'error': 'Acceso administrador no confirmado'}
        self.assertIn(name, catalog.visible_bots())
        with patch.object(catalog, 'running', return_value=[]):
            summary = catalog.summary(name, self.entry)
        self.assertEqual(summary['status'], 'Revisar acceso')
        self.assertIn('Renueva la sesión', summary['warnings'][0])
        with patch.object(catalog, 'preflight', return_value=[]), \
                patch.object(catalog.monitor, 'control', return_value='started') as control:
            self.assertEqual(catalog.control('start', name), 'started')
            control.assert_called_once_with('start', name)
        self.assertFalse(self.checked[name]['ok'])

    def test_essential_publisher_with_missing_program_stays_visible_but_cannot_start(self):
        name = 'bot_publica_10min'
        self.registry[name] = {**self.entry, 'argv': [sys.executable, 'missing.py']}
        self.assertIn(name, catalog.visible_bots())
        with patch.object(catalog, 'preflight', return_value=[]), patch.object(catalog.monitor, 'control') as control:
            with self.assertRaisesRegex(ValueError, 'No se encuentra el programa'):
                catalog.control('start', name)
            control.assert_not_called()

    def test_propublica_automatic_drafts_require_account_and_image(self):
        name = 'publisher_propublica'
        self.registry[name] = {**self.entry, 'argv': [sys.executable, 'bot.py', '--send-drafts', '--watch']}
        problems = catalog.readiness(name, self.registry[name])
        self.assertTrue(any('publisher-account' in message for message in problems))
        self.assertTrue(any('imagen HTTPS' in message for message in problems))
        (self.root / 'publisher_account.txt').write_text('placeholder')
        self.registry[name]['argv'] += ['--image-url', 'https://example.com/own.png']
        self.assertEqual(catalog.readiness(name, self.registry[name]), [])

    def test_service_backed_collector_uses_systemd_control(self):
        name = 'publisher_forbes'
        self.registry[name] = self.entry
        loaded = type('Result', (), {'returncode': 0, 'stdout': 'loaded\n'})()
        stopped = type('Result', (), {'returncode': 0, 'stdout': ''})()
        with patch.object(catalog, 'SYSTEMD_UNITS', {name: 'bot-forbes-collector.service'}), \
             patch.object(catalog.subprocess, 'run', side_effect=[loaded, stopped]) as run, \
             patch.object(catalog.monitor, 'control') as tmux_control:
            self.assertEqual(catalog.control('stop', name), 'Bot detenido: publisher_forbes')
        self.assertEqual(run.call_args_list[1].args[0],
                         ['systemctl', '--user', 'stop', 'bot-forbes-collector.service'])
        tmux_control.assert_not_called()

    def test_api_uses_filtered_catalog(self):
        self.registry.update(publisher_business=self.entry, publisher_health_copy=self.entry)
        self.checked['publisher_business'] = {'ok': True}
        with patch.object(app, 'settings', return_value={'secret': 'test'}), patch.object(catalog, 'running', return_value=[]):
            client = app.create_app({'TESTING': True}).test_client()
            with client.session_transaction() as session:
                session['authenticated'] = True
            response = client.get('/api/bots')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([bot['id'] for bot in response.json['bots']], ['publisher_business', 'bot_people', 'gazette'])

    def test_service_bot_control_and_activity_use_launchagent_adapter(self):
        with patch.object(app, 'settings', return_value={'secret': 'test'}), \
             patch.object(service_bots, 'control', return_value='Servicio iniciado') as control, \
             patch.object(service_bots, 'logs', return_value='cycle complete') as logs, \
             patch.object(app, 'submit', side_effect=lambda fn, action, bot: (fn(), 'job')[1]):
            client = app.create_app({'TESTING': True}).test_client()
            with client.session_transaction() as session:
                session.update(authenticated=True, csrf='token')
            response = client.post('/api/bots/gazette/start', headers={'X-CSRF-Token': 'token'}, json={})
            activity = client.get('/api/bots/bot_people/logs')
        self.assertEqual(response.status_code, 202)
        control.assert_called_once_with('start', 'gazette')
        self.assertEqual(activity.json['text'], 'cycle complete')
        logs.assert_called_once_with('bot_people')

    def test_invalid_verification_file_does_not_mark_bots_verified(self):
        path = self.root / 'verification.json'
        path.write_text('invalid json')
        # Llamar a la implementación real mientras el resto de pruebas usa un informe simulado.
        with patch.object(catalog, 'VERIFICATION', path):
            with patch.object(catalog, 'verification', wraps=self.original_verification):
                self.assertEqual(catalog.verification(), {})

    original_verification = staticmethod(catalog.verification)


if __name__ == '__main__':
    unittest.main()
