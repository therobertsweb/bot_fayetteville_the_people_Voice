"""Historial local, lectura pública y moderación con formularios del sitio."""
import hashlib
import http.cookiejar
import json
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

import catalog

SITE = 'https://fayettevillethepeoplevoice.com'

def normalize(value):
    return ' '.join(value.split())

def key(value):
    return hashlib.sha256(normalize(value).encode()).hexdigest()

def analyze(rows):
    counts = {}
    for row in rows:
        counts[normalize(row['text'])] = counts.get(normalize(row['text']), 0) + 1
    for row in rows:
        flags = []
        if 'automated bot reply' in row['text'].casefold():
            flags.append('Etiqueta antigua')
        if counts[normalize(row['text'])] > 1:
            flags.append('Texto repetido')
        if row.get('status') == 'pending':
            flags.append('Envío sin confirmar')
        row['flags'] = flags
    return rows

def local_history(name):
    root = Path(catalog.spec(name)['cwd'])
    rows = []
    for path in root.glob('*.sqlite3'):
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=2) as db:
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='replies'").fetchone()
            if not exists:
                continue
            for identifier, article, account, text, status, created in db.execute(
                    'SELECT key, article, account, text, status, created FROM replies ORDER BY created DESC LIMIT 500'):
                rows.append(dict(id='local:' + identifier, bot=name, article=article, account=account,
                                 text=text, status=status, created=created, source='Historial local', deletable=False))
    # Las generaciones anteriores solo guardan IDs/hashes; no inventar textos.
    return analyze(rows)

def known_ids(name):
    root = Path(catalog.spec(name)['cwd'])
    post_ids, author_ids = set(), set()
    for file in ('processed.json', 'negative_processed.json'):
        p = root / file
        if not p.exists():
            continue
        data = json.loads(p.read_text())
        post_ids.update(int(i) for i in data.get('processed_post_ids', []) if str(i).isdigit())
        for post, authors in data.get('reserved_authors', {}).items():
            if str(post).isdigit():
                post_ids.add(int(post))
            author_ids.update(int(i) for i in authors if str(i).isdigit())
        for action in data.get('actions', []):
            parts = action.split(':')
            if len(parts) >= 3 and parts[1] == 'post':
                if parts[0].isdigit():
                    author_ids.add(int(parts[0]))
                if parts[2].isdigit():
                    post_ids.add(int(parts[2]))
    return post_ids, author_ids

def get_json(path, params=None):
    response = requests.get(SITE + '/api/v1' + path, params=params, timeout=25, allow_redirects=False)
    if response.status_code != 200:
        raise ValueError(f'El sitio devolvió HTTP {response.status_code}; no se reintenta automáticamente')
    return response.json()

def articles(page=1):
    data = get_json('/posts', {'page': page})
    return dict(page=data.get('page', page), pages=data.get('pages', 1),
                articles=[dict(id=p['id'], title=p.get('title', ''), slug=p.get('url') or p.get('slug', '')) for p in data.get('data', [])])

def remote_history(name, post_id):
    if not str(post_id).isdigit() or int(post_id) < 1:
        raise ValueError('ID de artículo inválido')
    detail = get_json(f'/posts/{int(post_id)}')['data']
    slug = detail.get('url') or detail.get('slug')
    if not isinstance(slug, str) or not slug:
        raise ValueError('El artículo no tiene una dirección pública verificable')
    article = safe_url(slug if slug.startswith(('https://', '/blog/')) else '/blog/' + slug)
    local = local_history(name)
    texts = {normalize(r['text']): r for r in local if r['article'] == article}
    _, author_ids = known_ids(name)
    rows, page = [], 1
    while True:
        data = get_json(f'/posts/{int(post_id)}/comments', {'page': page})
        for item in data.get('data', []):
            match = texts.get(normalize(item['content']))
            attributed = bool(match) or item.get('author_id') in author_ids
            rows.append(dict(id=f"remote:{item['id']}", comment_id=item['id'], post_id=int(post_id),
                             author_id=item.get('author_id'), bot=name, article=article, title=detail.get('title', ''),
                             account=match['account'] if match else f"Usuario #{item.get('author_id', '?')}",
                             text=item['content'], parent_id=item.get('parent_id'), created=item.get('created', ''),
                             status='published', source='Sitio', attributed=attributed, deletable=True))
        if page >= int(data.get('pages', 1)):
            break
        if page >= 100:
            raise ValueError('Artículo con más de 2000 comentarios: hay que ampliar la paginación')
        page += 1
        time.sleep(.5)
    return analyze(rows)

def safe_url(value):
    url = urljoin(SITE, value)
    parts = urlsplit(url)
    if (parts.scheme, parts.netloc) != ('https', 'fayettevillethepeoplevoice.com') or parts.username:
        raise ValueError('La dirección debe pertenecer a FTPV')
    return url

