import io
import socket
import unittest
from unittest.mock import Mock, patch

from PIL import Image, PngImagePlugin

import bot_image_guard as guard


def picture(fmt='PNG', metadata=False):
    image = Image.new('RGB', (32, 24), (30, 140, 200))
    output = io.BytesIO()
    options = {}
    if metadata:
        info = PngImagePlugin.PngInfo()
        info.add_text('payload', '<?php echo "metadata-marker"; ?>')
        options['pnginfo'] = info
    image.save(output, format=fmt, **options)
    return output.getvalue()


class DecodeTests(unittest.TestCase):
    def test_rebuild_removes_metadata_and_trailing_payload(self):
        raw = picture(metadata=True) + b'<?php echo "appended-marker"; ?>'
        result = guard.sanitize_image(raw, 'image/png')
        self.assertNotIn(b'<?php', result)
        self.assertNotIn(b'metadata-marker', result)
        self.assertNotIn(b'appended-marker', result)
        with Image.open(io.BytesIO(result)) as image:
            self.assertEqual(image.format, 'JPEG')
            self.assertEqual(image.size, (32, 24))
            self.assertFalse(image.getexif())
            self.assertNotIn('icc_profile', image.info)

    def test_allowed_formats_become_single_jpeg(self):
        for fmt, mime in [('JPEG', 'image/jpeg'), ('PNG', 'image/png'), ('WEBP', 'image/webp'), ('GIF', 'image/gif')]:
            with self.subTest(fmt=fmt):
                result = guard.sanitize_image(picture(fmt), mime)
                with Image.open(io.BytesIO(result)) as image:
                    self.assertEqual(image.format, 'JPEG')

    def test_svg_html_wrong_mime_truncation_and_empty_rejected(self):
        for data, mime in [(b'<svg onload="alert(1)"/>', 'image/svg+xml'),
                           (b'<html>not a photo</html>', 'image/jpeg'),
                           (picture(), 'image/jpeg'), (picture()[:45], 'image/png'),
                           (b'', 'image/png'), (b'X' * (guard.MAX_BYTES + 1), 'image/jpeg')]:
            with self.subTest(mime=mime, size=len(data)), self.assertRaises(guard.ImageRejected):
                guard.sanitize_image(data, mime)

    def test_animated_and_pixel_bomb_rejected(self):
        out = io.BytesIO()
        Image.new('RGB', (4, 4), 'red').save(out, format='GIF', save_all=True,
                                           append_images=[Image.new('RGB', (4, 4), 'blue')], duration=100)
        with self.assertRaises(guard.ImageRejected):
            guard.sanitize_image(out.getvalue(), 'image/gif')
        # Minimal valid PNG with a huge declared canvas: rejected before load.
        import struct, zlib
        def chunk(kind, data):
            return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
        bomb = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 5000, 5000, 8, 2, 0, 0, 0)) + chunk(b'IEND', b'')
        with self.assertRaises(guard.ImageRejected):
            guard.sanitize_image(bomb, 'image/png')

    def test_missing_or_timed_out_decoder_fails_closed(self):
        import subprocess
        with patch.object(guard, 'WORKER_PYTHON', Mock(is_file=lambda: False)), self.assertRaises(guard.ImageRejected):
            guard.sanitize_image(picture(), 'image/png')
        with patch.object(guard.subprocess, 'run', side_effect=subprocess.TimeoutExpired('decoder', 20)), self.assertRaises(guard.ImageRejected):
            guard.sanitize_image(picture(), 'image/png')


def address(ip):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 443))]


