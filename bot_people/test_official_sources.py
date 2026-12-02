import json
import base64
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import bot
import official_sources as sources


class OfficialSourceTests(unittest.TestCase):
    config = {'counties': ['Washington'], 'max_case_age_days': 30}

    def collect(self, rows, detail):
        responses = [{'counties': [{'description': 'WASHINGTON', 'id': 72}]},
                     {'resultsCount': len(rows), 'results': rows}, detail]
        with patch('official_sources.fetch_json', side_effect=responses) as fetch:
            result = sources.collect(self.config, date(2026, 11, 22))
        return result, fetch

    def test_recent_detail_retains_citations_without_photos(self):
        row = {'personId': 1, 'lastContactDate': '11/4/2026', 'name': 'TEST PERSON'}
        result, fetch = self.collect([row], {'name': 'TEST PERSON', 'dateMissing': '11/4/2026',
                                           'base64Photos': ['image'], 'caseNumber': 'TEST'})
        self.assertEqual(len(result['cases']), 1)
        self.assertEqual(result['cases'][0]['county'], 'Washington')
        self.assertEqual(result['cases'][0]['last_seen_date'], '2026-11-04')
        self.assertNotIn('base64Photos', result['cases'][0]['facts'])
        self.assertIn(sources.API + 'MissingPersonDetail/1', result['urls'])
        self.assertIn('countyId=72', fetch.call_args_list[1].args[0])

    def test_old_future_unknown_dates_never_fetch_details(self):
        rows = [{'lastContactDate': d} for d in ['11/1/2006', '11/23/2026', '', None]]
        result, fetch = self.collect(rows, {})
        self.assertEqual(result['cases'], [])
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(result['coverage'][0]['excluded_dates'], 4)

    def test_conflicting_detail_is_not_evidence(self):
        row = {'personId': 1, 'lastContactDate': '11/4/2026', 'name': 'TEST PERSON'}
        result, _ = self.collect([row], {'name': 'TEST PERSON', 'dateMissing': '11/4/2006'})
        self.assertEqual(result['cases'], [])
        self.assertEqual(result['urls'], [])
        self.assertEqual(result['coverage'][0]['status'], 'partial')

    def test_outage_is_reported_without_aborting_web_research(self):
        with patch('official_sources.fetch_json', side_effect=TimeoutError):
            result = sources.collect(self.config)
        self.assertEqual(result['coverage'][0]['status'], 'unavailable')
        self.assertEqual(result['cases'], [])

    def test_direct_evidence_reaches_both_stages_and_is_saved(self):
        from test_bot import fixture
        article = fixture()
        url = sources.API + 'MissingPersonDetail/1'
        article['source_urls'] = [url]
        article['paragraphs'][0]['source_urls'] = [url]
        direct = {'cases': [{'facts': {'name': 'TEST PERSON'}}], 'coverage': [], 'urls': [url]}
        def response(text):
            return {'status': 'completed', 'output': [{'content': [{'type': 'output_text', 'text': text}]}]}
        config = json.loads((bot.ROOT / 'config.json').read_text())
        with tempfile.TemporaryDirectory() as folder, patch('official_sources.collect', return_value=direct), patch('bot.api', side_effect=[response('Official API evidence reviewed.'), response(json.dumps({'articles': [article]}))]) as api:
            result = bot.run(config, Path(folder), local_only=True, emit=False)
            self.assertEqual(len(result['draft_ids']), 1)
            for call in api.call_args_list:
                self.assertIn('TEST PERSON', call.args[0]['input'])
            self.assertTrue((Path(result['research']) / 'official-sources.json').exists())

    def test_photo_matches_name_date_and_reference_even_with_shared_case_number(self):
        article = {'person_name': 'PERSON A', 'last_seen_date': '2026-11-10',
                   'case_reference': 'CASE-1', 'source_urls': [
                       sources.API + 'MissingPersonDetail/147',
                       sources.API + 'MissingPersonDetail/234']}
        photo = base64.b64encode(b'\xff\xd8\xffcorrect-photo').decode()
        details = {147: {'name': 'PERSON A', 'dateMissing': '11/10/2026',
                         'caseNumber': 'CASE-1', 'base64Photos': [photo]},
                   234: {'name': 'PERSON B', 'dateMissing': '11/10/2026',
                         'caseNumber': 'CASE-1', 'base64Photos': [base64.b64encode(b'\xff\xd8\xffwrong').decode()]}}
        with patch('official_sources.fetch_json', side_effect=lambda url: details[int(url.rsplit('/', 1)[1])]):
            self.assertEqual(sources.official_photo(article),
                             ('missing-person.jpg', 'image/jpeg', b'\xff\xd8\xffcorrect-photo'))

    def test_photo_rejects_unmatched_or_invalid_image(self):
        article = {'person_name': 'PERSON A', 'last_seen_date': '2026-11-10',
                   'case_reference': 'CASE-1',
                   'source_urls': [sources.API + 'MissingPersonDetail/147']}
        with patch('official_sources.fetch_json', return_value={
                'name': 'PERSON B', 'dateMissing': '11/10/2026',
                'caseNumber': 'CASE-1', 'base64Photos': [base64.b64encode(b'\xff\xd8\xffwrong').decode()]}):
            with self.assertRaises(ValueError):
                sources.official_photo(article)
        with patch('official_sources.fetch_json', return_value={
                'name': 'PERSON A', 'dateMissing': '11/10/2026',
                'caseNumber': 'CASE-1', 'base64Photos': ['not valid base64']}):
            with self.assertRaises(ValueError):
                sources.official_photo(article)


if __name__ == '__main__':
    unittest.main()
