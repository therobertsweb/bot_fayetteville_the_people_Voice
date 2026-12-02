"""Read-only authenticated inspection. Does not create or publish articles."""
import html
from http.cookiejar import CookieJar
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, Request, HTTPRedirectHandler

ROOT = Path(__file__).resolve().parent
BASE = 'https://fayettevillethepeoplevoice.com'


class SameOriginRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).netloc != urlsplit(BASE).netloc or urlsplit(newurl).scheme != 'https':
            raise ValueError('Cross-origin redirect blocked')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Inputs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inputs = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'input' and attrs.get('name'):
            self.inputs[attrs['name']] = attrs.get('value', '')


def login():
    email, password = (ROOT / 'user_password.txt').read_text().strip().split('|', 1)
    opener = build_opener(HTTPCookieProcessor(CookieJar()), SameOriginRedirect())
    opener.addheaders = [('User-Agent', 'Mozilla/5.0'), ('Accept', 'text/html,application/json')]
    page = opener.open(BASE + '/auth/login', timeout=30).read().decode()
    parser = Inputs()
    parser.feed(page)
    token = parser.inputs.get('csrf_token')
    if not token:
        raise ValueError('Missing login CSRF token')
    payload = urlencode({'email': email.strip(), 'password': password, 'csrf_token': token}).encode()
    with opener.open(Request(BASE + '/auth/login', data=payload,
                             headers={'Referer': BASE + '/auth/login', 'Origin': BASE}), timeout=30) as response:
        page = response.read().decode()
        final_url = response.url
    if '/auth/login' in final_url or '/auth/logout' not in page:
        raise ValueError('Login could not be verified')
    return opener, page, final_url


def summarize(page):
    print('Links:', sorted(set(html.unescape(x) for x in re.findall(r'href=[\"\']([^\"\']+)', page)
                               if x.startswith('/') and not x.startswith('/static/'))))
    print('Scripts:', re.findall(r'<script[^>]*src=[\"\']([^\"\']+)', page))
    for line in page.splitlines():
        if any(x in line for x in ['fetch(', '/api/', '<form', 'name="', 'name=\'']):
            line = re.sub(r'value=[\"\'][^\"\']*[\"\']', 'value="[REDACTED]"', line)
            if 'token' not in line.lower() and 'password' not in line.lower():
                print(line[:500])


if __name__ == '__main__':
    import sys
    try:
        opener, page, final_url = login()
        print('Login verified; destination:', urlsplit(final_url).path)
        if len(sys.argv) > 1:
            path = sys.argv[1]
            if not path.startswith('/') or path.startswith('//'):
                raise ValueError('Expected same-origin path')
            page = opener.open(BASE + path, timeout=30).read().decode()
        folder = ROOT / 'data' / 'inspection'
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / 'page.html'
        target.write_text(page)
        target.chmod(0o600)
        summarize(page)
    except Exception as exc:
        print('Inspection failed:', type(exc).__name__, getattr(exc, 'code', ''))
        sys.exit(1)
