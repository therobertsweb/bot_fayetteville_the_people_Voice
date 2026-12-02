import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import requests
import generation_control as control

URL = 'https://api.openai.com/v1/chat/completions'
HEADERS = {'Authorization': 'Bearer test-secret'}

class GenerationControlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.patch = patch.object(control, 'STATE', self.state)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def response(self, code, error=None):
        response = requests.Response()
        response.status_code = code
        response._content = json.dumps({'error': error or {}}).encode()
        return response

    def test_quota_blocks_other_bot_without_retries_or_secret_storage(self):
        sender = Mock(return_value=self.response(429, {'code': 'credit_balance_exhausted', 'type': 'insufficient_quota'}))
        with patch.object(control.time, 'time', return_value=100):
            with self.assertRaisesRegex(control.GenerationUnavailable, 'saldo o cuota agotados'):
                control.guarded_post(URL, sender=sender, headers=HEADERS)
        sender.assert_called_once()
        self.assertEqual(json.loads(next(self.state.glob('*.json')).read_text())['until'], 3700)
        self.assertNotIn('test-secret', ''.join(p.read_text() for p in self.state.iterdir()))
        second = Mock()
        with patch.object(control.time, 'time', return_value=101), patch.object(control.time, 'sleep', side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                control.guarded_post(URL, sender=second, headers=HEADERS)
        second.assert_not_called()

    def test_retry_after_and_success_reset(self):
        response = self.response(429)
        response.headers['Retry-After'] = '180'
        with patch.object(control.time, 'time', return_value=100):
            with self.assertRaises(control.GenerationUnavailable):
                control.guarded_post(URL, sender=Mock(return_value=response), headers=HEADERS)
        self.assertEqual(json.loads(next(self.state.glob('*.json')).read_text())['until'], 280)
        success = self.response(200)
        with patch.object(control.time, 'time', return_value=281):
            self.assertIs(control.guarded_post(URL, sender=Mock(return_value=success), headers=HEADERS), success)
        saved = json.loads(next(self.state.glob('*.json')).read_text())
        self.assertEqual(saved['failures'], 0)
        self.assertEqual(saved['until'], 286)

    def test_other_key_is_not_blocked(self):
        sender = Mock(return_value=self.response(429, {'code': 'insufficient_quota'}))
        with self.assertRaises(control.GenerationUnavailable):
            control.guarded_post(URL, sender=sender, headers=HEADERS)
        other = Mock(return_value=self.response(200))
        control.guarded_post(URL, sender=other, headers={'Authorization': 'Bearer different'})
        other.assert_called_once()

    def test_http_date_and_invalid_retry_after(self):
        self.assertEqual(control.retry_after('Thu, 01 Jan 1970 00:03:00 GMT', 0), 180)
        for value in (None, 'bad', 'nan', 'inf', '-1'):
            self.assertEqual(control.retry_after(value, 0), 60)

    def test_supervised_bot_does_not_send_during_shared_cooldown(self):
        sender = Mock(return_value=self.response(429, {'code': 'insufficient_quota'}))
        with self.assertRaises(control.GenerationUnavailable):
            control.guarded_post(URL, sender=sender, headers=HEADERS)
        sender.reset_mock()
        with self.assertRaisesRegex(control.GenerationUnavailable, 'aplazada'):
            control.guarded_post(URL, sender=sender, headers=HEADERS, wait_for_cooldown=False)
        sender.assert_not_called()

    def test_timeout_is_not_retried(self):
        sender = Mock(side_effect=requests.Timeout)
        with self.assertRaises(requests.Timeout):
            control.guarded_post(URL, sender=sender, headers=HEADERS)
        sender.assert_called_once()
