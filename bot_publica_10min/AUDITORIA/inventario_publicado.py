"""Inventario de solo lectura del contenido público, sin copiar artículos completos."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
import requests

ROOT = Path(__file__).resolve().parent
SITE = 'https://fayettevillethepeoplevoice.com'


def run():
    result = dict(started_at=datetime.now(timezone.utc).isoformat(), complete=False, records=[], errors=[])
    seen = set()
    session = requests.Session()
    session.headers['User-Agent'] = 'FTPV-RightsAudit/1.0 (read-only inventory)'
    destination = ROOT / '.private/publicados.json'
    try:
        for page in range(1, 201):
            response = session.get(SITE + '/api/v1/posts', params={'page': page}, timeout=(10, 30))
            response.raise_for_status()
            payload = response.json()
            rows = payload['data']
            if not isinstance(rows, list):
                raise ValueError('Formato desconocido')
            result['reported_total'] = payload.get('total')
            for item in rows:
                if item['id'] in seen:
                    continue
                seen.add(item['id'])
                content = item.get('content') or ''
                soup = BeautifulSoup(content, 'html.parser')
                links = []
                for anchor in soup.select('a[href]'):
                    href = anchor['href']
                    if href.startswith(('http://', 'https://')) and urlsplit(href).hostname != urlsplit(SITE).hostname:
                        links.append(href)
                result['records'].append(dict(id=item['id'], title=item.get('title'), created=item.get('created'),
                    url=SITE + '/blog/' + str(item.get('url', '')), published=item.get('published'),
                    photo_link=item.get('photo_link'), external_links=sorted(set(links)),
                    content_sha256=hashlib.sha256(content.encode()).hexdigest(),
                    rights_status='sin_evidencia_por_articulo; no implica infracción confirmada'))
            result['last_page'] = page
            if page >= payload['pages']:
                result['complete'] = len(seen) == payload.get('total')
                break
            if page % 10 == 0:
                print('Inventario público:', len(seen), 'artículos; página', page, flush=True)
            time.sleep(2)
    except (requests.RequestException, KeyError, ValueError) as exc:
        result['errors'].append(type(exc).__name__)
    finally:
        session.close()
        result['finished_at'] = datetime.now(timezone.utc).isoformat()
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        destination.write_text(json.dumps(result, ensure_ascii=False, indent=2))
        destination.chmod(0o600)
    domains = Counter(urlsplit(url).hostname for item in result['records'] for url in item['external_links'])
    print(json.dumps(dict(complete=result['complete'], records=len(result['records']),
                          domains=dict(domains.most_common(12)), errors=result['errors']), ensure_ascii=False), flush=True)
    return result


if __name__ == '__main__':
    run()
