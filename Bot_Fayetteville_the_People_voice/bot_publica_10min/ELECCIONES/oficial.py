import json
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .common import canonical


def snapshot(source, body):
    soup = BeautifulSoup(body, 'html.parser')
    area = soup.select_one(source['selector'])
    if area is None:
        raise ValueError('El contenido oficial cambió de estructura')
    for element in area.select('script, style, nav, footer, form, noscript'):
        element.decompose()
    text = ' '.join(area.get_text(' ', strip=True).split())
    if len(text) < 100:
        raise ValueError('Contenido oficial vacío o incompleto')
    links = set()
    for anchor in area.select('a[href]'):
        href = anchor['href']
        if href.startswith(('#', 'mailto:', 'tel:', 'javascript:')):
            continue
        try:
            links.add(canonical(urljoin(source['url'], href)))
        except ValueError:
            continue
    return dict(text=text, links=sorted(links))


def collect(source, body, store):
    fresh = snapshot(source, body)
    previous = store.state(source['id']).get('snapshot')
    encoded = json.dumps(fresh, ensure_ascii=False, sort_keys=True)
    if previous == encoded:
        store.health(source['id'])
        return 0
    old = json.loads(previous) if previous else None
    payload = dict(title=('Change detected: ' if old else 'Monitoring started: ') + source['name'],
                   url=source['url'], added_links=sorted(set(fresh['links']) - set(old['links'])) if old else [],
                   removed_links=sorted(set(old['links']) - set(fresh['links'])) if old else [],
                   text_changed=bool(old and old['text'] != fresh['text']),
                   note='Check the source. A page change does not confirm figures, dates or winners.')
    store.event(source['id'], 'cambio_oficial' if old else 'inicio_seguimiento', payload)
    store.health(source['id'], snapshot=encoded)
    return 1
