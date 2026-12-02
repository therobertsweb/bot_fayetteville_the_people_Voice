"""Replace the first three unpublished Gazette link drafts with reviewed briefs."""
from http.cookiejar import CookieJar
from html.parser import HTMLParser
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, Request

from bot import ROOT, case_notes, data_dir, sentencing_payload
from draft_client import BASE, DraftClient, DeliveryError, SameOriginRedirect, credentials, verify


class TokenParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.csrf = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'input' and values.get('name') == 'csrf_token':
            self.csrf = values.get('value')


def editor_session():
    opener = build_opener(HTTPCookieProcessor(CookieJar()), SameOriginRedirect())
    email, password = credentials(ROOT)
    page = opener.open(Request(BASE + '/auth/login', headers={'User-Agent': 'Mozilla/5.0'}),
                       timeout=30).read().decode('utf-8', 'replace')
    parser = TokenParser()
    parser.feed(page)
    if not parser.csrf:
        raise DeliveryError('Login form is missing CSRF token.')
    body = urlencode({'email': email, 'password': password, 'csrf_token': parser.csrf}).encode()
    opener.open(Request(BASE + '/auth/login', data=body,
                        headers={'User-Agent': 'Mozilla/5.0', 'Referer': BASE + '/auth/login'}),
                timeout=30).read(100_000)
    return opener


def editor_token(opener, remote_id):
    page = opener.open(Request(BASE + '/post/update/' + str(remote_id),
                               headers={'User-Agent': 'Mozilla/5.0'}), timeout=30).read().decode('utf-8', 'replace')
    if '<form class="post-editor-form"' not in page:
        raise DeliveryError('Editor form was not available.')
    parser = TokenParser()
    parser.feed(page)
    if not parser.csrf:
        raise DeliveryError('Editor CSRF token was not available.')
    return parser.csrf


def discovered_items(data):
    items = {}
    for path in sorted((data / 'runs').glob('*/discovery.json')):
        for item in json.loads(path.read_text()).get('items', []):
            items[item['link']] = item
    return items


def main():
    data = data_dir()
    notes = case_notes()
    found = discovered_items(data)
    config = json.loads((ROOT / 'config.json').read_text())
    client = DraftClient(ROOT)
    client.login()
    with sqlite3.connect(data / 'bot.sqlite3') as db:
        plans = []
        for key, note in notes.items():
            row = db.execute('SELECT state, remote_id FROM drafts WHERE key=?', (key,)).fetchone()
            link_row = db.execute('SELECT link FROM links WHERE draft_key=?', (key,)).fetchone()
            if not row or row[0] != 'sent' or not row[1] or not link_row or link_row[0] not in found:
                raise DeliveryError('Existing draft or discovery evidence is missing for ' + key)
            draft = sentencing_payload(found[link_row[0]], key, config, note)
            remote = client.request('/posts/' + str(row[1])).get('data', {})
            if remote.get('published') is not False or remote.get('author', {}).get('id') != client.user_id:
                raise DeliveryError('Draft is published or belongs to another author: ' + key)
            if remote.get('url') != draft['url']:
                raise DeliveryError('Remote slug mismatch: ' + key)
            plans.append((key, row[1], draft))
        opener = editor_session()
        changed = []
        for key, remote_id, draft in plans:
            csrf = editor_token(opener, remote_id)
            fields = {name: draft[name] for name in ('title', 'tag_2', 'info', 'title_2',
                                                    'title_3', 'subtitle_2', 'categories')}
            fields.update({'ckeditor': draft['content'], 'csrf_token': csrf})
            body = urlencode(fields).encode()
            opener.open(Request(BASE + '/post/update/' + str(remote_id), data=body,
                                headers={'Content-Type': 'application/x-www-form-urlencoded',
                                         'User-Agent': 'Mozilla/5.0',
                                         'Referer': BASE + '/post/update/' + str(remote_id)}), timeout=45).read(100_000)
            remote = client.request('/posts/' + str(remote_id)).get('data', {})
            verify(remote, draft, client.user_id)
            with db:
                db.execute('UPDATE drafts SET kind=?, payload=? WHERE key=?',
                           ('sentencing_article', json.dumps(draft, ensure_ascii=False), key))
            changed.append({'id': remote_id, 'title': draft['title'], 'published': False})
    print(json.dumps(changed, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
