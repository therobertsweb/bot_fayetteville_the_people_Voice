import unittest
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
            return '<div class="user-list"><a href="/admin/users/3/posts">Posts</a></div>'
        return page(self.category, self.published)


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.adapter = SiteAdapter(self.client)
        self.adapter.refresh()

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
