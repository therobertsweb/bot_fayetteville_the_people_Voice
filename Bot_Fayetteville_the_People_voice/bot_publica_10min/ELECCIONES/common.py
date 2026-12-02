import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit, urljoin

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
UTC = timezone.utc


def now():
    return datetime.now(UTC).isoformat(timespec='seconds')


def plain(value):
    return ' '.join(BeautifulSoup(value or '', 'html.parser').get_text(' ', strip=True).split())


def canonical(url):
    p = urlsplit(url)
    if p.scheme not in ('https', 'http') or not p.hostname or p.username or p.password:
        raise ValueError('URL de fuente inválida')
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith('utm_') and k.lower() not in ('fbclid', 'gclid')]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path or '/', urlencode(query), ''))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def atomic_write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            out.write(content)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class Fetcher:
    """GET únicamente; no credenciales, formularios ni publicación remota."""
    def __init__(self):
        self.session = requests.Session()
        self.session.headers['User-Agent'] = 'ArkansasElectionMonitor/1.0 (news discovery; hourly)'

    def get(self, url):
        original_host = urlsplit(canonical(url)).hostname
        for _ in range(4):
            with self.session.get(url, timeout=(10, 30), stream=True, allow_redirects=False) as response:
                if response.is_redirect:
                    target = urljoin(url, response.headers['Location'])
                    parsed = urlsplit(canonical(target))
                    if parsed.scheme != 'https' or parsed.hostname != original_host:
                        raise ValueError('Redirección fuera de la fuente; revisar configuración')
                    url = target
                    continue
                response.raise_for_status()
                body = bytearray()
                for chunk in response.iter_content(65536):
                    body.extend(chunk)
                    if len(body) > 5_000_000:
                        raise ValueError('Respuesta demasiado grande')
                return bytes(body)
        raise ValueError('Demasiadas redirecciones')


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA busy_timeout=5000')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS items (
                key TEXT PRIMARY KEY, source_id TEXT NOT NULL, url TEXT NOT NULL,
                title TEXT NOT NULL, published_at TEXT, first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL, fingerprint TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, source_id TEXT NOT NULL, kind TEXT NOT NULL,
                observed_at TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sources (
                id TEXT PRIMARY KEY, last_attempt TEXT, last_success TEXT,
                error TEXT, snapshot TEXT);
        ''')

    def state(self, source_id):
        row = self.db.execute('SELECT * FROM sources WHERE id=?', (source_id,)).fetchone()
        return dict(row) if row else {}

    def health(self, source_id, error=None, snapshot=None):
        old = self.state(source_id)
        stamp = now()
        self.db.execute('INSERT OR REPLACE INTO sources VALUES (?, ?, ?, ?, ?)',
                        (source_id, stamp, old.get('last_success') if error else stamp,
                         error, snapshot if snapshot is not None else old.get('snapshot')))

    def event(self, source_id, kind, payload):
        self.db.execute('INSERT INTO events(source_id,kind,observed_at,payload) VALUES(?,?,?,?)',
                        (source_id, kind, now(), json.dumps(payload, ensure_ascii=False)))

    def news(self, source, item):
        # URL global: la misma noticia en dos canales no se duplica.
        key = digest(item['url'])
        old = self.db.execute('SELECT * FROM items WHERE key=?', (key,)).fetchone()
        fingerprint = digest(json.dumps(item, sort_keys=True, ensure_ascii=False))
        stamp = now()
        if old and old['fingerprint'] == fingerprint:
            self.db.execute('UPDATE items SET last_seen=? WHERE key=?', (stamp, key))
            return 0
        if old and old['source_id'] != source['id']:
            return 0
        self.db.execute('INSERT OR REPLACE INTO items VALUES(?,?,?,?,?,?,?,?,?)',
                        (key, source['id'], item['url'], item['title'], item['published_at'],
                         old['first_seen'] if old else stamp, stamp, fingerprint,
                         json.dumps(item, ensure_ascii=False)))
        self.event(source['id'], 'noticia_actualizada' if old else 'noticia', item)
        return 1

    def close(self):
        self.db.close()
