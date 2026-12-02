from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from PIL import Image
import source_photo


class SourcePhotoTests(unittest.TestCase):
    def test_metadata_image_precedes_body_images_and_resolves_relative_urls(self):
        soup = BeautifulSoup('<meta property="og:image" content="/photo.jpg"><article><img src="/logo.png"></article>', "html.parser")
        self.assertEqual(source_photo.image_url(soup, "https://example.org/story"), "https://example.org/photo.jpg")

    def test_rejects_non_https_and_credentials_in_image_urls(self):
        for url in ("http://example.org/photo.jpg", "https://user:password@example.org/photo.jpg", "data:image/png;base64,test"):
            self.assertIsNone(source_photo.public_image_url(url, "https://example.org/story"))

    def test_download_preserves_original_photo_bytes_and_mime(self):
        buffer = BytesIO()
        Image.new("RGB", (640, 360), (10, 90, 160)).save(buffer, "JPEG")
        original = buffer.getvalue()
        response = Mock(headers={"Content-Type": "image/jpeg"})
        response.iter_content.return_value = [original]
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        session = Mock(headers={})
        session.get.return_value = response
        draft = {"sources": [{"url": "https://example.org/story", "image_url": "https://images.example.org/photo.jpg", "publisher": "Publisher"}]}
        with tempfile.TemporaryDirectory() as directory, patch.object(source_photo.requests, "Session") as factory:
            factory.return_value.__enter__.return_value = session
            photo = source_photo.download_source_photo(draft, Path(directory) / "photo")
            self.assertEqual(Path(photo["path"]).read_bytes(), original)
            self.assertEqual(photo["mime"], "image/jpeg")
            self.assertEqual(photo["source_url"], draft["sources"][0]["url"])

    def test_missing_photo_has_no_generated_fallback(self):
        page = Mock(text="<article><p>No photo</p></article>", url="https://example.org/story")
        session = Mock(headers={})
        session.get.return_value = page
        with patch.object(source_photo.requests, "Session") as factory:
            factory.return_value.__enter__.return_value = session
            with self.assertRaisesRegex(ValueError, "no tiene foto"):
                source_photo.download_source_photo({"sources": [{"url": page.url}]}, Path("/tmp/unused-photo"))

    def test_oversized_download_is_rejected(self):
        response = Mock(headers={"Content-Type": "image/png"})
        response.iter_content.return_value = [b"12345", b"67890"]
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        session = Mock(headers={})
        session.get.return_value = response
        with patch.object(source_photo.requests, "Session") as factory, patch.object(source_photo, "MAX_BYTES", 8):
            factory.return_value.__enter__.return_value = session
            with self.assertRaisesRegex(ValueError, "supera"):
                source_photo.download_source_photo({"sources": [{"url": "https://example.org/story", "image_url": "https://example.org/photo.png"}]}, Path("/tmp/unused-photo"))
