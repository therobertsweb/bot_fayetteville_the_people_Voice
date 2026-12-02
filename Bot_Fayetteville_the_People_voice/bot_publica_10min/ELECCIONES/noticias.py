from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
import re
import xml.etree.ElementTree as ET

from .common import UTC, canonical, plain

ELECTION = re.compile(r'\b(elections?|vot(?:e|es|ed|ers?|ing)|ballots?|candidates?|'
                      r'campaigns?|midterms?|primar(?:y|ies)|runoffs?|redistricting|'
                      r'polling|electoral|elecciones|votaci[oó]n)\b', re.I)
LOCAL = re.compile(r'\b(arkansas|arkansans?|fayetteville|bentonville|springdale|'
                   r'little rock|washington county|benton county|pulaski county|ozarks)\b', re.I)


def date_value(value):
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (ValueError, TypeError, OverflowError):
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def parse_feed(body, max_age_days=30, clock=None, electoral_feed=False):
    if b'<!DOCTYPE' in body.upper() or b'<!ENTITY' in body.upper():
        raise ValueError('DTD no admitido en el canal')
    root = ET.fromstring(body)
    local = lambda tag: tag.rsplit('}', 1)[-1]
    if local(root.tag) not in ('rss', 'feed', 'RDF'):
        raise ValueError('La respuesta no es un canal RSS/Atom')
    stamp = clock or datetime.now(UTC)
    result = []
    entries = [e for e in root.iter() if local(e.tag) in ('item', 'entry')]
    # Un canal vacío se considera incidencia, no una comprobación satisfactoria.
    if not entries:
        raise ValueError('Canal vacío; comprobar que la fuente sigue funcionando')
    for entry in entries:
        fields = {local(e.tag): e for e in entry}
        def text(name):
            return ''.join(fields[name].itertext()).strip() if name in fields else ''
        title = plain(text('title'))
        summary = plain(text('description') or text('summary'))
        if not title or not (electoral_feed or ELECTION.search(title + ' ' + summary)):
            continue
        links = [e for e in entry if local(e.tag) == 'link' and e.get('rel', 'alternate') == 'alternate']
        url = (links[0].get('href') or links[0].text or '') if links else ''
        try:
            url = canonical(url.strip())
        except ValueError:
            continue
        published = date_value(text('pubDate') or text('published'))
        # No confundir updated con la fecha original de publicación.
        if published and (published < stamp - timedelta(days=max_age_days) or published > stamp + timedelta(minutes=5)):
            continue
        result.append(dict(title=title, url=url, published_at=published.isoformat() if published else None,
                           summary=summary[:500], scope='Arkansas' if LOCAL.search(title + ' ' + summary)
                           else 'Election context; location unverified',
                           result_status='Unclassified; not a certified result'))
    return result


def collect(source, body, store, max_age_days):
    items = parse_feed(body, max_age_days, electoral_feed=source.get('electoral_feed', False))
    count = sum(store.news(source, item) for item in items)
    store.health(source['id'])
    return count
