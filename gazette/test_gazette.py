import json
import hashlib
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

import bot
import discovery
from draft_client import DeliveryError


def feed(title, source='https://www.nwaonline.com', date=None):
    date = date or datetime(2026, 11, 22, 12, tzinfo=timezone.utc)
    root = ET.Element('rss')
    channel = ET.SubElement(root, 'channel')
    item = ET.SubElement(channel, 'item')
    ET.SubElement(item, 'title').text = title + ' - Northwest Arkansas Democrat-Gazette'
    ET.SubElement(item, 'link').text = 'https://news.google.com/rss/articles/abc?oc=5'
    ET.SubElement(item, 'pubDate').text = format_datetime(date)
    ET.SubElement(item, 'source', {'url': source}).text = 'Northwest Arkansas Democrat-Gazette'
    return ET.tostring(root)


class GazetteTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((bot.ROOT / 'config.json').read_text())
        self.now = datetime(2026, 11, 23, 2, tzinfo=timezone.utc)

    def test_source_region_and_recency_are_required(self):
        title = 'Fayetteville man sentenced to federal prison'
        good = discovery.parse_feed(feed(title), self.config, self.now)
        self.assertEqual(len(good), 1)
        self.assertEqual(good[0]['category'], 'sentencing_report')
        self.assertEqual(discovery.parse_feed(feed(title, 'https://evil.test'), self.config, self.now), [])
        self.assertEqual(discovery.parse_feed(feed('Little Rock man sentenced to federal prison'),
                                              self.config, self.now), [])
        self.assertEqual(discovery.parse_feed(feed(title, date=datetime(2026, 10, 1, tzinfo=timezone.utc)),
                                              self.config, self.now), [])
        self.assertEqual(discovery.parse_feed(feed(title, date=datetime(2026, 11, 24, tzinfo=timezone.utc)),
                                              self.config, self.now), [])

    def test_untrusted_markup_is_escaped_in_draft(self):
        item = discovery.parse_feed(feed('Fayetteville <script>alert(1)</script> sentenced to prison'),
                                    self.config, self.now)[0]
        note = {'title': 'Test', 'summary': 'Test',
                'paragraphs': ['Fact <script>here</script>', 'Context', 'Source']}
        draft = bot.sentencing_payload(item, 'test', self.config, note)
        self.assertNotIn('<script>', draft['content'])
        self.assertIn('&lt;script&gt;', draft['content'])

    def test_arrest_or_upcoming_sentence_is_not_prison_category(self):
        for title in ('Fayetteville man arrested on drug charges',
                      'Fayetteville man to be sentenced next week',
                      'Fayetteville man sentenced to probation'):
            item = discovery.parse_feed(feed(title), self.config, self.now)[0]
            self.assertEqual(item['category'], 'other_nwa')

    def test_preparation_requires_reviewed_notes_for_sentencing_article(self):
        items = discovery.parse_feed(feed('Fayetteville man sentenced to federal prison'),
                                     self.config, self.now)
        with tempfile.TemporaryDirectory() as folder, bot.database(Path(folder) / 'bot.sqlite3') as db:
            keys = bot.prepare(db, self.config, {'items': items}, notes={})
            self.assertEqual(len(keys), 1)
            self.assertEqual(db.execute('SELECT kind FROM drafts').fetchone()[0], 'roundup')
            self.assertEqual(bot.prepare(db, self.config, {'items': items}, notes={}), [])

    def test_reviewed_case_becomes_individual_article(self):
        items = discovery.parse_feed(feed('Fayetteville man sentenced to federal prison'),
                                     self.config, self.now)
        key = hashlib.sha256(items[0]['link'].encode()).hexdigest()[:24]
        note = {'title': 'Sentence in Fayetteville case', 'summary': 'A sentence was reported.',
                'paragraphs': ['The court imposed a sentence.', 'The case was in Fayetteville.',
                               'The person’s current custody is unknown.']}
        with tempfile.TemporaryDirectory() as folder, bot.database(Path(folder) / 'bot.sqlite3') as db:
            self.assertEqual(bot.prepare(db, self.config, {'items': items}, notes={key: note}), [key])
            kind, encoded = db.execute('SELECT kind, payload FROM drafts').fetchone()
            self.assertEqual(kind, 'sentencing_article')
            self.assertIn('The court imposed a sentence.', json.loads(encoded)['content'])

    def test_post_is_not_repeated_after_ambiguous_response(self):
        items = discovery.parse_feed(feed('Fayetteville man sentenced to federal prison'),
                                     self.config, self.now)
        with tempfile.TemporaryDirectory() as folder, bot.database(Path(folder) / 'bot.sqlite3') as db:
            key = bot.prepare(db, self.config, {'items': items}, notes={})[0]
            client = Mock(token=None, user_id=7)
            client.request.side_effect = DeliveryError('timeout')
            with self.assertRaises(DeliveryError):
                bot.send(db, key, client)
            self.assertEqual(db.execute('SELECT state FROM drafts').fetchone()[0], 'pending')
            client.request.side_effect = None
            client.find_owned_draft.return_value = None
            with self.assertRaises(DeliveryError):
                bot.send(db, key, client)
            self.assertEqual(client.request.call_count, 1)

    def test_success_requires_draft_readback(self):
        items = discovery.parse_feed(feed('Fayetteville man sentenced to federal prison'),
                                     self.config, self.now)
        with tempfile.TemporaryDirectory() as folder, bot.database(Path(folder) / 'bot.sqlite3') as db:
            key = bot.prepare(db, self.config, {'items': items}, notes={})[0]
            payload = json.loads(db.execute('SELECT payload FROM drafts').fetchone()[0])
            remote = dict(payload, id=91, published=False, author={'id': 7})
            client = Mock(token='already-logged-in', user_id=7)
            client.request.return_value = {'data': remote}
            result = bot.send(db, key, client)
            self.assertEqual(result['status'], 'sent')
            self.assertEqual(client.request.call_args_list[0].args, ('/posts', payload))
            self.assertEqual(client.request.call_args_list[1].args, ('/posts/91',))
            self.assertEqual(bot.send(db, key, client)['status'], 'already_sent')

    def test_discovery_and_draft_flow_with_mock_feeds(self):
        with tempfile.TemporaryDirectory() as folder, patch('bot.discover') as discover:
            items = discovery.parse_feed(feed('Fayetteville man sentenced to federal prison'),
                                         self.config, self.now)
            discover.return_value = {'items': items, 'feed_errors': [], 'notice': 'test'}
            result = bot.run(self.config, Path(folder), local_only=True)
            self.assertEqual(result['status'], 'local_drafts_ready')
            self.assertEqual(result['sentencing_candidates'], 1)
            self.assertTrue(Path(result['discovery_file']).exists())


if __name__ == '__main__':
    unittest.main()
