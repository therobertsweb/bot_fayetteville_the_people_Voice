import hashlib
from io import BytesIO
import unittest
from PIL import Image
from ELECCIONES.artwork import banner


class ArtworkTests(unittest.TestCase):
    def article(self, key, title):
        return {'key': key, 'source_date': '2026-10-11', 'payload': {'title': title}}

    def test_each_article_has_unique_artwork_even_with_same_headline(self):
        first = self.article('news:one', 'Arkansas voters prepare for the election')
        second = self.article('news:two', first['payload']['title'])
        self.assertNotEqual(hashlib.sha256(banner('noticias', first)).digest(),
                            hashlib.sha256(banner('noticias', second)).digest())

    def test_retries_reuse_the_same_image(self):
        article = self.article('news:one', 'Arkansas voters prepare for the election')
        self.assertEqual(banner('noticias', article), banner('noticias', article))
        with Image.open(BytesIO(banner('noticias', article))) as image:
            self.assertEqual(image.size, (1200, 630))
            self.assertEqual(image.format, 'PNG')

    def test_legacy_drafts_can_still_be_verified(self):
        self.assertEqual(banner('noticias'), banner('noticias'))
        self.assertNotEqual(banner('noticias'), banner('noticias', self.article('new', 'New election story')))
