"""Authenticated HTTP integration with the site's observed editorial forms."""
import html
from html.parser import HTMLParser
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import secrets
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, Request, HTTPRedirectHandler

BASE = 'https://fayettevillethepeoplevoice.com'
ROOT = Path(__file__).resolve().parent


class SiteError(ValueError):
    pass


class SameOriginRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != 'https' or urlsplit(newurl).netloc != urlsplit(BASE).netloc:
            raise SiteError('Se bloqueó una redirección fuera del sitio.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Form(HTMLParser):
    """Only collect fields in the relevant form, never the newsletter form."""
    def __init__(self, editor=False):
        super().__init__(convert_charrefs=True)
        self.editor = editor
        self.active = False
        self.fields = {}
        self.csrf = ''

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'form':
            self.active = ('post-editor-form' in attrs.get('class', '').split() if self.editor
                           else attrs.get('method', '').lower() == 'post' and not attrs.get('action'))
        if self.active and tag in ('input', 'textarea', 'select') and attrs.get('name'):
            self.fields[attrs['name']] = attrs
            if attrs['name'] == 'csrf_token':
                self.csrf = attrs.get('value', '')

    def handle_endtag(self, tag):
        if tag == 'form':
            self.active = False


def credentials():
    email, password = os.environ.get('FTPV_EMAIL'), os.environ.get('FTPV_PASSWORD')
    if email and password:
        return email, password
    path = ROOT / 'user_password.txt'
    if not path.exists():
        raise SiteError('Configura FTPV_EMAIL y FTPV_PASSWORD o user_password.txt.')
    parts = path.read_text().strip().split('|', 1)
    if len(parts) != 2 or not all(parts):
        raise SiteError('Formato de credenciales esperado: correo|contraseña.')
    return parts[0].strip(), parts[1]


def image_file(path):
    data = Path(path).read_bytes()
    if not data or len(data) > 10 * 1024 * 1024:
        raise SiteError('La imagen debe tener entre 1 byte y 10 MB.')
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        ext, mime = 'png', 'image/png'
    elif data.startswith(b'\xff\xd8\xff'):
        ext, mime = 'jpg', 'image/jpeg'
    elif data.startswith((b'GIF87a', b'GIF89a')):
        ext, mime = 'gif', 'image/gif'
    elif data.startswith(b'RIFF') and data[8:12] == b'WEBP':
        ext, mime = 'webp', 'image/webp'
    else:
        raise SiteError('La imagen debe ser PNG, JPEG, GIF o WebP.')
    return 'article.' + ext, mime, data


def multipart(fields, photo=None):
    boundary = 'ftpv-' + secrets.token_hex(24)
    chunks = []
    for name, value in fields.items():
        if not re.fullmatch(r'[a-zA-Z0-9_]+', name):
            raise SiteError('Nombre de campo inválido.')
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
                      + str(value).encode() + b'\r\n')
    if photo:
        filename, mime, data = photo
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode() + data + b'\r\n')
    chunks.append(f'--{boundary}--\r\n'.encode())
    return b''.join(chunks), 'multipart/form-data; boundary=' + boundary


def article_fields(article, slug, checked_at):
    escape = html.escape
    paragraphs = []
    for paragraph in article['paragraphs']:
        links = []
        for i, url in enumerate(paragraph['source_urls'], 1):
            if urlsplit(url).scheme != 'https' or not urlsplit(url).hostname:
                raise SiteError('Fuente no válida para publicación.')
            links.append(f'<a href="{escape(url, quote=True)}" rel="nofollow">Source {i}</a>')
        paragraphs.append(f'<p>{escape(paragraph["text"])} {" ".join(links)}</p>')
    paragraphs.append(f'<p>Sources checked: {escape(checked_at)} (UTC).</p>')
    return {'title': article['title'], 'title_3': article['title'], 'url': slug,
            'title_2': article['summary'], 'subtitle_2': article['summary'],
            'tag_2': 'Missing Persons', 'info': 'Local News', 'categories': 'Local News,Community',
            'ckeditor': ''.join(paragraphs)}


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain(value):
    parser = Text()
    parser.feed(value)
    return ' '.join(' '.join(parser.parts).split())


class SiteClient:
    def __init__(self):
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()), SameOriginRedirect())
        self.opener.addheaders = [('User-Agent', 'Mozilla/5.0'), ('Accept', 'text/html,application/json')]

    def request(self, path, data=None, content_type=None, missing_ok=False):
        if not path.startswith('/') or path.startswith('//'):
            raise SiteError('Ruta del sitio inválida.')
        headers = {'Origin': BASE, 'Referer': BASE + path}
        if content_type:
            headers['Content-Type'] = content_type
        try:
            with self.opener.open(Request(BASE + path, data=data, headers=headers), timeout=45) as response:
                return response.url, response.read().decode('utf-8')
        except HTTPError as exc:
            if exc.code == 404 and missing_ok:
                return BASE + path, None
            raise SiteError(f'El sitio devolvió HTTP {exc.code}.') from None
        except (URLError, TimeoutError, OSError):
            raise SiteError('Falló la conexión con el sitio; no se reintentó la publicación.') from None

    def login(self):
        email, password = credentials()
        _, page = self.request('/auth/login')
        form = Form()
        form.feed(page)
        if not form.csrf:
            raise SiteError('No se encontró el token CSRF del acceso.')
        payload = urlencode({'email': email, 'password': password, 'csrf_token': form.csrf}).encode()
        url, page = self.request('/auth/login', payload, 'application/x-www-form-urlencoded')
        if '/auth/login' in url or '/auth/logout' not in page:
            raise SiteError('No se pudo verificar el inicio de sesión.')

    def editor(self, path='/post/create'):
        url, page = self.request(path)
        form = Form(editor=True)
        form.feed(page)
        required = {'title', 'title_2', 'title_3', 'subtitle_2', 'tag_2', 'info', 'categories', 'ckeditor', 'photo'}
        if not form.csrf or not required.issubset(form.fields) or '/auth/login' in url:
            raise SiteError('El contrato del editor cambió o la cuenta no tiene acceso.')
        return form

    def verify(self, slug, article):
        _, page = self.request('/blog/' + slug, missing_ok=True)
        if page is None:
            return False
        content = plain(page)
        expected = [article['title'], article['summary']] + [p['text'] for p in article['paragraphs']]
        return all(' '.join(text.split()) in content for text in expected) and all(
            html.escape(url, quote=True) in page or url in page for url in article['source_urls'])

    def find_post_id(self, slug):
        _, page = self.request('/post/posts')
        # The list renders each post as a table row with its public and edit links.
        for row in re.findall(r'<tr\b[^>]*>.*?</tr>', page, re.S | re.I):
            if f'/blog/{slug}"' in row or f"/blog/{slug}'" in row:
                match = re.search(r'/post/update/(\d+)', row)
                if match:
                    return int(match.group(1))
        return None



def publish(*args, **kwargs):
    raise SiteError('Publicación directa deshabilitada: este bot solo genera borradores.')
