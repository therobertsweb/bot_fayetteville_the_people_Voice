import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import bot
import publisher
from test_bot import fixture


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.connection = bot.db(Path(self.temp.name) / 'bot.sqlite3')
        self.addCleanup(self.connection.close)
        self.article = fixture()
        self.article.update(status='missing', uncertainties=[])
        self.draft_id = bot.save_articles(self.connection, [self.article], 'test')[0]
        self.config = json.loads((bot.ROOT / 'config.json').read_text())
        self.image = Path(self.temp.name) / 'image.png'
        self.image.write_bytes(b'\x89PNG\r\n\x1a\nfixture')
        self.client = Mock()
        self.client.request.return_value = (publisher.BASE, None)
        self.client.editor.return_value = Mock(csrf='synthetic-token')
        self.client.verify.return_value = True
        self.client.find_post_id.return_value = 123

    def test_direct_publishing_disabled(self):
        with self.assertRaisesRegex(publisher.SiteError, 'deshabilitada'):
            publisher.publish(self.connection, self.draft_id, self.config, client=self.client)
        self.client.login.assert_not_called()
        self.client.request.assert_not_called()

    def test_scoped_csrf(self):
        form = publisher.Form(editor=True)
        form.feed('<form class="post-editor-form"><input name="csrf_token" value="editor"></form>'
                  '<form action="/newsletter/subscribe"><input name="csrf_token" value="other"></form>')
        self.assertEqual(form.csrf, 'editor')

    def test_escape_and_no_draft_banner_in_published_html(self):
        self.article['paragraphs'][0]['text'] = '<script>test</script>'
        fields = publisher.article_fields(self.article, 'test', bot.now())
        self.assertNotIn('<script>', fields['ckeditor'])
        self.assertNotIn('BORRADOR', fields['ckeditor'])
        self.assertIn('Source 1', fields['ckeditor'])

    def test_reject_cross_origin_redirect(self):
        with self.assertRaises(publisher.SiteError):
            publisher.SameOriginRedirect().redirect_request(None, None, 302, '', {}, 'https://other.example/')

    def test_reject_non_image(self):
        self.image.write_text('<html>not an image</html>')
        with self.assertRaises(publisher.SiteError):
            publisher.image_file(self.image)

    def test_post_id_is_scoped_to_correct_row(self):
        client = publisher.SiteClient()
        client.request = Mock(return_value=('', '<table><tr><a href="/blog/other">Other</a>'
            '<a href="/post/update/11">Edit</a></tr><tr><a href="/blog/target">Target</a>'
            '<a href="/post/update/22">Edit</a></tr></table>'))
        self.assertEqual(client.find_post_id('target'), 22)


if __name__ == '__main__':
    unittest.main()
