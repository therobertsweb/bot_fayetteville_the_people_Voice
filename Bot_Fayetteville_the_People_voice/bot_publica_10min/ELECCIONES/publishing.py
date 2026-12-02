"""Authenticated, recoverable election article delivery with stable slugs."""
from datetime import datetime, timezone
import json
import hashlib
import re
from pathlib import Path
import time
import sys

# Services execute from ELECCIONES; shared image modules live in the panel.
_panel = Path(__file__).resolve().parents[2] / 'bot_control_panel'
if str(_panel) not in sys.path:
    sys.path.insert(0, str(_panel))

import requests
from bs4 import BeautifulSoup

from .common import atomic_write, digest, now

SITE = 'https://fayettevillethepeoplevoice.com'


class DeliveryError(RuntimeError):
    pass


class Rejected(DeliveryError):
    """A definite validation/auth rejection, before any article is created."""


def equivalent_content(actual, expected):
    """The site adds rel=nofollow and auto-links domains inside plain text."""
    a, b = (BeautifulSoup(value or '', 'html.parser') for value in (actual, expected))
    text = lambda soup: ' '.join(soup.get_text().split())
    links = lambda soup: {link.get('href') for link in soup.select('a[href]')}
    return text(a) == text(b) and links(b) <= links(a) and not a.select('script, iframe, object')


