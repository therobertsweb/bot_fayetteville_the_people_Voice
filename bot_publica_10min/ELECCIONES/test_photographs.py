import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ELECCIONES.photographs import Photograph, PhotoLibrary, PhotoUnavailable, candidate, credit, topic
from ELECCIONES.publishing import Client
from ELECCIONES.accounts import Account


def page(title='File:Little Rock City Hall, Arkansas.jpg', license='CC BY-SA 4.0', width=3600):
    values = dict(ImageDescription='Little Rock City Hall, Arkansas', Artist='<b>A Photographer</b>',
                  LicenseShortName=license, LicenseUrl='https://creativecommons.org/licenses/by-sa/4.0', DateTimeOriginal='2022-10-09')
    return {'pageid': 7, 'title': title, 'imageinfo': [{'width': width, 'height': 2400,
        'thumburl': 'https://thumb.wikimedia.org/wikipedia/commons/test.jpg',
        'url': 'https://upload.wikimedia.org/wikipedia/commons/test.jpg',
        'descriptionurl': 'https://commons.wikimedia.org/wiki/File:Little_Rock_City_Hall.jpg',
        'extmetadata': {k: {'value': v} for k, v in values.items()}}]}


class PhotoTests(unittest.TestCase):
    def article(self, key='first'):
        return {'key': key, 'desk': 'noticias', 'payload': {'title': 'Little Rock City Board election', 'content': '<p>Original reporting.</p>'}}

    def test_selects_the_institution_named_in_the_article(self):
        self.assertEqual(topic(self.article())[0], 'city')
        self.assertEqual(topic({**self.article(), 'payload': {'title': 'Arkansas Senate District 16 race'}})[0], 'state')

    def test_rejects_maps_small_photos_wrong_city_and_unknown_rights(self):
        for value in (page('File:Little Rock City Hall map.png'), page(width=400), page(license='All rights reserved'),
                      page('File:North Little Rock City Hall.jpg')):
            self.assertIsNone(candidate(value, ('little rock city hall',), 'Little Rock City Hall'))
        self.assertIsNotNone(candidate(page(), ('little rock city hall',), 'Little Rock City Hall'))

    def test_unknown_thumbnail_hosts_are_not_downloaded(self):
        value = page()
        value['imageinfo'][0]['thumburl'] = 'https://example.test/untrusted.jpg'
        self.assertIsNone(candidate(value, ('little rock city hall',), 'Little Rock City Hall'))

    def test_undated_and_unrelated_space_voting_images_are_rejected(self):
        value = page()
        value['imageinfo'][0]['extmetadata']['DateTimeOriginal']['value'] = ''
        self.assertIsNone(candidate(value, ('little rock city hall',), 'Little Rock City Hall'))
        value = page('File:Astronaut voting in Arkansas.jpg')
        self.assertIsNone(candidate(value, ('voting',), 'Voting in Arkansas'))

    def test_no_duplicate_photograph_and_retries_keep_the_same_assignment(self):
        metadata = candidate(page(), ('little rock city hall',), 'Little Rock City Hall')
        with tempfile.TemporaryDirectory() as root:
            library = PhotoLibrary(root)
            with patch.object(library, 'candidates', return_value=[metadata]), patch.object(library, 'download', return_value=b'photo-bytes') as download:
                first = library.choose(self.article())
                self.assertEqual(library.choose(self.article()).content, first.content)
                download.assert_called_once()
                with self.assertRaises(PhotoUnavailable):
                    library.choose(self.article('second'))

    def test_credit_is_english_and_escapes_metadata(self):
        metadata = candidate(page(), ('little rock city hall',), 'Little Rock City Hall')
        metadata['author'] = '<script>alert(1)</script>'
        result = credit(metadata)
        self.assertIn('archive photograph, 2022-10-09', result)
        self.assertIn('CC BY-SA 4.0', result)
        self.assertNotIn('<script>', result)

    def test_upload_uses_the_actual_photo_bytes_and_preserves_credit(self):
        content = b'actual-photograph-bytes'
        metadata = {'origin': 'article', 'article_url': 'https://source.example/story', 'url': 'https://source.example/hero.jpg'}
        with tempfile.TemporaryDirectory() as root:
            client = Client(Account('author@example.test', 'private'), root)
            client.user_id = 18
            article = self.article()
            article['source_urls'] = ['https://source.example/story']
            with patch('news_images.source_article_image', return_value='news-image:' + 'a' * 64), \
                 patch('news_images.cached_image', return_value=(content, metadata)), \
                 patch.object(client, 'request', return_value={'data': {'url': '/static/photo.jpg'}}) as request, \
                 patch('AUDITORIA.editorial.register_image'):
                client.prepare(article)
            self.assertEqual(request.call_args.kwargs['files']['image'][1], content)
            self.assertEqual(article['image_origin'], 'source-article-photograph')
            self.assertIn('original source article', article['payload']['content'])
            self.assertEqual(article['payload']['photo_link'], '/static/photo.jpg')
            client.close()