class Moderation:
    def __init__(self, email='', password='', session_cookies=None):
        self.session = requests.Session()
        self.email, self.password = email, password
        self.session_cookies = session_cookies

    def page(self, method, url, **kwargs):
        if method.upper() != 'GET':
            kwargs['headers'] = {**kwargs.get('headers', {}), 'Referer': SITE + '/auth/login', 'Origin': SITE}
        # Un POST se envía una única vez; solo seguir la navegación posterior.
        response = self.session.request(method, safe_url(url), timeout=25, allow_redirects=False, **kwargs)
        response.raise_for_status()
        if response.is_redirect:
            target = safe_url(response.headers['Location'])
            if response.status_code in (307, 308) and method != 'GET':
                raise ValueError('Redirección de escritura no admitida')
            response = self.session.get(target, timeout=25, allow_redirects=False)
            response.raise_for_status()
        return BeautifulSoup(response.text, 'html.parser')

    def login(self):
        if self.session_cookies:
            jar = http.cookiejar.MozillaCookieJar(self.session_cookies)
            jar.load(ignore_discard=True, ignore_expires=True)
            for cookie in jar:
                if cookie.expires == 0:
                    cookie.expires = None
                    cookie.discard = True
            self.session.cookies.update(jar)
            page = self.page('GET', '/admin/users')
            profile = page.select_one('a[href^="/auth/profile/"]')
            user_id = profile['href'].rstrip('/').split('/')[-1] if profile else None
            card = next((c for c in page.select('.user-card') if user_id and c.select_one(f'a[href="/admin/users/{user_id}/posts"]')), None)
            role = card.select_one('.user-role') if card else None
            if not role or normalize(role.get_text(' ', strip=True)).casefold() != 'admin':
                raise ValueError('Renueva la sesión administradora del publicador; no se pudo confirmar su permiso')
            return
        page = self.page('GET', '/auth/login')
        field = page.select_one('input[name=password]')
        form = field.find_parent('form') if field else None
        if not form:
            raise ValueError('No se encuentra el formulario de acceso')
        data = {i['name']: i.get('value', '') for i in form.select('input[type=hidden][name]')}
        data.update(email=self.email, password=self.password)
        page = self.page('POST', urljoin(SITE + '/auth/login', form.get('action') or ''), data=data)
        if page.select_one('input[name=password]') or not page.select_one('a[href*="logout"]'):
            raise ValueError('Acceso no confirmado; revisa la cuenta de moderación')

    def locate(self, row):
        page = self.page('GET', row['article'])
        matches = []
        for box in page.select('.comments-container .comment-box'):
            body = box.select_one('.comment-body')
            if not body or normalize(body.get_text(' ', strip=True)) != normalize(row['text']):
                continue
            actions = box.select_one('.comment-actions')
            if not actions:
                continue
            # Solo controles de eliminación pertenecientes al comentario exacto.
            for control in actions.select('form[action], a[href]'):
                target = control.get('action') or control.get('href')
                if not re.search(r'delete|remove|eliminar', target, re.I):
                    continue
                url = safe_url(target)
                data = {i['name']: i.get('value', '') for i in control.select('input[type=hidden][name]')}
                identifiers = re.findall(r'\d+', urlsplit(url).path)
                identifiers += [v for k, v in data.items() if k in ('comment_id', 'id')]
                if str(row['comment_id']) not in identifiers:
                    continue
                if control.name == 'form' and control.get('method', 'get').lower() != 'post':
                    continue
                matches.append(dict(url=url, data=data, method='POST' if control.name == 'form' else 'GET'))
        if len(matches) != 1:
            raise ValueError('No se encontró un único control para eliminar este comentario. Esta cuenta puede carecer de permisos.')
        return matches[0]

    def lookup(self, row):
        data, page = None, 1
        while True:
            result = get_json(f"/posts/{row['post_id']}/comments", {'page': page})
            data = next((r for r in result['data'] if r['id'] == row['comment_id']), None)
            if data or page >= int(result.get('pages', 1)):
                break
            page += 1
            time.sleep(.5)
        return data

    def verify(self, row):
        data = self.lookup(row)
        if not data or normalize(data['content']) != normalize(row['text']) or data.get('author_id') != row.get('author_id'):
            raise ValueError('El comentario cambió o ya no está publicado; vuelve a cargar el artículo')
        return data

    def delete(self, row):
        self.verify(row)
        action = self.locate(row)
        # GET de eliminación solo cuando el sitio lo ofrece explícitamente como
        # control de moderación. Nunca se ejecuta durante lectura/preview.
        self.page(action['method'], action['url'], **({'data': action['data']} if action['method'] == 'POST' else {}))
        if self.lookup(row) is None:
            return 'Comentario eliminado del sitio'
        raise ValueError('El sitio no confirmó la eliminación; revisa el artículo antes de reintentar')
