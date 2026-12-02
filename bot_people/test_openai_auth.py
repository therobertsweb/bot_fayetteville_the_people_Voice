import io
import json
import unittest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError

import bot


class AuthenticationTests(unittest.TestCase):
    def test_invalid_key_error_never_echoes_secret(self):
        secret = 'synthetic-secret-for-test'
        body = json.dumps({'error': {'code': 'invalid_api_key', 'message': secret}}).encode()
        error = HTTPError('https://api.openai.com/v1/models', 401, 'Unauthorized', {}, io.BytesIO(body))
        with patch.dict('os.environ', {'OPENAI_API_KEY': secret}), patch('bot.urlopen', side_effect=error):
            with self.assertRaises(ValueError) as raised:
                bot.openai_request('models')
        self.assertIn('invalid_api_key', str(raised.exception))
        self.assertNotIn(secret, str(raised.exception))

    def test_non_json_401(self):
        error = HTTPError('https://api.openai.com/v1/models', 401, 'Unauthorized', {}, io.BytesIO(b'not json'))
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test'}), patch('bot.urlopen', side_effect=error):
            with self.assertRaisesRegex(ValueError, 'autenticación rechazada'):
                bot.openai_request('models')

    def test_check_uses_get_and_generates_no_content(self):
        response = MagicMock()
        response.__enter__.return_value = io.BytesIO(b'{"data": [{"id": "test-model"}]}')
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test', 'OPENAI_MODEL': 'test-model'}), patch('bot.urlopen', return_value=response) as request:
            result = bot.check_openai()
        self.assertTrue(result['model_listed'])
        self.assertEqual(request.call_args.args[0].get_method(), 'GET')
        self.assertEqual(request.call_args.args[0].full_url, 'https://api.openai.com/v1/models')


if __name__ == '__main__':
    unittest.main()
