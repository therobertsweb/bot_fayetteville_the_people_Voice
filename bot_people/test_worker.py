import fcntl
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bot
from publisher import SiteError
import service
from test_bot import fixture
import worker


class WorkerTests(unittest.TestCase):
    def test_batch_failure_does_not_block_other_cases(self):
        with tempfile.TemporaryDirectory() as folder, bot.db(Path(folder) / 'db.sqlite3') as connection:
            with patch('draft_api.send_draft', side_effect=[SiteError('Network failure'), {'status': 'draft_sent'}]):
                result = worker.deliver_batch(connection, ['a', 'b'], {})
            self.assertEqual([x['status'] for x in result], ['delivery_error', 'draft_sent'])

    def test_already_registered_case_does_not_block_new_case(self):
        with tempfile.TemporaryDirectory() as folder, bot.db(Path(folder) / 'db.sqlite3') as connection:
            article = fixture()
            old = bot.save_articles(connection, [article], 'old')[0]
            article['title'] = 'Rewritten title'
            new = bot.save_articles(connection, [article], 'new')[0]
            connection.execute('CREATE TABLE draft_deliveries (case_key TEXT, draft_id TEXT, remote_id INTEGER, state TEXT)')
            key = connection.execute('SELECT case_key FROM drafts WHERE id=?', (old,)).fetchone()[0]
            connection.execute('INSERT INTO draft_deliveries VALUES (?, ?, 1, ?)', (key, old, 'sent'))
            with patch('draft_api.send_draft') as send:
                result = worker.deliver_batch(connection, [new], {})
                send.assert_not_called()
            self.assertEqual(result[0]['status'], 'case_already_registered')
            self.assertEqual(worker.retry_candidates(connection), [])

    def test_one_worker_at_a_time(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            with (data / 'worker.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with patch('bot.run') as run:
                    self.assertEqual(worker.cycle(data), 0)
                    run.assert_not_called()

    def test_failure_records_status_and_next_cycle_can_run(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            with patch('bot.run', side_effect=ValueError('OpenAI unavailable')):
                self.assertEqual(worker.cycle(data), 1)
            self.assertEqual(json.loads((data / 'worker-status.json').read_text())['status'], 'error')
            result = {'status': 'no_drafts_created', 'research': 'local', 'deliveries': [], 'draft_ids': []}
            with patch('bot.run', return_value=result):
                self.assertEqual(worker.cycle(data), 0)
            self.assertEqual(json.loads((data / 'worker-status.json').read_text())['status'], 'no_drafts_created')

    def test_service_uses_hourly_draft_cycle_without_credentials(self):
        spec = service.specification()
        self.assertEqual(spec['StartInterval'], 3600)
        self.assertTrue(spec['RunAtLoad'])
        self.assertEqual(spec['ProgramArguments'][-1], 'cycle')
        self.assertNotIn('OPENAI_API_KEY', spec['EnvironmentVariables'])
        self.assertNotIn('KeepAlive', spec)

    def test_service_supports_background_user_session(self):
        from types import SimpleNamespace
        with patch('service.subprocess.run', side_effect=[SimpleNamespace(returncode=1),
                  SimpleNamespace(returncode=1), SimpleNamespace(returncode=125), SimpleNamespace(returncode=0)]):
            self.assertTrue(service.launch_domain().startswith('user/'))


if __name__ == '__main__':
    unittest.main()
