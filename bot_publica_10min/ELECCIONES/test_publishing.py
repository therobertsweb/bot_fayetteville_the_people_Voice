from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
import subprocess
import sys
import os

from ELECCIONES.accounts import Account, assignments, read_accounts
from ELECCIONES.articles import build
from ELECCIONES.common import Store, UTC
from ELECCIONES.publishing import DeliveryError, deliver, equivalent_content


class ElectionDeliveryTests(unittest.TestCase):
    def test_standalone_service_can_load_shared_image_modules(self):
        root = Path(__file__).resolve().parents[1]
        env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
        code = "from ELECCIONES import publishing; import news_images; import english_guard"
        result = subprocess.run([sys.executable, '-c', code], cwd=root, env=env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_remote_title_trim_is_accepted_but_content_or_owner_change_is_not(self):
        from ELECCIONES.publishing import Client
        client = Client(self.accounts[0], self.root)
        client.user_id = 7
        article = {'payload': dict(title='A verified headline ', url='story',
                                  content='<p>Verified text.</p>', photo_link='/static/news.jpg')}
        post = dict(article['payload'], id=42, author={'id': 7}, published=True,
                    title='A verified headline')
        try:
            self.assertIs(client.validate(post, article), post)
            for field, value in [('title', 'Different headline'), ('author', {'id': 8}),
                                 ('content', '<p>Different text.</p>')]:
                with self.subTest(field=field), self.assertRaises(DeliveryError):
                    client.validate({**post, field: value}, article)
        finally:
            client.close()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / 'db')
        self.accounts = [Account(f'{i}@example.test', 'secret') for i in range(7)]
        self.source = dict(id='radio', name='Arkansas Radio', enabled=True, type='rss')
        self.config = dict(sources=[self.source], max_age_days=30)
        self.clock = datetime(2026, 10, 11, tzinfo=UTC)
        self.store.db.execute('INSERT INTO sources VALUES(?,?,?,?,?)',
                              ('radio', self.clock.isoformat(), self.clock.isoformat(), None, None))
        self.store.news(self.source, dict(title='Arkansas voters compare election choices',
                        published_at=self.clock.isoformat(), url='https://example.test/story', summary='Do not copy this text'))
        self.store.db.commit()

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def candidates(self):
        return build(self.store, self.config, 'noticias', self.clock)

    def test_assignments_survive_account_reordering(self):
        path = self.root / 'assignments.json'
        first = assignments(self.accounts, path)
        second = assignments(list(reversed(self.accounts)), path)
        self.assertEqual(first, second)
        self.assertEqual(sorted(map(len, first.values())), [2, 2, 3])
        self.assertNotIn('secret', path.read_text())
        self.assertNotIn('secret', repr(self.accounts))

    def test_site_sanitization_preserves_text_and_source_links(self):
        expected = '<p>See Vote.org and <a href="https://example.test">our source</a>.</p>'
        actual = '<p>See <a href="http://Vote.org" rel="nofollow">Vote.org</a> and <a href="https://example.test" rel="nofollow">our source</a>.</p>'
        self.assertTrue(equivalent_content(actual, expected))
        self.assertFalse(equivalent_content(actual.replace('our source', 'a changed claim'), expected))
        self.assertFalse(equivalent_content(actual.replace('https://example.test', 'https://other.test'), expected))

    def test_rejects_duplicate_accounts_without_printing_password(self):
        path = self.root / 'users.txt'
        path.write_text('a@b.test|secret\nA@b.test|secret\nc@b.test|secret\n')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            read_accounts(path)

    def test_english_original_content_has_sources_and_disclosure(self):
        article = self.candidates()[0]
        self.assertEqual(article['language'], 'en')
        self.assertIn('https://example.test/story', article['payload']['content'])
        self.assertIn('automated Arkansas Election Desk', article['payload']['content'])
        self.assertNotIn('Do not copy this text', article['payload']['content'])
        self.assertEqual(article['payload']['photo_link'], '')

    def test_stale_failed_disabled_and_undated_sources_are_not_sent(self):
        self.source['enabled'] = False
        self.assertEqual(self.candidates(), [])
        self.source['enabled'] = True
        self.store.db.execute("UPDATE sources SET error='HTTP 503'")
        self.assertEqual(self.candidates(), [])
        self.store.db.execute("UPDATE sources SET error=NULL,last_success='2020-01-01'")
        self.assertEqual(self.candidates(), [])
        self.store.db.execute('UPDATE sources SET last_success=?', (self.clock.isoformat(),))
        self.store.db.execute('UPDATE items SET published_at=NULL')
        self.assertEqual(self.candidates(), [])

    def factory(self, fail_create=False, fail_publish=False):
        state = dict(creates=0, publishes=0, published=False)
        class Fake:
            def __init__(inner, *args): pass
            def login(inner): return 1
            def prepare(inner, article): pass
            def close(inner): pass
            def create(inner, article):
                state['creates'] += 1
                if fail_create:
                    raise DeliveryError('Connection lost after creation')
                return dict(id=42, published=False)
            def current(inner, identifier, article):
                return dict(id=42, published=state['published'])
            def publish(inner, identifier, article):
                state['publishes'] += 1
                state['published'] = True
                if fail_publish:
                    raise DeliveryError('Connection lost after publication')
                return dict(id=42, published=True)
            def recover(inner, article):
                raise DeliveryError('Remote draft needs reconciliation')
        return Fake, state

    def send(self, factory, candidates=None, desk='noticias'):
        return deliver(self.store, self.candidates() if candidates is None else candidates,
                       desk, self.accounts, self.root, self.root / 'out', client_factory=factory)

    def test_duplicate_prevention_survives_restart(self):
        factory, state = self.factory()
        self.assertEqual(self.send(factory), 1)
        self.store.close()
        self.store = Store(self.root / 'db')
        self.assertEqual(self.send(factory), 0)
        self.assertEqual(state['creates'], 1)

    def test_lost_create_response_does_not_resend(self):
        factory, state = self.factory(fail_create=True)
        for _ in range(2):
            with self.assertRaises(DeliveryError): self.send(factory)
        self.assertEqual(state['creates'], 1)

    def test_collectors_queue_drafts_without_publishing(self):
        factory, state = self.factory(fail_publish=True)
        self.assertEqual(self.send(factory), 1)
        self.assertEqual(self.send(factory), 0)
        self.assertEqual(state['creates'], 1)
        self.assertEqual(state['publishes'], 0)
        self.assertEqual(self.store.db.execute('SELECT status,remote_id FROM deliveries').fetchone()[:], ('draft', 42))

    def test_briefing_never_repeats_unchanged_news(self):
        first = build(self.store, self.config, 'boletin', self.clock)
        next_day = build(self.store, self.config, 'boletin', datetime(2026, 10, 12, tzinfo=UTC))
        self.assertEqual(first[0]['key'], next_day[0]['key'])


if __name__ == '__main__':
    unittest.main()
