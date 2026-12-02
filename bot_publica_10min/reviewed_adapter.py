"""Publish only newly reviewed English drafts with registered original artwork."""
from dataclasses import dataclass
import fcntl
import http.cookiejar
import json
from pathlib import Path
import time

import requests
from bs4 import BeautifulSoup

from AUDITORIA import editorial
from ELECCIONES.common import atomic_write, digest
from publication_policy import ALLOWED_ROLES, user_roles
from admin_account import ACCOUNT, read_account

BASE = editorial.SITE
PRIVATE = Path(__file__).resolve().parent / '.private'
SETTINGS = PRIVATE.parent.parent / 'bot_control_panel/private/settings.json'


class AdminAccessError(RuntimeError):
    """Access can recover after account.txt changes or the site becomes available."""


class ReviewRejected(RuntimeError):
    """An individual article is unavailable or no longer matches its review."""


@dataclass
class Draft:
    id: str
    category: str


@dataclass
class Post:
    id: str
    category: str
    unpublished: bool
    title: str


class Client:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(Origin=BASE, Referer=BASE + '/auth/login')
        self.expires = 0
        self.user_id = None
        self.fingerprint = None

    def credentials(self):
        try:
            account = read_account(ACCOUNT, allow_empty=True)
        except RuntimeError as exc:
            raise AdminAccessError(str(exc)) from None
        if account:
            return account
        data = json.loads(SETTINGS.read_text()).get('moderation', {}) if SETTINGS.exists() else {}
        if not data.get('email') or not data.get('password'):
            raise AdminAccessError('Configura la cuenta administradora en account.txt o en Cuentas del publicador')
        return data

    def login(self, force=False):
        credentials = self.credentials()
        cache = PRIVATE / 'editorial-admin-token.json'
        fingerprint = digest(credentials['email'] + '\0' + credentials['password'])
        if not force and self.fingerprint == fingerprint and self.expires > time.time() + 120:
            return
        saved = json.loads(cache.read_text()) if cache.exists() else {}
        if not force and saved.get('fingerprint') == fingerprint and saved.get('expires', 0) > time.time() + 120:
            self.session.headers['Authorization'] = 'Bearer ' + saved['token']
            self.expires, self.user_id = saved['expires'], saved['id']
            self.fingerprint = fingerprint
            return
        response = self.session.post(BASE + '/api/v1/auth/login', json={k: credentials[k] for k in ('email', 'password')},
                                     timeout=(10, 30), allow_redirects=False)
        if response.status_code != 200:
            raise AdminAccessError(f'Administrator login returned HTTP {response.status_code}; revisa account.txt')
        data = response.json()
        self.session.headers['Authorization'] = 'Bearer ' + data['access_token']
        self.expires = time.time() + data['expires_in']
        self.user_id = data['user']['id']
        self.fingerprint = fingerprint
        atomic_write(cache, json.dumps(dict(fingerprint=fingerprint, token=data['access_token'],
                                           expires=self.expires, id=self.user_id)))
        cache.chmod(0o600)

    def api(self, method, path, **kwargs):
        self.login()
        response = self.session.request(method, BASE + '/api/v1' + path, timeout=(10, 40),
                                         allow_redirects=False, **kwargs)
        if response.status_code == 401 and method.upper() == 'GET':
            self.expires = 0
            self.login(force=True)
            response = self.session.request(method, BASE + '/api/v1' + path, timeout=(10, 40),
                                            allow_redirects=False, **kwargs)
        if not 200 <= response.status_code < 300:
            if response.status_code == 401:
                self.expires = 0
                cache = PRIVATE / 'editorial-admin-token.json'
                if cache.exists(): cache.unlink()
            error = AdminAccessError if response.status_code in (401, 403, 429) or response.status_code >= 500 else RuntimeError
            raise error(f'Article API returned HTTP {response.status_code}')
        return response.json()

    def _browser_cookies(self):
        jar = http.cookiejar.MozillaCookieJar(str(PRIVATE / 'session.cookies'))
        if not Path(jar.filename).exists():
            return
        jar.load(ignore_discard=True, ignore_expires=True)
        for cookie in jar:
            if cookie.expires == 0:
                cookie.expires, cookie.discard = None, True
        self.session.cookies.update(jar)

    def _renew_browser_session(self):
        from bot_accounts import _admin_session
        credentials = self.credentials()
        try:
            cookies = _admin_session(credentials['email'], credentials['password'])
        except (requests.RequestException, ValueError) as exc:
            raise AdminAccessError('No se pudo renovar la sesión administradora; revisa account.txt y la conexión') from exc
        atomic_write(PRIVATE / 'session.cookies', cookies)
        self.session.cookies.clear()
        self._browser_cookies()

    def roles(self):
        self._browser_cookies()
        for attempt in range(2):
            result = self._read_roles()
            if result is not None:
                return result
            if attempt == 0:
                self._renew_browser_session()
        raise AdminAccessError('No se pudo renovar automáticamente la sesión administradora; revisa account.txt')

    def _read_roles(self):
        roles = {}
        for page in range(1, 101):
            response = self.session.get(BASE + '/admin/users', params={'page': page}, timeout=(10, 30), allow_redirects=False)
            if response.status_code in (301, 302, 303, 401, 403):
                return None
            if response.status_code != 200:
                raise AdminAccessError(f'Administrator browser session returned HTTP {response.status_code}')
            soup = BeautifulSoup(response.text, 'html.parser')
            if soup.select_one('input[type=password]'):
                return None
            roles.update(user_roles(soup))
            if not soup.select_one('a[rel~=next]'):
                break
        return roles


