"""Restricted client for creating and reading drafts on Fayetteville The People Voice."""
import json
import os
from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, HTTPCookieProcessor
from http.cookiejar import CookieJar

BASE = 'https://fayettevillethepeoplevoice.com'


class DeliveryError(ValueError):
    pass


class SameOriginRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != 'https' or parsed.netloc != urlsplit(BASE).netloc:
            raise DeliveryError('The site redirected outside its own domain.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class LoginInputs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.csrf = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'input' and attrs.get('name') == 'csrf_token':
            self.csrf = attrs.get('value')


def credentials(root):
    email, password = os.environ.get('FTPV_EMAIL'), os.environ.get('FTPV_PASSWORD')
    if email and password:
        return email, password
    path = Path(root) / 'user_password.txt'
    if not path.exists():
        raise DeliveryError('Configure FTPV_EMAIL and FTPV_PASSWORD or user_password.txt.')
    parts = path.read_text().strip().split('|', 1)
    if len(parts) != 2 or not all(parts):
        raise DeliveryError('Invalid credential file format.')
    return parts[0].strip(), parts[1]


class DraftClient:
    def __init__(self, root):
        self.root = Path(root)
        self.opener = build_opener(SameOriginRedirect())
        self.token = None
        self.user_id = None

    def request(self, path, payload=None):
        allowed = path in ('/auth/login', '/posts') if payload is not None else bool(
            re.fullmatch(r'/posts/[1-9][0-9]*', path))
        if not allowed:
            raise DeliveryError('Only draft creation and readback are permitted.')
        body = json.dumps(payload).encode() if payload is not None else None
        if body and len(body) > 256 * 1024:
            raise DeliveryError('Draft exceeds the API body limit.')
        headers = {'Accept': 'application/json', 'Content-Type': 'application/json',
                   'User-Agent': 'Mozilla/5.0'}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        try:
            with self.opener.open(Request(BASE + '/api/v1' + path, data=body,
                                          headers=headers), timeout=45) as response:
                return json.load(response)
        except HTTPError as exc:
            raise DeliveryError(f'Draft API returned HTTP {exc.code}.') from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise DeliveryError('Could not confirm the Draft API response.') from None

    def login(self):
        email, password = credentials(self.root)
        result = self.request('/auth/login', {'email': email, 'password': password})
        if not result.get('access_token') or not result.get('user', {}).get('can_publish'):
            raise DeliveryError('Account cannot create drafts.')
        self.token = result['access_token']
        self.user_id = result['user']['id']

    def find_owned_draft(self, slug):
        """Read the account's editor list, then verify a matching post by API."""
        email, password = credentials(self.root)
        opener = build_opener(HTTPCookieProcessor(CookieJar()), SameOriginRedirect())
        page = opener.open(Request(BASE + '/auth/login', headers={'User-Agent': 'Mozilla/5.0'}),
                           timeout=30).read().decode('utf-8', 'replace')
        inputs = LoginInputs()
        inputs.feed(page)
        if not inputs.csrf:
            raise DeliveryError('Could not read the account login form.')
        data = urlencode({'email': email, 'password': password,
                          'csrf_token': inputs.csrf}).encode()
        opener.open(Request(BASE + '/auth/login', data=data,
                            headers={'User-Agent': 'Mozilla/5.0', 'Referer': BASE + '/auth/login'}),
                    timeout=30).read(100_000)
        page = opener.open(Request(BASE + '/post/posts', headers={'User-Agent': 'Mozilla/5.0'}),
                           timeout=30).read(3_000_000).decode('utf-8', 'replace')
        for row in re.findall(r'<tr\b[^>]*>.*?</tr>', page, re.S | re.I):
            if f'/blog/{slug}"' in row or f"/blog/{slug}'" in row:
                match = re.search(r'/post/update/(\d+)', row)
                if match:
                    return self.request('/posts/' + match.group(1)).get('data')
        return None


def verify(remote, payload, user_id):
    if remote.get('published') is not False:
        raise DeliveryError('The API did not confirm an unpublished draft.')
    if remote.get('author', {}).get('id') != user_id:
        raise DeliveryError('The draft author does not match the account.')
    if not isinstance(remote.get('id'), int) or isinstance(remote['id'], bool) or remote['id'] <= 0:
        raise DeliveryError('Invalid remote draft ID.')
    if any(remote.get(field) != payload[field] for field in ('url', 'title', 'content', 'photo_link')):
        raise DeliveryError('Remote draft differs from the submitted content.')
