from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest

from ELECCIONES import noticias, oficial, boletin
from ELECCIONES.bot import cycle
from ELECCIONES.common import Store, UTC, canonical
from ELECCIONES.supervisar import source_issues


def feed(title='Arkansas voters prepare for election', date='Fri, 09 Oct 2026 20:00:00 GMT', url='https://example.org/story'):
    return (f'<rss><channel><item><title>{title}</title><link>{url}</link>'
            f'<pubDate>{date}</pubDate><description>Voter registration in Arkansas.</description>'
            '</item></channel></rss>').encode()


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / 'state.sqlite3')
        self.source = dict(id='radio', name='Radio', type='rss', url='https://example.org/feed', enabled=True)
        self.official = dict(id='official', name='Oficial', type='official', url='https://example.org/elections', selector='main', enabled=True)
        self.clock = datetime(2026, 10, 10, tzinfo=UTC)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_dedup_survives_restart_and_tracking_urls(self):
        first = noticias.parse_feed(feed(url='https://example.org/story?utm_source=feed'), clock=self.clock)[0]
        with self.store.db:
            self.assertEqual(self.store.news(self.source, first), 1)
        self.store.close()
        self.store = Store(self.root / 'state.sqlite3')
        same = noticias.parse_feed(feed(), clock=self.clock)[0]
        with self.store.db:
            self.assertEqual(self.store.news(self.source, same), 0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM events').fetchone()[0], 1)

    def test_correction_is_one_update(self):
        item = noticias.parse_feed(feed(), clock=self.clock)[0]
        self.store.news(self.source, item)
        item['title'] = 'Arkansas election date corrected'
        self.assertEqual(self.store.news(self.source, item), 1)
        self.assertEqual(self.store.news(self.source, item), 0)
        self.assertEqual(self.store.db.execute('SELECT kind FROM events ORDER BY id DESC').fetchone()[0], 'noticia_actualizada')

    def test_stale_future_and_undated_articles(self):
        self.assertEqual(noticias.parse_feed(feed(date='Mon, 01 Sep 2025 20:00:00 GMT'), clock=self.clock), [])
        self.assertEqual(noticias.parse_feed(feed(date='Mon, 01 Nov 2027 20:00:00 GMT'), clock=self.clock), [])
        self.assertIsNone(noticias.parse_feed(feed(date='invalid'), clock=self.clock)[0]['published_at'])

    def test_rejects_non_election_and_unsafe_links(self):
        body = feed(title='Arkansas cooking show').replace(b'Voter registration in Arkansas.', b'A recipe.')
        self.assertEqual(noticias.parse_feed(body, clock=self.clock), [])
        self.assertEqual(noticias.parse_feed(feed(url='javascript:alert(1)'), clock=self.clock), [])
        self.assertEqual(canonical('https://example.org/?page=2&amp;utm_medium=rss'.replace('&amp;', '&')), 'https://example.org/?page=2')

    def test_atom_and_missing_publication_date(self):
        body = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Arkansas election</title><link href="https://example.org/story"/><updated>2026-10-09T12:00:00Z</updated></entry></feed>'
        result = noticias.parse_feed(body, clock=self.clock)
        self.assertEqual(len(result), 1)
        self.assertIsNone(result[0]['published_at'])

    def test_electoral_channel_includes_headlines_without_keywords(self):
        body = feed(title='Meet the people on your November choices').replace(b'Voter registration in Arkansas.', b'An interview.')
        self.assertEqual(noticias.parse_feed(body, clock=self.clock), [])
        self.assertEqual(len(noticias.parse_feed(body, clock=self.clock, electoral_feed=True)), 1)

    def test_empty_and_malformed_feeds_do_not_claim_success(self):
        for body in (b'<rss><channel/></rss>', b'<html>Blocked</html>', b'<!DOCTYPE rss><rss/>'):
            with self.assertRaises(ValueError):
                noticias.parse_feed(body)

    def page(self, suffix=''):
        return ('<main><nav>Random menu</nav><p>' + 'Election information for Arkansas residents. ' * 5 +
                '</p><a href="/results">Results</a>' + suffix + '</main>').encode()

    def test_official_baseline_is_not_breaking_news(self):
        with self.store.db:
            self.assertEqual(oficial.collect(self.official, self.page(), self.store), 1)
        event = self.store.db.execute('SELECT * FROM events').fetchone()
        self.assertEqual(event['kind'], 'inicio_seguimiento')
        self.assertEqual(json.loads(event['payload'])['added_links'], [])
        with self.store.db:
            self.assertEqual(oficial.collect(self.official, self.page().replace(b'Random menu', b'Changed menu'), self.store), 0)
            self.assertEqual(oficial.collect(self.official, self.page('<a href="/new-results">New</a>'), self.store), 1)
        event = self.store.db.execute('SELECT * FROM events ORDER BY id DESC').fetchone()
        self.assertEqual(event['kind'], 'cambio_oficial')
        self.assertEqual(json.loads(event['payload'])['added_links'], ['https://example.org/new-results'])

    def test_missing_official_selector_fails(self):
        with self.assertRaises(ValueError):
            oficial.collect(self.official, b'<html>Not an election page</html>', self.store)
        self.assertEqual(self.store.state('official'), {})

    def test_failure_is_visible_and_other_source_continues(self):
        official = self.official
        class FakeFetcher:
            def get(inner, url):
                if url == official['url']:
                    return self.page()
                raise ValueError('invalid RSS')
        config = dict(max_age_days=30, sources=[self.source, official])
        errors = cycle(self.store, config, FakeFetcher(), 'todos', self.root / 'output', delay=0)
        self.assertEqual(errors, 1)
        self.assertIsNotNone(self.store.state('official')['last_success'])
        report = json.loads((self.root / 'output/boletin.json').read_text())
        self.assertEqual(report['sources'][0]['error'], 'ValueError')
        self.assertIsNone(report['sources'][0]['last_success'])

    def test_daily_health_check_accepts_recent_successful_sources(self):
        stamp = self.clock.isoformat()
        self.store.db.execute(
            'INSERT INTO sources VALUES (?, ?, ?, ?, ?)',
            (self.source['id'], stamp, stamp, None, None),
        )
        self.store.db.commit()
        self.assertEqual(source_issues(
            dict(sources=[self.source]), self.root / 'state.sqlite3', self.clock,
        ), [])

    def test_daily_health_check_reports_missing_stale_and_failed_sources(self):
        old_success = '2026-10-08T10:00:00+00:00'
        self.store.db.execute(
            'INSERT INTO sources VALUES (?, ?, ?, ?, ?)',
            (self.source['id'], old_success, old_success, 'HTTP 503', None),
        )
        self.store.db.commit()
        issues = source_issues(dict(sources=[self.source]), self.root / 'state.sqlite3', self.clock)
        self.assertEqual(len(issues), 2)
        self.assertIn('último éxito hace más de 26 horas', issues[0])
        self.assertIn('último intento falló (HTTP 503)', issues[1])
        self.assertEqual(source_issues(
            dict(sources=[self.official]), self.root / 'state.sqlite3', self.clock,
        ), ['official: nunca se ha registrado un éxito'])

    def test_markdown_escapes_untrusted_titles(self):
        result = boletin.link('[click](javascript:foo)<script>', 'https://example.org/story(x)')
        self.assertIn(r'\[click\]', result)
        self.assertIn('%28x%29', result)
        self.assertNotIn('<script>', result)


if __name__ == '__main__':
    unittest.main()