class SiteAdapter:
    def __init__(self, client, categories=None, progress=None):
        self.client = client
        self.categories = tuple(categories or ())
        self.discover_categories = categories is None
        self.progress = progress or (lambda message: None)
        self.posts = {}
        self.remote = {}

    def refresh(self):
        with editorial.database() as db:
            rows = [dict(r) for r in db.execute('SELECT * FROM articles WHERE id NOT IN (SELECT id FROM blocked) ORDER BY id')]
        pending = [r for r in rows if not r['published']]
        self.posts = {str(r['id']): Post(str(r['id']), r['category'], not bool(r['published']), r['title']) for r in rows}
        roles = self.client.roles() if pending else {}
        for row in pending:
            identifier = str(row['id'])
            if roles.get(f'/admin/users/{row["author"]}/posts') not in ALLOWED_ROLES:
                self.posts[identifier].unpublished = False
                continue
            try:
                post = self.current(identifier)
            except ReviewRejected as exc:
                self.posts[identifier].unpublished = False
                self.progress(f'Borrador {identifier} omitido: {exc}')
                continue
            self.posts[identifier] = post
        if self.discover_categories:
            self.categories = tuple(sorted({p.category for p in self.posts.values() if p.unpublished}))
        self.progress(f'Reviewed queue: {sum(p.unpublished for p in self.posts.values())} drafts with original artwork')
        return {category: sum(p.unpublished and p.category == category for p in self.posts.values()) for category in self.categories}

    def drafts(self, category):
        return [Draft(p.id, p.category) for p in self.posts.values() if p.unpublished and p.category == category]

    def current(self, identifier):
        # The public detail endpoint grants draft access only to the author.
        # Admin's cursor endpoint is ordered by ID and includes draft contents.
        listing = self.client.api('GET', f'/admin/posts?cursor={int(identifier) - 1}&limit=1')['data']
        raw = next((p for p in listing if p['id'] == int(identifier)), None)
        if raw is None:
            raise ReviewRejected('Reviewed draft is no longer available in the administrator queue')
        try:
            editorial.validate(raw)
        except (RuntimeError, ValueError) as exc:
            raise ReviewRejected(str(exc)) from exc
        self.remote[str(identifier)] = raw
        if raw['published']:
            editorial.mark_published(int(identifier))
        return Post(str(identifier), raw['categories'], not raw['published'], raw['title'])

    def is_draft(self, identifier):
        try:
            post = self.current(identifier)
        except ReviewRejected as exc:
            self.progress(f'Borrador {identifier} omitido: {exc}')
            return False
        return post.unpublished and post.category in self.categories

    def publish(self, identifier):
        # Shared lock prevents the dispatchers from toggling the same article.
        with (PRIVATE / 'reviewed-publication.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            record = editorial.approved(identifier)
            if not record or self.client.roles().get(f'/admin/users/{record["author"]}/posts') not in ALLOWED_ROLES:
                raise RuntimeError('Article owner is not an approved publisher')
            current = self.current(identifier)
            if not current.unpublished:
                return True
            if current.category not in self.categories:
                raise RuntimeError('Article category changed')
            # /api/v1/admin/posts/<id> edits articles; it does not accept action=publish.
            # Use the site's existing CSRF protected form, checked immediately before sending.
            from site_adapter import Links, parse_posts
            path = f'/admin/users/{record["author"]}/posts'
            seen = set()
            form = None
            while path and path not in seen and len(seen) < 100:
                if not path.startswith(f'/admin/users/{record["author"]}/posts'):
                    raise RuntimeError('Unexpected administrator pagination')
                seen.add(path)
                response = self.client.session.get(BASE + path, timeout=(10, 30), allow_redirects=False)
                if response.status_code != 200:
                    raise RuntimeError('Administrator article list unavailable')
                form = next((p for p in parse_posts(response.text, path) if p.id == str(identifier)), None)
                if form:
                    break
                path = Links(response.text).next
            if not form or not form.unpublished or form.category != current.category:
                raise RuntimeError('Article publication form or state changed')
            # Revalidate reviewed content and status after locating the form.
            if not self.current(identifier).unpublished:
                return True
            response = self.client.session.post(BASE + form.action, data={'csrf_token': form.token},
                                                timeout=(10, 40), allow_redirects=False)
            if response.status_code not in (200, 302, 303):
                raise RuntimeError(f'Publication form returned HTTP {response.status_code}')
            return not self.current(identifier).unpublished
