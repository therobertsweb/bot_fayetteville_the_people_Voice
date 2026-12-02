"""Encontrar imágenes destacadas de noticias y validarlas antes de usarlas."""
from datetime import datetime, timezone
import fcntl
import hashlib
import html
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
import requests

from bot_image_guard import (ImageRejected, MAX_BYTES, WORKER_PYTHON, prepare_image,
                             sanitize_image, validate_image_candidates)

CACHE_DIR = Path(__file__).resolve().parent / 'private/news-images'
CACHE_PREFIX = 'news-image:'
SEARCH_HEADERS = {'User-Agent': 'FayettevilleArticleResearch/1.0'}


def _save_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def _cache_key(reference):
    if not isinstance(reference, str) or not re.fullmatch(r'news-image:[a-f0-9]{64}', reference):
        raise ImageRejected('Referencia de imagen guardada inválida')
    return reference[len(CACHE_PREFIX):]


def cached_image(reference):
    """Solo leer archivos propios, sin permitir rutas suministradas por el artículo."""
    key = _cache_key(reference)
    metadata = json.loads((CACHE_DIR / (key + '.json')).read_text(encoding='utf-8'))
    if metadata.get('origin') != 'article':
        raise ImageRejected('La caché no contiene la foto principal de la fuente; se debe obtener de nuevo')
    with (CACHE_DIR / (key + '.jpg')).open('rb') as file:
        data = file.read(MAX_BYTES + 1)
    return sanitize_image(data, 'image/jpeg'), metadata


def image_credit(metadata):
    if metadata.get('origin') != 'article':
        raise ImageRejected('La imagen no procede de la noticia original')
    page = metadata.get('article_url', '')
    if urlsplit(page).scheme != 'https':
        raise ImageRejected('Falta la fuente de la fotografía')
    return ('<p>Image from the <a href="' + html.escape(page, quote=True)
            + '">original source article</a>.</p>')


def resolve_article_image(candidates, article_url, title):
    """Use only the article's own lead photo. Never search or generate a substitute."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(article_url.encode()).hexdigest()
    reference = CACHE_PREFIX + key
    with (CACHE_DIR / (key + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (CACHE_DIR / (key + '.json')).exists():
            try:
                cached_image(reference)
                return reference
            except (ImageRejected, OSError, ValueError):
                pass
        if not WORKER_PYTHON.is_file():
            raise ImageRejected('Falta el validador de imágenes')
        seen = set()
        for candidate in candidates:
            if not isinstance(candidate, str) or not candidate.strip():
                continue
            url = urljoin(article_url, candidate.strip())
            if url in seen or any(w in url.lower() for w in ('logo', 'avatar', 'favicon')):
                continue
            seen.add(url)
            if len(seen) > 12:
                break
            try:
                clean = prepare_image(url)
            except ImageRejected:
                continue
            metadata = dict(origin='article', url=url, article_url=article_url,
                            created_at=datetime.now(timezone.utc).isoformat())
            temporary = CACHE_DIR / (key + '.jpg.tmp')
            temporary.write_bytes(clean)
            temporary.replace(CACHE_DIR / (key + '.jpg'))
            _save_json(CACHE_DIR / (key + '.json'), metadata)
            print('IMAGE: original source photo | ' + article_url, flush=True)
            return reference
        raise ImageRejected('No se pudo obtener la imagen principal de la noticia; el artículo queda pendiente')


def source_article_image(article_url, candidates=(), title=''):
    """Prefer lead-image metadata from the source page, then its feed image."""
    found = []
    try:
        with requests.get(article_url, headers=SEARCH_HEADERS, timeout=(10, 30)) as response:
            response.raise_for_status()
            found = page_candidates(response.text)
    except requests.RequestException:
        pass
    return resolve_article_image(found + list(candidates), article_url, title)


def page_candidates(document):
    """Devolver primero las imágenes que el editor identificó como destacadas."""
    soup = document if hasattr(document, 'select') else BeautifulSoup(document or '', 'html.parser')
    candidates = []
    for selector, attribute in (
        ('meta[property="og:image:secure_url"]', 'content'),
        ('meta[property="og:image"]', 'content'),
        ('meta[name="twitter:image"]', 'content'),
        ('meta[name="twitter:image:src"]', 'content'),
        ('link[rel="image_src"]', 'href'),
    ):
        for node in soup.select(selector):
            value = node.get(attribute)
            if value:
                candidates.append(value)
    for node in soup.select('script[type="application/ld+json"]'):
        try:
            structured = json.loads(node.string or node.get_text())
        except (TypeError, ValueError):
            continue
        def collect(value):
            if isinstance(value, list):
                for item in value:
                    collect(item)
            elif isinstance(value, dict):
                image = value.get('image')
                for item in image if isinstance(image, list) else [image]:
                    url = item.get('url') or item.get('contentUrl') if isinstance(item, dict) else item
                    if isinstance(url, str):
                        candidates.append(url)
                for key, item in value.items():
                    if key not in ('image', 'logo') and isinstance(item, (dict, list)):
                        collect(item)
        collect(structured)
    article = soup.select_one('article') or soup
    for node in article.select('img'):
        for attribute in ('src', 'data-src', 'data-original', 'data-lazy-src'):
            value = node.get(attribute)
            if value:
                candidates.append(value)
        srcset = node.get('srcset') or node.get('data-srcset') or ''
        for candidate in srcset.split(','):
            value = candidate.strip().split(' ', 1)[0]
            if value:
                candidates.append(value)
    return candidates


def feed_candidates(item, *html_fields):
    """Leer solo campos RSS de imagen y elementos de imagen incluidos."""
    candidates = []
    for element in item.iter():
        local = element.tag.rsplit('}', 1)[-1].split(':')[-1].lower()
        if local in ('content', 'thumbnail', 'enclosure', 'image') and element.get('url'):
            candidates.append(element.get('url'))
    for markup in html_fields:
        if markup:
            candidates.extend(page_candidates(markup))
    return candidates


def licensed_source_image(candidates, article_url):
    """Descargar, validar y reconstruir candidatos; devolver una URL ya probada."""
    resolved = []
    seen = set()
    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            url = urljoin(article_url, candidate.strip())
            if url not in seen:
                resolved.append(url)
                seen.add(url)
            if len(resolved) >= 12:
                break
    result = validate_image_candidates(resolved, article_url)
    if not result:
        raise ValueError('No se encontró una imagen destacada que supere la revisión de seguridad')
    return result
