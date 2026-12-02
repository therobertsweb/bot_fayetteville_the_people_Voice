"""Enviar notas originales a Draft; nunca activar su publicación pública."""
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re

from bs4 import BeautifulSoup
import requests

from bot_image_guard import ImageRejected, prepare_image, upload_image, validate_article_html
from news_images import CACHE_PREFIX, cached_image, image_credit, resolve_article_image
from bot_output_guard import validate_draft
from publication_policy import ALLOWED_ROLES, user_roles
from publication_stats import pages, publisher_cookies
from responses import Moderation

SITE = 'https://fayettevillethepeoplevoice.com'
DEFAULT_IMAGE_URL = SITE + '/static/assets/img/180x180.png'
DESKTOP = Path(__file__).resolve().parent.parent


def required_env(name):
    value = os.getenv(name, '').strip()
    if not value:
        raise ValueError('Falta ' + name)
    return value


def read_account(path):
    rows = [s.strip() for s in Path(path).read_text().splitlines()
            if s.strip() and not s.lstrip().startswith('#')]
    if len(rows) != 1 or '|' not in rows[0]:
        raise ValueError('La cuenta debe contener una línea email|password')
    email, password = (part.strip() for part in rows[0].split('|', 1))
    if not email or not password:
        raise ValueError('La cuenta está incompleta')
    return email, password


def slugify(value):
    return re.sub(r'[^a-z0-9]+', '-', value.lower()).strip('-')[:90] or 'draft'


def source_slug(source_url):
    return 'source-' + hashlib.sha256(source_url.encode()).hexdigest()[:40]


class DraftClient:
    def __init__(self, base_url, account_path):
        if base_url.rstrip('/') != SITE:
            raise ValueError('El destino debe ser FTPV')
        self.base_url = SITE
        self.account_path = Path(account_path)
        self.session = requests.Session()
        self.user_id = None
        self.role = None
        self.reader = None

    def login(self):
        email, password = read_account(self.account_path)
        response = self.session.post(SITE + '/api/v1/auth/login',
                                     json={'email': email, 'password': password},
                                     timeout=(10, 30), allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        user = data.get('user', {})
        if not data.get('access_token') or not user.get('id') or user.get('can_publish') is not True:
            raise ValueError('La cuenta no tiene permiso para crear borradores')
        self.session.headers['Authorization'] = 'Bearer ' + data['access_token']
        self.user_id = int(user['id'])
        self.reader = Moderation(session_cookies=str(publisher_cookies(DESKTOP / 'bot_publica_10min')))
        self.reader.login()
        target = f'/admin/users/{self.user_id}/posts'
        for page in pages(self.reader, '/admin/users'):
            roles = user_roles(page)
            if target in roles:
                self.role = roles[target]
                break
        if self.role not in ALLOWED_ROLES:
            raise ValueError('La cuenta debe ser admin o advertiser para entrar en la cola de diez minutos')
        return {'account_id': self.user_id, 'role': self.role}

    def validate_remote(self, post, source_url, *, recovering=False):
        if (not isinstance(post, dict) or type(post.get('id')) is not int
                or post['id'] < 1 or post.get('url') != source_slug(source_url)
                or post.get('author', {}).get('id') != self.user_id):
            raise RuntimeError('La API no confirmó el ID, propietario y URL del borrador')
        body = BeautifulSoup(post.get('content') or '', 'html.parser')
        if not any(a.get('href') == source_url for a in body.select('a[href]')):
            raise RuntimeError('El artículo remoto no conserva el enlace a la fuente')
        if post.get('published') is not False and not (recovering and post.get('published') is True):
            raise RuntimeError('La API no confirmó published=false; revisar antes de reenviar')
        return {'id': post['id'], 'slug': post['url'], 'published': post['published'],
                'account_id': self.user_id, 'role': self.role}

    def find_existing(self, source_url):
        """Recuperar un envío de resultado incierto sin cambiar el artículo."""
        slug = source_slug(source_url)
        for page in pages(self.reader, f'/admin/users/{self.user_id}/posts'):
            for card in page.select('.manager-post-card'):
                if not any(a.get('href') == '/blog/' + slug for a in card.select('a[href]')):
                    continue
                form = next((f for f in card.select('form[action]')
                             if re.fullmatch(r'/admin/post/\d+/toggle_publish', f['action'])), None)
                if form is None:
                    raise RuntimeError('No se pudo identificar el borrador remoto')
                identifier = int(form['action'].split('/')[3])
                response = self.session.get(SITE + f'/api/v1/posts/{identifier}',
                                            timeout=(10, 30), allow_redirects=False)
                response.raise_for_status()
                return self.validate_remote(response.json().get('data'), source_url, recovering=True)
        return None

    def send(self, draft, category, source_url, image_url, *, recovering=False):
        import copyright_guard
        copyright_guard.require_publication_review()
        validate_draft(draft)
        validate_article_html(draft['content_html'])
        if not any(a.get('href') == source_url for a in BeautifulSoup(
                draft['content_html'], 'html.parser').select('a[href]')):
            raise ValueError('Falta el enlace obligatorio a la fuente')
        if self.user_id is None:
            self.login()
        if recovering:
            existing = self.find_existing(source_url)
            if existing:
                return existing
        if image_url.startswith(CACHE_PREFIX):
            try:
                clean, metadata = cached_image(image_url)
            except ImageRejected:
                from news_images import source_article_image
                clean, metadata = cached_image(source_article_image(source_url, title=draft['title']))
        elif image_url and image_url != DEFAULT_IMAGE_URL:
            clean = prepare_image(image_url)
            metadata = dict(origin='article', url=image_url, article_url=source_url)
        else:
            from news_images import source_article_image
            reference = source_article_image(source_url, title=draft['title'])
            clean, metadata = cached_image(reference)
        credit = image_credit(metadata)
        content = draft['content_html'] + ('\n' + credit if credit else '')
        validate_article_html(content)
        photo_link = upload_image(self.session, SITE, clean)
        from AUDITORIA import editorial
        editorial.register_image(photo_link, clean, metadata)
        payload = dict(title=draft['title'], title_2=draft['title_2'],
                       subtitle=draft['subtitle'], subtitle_2=draft['subtitle'],
                       tag_1=draft['tag_1'], tag_2=draft['tag_2'],
                       content=content, categories=category,
                       url=source_slug(source_url), photo_link=photo_link, info=category.title())
        # Contrato API: POST /posts siempre crea un Draft. Nunca se llama a /publish.
        # El slug es único y estable incluso si se pierde la respuesta del POST.
        response = self.session.post(SITE + '/api/v1/posts', json=payload,
                                     timeout=(10, 60), allow_redirects=False)
        if response.status_code == 409:
            existing = self.find_existing(source_url)
            if existing:
                return existing
            raise RuntimeError('Conflicto de slug sin artículo recuperable; revisar antes de reenviar')
        response.raise_for_status()
        return self.validate_remote(response.json().get('data'), source_url)
