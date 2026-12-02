import json
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

import bot

URL = 'https://www.neverforgotten.ar.gov/case/example'


def fixture():
    return {'person_name': 'FICTIONAL TEST PERSON', 'case_reference': 'TEST-1',
            'last_seen_date': bot.now()[:10], 'county': 'Washington', 'state': 'AR',
            'status': 'uncertain', 'title': 'Test draft', 'summary': 'Synthetic fixture',
            'paragraphs': [{'text': 'Synthetic data for tests only.', 'source_urls': [URL]}],
            'source_urls': [URL], 'uncertainties': ['Fixture, not a real case.']}


class BotTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((bot.ROOT / 'config.json').read_text())
        self.config['direct_official_sources'] = False

    def test_domain_boundary(self):
        self.assertTrue(bot.trusted(URL, self.config['domains']))
        for url in ['https://neverforgotten.ar.gov.evil.test/case',
                    'https://neverforgotten.ar.gov@evil.test/case',
                    'http://neverforgotten.ar.gov/case', 'javascript:alert(1)']:
            self.assertFalse(bot.trusted(url, self.config['domains']))

    def test_reject_unknown_sources_and_region(self):
        for field, value in [('source_urls', ['https://invented.test']),
                             ('state', 'NC'), ('county', 'Cumberland')]:
            article = fixture()
            article[field] = value
            with self.assertRaises(ValueError):
                bot.validate_articles({'articles': [article]}, {URL}, self.config)

    def test_paragraph_needs_evidence(self):
        article = fixture()
        article['paragraphs'][0]['source_urls'] = []
        with self.assertRaises(ValueError):
            bot.validate_articles({'articles': [article]}, {URL}, self.config)

    def test_incomplete_and_refused(self):
        for response in [{'status': 'incomplete'}, {'status': 'completed', 'output': []},
                         {'status': 'completed', 'output': [{'content': [{'type': 'refusal'}]}]}]:
            with self.assertRaises(ValueError):
                bot.response_text(response)

    def test_dedup_and_status_revisions(self):
        with tempfile.TemporaryDirectory() as folder:
            with bot.db(Path(folder) / 'test.sqlite3') as connection:
                first = bot.save_articles(connection, [fixture()], 'one')
                self.assertEqual(first, bot.save_articles(connection, [fixture()], 'two'))
                changed = fixture()
                changed['status'] = 'located'
                second = bot.save_articles(connection, [changed], 'three')
                self.assertNotEqual(first, second)
                self.assertEqual(connection.execute('SELECT count(*) FROM drafts').fetchone()[0], 2)

    def test_escape_html(self):
        article = fixture()
        article['title'] = '<script>alert(1)</script>'
        self.assertNotIn('<script>', bot.render(article, bot.now()))
        self.assertIn('href="' + URL, bot.render(article, bot.now()))

    def test_mocked_pipeline_preserves_evidence(self):
        research = {'status': 'completed', 'output': [
            {'type': 'web_search_call', 'action': {'sources': [{'url': URL}]}},
            {'type': 'message', 'content': [{'type': 'output_text', 'text': 'Synthetic research'}]}]}
        writing = {'status': 'completed', 'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': json.dumps({'articles': [fixture()]})}]}]}
        with tempfile.TemporaryDirectory() as folder, patch('bot.api', side_effect=[research, writing]), patch('builtins.print'):
            bot.run(self.config, Path(folder), local_only=True)
            with bot.db(Path(folder) / 'bot.sqlite3') as connection:
                self.assertEqual(connection.execute('SELECT count(*) FROM drafts').fetchone()[0], 1)
            self.assertEqual(len(list(Path(folder).glob('runs/*/research.json'))), 1)

    def test_no_evidence_means_no_drafts(self):
        research = {'status': 'completed', 'output': [{'content': [
            {'type': 'output_text', 'text': 'No sources'}]}]}
        with tempfile.TemporaryDirectory() as folder, patch('bot.api', return_value=research) as api:
            with self.assertRaises(ValueError):
                bot.run(self.config, Path(folder))
            self.assertEqual(api.call_count, 1)
            self.assertFalse((Path(folder) / 'bot.sqlite3').exists())

    def test_deepseek_research_uses_search_api_and_keeps_official_urls(self):
        research = {'status': 'completed', 'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': 'Official source only'}]}]}
        results = {'results': [{'url': URL, 'title': 'Official case', 'summary': 'Case details'},
                               {'url': 'https://untrusted.test/case', 'title': 'Other'}]}
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': 'deepseek',
                                     'DEEPSEEK_API_KEY': 'test-key',
                                     'DEEPSEEK_REASONING_EFFORT': 'none'}), \
             patch('bot.deepseek_post', side_effect=[results, research]) as post:
            response = bot.api({'input': 'Investigate', 'tools': [
                {'type': 'web_search', 'filters': {'allowed_domains': ['neverforgotten.ar.gov']}}]})
        self.assertEqual(post.call_args_list[0].args[0], bot.DEEPSEEK_SEARCH_API)
        self.assertEqual(post.call_args_list[1].args[0], bot.DEEPSEEK_RESPONSES_API)
        self.assertIn(URL, post.call_args_list[1].args[1]['input'])
        self.assertNotIn('untrusted.test', post.call_args_list[1].args[1]['input'])
        self.assertEqual(bot.source_urls(response, ['neverforgotten.ar.gov']), [URL])

    def test_deepseek_fallback_only_on_openai_quota(self):
        with patch.dict(os.environ, {'TEXT_GENERATION_PROVIDER': '',
                                     'DEEPSEEK_FALLBACK': '1',
                                     'DEEPSEEK_API_KEY': 'test-key'}), \
             patch('bot.openai_request', side_effect=bot.OpenAIQuotaError('quota')), \
             patch('bot.deepseek_api', return_value={'status': 'completed'}) as deepseek:
            self.assertEqual(bot.api({'input': 'x'})['status'], 'completed')
        deepseek.assert_called_once()

    def test_empty_writing_reports_no_drafts_and_never_sends(self):
        research = {'status': 'completed', 'output': [
            {'type': 'web_search_call', 'action': {'sources': [{'url': URL}]}},
            {'content': [{'type': 'output_text', 'text': 'No cases verified; source inaccessible.'}]}]}
        writing = {'status': 'completed', 'output': [{'content': [
            {'type': 'output_text', 'text': '{"articles": []}'}]}]}
        with tempfile.TemporaryDirectory() as folder, patch('bot.api', side_effect=[research, writing]) as api, patch('draft_api.send_draft') as send, patch('builtins.print') as output:
            bot.run(self.config, Path(folder))
            send.assert_not_called()
            result = json.loads(output.call_args.args[0])
            self.assertEqual(result['status'], 'no_drafts_created')
            self.assertIn('source inaccessible', result['research_summary'])
            self.assertTrue(Path(result['research_summary_file']).exists())
            self.assertIn('casos antiguos', api.call_args_list[0].args[0]['input'])


if __name__ == '__main__':
    unittest.main()
