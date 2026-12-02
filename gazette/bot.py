"""Curate NWA Gazette headlines into sourced briefs and a link roundup."""
import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

from discovery import discover
from draft_client import DraftClient, DeliveryError, verify

ROOT = Path(__file__).resolve().parent
LOCAL = ZoneInfo('America/Chicago')
AUTOMATION_LABEL = re.compile(
    r'\b(?:automated[\s-]*(?:bot|reply|response)|bot[\s-]+(?:reply|response)|'
    r'ai[\s-]*generated|(?:as\s+an?|i\s+am|i[’\']m)\s+(?:an?\s+)?'
    r'(?:ai|bot|robot|language\s+model|artificial\s+intelligence))\b', re.IGNORECASE)


def validate_text(value):
    plain = html.unescape(re.sub(r'<[^>]*>', ' ', value))
    if not plain.strip() or AUTOMATION_LABEL.search(plain):
        raise ValueError('Draft contains empty text or an automation label.')
    return value


def data_dir():
    pointer = ROOT / 'data' / 'service-runtime.json'
    if pointer.exists():
        return Path(json.loads(pointer.read_text())['data_dir'])
    return ROOT / 'data'


def database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute('''CREATE TABLE IF NOT EXISTS drafts (
      key TEXT PRIMARY KEY, kind TEXT NOT NULL, created_at TEXT NOT NULL,
      state TEXT NOT NULL, remote_id INTEGER, payload TEXT NOT NULL)''')
    connection.execute('''CREATE TABLE IF NOT EXISTS links (
      link TEXT PRIMARY KEY, draft_key TEXT NOT NULL REFERENCES drafts(key))''')
    return connection


def slug(key):
    return 'gazette-nwa-' + key


def payload(title, summary, paragraphs, key, config):
    body = ''.join('<p>' + paragraph + '</p>' for paragraph in paragraphs)
    result = {'url': slug(key), 'title': title[:100], 'content': body,
              'photo_link': config['draft_photo_link'], 'title_2': summary[:1000],
              'title_3': title[:1000], 'subtitle_2': summary[:2000],
              'info': 'Local News', 'categories': 'Local News,Community',
              'tag_2': 'Northwest Arkansas'}
    if not result['title'] or not body or len(body) > 100000:
        raise ValueError('Invalid draft content')
    return result


def link_html(item):
    title = html.escape(item['title'])
    link = html.escape(item['link'], quote=True)
    date = datetime.fromisoformat(item['published_at']).astimezone(LOCAL).strftime('%B %-d, %Y')
    return f'<a href="{link}" rel="nofollow">{title}</a> ({date}).'


def case_notes():
    return json.loads((ROOT / 'case_notes.json').read_text())


def sentencing_payload(item, key, config, note):
    if not note or not note.get('title') or not note.get('summary') or len(note.get('paragraphs', [])) < 3:
        raise ValueError('A sentencing article requires reviewed case notes.')
    paragraphs = [html.escape(paragraph) for paragraph in note['paragraphs']]
    paragraphs.append('Source: ' + link_html(item))
    for source in note.get('sources', []):
        if not source['url'].startswith('https://'):
            raise ValueError('Invalid corroborating source URL.')
        paragraphs.append('Additional source: <a href="' + html.escape(source['url'], quote=True) +
                          '" rel="nofollow">' + html.escape(source['label']) + '</a>.')
    return payload(note['title'], note['summary'], paragraphs, key, config)


def roundup_payload(items, key, config, today):
    title = 'Northwest Arkansas Gazette news links — ' + today.strftime('%b %-d, %Y')
    summary = ('Recent Northwest Arkansas stories reported by the Northwest Arkansas '
               'Democrat-Gazette. Follow each link for the original reporting.')
    paragraphs = ['A selection of recent Northwest Arkansas Democrat-Gazette headlines '
                  'and publication dates, indexed by Google News.']
    paragraphs.extend(link_html(item) for item in items)
    return payload(title, summary, paragraphs, key, config)


def prepare(connection, config, discovery, today=None, notes=None):
    today = today or datetime.now(LOCAL).date()
    known = {row[0] for row in connection.execute('SELECT link FROM links')}
    new = [item for item in discovery['items'] if item['link'] not in known]
    notes = case_notes() if notes is None else notes
    sentencing = [item for item in new if item['category'] == 'sentencing_report'
                  and hashlib.sha256(item['link'].encode()).hexdigest()[:24] in notes][:config['max_sentencing_drafts']]
    other = [item for item in new if item not in sentencing][:config['max_roundup_items']]
    candidates = []
    for item in sentencing:
        key = hashlib.sha256(item['link'].encode()).hexdigest()[:24]
        candidates.append((key, 'sentencing_article', sentencing_payload(item, key, config, notes[key]), [item['link']]))
    if config['roundup_enabled'] and other:
        key = 'roundup-' + today.strftime('%Y%m%d')
        if not connection.execute('SELECT 1 FROM drafts WHERE key=?', (key,)).fetchone():
            candidates.append((key, 'roundup', roundup_payload(other, key, config, today),
                               [item['link'] for item in other]))
    with connection:
        for key, kind, draft, links in candidates:
            connection.execute('INSERT INTO drafts VALUES (?, ?, ?, ?, ?, ?)',
                               (key, kind, datetime.now(timezone.utc).isoformat(),
                                'ready', None, json.dumps(draft, ensure_ascii=False)))
            connection.executemany('INSERT INTO links VALUES (?, ?)', [(link, key) for link in links])
    return [key for key, _, _, _ in candidates]


