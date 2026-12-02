"""Conteos del publicador de diez minutos: historial local y cola del sitio."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, time as day_time, timedelta, timezone
from pathlib import Path
import re
import sqlite3
import threading
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests
import responses

BOT = 'bot_publica_10min'
DEFAULT_TIMEZONE = 'America/Los_Angeles'


def daily_publications(root, zone=DEFAULT_TIMEZONE, now=None):
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(zone))
    start = datetime.combine(local.date(), day_time.min, tzinfo=ZoneInfo(zone))
    end = start + timedelta(days=1)
    result = dict(date=local.date().isoformat(), timezone=zone, published_today=None, uncertain=None, error=None)
    database = Path(root) / '.private' / 'state.sqlite3'
    try:
        # Solo la base del publicador de diez minutos; nunca crear otra base.
        with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            rows = dict(db.execute(
                'SELECT status, COUNT(DISTINCT post_id) FROM attempts '
                'WHERE attempted >= ? AND attempted < ? GROUP BY status',
                (start.timestamp(), end.timestamp())))
        result.update(published_today=rows.get('published', 0), uncertain=rows.get('uncertain', 0))
    except sqlite3.Error:
        result['error'] = 'No se pudo leer el historial del publicador de cada 10 minutos.'
    return result


def publisher_cookies(root):
    root = Path(root)
    private = root / '.private'
    source = private / 'session.cookies'
    if not source.is_file():
        source = root.parent / 'bot_publica' / '.private' / 'session.cookies'
    saved = private / 'bot.cookies'
    if not source.is_file():
        raise ValueError('Renueva la sesión administradora para consultar los borradores.')
    return source if not saved.is_file() or source.stat().st_mtime > saved.stat().st_mtime else saved


def pages(client, first):
    """Seguir únicamente páginas de la misma lista, sin controles de escritura."""
    path, visited = first, set()
    root = urlsplit(first).path
    while path:
        if path in visited or len(visited) >= 1000:
            raise ValueError('La lista cambió durante la consulta; vuelve a actualizar los borradores.')
        visited.add(path)
        page = client.page('GET', path)
        if page.select_one('input[name=password]'):
            raise ValueError('Renueva la sesión administradora para consultar los borradores.')
        yield page
        link = page.select_one('a[rel~=next]')
        path = link.get('href') if link else None
        if path:
            parsed = urlsplit(responses.safe_url(path))
            if parsed.path != root or not re.fullmatch(r'page=\d+', parsed.query):
                raise ValueError('No se pudo recorrer la lista de artículos de forma completa.')
            path = parsed.path + '?' + parsed.query


def draft_inventory(client):
    from publication_policy import ALLOWED_ROLES, merge_roles, user_roles

    users = {}
    for page in pages(client, '/admin/users'):
        if not page.select_one('.user-list'):
            raise ValueError('Renueva la sesión administradora para consultar los borradores.')
        merge_roles(users, user_roles(page))
    articles, drafts = set(), set()
    for user in sorted(users):
        if users[user] not in ALLOWED_ROLES:
            continue
        for page in pages(client, user):
            if not page.select_one('.manager-post-list, .manager-empty') and not any(
                    "'s posts" in heading.get_text() for heading in page.select('h1')):
                raise ValueError('El sitio no devolvió una lista de artículos reconocible.')
            for card in page.select('.manager-post-card'):
                forms = [(form, re.fullmatch(r'/admin/post/(\d+)/toggle_publish', form.get('action', '')))
                         for form in card.select('form[action]')]
                forms = [(form, match) for form, match in forms if match]
                if len(forms) != 1:
                    raise ValueError('Hay un artículo cuyo estado no se pudo confirmar.')
                form, match = forms[0]
                identifier = match[1]
                if identifier in articles:
                    raise ValueError('El inventario cambió durante la consulta; vuelve a actualizar.')
                articles.add(identifier)
                button = form.select_one('button')
                label = button.get_text(' ', strip=True) if button else ''
                if label == 'Publish':
                    drafts.add(identifier)
                elif label != 'Unpublish':
                    raise ValueError('Hay un artículo cuyo estado no se pudo confirmar.')
    return len(drafts)


def fetch_drafts(root):
    client = responses.Moderation(session_cookies=str(publisher_cookies(root)))
    try:
        client.login()
        return draft_inventory(client)
    finally:
        client.session.close()


class Statistics:
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.lock = threading.Lock()
        self.next_refresh = 0
        self.refreshing = False
        self.drafts = dict(count=None, checked_at=None, error=None, stale=False)

    def _refresh(self, root):
        try:
            count = fetch_drafts(root)
            updated = dict(count=count, checked_at=datetime.now(timezone.utc).isoformat(), error=None, stale=False)
        except (OSError, ValueError, requests.RequestException):
            updated = dict(error='No se pudo consultar la cola. Revisa la conexión y renueva la sesión administradora del publicador.', stale=True)
        except Exception:
            updated = dict(error='No se pudo completar la consulta de borradores.', stale=True)
        with self.lock:
            self.drafts.update(updated)
            self.refreshing = False
            self.next_refresh = time.monotonic() + 300

    def snapshot(self, root, zone=DEFAULT_TIMEZONE, force=False):
        daily = daily_publications(root, zone)
        with self.lock:
            if not self.refreshing and (force or time.monotonic() >= self.next_refresh):
                self.refreshing = True
                self.pool.submit(self._refresh, root)
            return dict(bot=BOT, daily=daily, drafts={**self.drafts, 'refreshing': self.refreshing})
