from datetime import datetime, timezone
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import publication_stats as stats


def html(text):
    return BeautifulSoup(text, 'html.parser')


def post(identifier, label):
    return f'<article class="manager-post-card"><form action="/admin/post/{identifier}/toggle_publish"><button>{label}</button></form></article>'


class DailyTests(unittest.TestCase):
    def test_only_confirmed_publications_in_local_day_are_counted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.private').mkdir()
            with closing(sqlite3.connect(root / '.private/state.sqlite3')) as db:
                db.execute('CREATE TABLE attempts(post_id TEXT, category TEXT, attempted REAL, status TEXT)')
                for identifier, date, status in (
                        ('old', '2026-10-01T06:59:59+00:00', 'published'),
                        ('today', '2026-10-01T07:00:00+00:00', 'published'),
                        ('uncertain', '2026-10-01T12:00:00+00:00', 'uncertain'),
                        ('tomorrow', '2026-10-02T07:00:00+00:00', 'published')):
                    db.execute('INSERT INTO attempts VALUES (?, ?, ?, ?)',
                               (identifier, 'Opinion', datetime.fromisoformat(date).timestamp(), status))
                db.commit()
            result = stats.daily_publications(root, now=datetime(2026, 10, 1, 21, tzinfo=timezone.utc))
            self.assertEqual(result['published_today'], 1)
            self.assertEqual(result['uncertain'], 1)
            self.assertEqual(result['date'], '2026-10-01')
            self.assertIsNone(result['error'])

    def test_missing_history_is_unavailable_and_never_created(self):
        with tempfile.TemporaryDirectory() as directory:
            result = stats.daily_publications(directory)
            self.assertIsNone(result['published_today'])
            self.assertTrue(result['error'])
            self.assertFalse((Path(directory) / '.private').exists())


class DraftTests(unittest.TestCase):
    def test_all_user_and_article_pages_count_only_drafts(self):
        pages = {
            '/admin/users': '<div class="user-list"><div class="user-card"><span class="user-role">Admin</span><a href="/admin/users/1/posts">User</a></div></div><a rel="next" href="/admin/users?page=2">Next</a>',
            '/admin/users?page=2': '<div class="user-list"><div class="user-card"><span class="user-role">Advertiser</span><a href="/admin/users/2/posts">User</a></div></div>',
            '/admin/users/1/posts': '<div class="manager-post-list">' + post(1, 'Publish') + post(2, 'Unpublish') + '</div><a rel="next" href="/admin/users/1/posts?page=2">Next</a>',
            '/admin/users/1/posts?page=2': '<div class="manager-post-list">' + post(3, 'Publish') + '</div>',
            '/admin/users/2/posts': '<div class="manager-empty">No posts</div>',
        }
        client = Mock()
        client.page.side_effect = lambda method, path: html(pages[path])
        self.assertEqual(stats.draft_inventory(client), 2)
        self.assertTrue(all(call.args[0] == 'GET' for call in client.page.call_args_list))

    def test_expired_session_never_looks_like_an_empty_queue(self):
        client = Mock()
        client.page.return_value = html('<input name="password">')
        with self.assertRaisesRegex(ValueError, 'Renueva la sesión'):
            stats.draft_inventory(client)

    def test_repeated_article_rejects_partial_inventory(self):
        client = Mock()
        client.page.side_effect = [html('<div class="user-list"><div class="user-card"><span class="user-role">Admin</span><a href="/admin/users/1/posts">User</a></div></div>'),
                                  html('<div class="manager-post-list">' + post(1, 'Publish') * 2 + '</div>')]
        with self.assertRaisesRegex(ValueError, 'inventario cambió'):
            stats.draft_inventory(client)

    def test_pagination_cannot_follow_write_actions(self):
        client = Mock()
        client.page.return_value = html('<div class="user-list"></div><a rel="next" href="/admin/post/1/toggle_publish">Next</a>')
        with self.assertRaises(ValueError):
            list(stats.pages(client, '/admin/users'))
        self.assertEqual(client.page.call_count, 1)

    def test_refresh_failure_keeps_last_count_marked_stale(self):
        with patch.object(stats, 'ThreadPoolExecutor'):
            service = stats.Statistics()
        service.drafts.update(count=8, checked_at='2026-10-01T10:00:00+00:00')
        with patch.object(stats, 'fetch_drafts', side_effect=ValueError('expired')):
            service._refresh('/tmp/example')
        self.assertEqual(service.drafts['count'], 8)
        self.assertTrue(service.drafts['stale'])
        self.assertTrue(service.drafts['error'])

    def test_parallel_polling_schedules_only_one_inventory_scan(self):
        with patch.object(stats, 'ThreadPoolExecutor'), patch.object(stats, 'daily_publications', return_value={}):
            service = stats.Statistics()
            service.snapshot('/tmp/example')
            service.snapshot('/tmp/example', force=True)
        self.assertEqual(service.pool.submit.call_count, 1)


class EndpointTests(unittest.TestCase):
    def test_counts_require_login_and_refresh_requires_csrf(self):
        with patch.object(app, 'settings', return_value={'secret': 'test'}), \
                patch.object(app.catalog, 'spec', return_value={'cwd': '/tmp/publisher'}), \
                patch.object(app.PUBLICATION_STATS, 'snapshot', return_value={'bot': stats.BOT, 'daily': {}, 'drafts': {}}) as snapshot:
            client = app.create_app({'TESTING': True}).test_client()
            self.assertEqual(client.get('/api/publication-stats').status_code, 401)
            with client.session_transaction() as session:
                session.update(authenticated=True, csrf='test-token')
            self.assertEqual(client.get('/api/publication-stats').json['bot'], stats.BOT)
            self.assertEqual(client.post('/api/publication-stats', json={}).status_code, 403)
            response = client.post('/api/publication-stats', json={}, headers={'X-CSRF-Token': 'test-token'})
            self.assertEqual(response.status_code, 200)
            snapshot.assert_called_with('/tmp/publisher', force=True)


if __name__ == '__main__':
    unittest.main()
