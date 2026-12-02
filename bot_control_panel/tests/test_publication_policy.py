import unittest
from unittest.mock import Mock

from bs4 import BeautifulSoup

from publication_policy import ALLOWED_ROLES, merge_roles, user_roles
from publication_stats import draft_inventory


def card(identifier, role):
    label = '' if role is None else f'<span class="user-role">{role}</span>'
    return f'<div class="user-card"><div>{label}</div><a href="/admin/users/{identifier}/posts">Posts</a></div>'


class PolicyTests(unittest.TestCase):
    def test_current_role_overrides_legacy_publisher_or_commenter_badge(self):
        for badge in ('Publisher', 'Commenter', 'Admin'):
            for current in ('advertiser', 'admin', 'commenter', 'editor'):
                selector = f'<form action="/admin/role/1"><select name="role"><option value="commenter">Commenter</option><option value="{current}" selected>{current}</option></select></form>'
                page = '<div class="user-list">' + card(1, badge).replace('</div>', selector + '</div>', 1) + '</div>'
                self.assertEqual(user_roles(page), {'/admin/users/1/posts': current})

    def test_ambiguous_or_wrong_account_selector_never_falls_back_to_badge(self):
        for action, options in (
                ('/admin/role/1', '<option value="admin">Admin</option>'),
                ('/admin/role/1', '<option value="admin" selected>Admin</option><option value="advertiser" selected>Advertiser</option>'),
                ('/admin/role/2', '<option value="admin" selected>Admin</option>')):
            selector = f'<form action="{action}"><select name="role">{options}</select></form>'
            page = '<div class="user-list">' + card(1, 'Admin').replace('</div>', selector + '</div>', 1) + '</div>'
            self.assertEqual(user_roles(page), {'/admin/users/1/posts': None})

    def test_only_explicit_admin_and_advertiser_roles_are_eligible(self):
        roles = ['Admin', ' Advertiser ', 'Publisher', 'Commenter', None, 'unknown', 'superadmin']
        page = '<div class="user-list">' + ''.join(card(i, role) for i, role in enumerate(roles)) + '</div>'
        found = user_roles(page)
        self.assertEqual({path for path, role in found.items() if role in ALLOWED_ROLES},
                         {'/admin/users/0/posts', '/admin/users/1/posts'})

    def test_missing_list_and_unrecognized_cards_fail_closed(self):
        for page in ('<input name="password">', '<div class="user-list"><a href="/admin/users/1/posts">Posts</a></div>'):
            with self.assertRaises(ValueError):
                user_roles(page)

    def test_conflicting_roles_on_same_or_later_page_are_rejected(self):
        with self.assertRaises(ValueError):
            user_roles('<div class="user-list">' + card(1, 'Admin') + card(1, 'Publisher') + '</div>')
        with self.assertRaises(ValueError):
            merge_roles({'/admin/users/1/posts': 'admin'}, {'/admin/users/1/posts': 'publisher'})

    def test_draft_count_never_reads_excluded_accounts(self):
        pages = {
            '/admin/users': '<div class="user-list">' + card(1, 'Publisher') + card(2, None) + '</div><a rel="next" href="/admin/users?page=2">Next</a>',
            '/admin/users?page=2': '<div class="user-list">' + card(3, 'Admin') + card(4, 'Advertiser') + '</div>',
        }
        for identifier in (3, 4):
            pages[f'/admin/users/{identifier}/posts'] = f'<div class="manager-post-list"><article class="manager-post-card"><form action="/admin/post/{identifier}/toggle_publish"><button>Publish</button></form></article></div>'
        client = Mock()
        client.page.side_effect = lambda method, path: BeautifulSoup(pages[path], 'html.parser')
        self.assertEqual(draft_inventory(client), 2)
        self.assertEqual([call.args[1] for call in client.page.call_args_list], list(pages))

    def test_no_eligible_accounts_means_empty_queue(self):
        client = Mock()
        client.page.return_value = BeautifulSoup('<div class="user-list">' + card(1, 'Publisher') + '</div>', 'html.parser')
        self.assertEqual(draft_inventory(client), 0)
        client.page.assert_called_once_with('GET', '/admin/users')

    def test_count_uses_current_selected_role_not_legacy_badge(self):
        listing = '<div class="user-list">' + ''.join(
            card(i, badge).replace('</div>', f'<form action="/admin/role/{i}"><select name="role"><option value="{role}" selected>{role}</option></select></form></div>', 1)
            for i, badge, role in ((1, 'Commenter', 'advertiser'), (2, 'Admin', 'commenter'))
        ) + '</div>'
        pages = {
            '/admin/users': listing,
            '/admin/users/1/posts': '<div class="manager-post-list"><article class="manager-post-card"><form action="/admin/post/100/toggle_publish"><button>Publish</button></form></article></div>',
        }
        client = Mock()
        client.page.side_effect = lambda method, path: BeautifulSoup(pages[path], 'html.parser')
        self.assertEqual(draft_inventory(client), 1)
        self.assertEqual(client.page.call_count, 2)
