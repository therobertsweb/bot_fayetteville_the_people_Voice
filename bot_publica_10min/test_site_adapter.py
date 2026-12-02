import unittest
from scheduler import PublicationNotAttempted
from site_adapter import SiteAdapter, parse_posts


def page(category="community", published=False):
    return f'''<h1>Example's posts</h1><div class="manager-post-list">
    <article class="manager-post-card"><div class="manager-post-topline"><span>{category}</span></div>
    <h3>A story</h3><form method="post" action="/admin/post/10/toggle_publish">
    <input name="csrf_token" value="test-token"><button>{'Unpublish' if published else 'Publish'}</button>
    </form></article></div>'''


class FakeClient:
    def __init__(self):
        self.category = "community"
        self.published = False
        self.writes = []
        self.fail = False

    def request(self, path, data=None):
        if data is not None:
            self.writes.append(path)
            if self.fail:
                raise RuntimeError("timeout")
            self.published = True
        if path == "/admin/users":
            return '<div class="user-list"><div class="user-card"><span class="user-role">Admin</span><a href="/admin/users/3/posts">Posts</a></div></div>'
        return page(self.category, self.published)


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.adapter = SiteAdapter(self.client, categories=("community", "Events"))
        self.adapter.refresh()

    def test_automatic_categories_and_new_drafts(self):
        adapter = SiteAdapter(self.client)
        self.assertEqual(adapter.refresh(), {"community": 1})
        self.client.category = "Health"
        self.assertEqual(adapter.refresh(), {"Health": 1})
        self.assertTrue(adapter.is_draft("10"))
        self.client.published = True
        self.assertEqual(adapter.refresh(), {})

    def test_only_admin_and_advertiser_accounts_can_be_published(self):
        original = self.client.request
        reads = []
        def request(path, data=None):
            reads.append(path)
            if path == '/admin/users':
                return '<div class="user-list">' + ''.join(
                    f'<div class="user-card"><span class="user-role">{role}</span><a href="/admin/users/{i}/posts">Posts</a></div>'
                    for i, role in ((1, 'Publisher'), (2, 'Commenter'), (3, 'Admin'))
                ) + '</div><a rel="next" href="/admin/users?page=2">Next</a>'
            if path == '/admin/users?page=2':
                return '<div class="user-list"><div class="user-card"><span class="user-role">Commenter</span><form action="/admin/role/4"><select name="role"><option value="advertiser" selected>Advertiser</option></select></form><a href="/admin/users/4/posts">Posts</a></div></div>'
            if path in ('/admin/users/1/posts', '/admin/users/2/posts'):
                self.fail('No debe consultar artículos de cuentas excluidas')
            if path == '/admin/users/4/posts':
                return page('Events', self.client.published).replace('/10/', '/11/')
            return original(path, data)
        self.client.request = request
        self.assertEqual(self.adapter.refresh(), {'community': 1, 'Events': 1})
        self.assertEqual(set(self.adapter.posts), {'10', '11'})
        self.assertTrue(self.adapter.publish('10'))
        self.client.published = False
        self.assertTrue(self.adapter.publish('11'))
        self.assertEqual(self.client.writes, ['/admin/post/10/toggle_publish', '/admin/post/11/toggle_publish'])

    def test_role_change_or_missing_role_prevents_any_write(self):
        original = self.client.request
        for role in ('Publisher', 'Commenter', '', 'unknown'):
            def request(path, data=None):
                body = original(path, data)
                return body.replace('>Admin<', f'>{role}<') if path == '/admin/users' else body
            self.client.request = request
            with self.assertRaisesRegex(PublicationNotAttempted, 'rol admin o advertiser'):
                self.adapter.publish('10')
        self.assertEqual(self.client.writes, [])

    def test_selected_role_downgrade_prevents_write_despite_admin_badge(self):
        original = self.client.request
        def request(path, data=None):
            body = original(path, data)
            if path == '/admin/users':
                body = body.replace('<span class="user-role">Admin</span>', '<span class="user-role">Admin</span><form action="/admin/role/3"><select name="role"><option value="commenter" selected>Commenter</option></select></form>')
            return body
        self.client.request = request
        with self.assertRaisesRegex(PublicationNotAttempted, 'rol admin o advertiser'):
            self.adapter.publish('10')
        self.assertEqual(self.client.writes, [])

    def test_no_eligible_accounts_clears_previous_drafts(self):
        original = self.client.request
        self.client.request = lambda path, data=None: original(path, data).replace('>Admin<', '>Publisher<')
        self.assertEqual(self.adapter.refresh(), {'community': 0, 'Events': 0})
        self.assertEqual(self.adapter.posts, {})
        self.assertEqual(self.adapter.drafts('community'), [])

    def test_exact_case(self):
        self.client.category = "Community"
        self.assertEqual(self.adapter.refresh(), {"community": 0, "Events": 0})

    def test_single_toggle_and_confirmation(self):
        self.assertTrue(self.adapter.publish("10"))
        self.assertEqual(self.client.writes, ["/admin/post/10/toggle_publish"])
        with self.assertRaises(RuntimeError):
            self.adapter.publish("10")
        self.assertEqual(len(self.client.writes), 1)

    def test_category_changed_before_publish(self):
        self.client.category = "Community"
        with self.assertRaises(RuntimeError):
            self.adapter.publish("10")
        self.assertEqual(self.client.writes, [])

    def test_no_retry_on_timeout(self):
        self.client.fail = True
        with self.assertRaises(RuntimeError):
            self.adapter.publish("10")
        self.assertEqual(len(self.client.writes), 1)

    def test_expired_session_before_submit_is_identified(self):
        self.client.request = lambda path, data=None: (_ for _ in ()).throw(RuntimeError("HTTP 302"))
        with self.assertRaises(PublicationNotAttempted):
            self.adapter.publish("10")

    def test_missing_csrf_fails_closed(self):
        with self.assertRaises(RuntimeError):
            parse_posts(page().replace('name="csrf_token"', 'name="other"'), "/admin/users/3/posts")

    def test_pagination(self):
        original = self.client.request
        def request(path, data=None):
            if path == "/admin/users/3/posts":
                return page() + '<a href="/admin/users/3/posts?page=2" rel="next">Next</a>'
            if path.endswith("?page=2"):
                return page("Events").replace("/10/", "/11/")
            return original(path, data)
        self.client.request = request
        self.assertEqual(self.adapter.refresh(), {"community": 1, "Events": 1})


if __name__ == "__main__":
    unittest.main()