class Client:
    def __init__(self, account, private):
        self.account = account
        self.session = requests.Session()
        self.session.headers['User-Agent'] = 'ArkansasElectionDesk/2.0'
        self.cache = Path(private) / ('token-' + digest(account.email)[:20] + '.json')
        self.user_id = None

    def request(self, method, path, **kwargs):
        try:
            response = self.session.request(method, SITE + '/api/v1' + path,
                                            timeout=(10, 45), allow_redirects=False, **kwargs)
        except requests.RequestException:
            raise DeliveryError('Site connection failed; delivery will be reconciled before another attempt') from None
        if not 200 <= response.status_code < 300:
            if response.status_code == 401 and self.cache.exists():
                self.cache.unlink()
            if response.status_code in (400, 401, 403, 422, 429):
                detail = ''
                if path == '/posts' and response.status_code in (400, 422):
                    try:
                        error = response.json().get('error', {})
                        detail = ': ' + str(error)[:200]
                    except ValueError:
                        pass
                raise Rejected(f'Site returned HTTP {response.status_code}' + detail)
            raise DeliveryError(f'Site returned HTTP {response.status_code}')
        try:
            return response.json()
        except ValueError:
            raise DeliveryError('Site returned invalid JSON') from None

    def login(self):
        if self.cache.exists():
            saved = json.loads(self.cache.read_text())
            if saved.get('credential_hash') == digest(self.account.email + self.account.password) and saved.get('expires', 0) > time.time() + 120:
                self.session.headers['Authorization'] = 'Bearer ' + saved['token']
                self.user_id = saved['id']
                return self.user_id
        data = self.request('POST', '/auth/login', json=dict(email=self.account.email, password=self.account.password))
        user = data.get('user', {})
        if not data.get('access_token') or type(user.get('id')) is not int or user.get('can_publish') is not True:
            raise DeliveryError('Account is not permitted to create election articles')
        self.user_id = user['id']
        self.session.headers['Authorization'] = 'Bearer ' + data['access_token']
        atomic_write(self.cache, json.dumps(dict(token=data['access_token'], id=self.user_id,
                    credential_hash=digest(self.account.email + self.account.password),
                    expires=time.time() + data.get('expires_in', 900))))
        self.cache.chmod(0o600)
        return self.user_id

    def validate(self, post, article):
        expected = article['payload']
        if (not isinstance(post, dict) or type(post.get('id')) is not int
                or post.get('author', {}).get('id') != self.user_id
                or post.get('url') != expected['url'] or not equivalent_content(post.get('content'), expected['content'])
                or post.get('photo_link') != expected['photo_link']
                or post.get('title') != expected['title'].strip() or type(post.get('published')) is not bool):
            raise DeliveryError('Site did not confirm article identity, ownership and content')
        # Also register recovered drafts created before the shared queue integration.
        if not post['published']:
            from AUDITORIA import editorial
            from types import SimpleNamespace
            if article.get('image_origin') == 'source-article-photograph':
                from news_images import cached_image
                content = cached_image(article['image_reference'])[0]
            elif article.get('image_origin') == 'licensed-editorial-photograph':
                from .photographs import PhotoLibrary
                content = PhotoLibrary().load(article['image_metadata']).content
            else:
                from .artwork import banner
                content = banner(article['desk'], article)
                if hashlib.sha256(content).hexdigest() != article.get('image_sha256'):
                    content = banner(article['desk'])
            if hashlib.sha256(content).hexdigest() != article.get('image_sha256'):
                raise DeliveryError('Original election artwork could not be verified')
            editorial.register_image(post['photo_link'], content, article.get('image_metadata'))
            editorial.record_draft(SimpleNamespace(
                request=SimpleNamespace(method='POST', url=SITE + '/api/v1/posts', body=json.dumps(article['payload'])),
                status_code=201, json=lambda: {'data': post}))
        return post

    def create(self, article):
        from english_guard import validate_english_draft
        validate_english_draft(article['payload'])
        return self.validate(self.request('POST', '/posts', json=article['payload']).get('data'), article)

    def prepare(self, article):
        from news_images import source_article_image, cached_image, image_credit
        from bot_image_guard import ImageRejected
        try:
            source = article.get('source_urls', [])[0]
            reference = source_article_image(source, title=article['payload']['title'])
            content, metadata = cached_image(reference)
        except (ImageRejected, OSError, requests.RequestException, IndexError) as exc:
            raise DeliveryError('The source lead photograph is unavailable; the article remains pending') from exc
        fingerprint = hashlib.sha256(content).hexdigest()
        cache = self.cache.parent / f'image-{self.user_id}-{fingerprint[:16]}.json'
        if cache.exists():
            path = json.loads(cache.read_text())['url']
        else:
            result = self.request('POST', '/media/images', files={'image': (fingerprint + '.jpg', content, 'image/jpeg')})
            path = result.get('data', {}).get('url')
        if not isinstance(path, str) or not re.fullmatch(r'/static/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:webp|jpg|jpeg|png)', path):
            raise DeliveryError('Site did not confirm the original banner upload')
        atomic_write(cache, json.dumps(dict(url=path)))
        article['payload']['photo_link'] = path
        article['image_origin'] = 'source-article-photograph'
        article['image_reference'] = reference
        article['image_sha256'] = fingerprint
        article['image_metadata'] = metadata
        article['payload']['content'] = article['payload']['content'].split('<p class="editorial-photo-credit">', 1)[0] + image_credit(metadata)
        from AUDITORIA import editorial
        editorial.register_image(path, content, metadata)
        if editorial.record_draft not in self.session.hooks['response']:
            self.session.hooks['response'].append(editorial.record_draft)

    def current(self, identifier, article):
        return self.validate(self.request('GET', f'/posts/{identifier}').get('data'), article)

    def publish(self, identifier, article):
        self.request('POST', f'/posts/{identifier}/publish', json={})
        post = self.current(identifier, article)
        if not post['published']:
            raise DeliveryError('Publication has not been confirmed')
        return post

    def recover(self, article):
        import http.cookiejar
        from .common import ROOT
        cookies = ROOT.parent / '.private/session.cookies'
        if cookies.exists():
            reader = requests.Session()
            try:
                jar = http.cookiejar.MozillaCookieJar(str(cookies))
                jar.load(ignore_discard=True, ignore_expires=True)
                for cookie in jar:
                    if cookie.expires == 0:
                        cookie.expires, cookie.discard = None, True
                reader.cookies.update(jar)
                for page in range(1, 101):
                    response = reader.get(SITE + f'/admin/users/{self.user_id}/posts',
                                          params={'page': page}, timeout=(10, 30), allow_redirects=False)
                    if response.status_code != 200:
                        break
                    soup = BeautifulSoup(response.text, 'html.parser')
                    for card in soup.select('.manager-post-card'):
                        if not any(a.get('href') == '/blog/' + article['payload']['url'] for a in card.select('a[href]')):
                            continue
                        form = card.select_one('form[action*="toggle_publish"]')
                        if form and re.fullmatch(r'/admin/post/\d+/toggle_publish', form['action']):
                            return self.current(int(form['action'].split('/')[3]), article)
                    if not soup.select_one(f'a[href$="page={page + 1}"]'):
                        break
            except (OSError, requests.RequestException):
                pass
            finally:
                reader.close()
        # Public article list can recover a response lost after publication.
        for page in range(1, 51):
            data = self.request('GET', '/posts', params={'page': page})
            for post in data.get('data', []):
                if post.get('url') == article['payload']['url']:
                    return self.current(post['id'], article)
            if page >= data.get('pages', 1):
                break
        raise DeliveryError('Unconfirmed draft creation: reconcile its remote ID before retrying')

    def close(self):
        self.session.close()


