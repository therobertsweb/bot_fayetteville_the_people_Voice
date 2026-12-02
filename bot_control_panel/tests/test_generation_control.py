import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import requests
import generation_control as control

URL = 'https://api.openai.com/v1/chat/completions'
RESPONSES_URL = 'https://api.openai.com/v1/responses'
HEADERS = {'Authorization': 'Bearer test-secret'}

class GenerationControlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.patch = patch.object(control, 'STATE', self.state)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        env_patch = patch.dict(os.environ, {'GEMINI_API_KEY': '', 'TEXT_GENERATION_PROVIDER': '',
                                           'COPILOT_FALLBACK': '', 'OLLAMA_FALLBACK': '',
                                           'OLLAMA_MODEL': '', 'OLLAMA_BASE_URL': '',
                                           'DEEPSEEK_API_KEY': '', 'DEEPSEEK_FALLBACK': '',
                                           'DEEPSEEK_REASONING_EFFORT': 'none'})
        env_patch.start()
        self.addCleanup(env_patch.stop)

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

    def test_quota_uses_gemini_and_shared_pause_skips_openai(self):
        quota = self.response(429, {'code': 'credit_balance_exhausted'})
        success = self.response(200)
        success._content = b'{"choices":[{"message":{"content":"hello"}}]}'
        sender = Mock(side_effect=[quota, success, success])
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'free-key'}), patch.object(control.time, 'time', return_value=100):
            first = control.guarded_post(URL, sender=sender, headers=HEADERS,
                                         json={'model': 'gpt-4o-mini', 'messages': []})
            second = control.guarded_post(URL, sender=sender, headers=HEADERS,
                                          json={'model': 'gpt-4o-mini', 'messages': []})
        self.assertIs(first, success)
        self.assertIs(second, success)
        self.assertEqual(sender.call_count, 3)
        self.assertEqual(sender.call_args_list[1].args[0], control.GEMINI_API)
        self.assertEqual(sender.call_args_list[2].args[0], control.GEMINI_API)
        self.assertEqual(sender.call_args_list[1].kwargs['headers']['Authorization'], 'Bearer free-key')
        self.assertEqual(sender.call_args_list[1].kwargs['json']['model'], 'gemini-3.5-flash-lite')
        self.assertNotIn('free-key', ''.join(p.read_text() for p in self.state.iterdir()))

    def test_gemini_limit_stops_cycle_and_is_shared(self):
        sender = Mock(side_effect=[self.response(429, {'type': 'insufficient_quota'}),
                                   self.response(429)])
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'free-key'}), patch.object(control.time, 'time', return_value=100):
            with self.assertRaisesRegex(control.GenerationUnavailable, 'Gemini: límite'):
                control.guarded_post(URL, sender=sender, headers=HEADERS)
            with self.assertRaisesRegex(control.GenerationUnavailable, 'Gemini: generación aplazada'):
                control.guarded_post(URL, sender=sender, headers=HEADERS)
        self.assertEqual(sender.call_count, 2)

    def test_responses_endpoint_does_not_route_to_gemini(self):
        sender = Mock(return_value=self.response(429, {'code': 'credit_balance_exhausted'}))
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'free-key'}):
            with self.assertRaises(control.GenerationUnavailable):
                control.guarded_post('https://api.openai.com/v1/responses', sender=sender, headers=HEADERS)
        sender.assert_called_once()

    def test_free_first_mode_never_calls_openai(self):
        sender = Mock(return_value=self.response(200))
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'free-key', 'TEXT_GENERATION_PROVIDER': 'gemini'}):
            control.guarded_post(URL, sender=sender, headers=HEADERS, json={'model': 'gpt-4o-mini'})
        sender.assert_called_once()
        self.assertEqual(sender.call_args.args[0], control.GEMINI_API)

    def test_copilot_mode_returns_chat_completion_without_openai(self):
        sender = Mock()
        completed = Mock(returncode=0, stdout='A short comment', stderr='')
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': 'copilot'}), \
             patch.object(control.shutil, 'which', return_value='/usr/bin/copilot'), \
             patch.object(control.subprocess, 'run', return_value=completed) as run:
            response = control.guarded_post(URL, sender=sender, headers=HEADERS,
                                            json={'messages': [{'role': 'user', 'content': 'Write a comment'}]})
        sender.assert_not_called()
        self.assertEqual(response.json()['choices'][0]['message']['content'], 'A short comment')
        self.assertIn('--deny-tool=shell,write,read,url,memory', run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs['env']['COPILOT_ALLOW_ALL'], 'false')

    def test_quota_can_fall_back_to_copilot(self):
        sender = Mock(return_value=self.response(429, {'code': 'credit_balance_exhausted'}))
        completed = Mock(returncode=0, stdout='Fallback comment', stderr='')
        with patch.dict(os.environ, {'COPILOT_FALLBACK': '1'}), \
             patch.object(control.shutil, 'which', return_value='/usr/bin/copilot'), \
             patch.object(control.subprocess, 'run', return_value=completed) as run:
            response = control.guarded_post(URL, sender=sender, headers=HEADERS,
                                            json={'messages': [{'role': 'user', 'content': 'Comment'}]})
        self.assertEqual(response.json()['choices'][0]['message']['content'], 'Fallback comment')
        sender.assert_called_once()
        run.assert_called_once()

    def test_copilot_failure_pauses_shared_account(self):
        completed = Mock(returncode=1, stdout='', stderr='private error')
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': 'copilot'}), \
             patch.object(control.shutil, 'which', return_value='/usr/bin/copilot'), \
             patch.object(control.subprocess, 'run', return_value=completed) as run, \
             patch.object(control.time, 'time', return_value=100):
            with self.assertRaisesRegex(control.GenerationUnavailable, 'revis[a] el acceso'):
                control.guarded_post(URL, json={'messages': [{'role': 'user', 'content': 'x'}]})
            with self.assertRaisesRegex(control.GenerationUnavailable, 'aplazada'):
                control.guarded_post(URL, json={'messages': [{'role': 'user', 'content': 'x'}]})
        run.assert_called_once()
        self.assertNotIn('private error', ''.join(p.read_text() for p in self.state.iterdir()))

    def test_gemini_is_used_if_copilot_fallback_fails(self):
        sender = Mock(side_effect=[self.response(429, {'code': 'credit_balance_exhausted'}),
                                   self.response(200)])
        completed = Mock(returncode=1, stdout='', stderr='failure')
        with patch.dict(os.environ, {'COPILOT_FALLBACK': '1', 'GEMINI_API_KEY': 'free-key'}), \
             patch.object(control.shutil, 'which', return_value='/usr/bin/copilot'), \
             patch.object(control.subprocess, 'run', return_value=completed):
            response = control.guarded_post(URL, sender=sender, headers=HEADERS,
                                            json={'messages': [{'role': 'user', 'content': 'Comment'}]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(sender.call_args_list[-1].args[0], control.GEMINI_API)

    def test_ollama_mode_uses_local_model_without_openai_key(self):
        sender = Mock()
        local = self.response(200)
        local._content = b'{"choices":[{"message":{"content":"Local comment"}}]}'
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': 'ollama',
                                     'OLLAMA_MODEL': 'llama3.2', 'OLLAMA_BASE_URL': 'http://127.0.0.1:11434'}), \
             patch.object(control.requests, 'post', return_value=local) as post:
            response = control.guarded_post(URL, sender=sender, headers=HEADERS,
                                            json={'model': 'gpt-4o-mini', 'messages': [],
                                                  'response_format': {'type': 'json_object'}})
        self.assertEqual(response.json()['choices'][0]['message']['content'], 'Local comment')
        self.assertEqual(post.call_args.args[0], 'http://127.0.0.1:11434/v1/chat/completions')
        self.assertEqual(post.call_args.kwargs['json']['model'], 'llama3.2')
        self.assertEqual(post.call_args.kwargs['json']['response_format'], {'type': 'json_object'})
        self.assertNotIn('headers', post.call_args.kwargs)
        sender.assert_not_called()

    def test_quota_uses_ollama_before_other_fallbacks(self):
        sender = Mock(return_value=self.response(429, {'code': 'credit_balance_exhausted'}))
        local = self.response(200)
        with patch.dict(os.environ, {'OLLAMA_FALLBACK': '1', 'OLLAMA_MODEL': 'llama3.2'}), \
             patch.object(control.requests, 'post', return_value=local) as post:
            response = control.guarded_post(URL, sender=sender, headers=HEADERS, json={'messages': []})
        self.assertIs(response, local)
        sender.assert_called_once()
        post.assert_called_once()

    def test_ollama_connection_failure_can_use_gemini(self):
        sender = Mock(side_effect=[self.response(429, {'code': 'credit_balance_exhausted'}),
                                   self.response(200)])
        with patch.dict(os.environ, {'OLLAMA_FALLBACK': '1', 'OLLAMA_MODEL': 'llama3.2',
                                     'GEMINI_API_KEY': 'free-key'}), \
             patch.object(control.requests, 'post', side_effect=requests.ConnectionError):
            response = control.guarded_post(URL, sender=sender, headers=HEADERS, json={'messages': []})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(sender.call_args_list[-1].args[0], control.GEMINI_API)

    def test_ollama_rejects_nonlocal_server_and_cloud_model(self):
        sender = Mock()
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': 'ollama',
                                     'OLLAMA_MODEL': 'llama3.2',
                                     'OLLAMA_BASE_URL': 'https://example.com'}):
            with self.assertRaisesRegex(control.GenerationUnavailable, 'servidor HTTP local'):
                control.guarded_post(URL, sender=sender, json={'messages': []})
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': 'ollama',
                                     'OLLAMA_MODEL': 'gemma4:cloud',
                                     'OLLAMA_BASE_URL': 'http://127.0.0.1:11434'}):
            with self.assertRaisesRegex(control.GenerationUnavailable, 'modelo local'):
                control.guarded_post(URL, sender=sender, json={'messages': []})
        sender.assert_not_called()

    def test_local_primary_provider_does_not_require_openai_key(self):
        with patch.dict(os.environ, {'OPENAI_API_KEY': '', 'TEXT_GENERATION_PROVIDER': 'ollama'}):
            self.assertEqual(control.generation_api_key(), 'unused-openai-key')
        with patch.dict(os.environ, {'OPENAI_API_KEY': '', 'TEXT_GENERATION_PROVIDER': ''}):
            with self.assertRaisesRegex(control.GenerationUnavailable, 'Falta OPENAI_API_KEY'):
                control.generation_api_key()

    def test_deepseek_primary_uses_its_key_and_model_without_openai(self):
        sender = Mock(return_value=self.response(200))
        with patch.dict(os.environ, {'OPENAI_API_KEY': '', 'TEXT_GENERATION_PROVIDER': 'deepseek',
                                     'DEEPSEEK_API_KEY': 'deepseek-secret'}):
            self.assertEqual(control.generation_api_key(), 'unused-openai-key')
            control.guarded_post(URL, sender=sender, headers=HEADERS,
                                 json={'model': 'gpt-4o-mini', 'messages': [],
                                       'response_format': {'type': 'json_object'}})
        sender.assert_called_once()
        self.assertEqual(sender.call_args.args[0], control.DEEPSEEK_API)
        self.assertEqual(sender.call_args.kwargs['headers']['Authorization'], 'Bearer deepseek-secret')
        self.assertEqual(sender.call_args.kwargs['json']['model'], 'deepseek-flash')
        self.assertEqual(sender.call_args.kwargs['json']['reasoning_effort'], 'none')
        self.assertEqual(sender.call_args.kwargs['json']['response_format'], {'type': 'json_object'})
        self.assertNotIn('test-secret', str(sender.call_args))
        self.assertNotIn('deepseek-secret', ''.join(p.read_text() for p in self.state.iterdir()))

    def test_deepseek_fallback_is_explicit_and_runs_after_gemini_limit(self):
        sender = Mock(side_effect=[self.response(429, {'code': 'credit_balance_exhausted'}),
                                   self.response(429), self.response(200)])
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'free-key',
                                     'DEEPSEEK_API_KEY': 'deepseek-secret',
                                     'DEEPSEEK_FALLBACK': '1'}), \
             patch.object(control.time, 'time', return_value=100):
            response = control.guarded_post(URL, sender=sender, headers=HEADERS,
                                            json={'messages': []})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([call.args[0] for call in sender.call_args_list],
                         [URL, control.GEMINI_API, control.DEEPSEEK_API])

    def test_deepseek_key_alone_does_not_enable_paid_fallback(self):
        sender = Mock(return_value=self.response(429, {'code': 'credit_balance_exhausted'}))
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'deepseek-secret'}):
            with self.assertRaisesRegex(control.GenerationUnavailable, 'saldo o cuota agotados'):
                control.guarded_post(URL, sender=sender, headers=HEADERS)
        sender.assert_called_once()

    def test_deepseek_insufficient_balance_pauses_shared_account(self):
        sender = Mock(return_value=self.response(402))
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': 'deepseek',
                                     'DEEPSEEK_API_KEY': 'deepseek-secret'}), \
             patch.object(control.time, 'time', return_value=100):
            with self.assertRaisesRegex(control.GenerationUnavailable, 'saldo insuficiente'):
                control.guarded_post(URL, sender=sender, headers=HEADERS)
            with self.assertRaisesRegex(control.GenerationUnavailable, 'generación aplazada'):
                control.guarded_post(URL, sender=sender, headers=HEADERS)
        sender.assert_called_once()
        saved = json.loads(next(self.state.glob('*.json')).read_text())
        self.assertEqual(saved['until'], 3700)
        self.assertNotIn('deepseek-secret', ''.join(p.read_text() for p in self.state.iterdir()))

    def test_deepseek_rate_limit_respects_retry_after(self):
        limited = self.response(429)
        limited.headers['Retry-After'] = '180'
        sender = Mock(return_value=limited)
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': 'deepseek',
                                     'DEEPSEEK_API_KEY': 'deepseek-secret'}), \
             patch.object(control.time, 'time', return_value=100):
            with self.assertRaisesRegex(control.GenerationUnavailable, 'límite temporal'):
                control.guarded_post(URL, sender=sender, headers=HEADERS)
        self.assertEqual(json.loads(next(self.state.glob('*.json')).read_text())['until'], 280)

    def test_deepseek_responses_keeps_structured_output(self):
        sender = Mock(return_value=self.response(200))
        payload = {'model': 'gpt-4o-mini', 'input': 'Write JSON',
                   'text': {'format': {'type': 'json_schema', 'name': 'article',
                                       'schema': {'type': 'object'}}}}
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': 'deepseek',
                                     'DEEPSEEK_API_KEY': 'deepseek-secret'}):
            control.guarded_post(RESPONSES_URL, sender=sender, headers=HEADERS,
                                 json=payload)
        self.assertEqual(sender.call_args.args[0], control.DEEPSEEK_RESPONSES_API)
        self.assertEqual(sender.call_args.kwargs['json']['model'], 'deepseek-flash')
        self.assertEqual(sender.call_args.kwargs['json']['reasoning'], {'effort': 'none'})
        self.assertEqual(sender.call_args.kwargs['json']['text'], payload['text'])

    def test_deepseek_rejects_unfiltered_research_conversion(self):
        sender = Mock()
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': 'deepseek',
                                     'DEEPSEEK_API_KEY': 'deepseek-secret'}):
            with self.assertRaisesRegex(control.GenerationUnavailable, 'filtros de dominios'):
                control.guarded_post(RESPONSES_URL, sender=sender, headers=HEADERS,
                                     json={'tools': [{'type': 'web_search',
                                                      'filters': {'allowed_domains': ['example.org']}}]})
        sender.assert_not_called()
