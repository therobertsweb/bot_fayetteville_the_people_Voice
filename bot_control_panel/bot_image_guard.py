"""Descarga limitada, reconstrucción y subida de imágenes de publishers.

Nunca enviar el enlace externo original como photo_link. El servidor recibe
solo el JPEG producido por image_worker.py, usando su API de medios.
"""
import hashlib
import io
import sys
import http.client
from html.parser import HTMLParser
import ipaddress
import re
import socket
import ssl
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / 'bot_publica_10min'))
WORKER_PYTHON = ROOT.parent / '.venv/bin/python'
MAX_BYTES = 5 * 1024 * 1024
MIME_TYPES = {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}


class ImageRejected(ValueError):
    pass


class SourcePhoto(bytes):
    def __new__(cls, data, provenance):
        photo = super().__new__(cls, data)
        photo.provenance = provenance
        return photo


class ImageRateLimited(ImageRejected):
    def __init__(self, retry_after):
        self.retry_after = int(retry_after) if str(retry_after).isdigit() else 60
        super().__init__(f'El sitio requiere esperar {self.retry_after} segundos antes de subir más imágenes')


def validate_article_html(content):
    """Impedir imágenes y contenido activo alternativo dentro del artículo."""
    class EditorialHTML(HTMLParser):
        def handle_starttag(self, tag, attrs):
            allowed = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li',
                       'strong', 'em', 'b', 'i', 'u', 'blockquote', 'a', 'br', 'hr',
                       'table', 'thead', 'tbody', 'tr', 'th', 'td', 'caption', 'sup', 'sub'}
            if tag not in allowed:
                raise ImageRejected('El artículo contiene HTML o imágenes incrustadas no admitidos')
            for name, value in attrs:
                if tag != 'a' or name not in ('href', 'title'):
                    raise ImageRejected('El artículo contiene atributos HTML no admitidos')
                if name == 'href':
                    value = value or ''
                    if (any(ord(c) < 33 or ord(c) == 127 for c in value)
                            or urlsplit(value).scheme not in ('https', 'http')):
                        raise ImageRejected('El artículo contiene un enlace no admitido')

        handle_startendtag = handle_starttag

    parser = EditorialHTML(convert_charrefs=True)
    parser.feed(content)
    parser.close()


def public_url(url):
    if not isinstance(url, str) or len(url) > 2048:
        raise ImageRejected('URL de imagen inválida')
    if any(ord(c) < 33 or ord(c) == 127 for c in url) or '\\' in unquote(url):
        raise ImageRejected('URL de imagen inválida')
    try:
        parts = urlsplit(url)
        if (parts.scheme != 'https' or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.port not in (None, 443) or parts.fragment):
            raise ValueError()
        host = parts.hostname.encode('idna').decode('ascii')
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ips = {item[4][0] for item in addresses}
        if not ips:
            raise ValueError()
        for value in ips:
            ip = ipaddress.ip_address(value)
            if not ip.is_global or ip.is_multicast or ip.is_reserved:
                raise ValueError()
        authority = '[' + host + ']' if ':' in host else host
        normalized = urlunsplit(('https', authority, quote(parts.path or '/', safe='/%:@!$&\'()*+,;=-._~'),
                                 quote(parts.query, safe='%=&?/:@!$\'()*+,;~-._'), ''))
        return normalized, host, sorted(ips)[0]
    except (ValueError, UnicodeError, OSError):
        raise ImageRejected('Solo se admiten imágenes HTTPS de direcciones públicas') from None


