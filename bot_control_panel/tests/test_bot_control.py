"""Arranque desde la API con un servidor tmux aislado y bots locales de prueba."""
import json
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import catalog


class SocketPreparationTests(unittest.TestCase):
    def test_missing_socket_directory_is_created_before_tmux(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            socket_path = root / 'missing' / 'default'
            entry = dict(socket=str(socket_path), cwd=directory, argv=['python3', 'bot.py'])

            def run(args, **kwargs):
                self.assertTrue(socket_path.parent.is_dir())
                return subprocess.CompletedProcess(args, 1 if 'has-session' in args else 0)

            with patch.object(catalog.monitor, 'REGISTRY', root / 'bots.json'), \
                    patch.object(catalog.monitor, 'registry_read', return_value={'example': entry}), \
                    patch.object(catalog.monitor, 'bot_processes', side_effect=[[], [42]]), \
                    patch.object(catalog.monitor.subprocess, 'run', side_effect=run), \
                    patch.object(catalog.monitor.time, 'sleep'):
                self.assertIn('Bot iniciado', catalog.monitor.control('start', 'example'))
            self.assertEqual(stat.S_IMODE(socket_path.parent.stat().st_mode), 0o700)

    def test_invalid_socket_directory_reports_failure_without_launching(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            blocked = root / 'not-a-directory'
            blocked.write_text('file')
            entry = dict(socket=str(blocked / 'default'))
            with patch.object(catalog.monitor, 'REGISTRY', root / 'bots.json'), \
                    patch.object(catalog.monitor, 'registry_read', return_value={'example': entry}), \
                    patch.object(catalog.monitor, 'bot_processes', return_value=[]), \
                    patch.object(catalog.monitor.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'carpeta del socket'):
                    catalog.monitor.control('start', 'example')
                run.assert_not_called()


@unittest.skipUnless(shutil.which('tmux'), 'Requiere tmux')
class BotControlIntegrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='panel-bot-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.socket = self.root / 'tmux' / 'default'
        self.addCleanup(self.stop_server)
        self.entries = {}
        for name in ('selected', 'other'):
            folder = self.root / name
            folder.mkdir()
            (folder / 'bot.py').write_text(
                'import argparse, json, os, sys, time\n'
                'from pathlib import Path\n'
                'parser = argparse.ArgumentParser()\n'
                'parser.add_argument("--label")\n'
                'parser.parse_args()\n'
                'Path("started.json").write_text(json.dumps(dict('
                'pid=os.getpid(), cwd=os.getcwd(), argv=sys.argv[1:], '
                'env=os.environ.get("PANEL_TEST_VALUE"))))\n'
                'print("Bot de prueba iniciado", flush=True)\n'
                'time.sleep(120)\n'
            )
            self.entries[name] = dict(socket=str(self.socket), cwd=str(folder),
                                      argv=[sys.executable, '-u', 'bot.py', '--label', 'texto con espacios; literal'],
                                      env={'PANEL_TEST_VALUE': 'valor de prueba'})
        registry = self.root / 'bots.json'
        registry.write_text(json.dumps(self.entries))
        for replacement in (
                patch.object(catalog.monitor, 'REGISTRY', registry),
                patch.object(app, 'PRIVATE', self.root),
                patch.object(app, 'settings', return_value={'secret': 'test'}),
                patch.object(app, 'JOBS', {})):
            replacement.start()
            self.addCleanup(replacement.stop)
        self.client = app.create_app({'TESTING': True}).test_client()
        with self.client.session_transaction() as session:
            session.update(authenticated=True, csrf='test-csrf')

    def tmux(self, *args, check=True):
        return subprocess.run(['tmux', '-S', str(self.socket), *args],
                              capture_output=True, text=True, timeout=10, check=check)

    def stop_server(self):
        self.tmux('kill-server', check=False)

    def control(self, action):
        response = self.client.post('/api/bots/selected/' + action, json={},
                                    headers={'X-CSRF-Token': 'test-csrf'})
        self.assertEqual(response.status_code, 202, response.text)
        identifier = response.json['job']
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = self.client.get('/api/jobs/' + identifier).json
            if job['status'] in ('done', 'error'):
                self.assertEqual(job['status'], 'done', job)
                return job['result']
            time.sleep(.05)
        self.fail('El trabajo no terminó')

    def started(self):
        return json.loads((self.root / 'selected' / 'started.json').read_text())

    def test_start_without_server_or_socket_directory_runs_only_selected_bot(self):
        self.assertFalse(self.socket.parent.exists())
        self.assertIn('Bot iniciado', self.control('start'))
        record = self.started()
        self.assertEqual(Path(record['cwd']).resolve(), Path(self.entries['selected']['cwd']).resolve())
        self.assertEqual(record['argv'], self.entries['selected']['argv'][3:])
        self.assertEqual(record['env'], 'valor de prueba')
        self.assertFalse((self.root / 'other' / 'started.json').exists())
        self.assertEqual(self.tmux('list-sessions', '-F', '#{session_name}').stdout.strip(), 'selected')
        self.assertEqual(self.tmux('list-windows', '-t', '=selected', '-F', '#{window_name}').stdout.strip(), 'monitor-control')
        logs = self.client.get('/api/bots/selected/logs')
        self.assertEqual(logs.status_code, 200)
        self.assertIn('Bot de prueba iniciado', logs.json['text'])

    def test_start_without_server_in_existing_socket_directory(self):
        self.socket.parent.mkdir(mode=0o700)
        self.assertIn('Bot iniciado', self.control('start'))
        self.assertEqual(len(catalog.running(self.entries['selected'])), 1)

    def test_missing_session_is_created_and_existing_session_is_preserved(self):
        self.socket.parent.mkdir(mode=0o700)
        self.tmux('new-session', '-d', '-s', 'unrelated', 'sleep 120')
        self.assertIn('Bot iniciado', self.control('start'))
        sessions = set(self.tmux('list-sessions', '-F', '#{session_name}').stdout.splitlines())
        self.assertEqual(sessions, {'unrelated', 'selected'})

    def test_existing_selected_session_is_reused_without_duplicate_bot(self):
        self.socket.parent.mkdir(mode=0o700)
        self.tmux('new-session', '-d', '-s', 'selected', '-n', 'original', 'sleep 120')
        self.assertIn('Bot iniciado', self.control('start'))
        pid = self.started()['pid']
        self.assertIn('ya está ejecutándose', self.control('start'))
        self.assertEqual(catalog.running(self.entries['selected']), [pid])
        windows = set(self.tmux('list-windows', '-t', '=selected', '-F', '#{window_name}').stdout.splitlines())
        self.assertEqual(windows, {'original', 'monitor-control'})

    def test_restart_recreates_session_after_bot_exits_and_stop_finishes(self):
        self.control('start')
        first_pid = self.started()['pid']
        self.assertIn('Bot iniciado', self.control('restart'))
        self.assertNotEqual(self.started()['pid'], first_pid)
        self.assertEqual(len(catalog.running(self.entries['selected'])), 1)
        self.assertIn('Bot detenido', self.control('stop'))
        self.assertFalse(catalog.running(self.entries['selected']))


if __name__ == '__main__':
    unittest.main()
