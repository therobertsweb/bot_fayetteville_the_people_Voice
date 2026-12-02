import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from AUDITORIA import editorial
from reviewed_adapter import SiteAdapter


class ReviewedQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.patch = patch.object(editorial, 'DATABASE', Path(self.temp.name) / 'ledger.sqlite3')
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.post = dict(id=77, author={'id': 4}, url='new-original-story', title='English headline',
                         content='<p>An original English article.</p>', photo_link='/static/images/owned.webp',
                         categories='news', published=False)

    def record(self):
        editorial.register_image(self.post['photo_link'], b'owned-image')
        payload = {k: v for k, v in self.post.items() if k not in ('id','author','published')}
        response = Mock(status_code=201)
        response.request = Mock(method='POST', url=editorial.SITE+'/api/v1/posts', body=json.dumps(payload).encode())
        response.json.return_value = {'data': self.post.copy()}
        editorial.record_draft(response)

    def test_unregistered_old_articles_remain_blocked(self):
        self.assertIsNone(editorial.approved(77))
        with self.assertRaises(RuntimeError): editorial.validate(self.post)

    def test_new_draft_records_owned_artwork_and_detects_later_changes(self):
        self.record()
        self.assertEqual(editorial.validate(self.post)['id'], 77)
        for field, replacement in [('content','Changed'),('photo_link','https://other.test/image'),('title','Changed')]:
            changed = {**self.post, field: replacement}
            with self.assertRaises(RuntimeError): editorial.validate(changed)

    def test_wrong_author_is_rejected(self):
        self.record()
        with self.assertRaises(RuntimeError): editorial.validate({**self.post, 'author': {'id': 5}})

    def test_dispatcher_uses_idempotent_publish_and_shared_review(self):
        self.record()
        client = Mock()
        client.roles.return_value = {'/admin/users/4/posts': 'advertiser'}
        def api(method, path, **kwargs):
            self.assertEqual(method, 'GET')
            return {'data': [self.post.copy()]}
        client.api.side_effect = api
        client.session.get.return_value = Mock(status_code=200, text='''
            <div class="manager-post-list"><article class="manager-post-card">
            <div class="manager-post-topline"><span>news</span></div><h3>English headline</h3>
            <form action="/admin/post/77/toggle_publish"><input name="csrf_token" value="test-token">
            <button>Publish</button></form></article></div>''')
        def publish_form(url, **kwargs):
            self.assertEqual(url, editorial.SITE + '/admin/post/77/toggle_publish')
            self.assertEqual(kwargs['data'], {'csrf_token': 'test-token'})
            self.post['published'] = True
            return Mock(status_code=303)
        client.session.post.side_effect = publish_form
        adapter = SiteAdapter(client)
        self.assertEqual(adapter.refresh(), {'news': 1})
        with patch('reviewed_adapter.PRIVATE', Path(self.temp.name)):
            self.assertTrue(adapter.publish('77'))
            self.assertTrue(adapter.publish('77'))
        client.session.post.assert_called_once()

    def test_disallowed_roles_are_not_queued(self):
        self.record()
        client = Mock()
        client.roles.return_value = {'/admin/users/4/posts': 'commenter'}
        adapter = SiteAdapter(client)
        self.assertEqual(adapter.refresh(), {})
        client.api.assert_not_called()

    def test_changed_image_does_not_block_valid_drafts_and_can_recover(self):
        self.record()
        self.post = {**self.post, 'id': 78, 'url': 'another-original-story'}
        self.record()
        client = Mock()
        client.roles.return_value = {'/admin/users/4/posts': 'advertiser'}
        changed = {**self.post, 'id': 77, 'url': 'new-original-story',
                   'photo_link': '/static/images/changed.webp'}
        client.api.side_effect = [{'data': [changed]}, {'data': [self.post.copy()]}]
        progress = Mock()
        adapter = SiteAdapter(client, progress=progress)
        self.assertEqual(adapter.refresh(), {'news': 1})
        self.assertEqual([p.id for p in adapter.drafts('news')], ['78'])
        progress.assert_any_call('Borrador 77 omitido: Article changed or has no original-content review record')
        client.session.post.assert_not_called()
        # The ledger remains intact; restoring the reviewed image requeues it.
        restored = {**changed, 'photo_link': self.post['photo_link']}
        client.api.side_effect = [{'data': [restored]}, {'data': [self.post.copy()]}]
        self.assertEqual(adapter.refresh(), {'news': 2})

    def test_changed_draft_after_refresh_is_skipped_before_reservation(self):
        from scheduler import Scheduler
        self.record()
        client = Mock()
        client.roles.return_value = {'/admin/users/4/posts': 'admin'}
        client.api.side_effect = [{'data': [self.post.copy()]},
                                 {'data': [{**self.post, 'photo_link': '/changed.webp'}]}]
        adapter = SiteAdapter(client)
        self.assertEqual(adapter.refresh(), {'news': 1})
        scheduler = Scheduler(':memory:', categories=adapter.categories)
        self.addCleanup(scheduler.close)
        self.assertEqual(scheduler.cycle(adapter), [])
        self.assertEqual(scheduler.db.execute('SELECT COUNT(*) FROM attempts').fetchone()[0], 0)
        client.session.post.assert_not_called()

    def test_access_failure_is_not_treated_as_an_invalid_draft(self):
        from reviewed_adapter import AdminAccessError
        self.record()
        client = Mock()
        client.roles.return_value = {'/admin/users/4/posts': 'admin'}
        client.api.side_effect = AdminAccessError('service unavailable')
        with self.assertRaises(AdminAccessError):
            SiteAdapter(client).refresh()


if __name__ == '__main__': unittest.main()