def setup(store):
    store.db.execute('''CREATE TABLE IF NOT EXISTS deliveries (
        key TEXT PRIMARY KEY, desk TEXT NOT NULL, email TEXT NOT NULL,
        article TEXT NOT NULL, status TEXT NOT NULL, remote_id INTEGER,
        attempted TEXT NOT NULL, confirmed TEXT, error TEXT)''')
    store.db.commit()


def deliver(store, candidates, desk, accounts, private, output, limit=1, client_factory=Client):
    setup(store)
    sent = 0
    pending = [dict(r) for r in store.db.execute(
        "SELECT * FROM deliveries WHERE desk=? AND status NOT IN ('published','draft') ORDER BY attempted", (desk,))]
    known = {r[0] for r in store.db.execute('SELECT key FROM deliveries')}
    by_key = {a['key']: a for a in candidates}
    work = [(by_key.get(r['key'], json.loads(r['article'])) if r['status'] == 'rejected' else json.loads(r['article']), r)
            for r in pending]
    # Never send more than one briefing per UTC day, including uncertain attempts.
    daily_used = desk == 'boletin' and store.db.execute(
        'SELECT 1 FROM deliveries WHERE desk=? AND attempted>=?', (desk, now()[:10])).fetchone()
    if not daily_used:
        work += [(a, None) for a in candidates if a['key'] not in known]
    for article, previous in work[:limit]:
        selected = next((a for a in accounts if previous and a.email == previous['email']), None)
        if previous and selected is None:
            raise DeliveryError('The account for a pending article is missing from users.txt')
        if not selected:
            selected = accounts[int(digest(article['key'])[:8], 16) % len(accounts)]
        client = client_factory(selected, private)
        creating_request = False
        try:
            client.login()  # Authentication errors do not reserve an article.
            if not previous or previous['status'] == 'rejected':
                client.prepare(article)
                atomic_write(Path(output) / (article['payload']['url'] + '.json'), json.dumps(article, indent=2) + '\n')
                with store.db:
                    store.db.execute('INSERT OR REPLACE INTO deliveries VALUES (?,?,?,?,?,NULL,?,NULL,NULL)',
                                     (article['key'], desk, selected.email, json.dumps(article), 'creating', now()))
                creating_request = True
                post = client.create(article)
                creating_request = False
            elif previous['remote_id']:
                post = client.current(previous['remote_id'], article)
            else:
                post = client.recover(article)
            with store.db:
                store.db.execute("UPDATE deliveries SET remote_id=?,status=?,confirmed=?,error=NULL WHERE key=?",
                                 (post['id'], 'published' if post['published'] else 'draft', now(), article['key']))
            sent += 1
            print(now(), desk, 'Article already published' if post['published'] else 'Draft queued for ten-minute publisher', post['id'], flush=True)
        except Rejected as exc:
            with store.db:
                store.db.execute("UPDATE deliveries SET status=CASE WHEN ? AND remote_id IS NULL THEN 'rejected' ELSE status END,error=? WHERE key=?",
                                 (creating_request, str(exc), article['key']))
            raise
        except DeliveryError as exc:
            with store.db:
                store.db.execute('UPDATE deliveries SET error=? WHERE key=?', (str(exc), article['key']))
            raise
        finally:
            client.close()
    return sent
