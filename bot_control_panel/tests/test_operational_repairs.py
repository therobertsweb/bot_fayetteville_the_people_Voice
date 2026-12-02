import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests
import generation_control as control
import publisher_recovery
from english_guard import validate_english_draft
from news_drafts import source_slug


class OperationalRepairsTests(unittest.TestCase):
    def test_supervised_draft_and_audit_wait_for_spacing(self):
        with tempfile.TemporaryDirectory() as directory:
            clock = [100.0]
            response = requests.Response()
            response.status_code = 200
            sender = Mock(return_value=response)
            with patch.dict(control.os.environ, {'TEXT_GENERATION_PROVIDER': 'openai'}), \
                 patch.object(control, 'STATE', Path(directory)), \
                 patch.object(control.time, 'time', side_effect=lambda: clock[0]), \
                 patch.object(control.time, 'sleep', side_effect=lambda delay: clock.__setitem__(0, clock[0] + delay)):
                for _ in range(2):
                    control.guarded_post('https://api.openai.com/v1/responses', sender=sender,
                                         headers={'Authorization': 'Bearer test'}, wait_for_cooldown=False)
            self.assertEqual(sender.call_count, 2)
            self.assertEqual(clock[0], 105)

    def test_stable_source_slug_recovers_record_without_source_anchor(self):
        source = 'https://source.test/story'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ledger.db'
            with sqlite3.connect(path) as db:
                db.executescript('CREATE TABLE articles(id INTEGER, slug TEXT, content TEXT); CREATE TABLE blocked(id INTEGER);')
                db.execute('INSERT INTO articles VALUES(7,?,?)', (source_slug(source), '<p>English summary</p>'))
            with patch.object(publisher_recovery, 'DATABASE', path):
                self.assertEqual(publisher_recovery.reviewed_source_id(source), 7)
                self.assertIsNone(publisher_recovery.reviewed_source_id(source + '-other'))
                with sqlite3.connect(path) as db:
                    db.execute('INSERT INTO blocked VALUES(7)')
                self.assertIsNone(publisher_recovery.reviewed_source_id(source))

    def test_short_english_event_headline_uses_subtitle_context(self):
        validate_english_draft({'title_2': 'Toddler Time Event at Fayetteville Library',
                               'subtitle': 'Enjoy an engaging story time for toddlers ages 2-3 at the Fayetteville Public Library.'})

    def test_spanish_headline_stays_blocked_with_english_context(self):
        with self.assertRaises(ValueError):
            validate_english_draft({'title': 'Noticias de la comunidad',
                                   'subtitle': 'Residents can check the official schedule for details.'})
