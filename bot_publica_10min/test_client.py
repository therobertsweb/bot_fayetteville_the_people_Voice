"""Regresiones del transporte: CSRF estricto y envío único."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from site_adapter import BASE, Client


class ClientTests(unittest.TestCase):
    def setUp(self):
        # Authorization is covered by AUDITORIA.test_editorial; these tests
        # isolate transport behavior after a review has succeeded.
        check = patch('copyright_guard.require_publication_review')
        check.start()
        self.addCleanup(check.stop)

    def client(self):
        client = Client.__new__(Client)
        client.cookies = Path('/tmp/test-publication-cookies')
        client.next_request = 0
        return client

    def test_strict_csrf_server_accepts_publication(self):
        def strict_server(cmd, **kwargs):
            headers = [cmd[i + 1] for i, item in enumerate(cmd) if item == '--header']
            valid = ('--referer' in cmd and
                     cmd[cmd.index('--referer') + 1].startswith(BASE + '/') and
                     'Origin: ' + BASE in headers and
                     kwargs['input'] == 'csrf_token=test-token')
            return SimpleNamespace(returncode=0, stdout='\n303\n' if valid else '\n400\n')

        with patch('site_adapter.subprocess.run', side_effect=strict_server) as send:
            self.client().request('/admin/post/10/toggle_publish', {'csrf_token': 'test-token'})
        self.assertEqual(send.call_count, 1)

    def test_ambiguous_transport_failure_does_not_repeat_post(self):
        with patch('site_adapter.subprocess.run', return_value=SimpleNamespace(returncode=28)) as send:
            with self.assertRaisesRegex(RuntimeError, 'no se reintenta'):
                self.client().request('/admin/post/10/toggle_publish', {'csrf_token': 'test-token'})
        self.assertEqual(send.call_count, 1)


if __name__ == '__main__':
    unittest.main()