def verify_identity(remote, draft, client):
    if remote.get('published') is not False or remote.get('author', {}).get('id') != client.user_id:
        raise DeliveryError('Remote article is not an owned unpublished draft.')
    if (remote.get('url') != draft['url'] or not isinstance(remote.get('id'), int)
            or isinstance(remote['id'], bool) or remote['id'] <= 0):
        raise DeliveryError('Remote draft identity did not match.')


def send(connection, key, client):
    row = connection.execute('SELECT state, remote_id, payload FROM drafts WHERE key=?', (key,)).fetchone()
    if row is None:
        raise ValueError('Draft not found')
    state, remote_id, encoded = row
    draft = json.loads(encoded)
    for field in ('title', 'title_2', 'title_3', 'subtitle_2', 'content'):
        validate_text(draft[field])
    if state == 'sent':
        return {'key': key, 'status': 'already_sent', 'remote_id': remote_id}
    if not client.token:
        client.login()
    if state == 'ready':
        with connection:
            connection.execute("UPDATE drafts SET state='pending' WHERE key=? AND state='ready'", (key,))
        response = client.request('/posts', draft)
        remote = response.get('data', {})
        verify_identity(remote, draft, client)
        remote_id = remote['id']
        with connection:
            connection.execute('UPDATE drafts SET remote_id=? WHERE key=?', (remote_id, key))
    else:
        remote = (client.request('/posts/' + str(remote_id)).get('data') if remote_id
                  else client.find_owned_draft(draft['url']))
        if remote is None:
            raise DeliveryError('Previous submission is pending; no second POST was attempted.')
        verify_identity(remote, draft, client)
        remote_id = remote['id']
        with connection:
            connection.execute('UPDATE drafts SET remote_id=? WHERE key=?', (remote_id, key))
    remote = client.request('/posts/' + str(remote_id)).get('data', {})
    verify(remote, draft, client.user_id)
    with connection:
        connection.execute("UPDATE drafts SET state='sent', remote_id=? WHERE key=?", (remote_id, key))
    return {'key': key, 'status': 'sent', 'remote_id': remote_id, 'published': False}


def run(config, data, local_only=False):
    data = Path(data)
    data.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    folder = data / 'runs' / run_id
    folder.mkdir(parents=True)
    found = discover(config)
    (folder / 'discovery.json').write_text(json.dumps(found, ensure_ascii=False, indent=2))
    if len(found['feed_errors']) == 2:
        raise ValueError('Both public headline feeds failed; no drafts were created.')
    with database(data / 'bot.sqlite3') as connection:
        keys = prepare(connection, config, found)
        to_send = [row[0] for row in connection.execute(
            "SELECT key FROM drafts WHERE state IN ('ready','pending') ORDER BY created_at LIMIT 20")]
        deliveries = []
        if not local_only and config.get('send_to_drafts', False):
            client = DraftClient(ROOT)
            for key in to_send:
                try:
                    deliveries.append(send(connection, key, client))
                except (DeliveryError, OSError, ValueError) as exc:
                    deliveries.append({'key': key, 'status': 'delivery_error',
                                       'error': str(exc) if isinstance(exc, DeliveryError) else type(exc).__name__})
    result = {'status': 'delivery_errors' if any(x['status'] == 'delivery_error' for x in deliveries)
              else 'drafts_sent' if any(x['status'] == 'sent' for x in deliveries)
              else 'local_drafts_ready' if keys else 'no_new_drafts',
              'created_keys': keys, 'deliveries': deliveries,
              'discovered': len(found['items']), 'sentencing_candidates': sum(
                  x['category'] == 'sentencing_report' for x in found['items']),
              'discovery_file': str(folder / 'discovery.json'), 'feed_errors': found['feed_errors']}
    (folder / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description='NWA Gazette headline curation to Drafts')
    parser.add_argument('command', choices=('run', 'cycle', 'list', 'site-check', 'send-draft'))
    parser.add_argument('key', nargs='?')
    parser.add_argument('--local-only', action='store_true')
    parser.add_argument('--data-dir', type=Path, default=data_dir())
    args = parser.parse_args()
    config = json.loads((ROOT / 'config.json').read_text())
    if args.command == 'site-check':
        client = DraftClient(ROOT)
        client.login()
        result = {'login': 'verified', 'drafts_only': True}
    elif args.command == 'list':
        with database(args.data_dir / 'bot.sqlite3') as connection:
            result = [dict(zip(('key','kind','state','remote_id'), row)) for row in connection.execute(
                'SELECT key, kind, state, remote_id FROM drafts ORDER BY created_at DESC')]
    elif args.command == 'send-draft':
        if not args.key:
            parser.error('send-draft requires a key')
        with database(args.data_dir / 'bot.sqlite3') as connection:
            result = send(connection, args.key, DraftClient(ROOT))
    elif args.command == 'cycle':
        from worker import cycle
        return cycle(args.data_dir)
    else:
        result = run(config, args.data_dir, args.local_only)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
