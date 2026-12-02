import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import reviewed_adapter as reviewed
from test_site_adapter import page


class ReviewedDispatchTests(unittest.TestCase):
    def test_verified_form_publishes_once_and_checks_remote_result(self):
        client = Mock()
        client.roles.return_value = {'/admin/users/3/posts': 'admin'}
        client.session.get.return_value = SimpleNamespace(status_code=200, text=page())
        client.session.post.return_value = SimpleNamespace(status_code=302)
        adapter = reviewed.SiteAdapter(client, categories=['community'])
        adapter.current = Mock(side_effect=[reviewed.Post('10', 'community', True, 'A story'),
                                           reviewed.Post('10', 'community', True, 'A story'),
                                           reviewed.Post('10', 'community', False, 'A story')])
        with tempfile.TemporaryDirectory() as root, patch.object(reviewed, 'PRIVATE', Path(root)), \
                patch.object(reviewed.editorial, 'approved', return_value={'author': 3}):
            self.assertTrue(adapter.publish('10'))
        client.session.post.assert_called_once_with(reviewed.BASE + '/admin/post/10/toggle_publish',
            data={'csrf_token': 'test-token'}, timeout=(10, 40), allow_redirects=False)

    def test_already_published_article_is_never_toggled(self):
        client = Mock()
        client.roles.return_value = {'/admin/users/3/posts': 'admin'}
        adapter = reviewed.SiteAdapter(client, categories=['community'])
        adapter.current = Mock(return_value=reviewed.Post('10', 'community', False, 'A story'))
        with tempfile.TemporaryDirectory() as root, patch.object(reviewed, 'PRIVATE', Path(root)), \
                patch.object(reviewed.editorial, 'approved', return_value={'author': 3}):
            self.assertTrue(adapter.publish('10'))
        client.session.post.assert_not_called()

    def test_changed_form_does_not_publish(self):
        client = Mock()
        client.roles.return_value = {'/admin/users/3/posts': 'admin'}
        client.session.get.return_value = SimpleNamespace(status_code=200, text=page(published=True))
        adapter = reviewed.SiteAdapter(client, categories=['community'])
        adapter.current = Mock(return_value=reviewed.Post('10', 'community', True, 'A story'))
        with tempfile.TemporaryDirectory() as root, patch.object(reviewed, 'PRIVATE', Path(root)), \
                patch.object(reviewed.editorial, 'approved', return_value={'author': 3}):
            with self.assertRaises(RuntimeError):
                adapter.publish('10')
        client.session.post.assert_not_called()