class DownloadTests(unittest.TestCase):
    def test_private_loopback_metadata_and_mixed_dns_rejected(self):
        for ip in ('127.0.0.1', '10.0.0.1', '169.254.169.254', '::1', 'fc00::1', '224.0.0.1', '0.0.0.0'):
            with patch.object(guard.socket, 'getaddrinfo', return_value=address(ip)), self.assertRaises(guard.ImageRejected):
                guard.public_url('https://images.example/photo.jpg')
        with patch.object(guard.socket, 'getaddrinfo', return_value=address('8.8.8.8') + address('10.0.0.1')), self.assertRaises(guard.ImageRejected):
            guard.public_url('https://images.example/photo.jpg')

    def test_bad_schemes_credentials_ports_and_backslashes_rejected(self):
        for url in ('http://example.com/x', 'file:///tmp/x', 'data:image/png,abc',
                    'https://user:password@example.com/x', 'https://example.com:444/x',
                    'https://example.com/%5cevil', 'https://example.com/x\nX:injected'):
            with self.assertRaises(guard.ImageRejected):
                guard.public_url(url)

    def response(self, body=b'abc', **headers):
        response = Mock(status=200)
        response.getheader.side_effect = lambda key, default=None: {'Content-Type': 'image/png', **headers}.get(key, default)
        stream = io.BytesIO(body)
        response.read.side_effect = stream.read
        return response

    def connection(self, response):
        connection = Mock()
        connection.getresponse.return_value = response
        return connection

    def test_download_pins_public_ip_and_never_sends_credentials(self):
        connection = self.connection(self.response())
        with patch.object(guard.socket, 'getaddrinfo', return_value=address('8.8.8.8')), \
                patch.object(guard, 'PinnedHTTPS', return_value=connection) as transport:
            self.assertEqual(guard.download_image('https://images.example/photo.png'), (b'abc', 'image/png'))
        transport.assert_called_once_with('images.example', '8.8.8.8')
        headers = connection.request.call_args.kwargs['headers']
        self.assertNotIn('Authorization', headers)
        self.assertNotIn('Cookie', headers)
        connection.close.assert_called_once()

    def test_transport_reset_retries_only_the_validated_public_address(self):
        connection = Mock()
        connection.request.side_effect = ConnectionResetError()
        with patch.object(guard.socket, 'getaddrinfo', return_value=address('8.8.8.8')), \
                patch.object(guard, 'PinnedHTTPS', return_value=connection), \
                patch.object(guard, '_curl_pinned_image', return_value=self.response()) as fallback:
            self.assertEqual(guard.download_image('https://images.example/photo.png'), (b'abc', 'image/png'))
        fallback.assert_called_once_with('https://images.example/photo.png', 'images.example', '8.8.8.8')
        connection.close.assert_called_once()

    def test_redirect_to_private_ip_never_connects(self):
        response = Mock(status=302)
        response.getheader.return_value = 'https://internal.example/photo'
        connection = self.connection(response)
        with patch.object(guard.socket, 'getaddrinfo', side_effect=[address('8.8.8.8'), address('10.0.0.1')]), \
                patch.object(guard, 'PinnedHTTPS', return_value=connection) as transport, self.assertRaises(guard.ImageRejected):
            guard.download_image('https://images.example/photo.png')
        transport.assert_called_once()

    def test_redirect_loop_is_bounded(self):
        response = Mock(status=302)
        response.getheader.return_value = '/loop'
        with patch.object(guard.socket, 'getaddrinfo', return_value=address('8.8.8.8')), \
                patch.object(guard, 'PinnedHTTPS', return_value=self.connection(response)) as transport, self.assertRaises(guard.ImageRejected):
            guard.download_image('https://images.example/photo.png')
        self.assertEqual(transport.call_count, 4)

    def test_size_limits_truncation_mime_and_encoding(self):
        cases = [self.response(**{'Content-Length': str(guard.MAX_BYTES + 1)}),
                 self.response(b'a' * (guard.MAX_BYTES + 1)),
                 self.response(**{'Content-Length': '100'}),
                 self.response(**{'Content-Type': 'image/svg+xml'}),
                 self.response(**{'Content-Encoding': 'gzip'})]
        for response in cases:
            with patch.object(guard.socket, 'getaddrinfo', return_value=address('8.8.8.8')), \
                    patch.object(guard, 'PinnedHTTPS', return_value=self.connection(response)), self.assertRaises(guard.ImageRejected):
                guard.download_image('https://images.example/photo.png')


class UploadTests(unittest.TestCase):
    def test_only_rebuilt_bytes_and_generated_filename_are_uploaded(self):
        session = Mock()
        session.hooks = {'response': []}
        session.post.return_value = Mock(status_code=201, json=lambda: {'data': {'url': '/static/media/abc.webp'}})
        clean = guard.sanitize_image(picture(metadata=True), 'image/png')
        result = guard.upload_image(session, 'https://example.com', clean + b'<?php trailing ?>')
        self.assertEqual(result, '/static/media/abc.webp')
        args = session.post.call_args
        self.assertEqual(args.args[0], 'https://example.com/api/v1/media/images')
        filename, body, mime = args.kwargs['files']['image']
        self.assertRegex(filename, r'^[a-f0-9]{64}\.jpg$')
        self.assertEqual(mime, 'image/jpeg')
        self.assertNotIn(b'<?php', body)
        self.assertFalse(args.kwargs['allow_redirects'])
        session.post.assert_called_once()

    def test_upload_failure_redirect_or_untrusted_return_path_never_falls_back(self):
        clean = picture('JPEG')
        for code, path in ((429, '/static/x.webp'), (302, '/static/x.webp'), (500, '/static/x.webp'),
                           (201, 'https://evil.example/a.jpg'), (201, '/static/../shell.php'),
                           (201, '/static/a.svg'), (201, '/static/a.jpg?x=1')):
            session = Mock()
            session.hooks = {'response': []}
            session.post.return_value = Mock(status_code=code, json=lambda: {'data': {'url': path}})
            with self.assertRaises(guard.ImageRejected):
                guard.upload_image(session, 'https://example.com', clean)
            session.post.assert_called_once()

    def test_embedded_images_and_active_html_cannot_bypass_photo_validation(self):
        for html in ('<img src="https://evil/image">', '<svg/>', '<p onmouseover="x()">X</p>',
                     '<script>x()</script>', '<a href="javascript:alert(1)">x</a>', '<iframe src="x"></iframe>',
                     '<p style="background:url(x)">X</p>'):
            with self.assertRaises(guard.ImageRejected):
                guard.validate_article_html(html)
        guard.validate_article_html('<h2>News</h2><p>Hello <strong>world</strong>. <a href="https://example.com/news">Source</a></p>')
