"""Replace election covers with verified real photos, preserving article status."""
import argparse
from copy import deepcopy
import fcntl
import json
from pathlib import Path
import sqlite3
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ELECCIONES.accounts import read_accounts
from ELECCIONES.common import ROOT, atomic_write, now
from ELECCIONES.publishing import Client, equivalent_content
from ELECCIONES.photographs import PhotoLibrary, credit
from AUDITORIA import editorial
from reviewed_adapter import Client as Administrator


def refreshed_payload(post, article, photograph, original=None):
    baseline = original or article
    if (post['url'] != baseline['payload']['url']
            or post['title'] != baseline['payload']['title']
            or not equivalent_content(post['content'], baseline['payload']['content'])):
        raise RuntimeError('The article changed since delivery; review before updating its cover')
    keys = ('url', 'title', 'title_2', 'title_3', 'subtitle', 'subtitle_2', 'content',
            'photo_link', 'categories', 'info', 'tag_1', 'tag_2')
    payload = {k: post[k] for k in keys if k in post}
    payload.update(photo_link=article['payload']['photo_link'],
        content=post['content'].split('<p class="editorial-photo-credit">', 1)[0] + credit(photograph.metadata))
    return payload


def verify_update(before, after, payload):
    if (after.get('id') != before['id'] or after.get('author', {}).get('id') != before['author']['id']
            or after.get('published') is not before['published']
            or after.get('photo_link') != payload['photo_link']
            or not equivalent_content(after.get('content'), payload['content'])):
        raise RuntimeError('The site did not confirm the cover replacement and unchanged publication status')
    for key in ('url', 'title', 'title_2', 'title_3', 'subtitle', 'subtitle_2', 'categories', 'tag_1', 'tag_2', 'info'):
        if (after.get(key) or '') != (before.get(key) or ''):
            raise RuntimeError('An unrelated article field changed: ' + key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--ids', nargs='*', type=int)
    args = parser.parse_args()
    accounts = {a.email: a for a in read_accounts(ROOT / 'users.txt')}
    private = ROOT / '.private'
    backup = private / 'photo-refresh'
    backup.mkdir(mode=0o700, exist_ok=True)
    admin = Administrator()
    db = sqlite3.connect(private / 'elecciones.sqlite3')
    db.row_factory = sqlite3.Row
    rows = [dict(r) for r in db.execute('SELECT * FROM deliveries WHERE remote_id IS NOT NULL ORDER BY attempted DESC')]
    if args.ids:
        rows = [r for r in rows if r['remote_id'] in args.ids]
    with (ROOT.parent / '.private/reviewed-publication.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for row in rows:
            original = json.loads(row['article'])
            if original.get('image_origin') == 'licensed-editorial-photograph':
                print('ALREADY UPDATED', row['remote_id'], flush=True)
                continue
            article = deepcopy(original)
            identifier = row['remote_id']
            author = Client(accounts[row['email']], private)
            try:
                author.login()
                listing = admin.api('GET', f'/admin/posts?cursor={identifier-1}&limit=1')['data']
                before = next(p for p in listing if p['id'] == identifier)
                if before['author']['id'] != author.user_id:
                    raise RuntimeError('Article ownership does not match its delivery account')
                # Compare the original article before uploading or changing anything.
                if not equivalent_content(before['content'], original['payload']['content']) or before['url'] != original['payload']['url']:
                    raise RuntimeError('The article no longer matches its delivery record')
                snapshot = backup / f'{identifier}-before.json'
                if not snapshot.exists():
                    atomic_write(snapshot, json.dumps(dict(post=before, delivery=row), indent=2))
                photo = PhotoLibrary().choose(article)
                if not args.apply:
                    print('READY', identifier, photo.metadata['subject'], photo.metadata['source_url'], flush=True)
                    continue
                author.prepare(article)
                payload = refreshed_payload(before, article, photo, original)
                from english_guard import validate_english_draft
                validate_english_draft(payload)
                # One update request. A lost response is reconciled by reading the post.
                admin.login()
                # The administrator endpoint accepts editorial fields, action,
                # operation_id and version. Slug, owner and status are read-only here.
                wire = {k: (v if v is not None else '') for k, v in payload.items() if k != 'url'}
                wire.update(action='update', version=before['version'],
                    operation_id=str(uuid.uuid5(uuid.NAMESPACE_URL, str(identifier) + ':' + article['image_sha256'])))
                response = admin.session.post(editorial.SITE + f'/api/v1/admin/posts/{identifier}',
                    json=wire, timeout=(10, 40), allow_redirects=False)
                if response.status_code != 200:
                    message = json.dumps(response.json().get('error', {}))[:2000]
                    raise RuntimeError(f'Cover update returned HTTP {response.status_code}: {message}')
                listing = admin.api('GET', f'/admin/posts?cursor={identifier-1}&limit=1')['data']
                after = next(p for p in listing if p['id'] == identifier)
                verify_update(before, after, payload)
                article['payload'].update({k: after[k] for k in article['payload'] if k in after})
                article['payload']['content'] = after['content']
                with editorial.database() as ledger:
                    ledger.execute('INSERT OR REPLACE INTO articles VALUES(?,?,?,?,?,?,?,?,?)',
                        (identifier, after['author']['id'], after['url'], after['title'], after['categories'],
                         after['content'], after['photo_link'], now(), int(after['published'])))
                with db:
                    db.execute('UPDATE deliveries SET article=?,status=? WHERE key=?',
                        (json.dumps(article), 'published' if after['published'] else 'draft', row['key']))
                atomic_write(backup / f'{identifier}-after.json', json.dumps(after, indent=2))
                print('UPDATED', identifier, 'published=' + str(after['published']), photo.metadata['subject'], flush=True)
            finally:
                author.close()
    db.close()


if __name__ == '__main__':
    main()