class PinnedHTTPS(http.client.HTTPSConnection):
    """Conectar a la IP ya validada conservando SNI y validación TLS del host."""
    def __init__(self, host, ip):
        super().__init__(host, timeout=10, context=ssl.create_default_context())
        self.ip = ip

    def connect(self):
        sock = socket.create_connection((self.ip, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def download_image(url):
    deadline = time.monotonic() + 60
    for hop in range(4):
        normalized, host, ip = public_url(url)
        parts = urlsplit(normalized)
        connection = PinnedHTTPS(host, ip)
        try:
            target = parts.path + ('?' + parts.query if parts.query else '')
            try:
                connection.request('GET', target, headers={
                    'User-Agent': 'FTPVImageGuard/1.0', 'Accept': ', '.join(sorted(MIME_TYPES)),
                    'Accept-Encoding': 'identity',
                })
                response = connection.getresponse()
            except (OSError, http.client.HTTPException):
                response = _curl_pinned_image(normalized, host, ip)
            if time.monotonic() > deadline:
                raise ImageRejected('Tiempo máximo de descarga agotado')
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader('Location')
                if not location:
                    raise ImageRejected('Redirección de imagen inválida')
                url = urljoin(normalized, location)
                continue
            if response.status != 200:
                raise ImageRejected(f'La imagen respondió HTTP {response.status}')
            mime = response.getheader('Content-Type', '').split(';', 1)[0].strip().lower()
            if mime not in MIME_TYPES:
                raise ImageRejected('Tipo de imagen no admitido')
            if response.getheader('Content-Encoding', 'identity').lower() != 'identity':
                raise ImageRejected('Descarga comprimida no admitida')
            length = response.getheader('Content-Length')
            if length is not None and (not length.isdigit() or int(length) > MAX_BYTES):
                raise ImageRejected('Imagen demasiado grande o longitud inválida')
            chunks, size = [], 0
            while True:
                if time.monotonic() > deadline:
                    raise ImageRejected('Tiempo máximo de descarga agotado')
                chunk = response.read(min(64 * 1024, MAX_BYTES + 1 - size))
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ImageRejected('La imagen supera 5 MiB')
                chunks.append(chunk)
            if not size or (length is not None and size != int(length)):
                raise ImageRejected('Imagen vacía o incompleta')
            return b''.join(chunks), mime
        except (OSError, http.client.HTTPException):
            raise ImageRejected('No se pudo descargar la imagen de forma segura') from None
        finally:
            connection.close()
    raise ImageRejected('Demasiadas redirecciones de imagen')


def _curl_pinned_image(url, host, ip):
    """Retry a transport failure with curl while keeping the validated DNS pin."""
    with tempfile.TemporaryDirectory(prefix='ftpv-image-fetch-') as directory:
        header_path = Path(directory) / 'headers'
        body_path = Path(directory) / 'body'
        address = '[' + ip + ']' if ':' in ip else ip
        command = ['curl', '--silent', '--show-error', '--noproxy', '*',
                   '--proto', '=https', '--resolve', f'{host}:443:{address}',
                   '--max-time', '20', '--max-filesize', str(MAX_BYTES),
                   '--max-redirs', '0', '--header', 'User-Agent: FTPVImageGuard/1.0',
                   '--header', 'Accept-Encoding: identity',
                   '--header', 'Accept: ' + ', '.join(sorted(MIME_TYPES)),
                   '--dump-header', str(header_path), '--output', str(body_path),
                   '--write-out', '%{http_code}', url]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=25)
        except (OSError, subprocess.TimeoutExpired):
            raise ImageRejected('No se pudo descargar la imagen de forma segura') from None
        if result.returncode or not result.stdout.strip().isdigit():
            raise ImageRejected('No se pudo descargar la imagen de forma segura')
        headers = {}
        for line in header_path.read_text(errors='replace').splitlines():
            if line.startswith('HTTP/'):
                headers = {}
            elif ':' in line:
                name, value = line.split(':', 1)
                headers[name.lower()] = value.strip()
        if body_path.stat().st_size > MAX_BYTES:
            raise ImageRejected('La imagen supera 5 MiB')
        body = io.BytesIO(body_path.read_bytes())
        class Response:
            status = int(result.stdout.strip())
            def getheader(self, name, default=None):
                return headers.get(name.lower(), default)
            def read(self, size=-1):
                return body.read(size)
        return Response()


def sanitize_image(data, mime):
    if mime not in MIME_TYPES or not data or len(data) > MAX_BYTES:
        raise ImageRejected('Tipo o tamaño de imagen no admitido')
    if not WORKER_PYTHON.is_file():
        raise ImageRejected('Falta instalar el validador de imágenes; publicación bloqueada')
    try:
        with tempfile.TemporaryDirectory(prefix='ftpv-image-') as directory:
            result = subprocess.run(
                [str(WORKER_PYTHON), '-I', str(ROOT / 'image_worker.py'), mime], input=data,
                capture_output=True, timeout=60, cwd=directory,
                env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'},
            )
    except (OSError, subprocess.TimeoutExpired):
        raise ImageRejected('El validador de imágenes no pudo completar la revisión') from None
    if (result.returncode or len(result.stdout) > MAX_BYTES
            or not result.stdout.startswith(b'\xff\xd8\xff') or not result.stdout.endswith(b'\xff\xd9')):
        raise ImageRejected('Imagen dañada, formato falso, animación o resolución no admitida')
    return result.stdout


def prepare_image(url):
    data, mime = download_image(url)
    return SourcePhoto(sanitize_image(data, mime), dict(origin='article', url=url))


def validate_image_candidates(candidates, source_url):
    seen = set()
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        url = urljoin(source_url, candidate.strip())
        if url in seen or any(word in url.lower() for word in ('logo', 'avatar', 'favicon', 'icon')):
            continue
        seen.add(url)
        try:
            prepare_image(url)
            return url
        except ImageRejected:
            continue
    return ''


def upload_image(session, base_url, clean):
    """Subir una vez. Nunca recurrir a la URL externa cuando falle la API."""
    import copyright_guard
    copyright_guard.require_publication_review()
    base = urlsplit(base_url)
    if (base.scheme != 'https' or not base.hostname or base.username is not None
            or base.password is not None or base.port not in (None, 443)
            or base.path not in ('', '/') or base.query or base.fragment):
        raise ImageRejected('Origen de publicación inválido')
    # Volver a reconstruir bytes suministrados por un llamador evita que un
    # acceso directo a esta función omita la validación.
    from AUDITORIA import editorial
    provenance = getattr(clean, 'provenance', None)
    clean = sanitize_image(clean, 'image/jpeg')
    filename = hashlib.sha256(clean).hexdigest() + '.jpg'
    response = session.post(base_url.rstrip('/') + '/api/v1/media/images',
                            files={'image': (filename, clean, 'image/jpeg')},
                            timeout=(10, 60), allow_redirects=False)
    try:
        if response.status_code == 429:
            raise ImageRateLimited(response.headers.get('Retry-After', '60'))
        if response.status_code != 201:
            raise ImageRejected(f'No se confirmó la subida de imagen (HTTP {response.status_code}); artículo omitido')
        try:
            result = response.json()
            path = result['data']['url']
        except (ValueError, KeyError, TypeError):
            raise ImageRejected('La API no confirmó la URL de la imagen') from None
        if (not isinstance(path, str) or len(path) > 2000
                or not re.fullmatch(r'/static/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:webp|jpg|jpeg|png)', path)):
            raise ImageRejected('La API devolvió una ruta de imagen no admitida')
        editorial.register_image(path, clean, provenance)
        if editorial.record_draft not in session.hooks['response']:
            session.hooks['response'].append(editorial.record_draft)
        return path
    finally:
        response.close()


def original_image(url=None):
    """Compatibility entry point: preserve the source image, never draw a banner."""
    if isinstance(url, str) and url.startswith('news-image:'):
        from news_images import cached_image
        content, metadata = cached_image(url)
        return SourcePhoto(content, metadata)
    if not url or '/static/assets/img/180x180.png' in url:
        raise ImageRejected('Falta la imagen principal de la noticia; el artículo queda pendiente')
    return prepare_image(url)


def original_candidates(candidates, source_url):
    from news_images import cached_image, resolve_article_image, source_article_image
    selected = [u for u in candidates if isinstance(u, str) and u and '180x180.png' not in u]
    for candidate in selected:
        if candidate.startswith('news-image:'):
            try:
                cached_image(candidate)
                return candidate
            except (ImageRejected, OSError, ValueError):
                pass
    selected = [u for u in selected if not u.startswith('news-image:')]
    try:
        return resolve_article_image(selected, source_url, '') if selected else source_article_image(source_url)
    except ImageRejected:
        return ''


def original_reference(candidates, source_url, title):
    from news_images import resolve_article_image
    return resolve_article_image(candidates, source_url, title)
