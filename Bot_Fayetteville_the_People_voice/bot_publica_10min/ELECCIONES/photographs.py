"""Real, credited editorial photographs selected for the article's subject."""
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import hashlib
from contextlib import closing
from html import escape
import json
from pathlib import Path
import re
import sqlite3
import sys
import time

from bs4 import BeautifulSoup
import requests

from .common import atomic_write

COMMONS = 'https://commons.wikimedia.org/w/api.php'
ROOT = Path(__file__).resolve().parent / '.private/photographs'
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'bot_control_panel'))


class PhotoUnavailable(RuntimeError):
    pass


@dataclass
class Photograph:
    content: bytes
    metadata: dict


def topic(article):
    title = article['payload']['title'].lower()
    if 'congressional context photograph' in title:
        return 'federal', '"United States Capitol" filetype:bitmap', ('united states capitol', 'u s capitol'), 'U.S. Capitol in Washington, D.C.'
    if 'skyline photograph' in title:
        return 'city-view', '"Little Rock" "skyline" filetype:bitmap', ('little rock',), 'Little Rock, Arkansas'
    if 'westerman' in title:
        return 'westerman', 'intitle:"Bruce Westerman" filetype:bitmap', ('bruce westerman',), 'U.S. Representative Bruce Westerman'
    if 'frank scott' in title:
        return 'scott', '"Frank Scott" filetype:bitmap', ('frank scott',), 'Little Rock Mayor Frank Scott Jr.'
    if 'pulaski county' in title:
        return 'county', '"Pulaski County Courthouse" "Arkansas" filetype:bitmap', ('pulaski county courthouse',), 'Pulaski County Courthouse in Little Rock'
    if any(word in title for word in ('city board', 'city director', 'mayor', 'ward ', 'little rock')):
        return 'city', '"Little Rock City Hall" filetype:bitmap', ('little rock city hall',), 'Little Rock City Hall'
    if any(word in title for word in ('registration', 'voter', 'voting')) and article['desk'] != 'oficial':
        return 'voting-arkansas', '"Arkansas" "voting" filetype:bitmap', ('voting', 'polling'), 'Voting in Arkansas'
    return 'state', '"Arkansas State Capitol" filetype:bitmap', ('arkansas state capitol',), 'Arkansas State Capitol in Little Rock'


def plain(value):
    value = str(value or '')
    if '<' not in value:
        return ' '.join(value.split())
    return ' '.join(BeautifulSoup(value, 'html.parser').get_text(' ').split())


def candidate(page, words, subject):
    info = page.get('imageinfo', [{}])[0]
    meta = info.get('extmetadata', {})
    value = lambda name: plain(meta.get(name, {}).get('value', ''))
    title = page.get('title', '')
    description = value('ImageDescription')
    normalized = re.sub(r'[^a-z0-9]+', ' ', (title + ' ' + description).lower())
    if not any(word in normalized for word in words):
        return None
    if re.search(r'\b(astronaut|space station|spaceflight|nasa)\b', normalized):
        return None
    if subject == 'Voting in Arkansas' and 'arkansas' not in normalized:
        return None
    if 'north little rock' in normalized or re.search(r'\b(map|diagram|drawing|rendering|painting|illustration|postcard|logo|flag|poster|seal|screenshot)\b', title.lower()):
        return None
    if not re.search(r'\.(?:jpe?g|png)$', title, re.I):
        return None
    width, height = info.get('width', 0), info.get('height', 0)
    if width < 1200 or height < 720 or not .65 <= width / height <= 2.8:
        return None
    license_name, license_url = value('LicenseShortName'), value('LicenseUrl')
    if re.fullmatch(r'CC BY(?:-SA)? [234]\.0', license_name):
        if not re.fullmatch(r'https?://creativecommons\.org/licenses/by(?:-sa)?/[234]\.0/?', license_url):
            return None
        license_url = license_url.replace('http://', 'https://')
    elif license_name in ('Public domain', 'CC0'):
        license_url = 'https://creativecommons.org/publicdomain/' + ('zero/1.0/' if license_name == 'CC0' else 'mark/1.0/')
    else:
        return None
    author = value('Artist')
    source = info.get('descriptionurl', '')
    original = info.get('url', '').split('?', 1)[0]
    thumb = info.get('thumburl', '').split('?', 1)[0]
    if not author or not source.startswith('https://commons.wikimedia.org/wiki/File:'):
        return None
    if not thumb.startswith('https://thumb.wikimedia.org/') or not original.startswith('https://upload.wikimedia.org/'):
        return None
    date = value('DateTimeOriginal')
    year = re.search(r'\b(19\d{2}|20\d{2})\b', date)
    year = int(year.group()) if year else 0
    if not year or year < 2000:
        return None
    # Prefer modern color photographs and independently assessed pictures.
    assessments = value('Assessments')
    score = (30 if 'featured' in assessments else 0) + (10 if 'quality' in assessments else 0) + (20 if year >= 2000 else 0)
    score += min(width * height / 1_000_000, 15)
    if 'portrait' in title.lower():
        score += 10
    return dict(id=str(page['pageid']), title=title, author=author, source_url=source,
                download_url=thumb, original_url=original, size=info.get('size', 0),
                width=width, height=height, license=license_name, license_url=license_url,
                date=date, subject=subject, score=score, kind='licensed-editorial-photograph')


def credit(metadata):
    date = metadata.get('date', '')
    match = re.search(r'\b(19\d{2}|20\d{2})(?:-\d\d-\d\d)?\b', date)
    when = ', ' + match.group() if match else ''
    # A contextual archive photo is never presented as a photograph of today's race.
    return ('<p class="editorial-photo-credit"><small>'
            + escape(metadata['subject']) + ' (archive photograph' + when + '). Photo: '
            + escape(metadata['author']) + ' / <a href="' + escape(metadata['source_url'], quote=True)
            + '">Wikimedia Commons</a>. <a href="' + escape(metadata['license_url'], quote=True)
            + '">' + escape(metadata['license']) + '</a>. Image resized and re-encoded for the website.'
            + '</small></p>')


class PhotoLibrary:
    def __init__(self, root=ROOT, session=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.session = session or requests.Session()
        self.session.headers['User-Agent'] = 'FTPVEditorialPhotos/1.0 (https://fayettevillethepeoplevoice.com)'

    def candidates(self, article):
        name, query, words, subject = topic(article)
        cache = self.root / ('catalog-v2-' + name + '.json')
        if cache.exists() and time.time() - cache.stat().st_mtime < 86400:
            return json.loads(cache.read_text())
        response = self.session.get(COMMONS, params=dict(action='query', format='json',
            generator='search', gsrnamespace=6, gsrlimit=50, gsrsearch=query, prop='imageinfo',
            iiprop='url|extmetadata|size', iiurlwidth=1920, iiextmetadatalanguage='en'), timeout=(10, 30))
        response.raise_for_status()
        pages = response.json().get('query', {}).get('pages', {})
        photos = [p for page in pages.values() if (p := candidate(page, words, subject))]
        photos.sort(key=lambda p: p['score'], reverse=True)
        # A mayor's race can use a real City Hall photo if no reusable portrait exists.
        if not photos and name == 'scott':
            replacement = {**article, 'payload': {**article['payload'], 'title': 'Little Rock mayor'}}
            return self.candidates(replacement)
        atomic_write(cache, json.dumps(photos, indent=2))
        return photos

    def choose(self, article):
        key = article['key']
        assignment = self.root / ('article-' + hashlib.sha256(key.encode()).hexdigest() + '.json')
        with (self.root / 'selection.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if assignment.exists():
                metadata = json.loads(assignment.read_text())
                return self.load(metadata)
            with closing(sqlite3.connect(self.root / 'usage.sqlite3')) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS used(photo_id TEXT PRIMARY KEY, article_key TEXT UNIQUE, assigned TEXT)')
                used = {r[0] for r in db.execute('SELECT photo_id FROM used')}
                photos = self.candidates(article)
                name = topic(article)[0]
                if name in ('city', 'scott', 'county'):
                    alternative = {**article, 'payload': {**article['payload'], 'title': 'Little Rock skyline photograph'}}
                    photos += self.candidates(alternative)
                if not photos and name in ('voting-arkansas', 'westerman'):
                    alternative = {**article, 'payload': {**article['payload'], 'title': 'Arkansas State Capitol'}}
                    if name == 'westerman':
                        alternative['payload']['title'] = 'Congressional context photograph'
                    photos = self.candidates(alternative)
                for metadata in photos:
                    if metadata['id'] in used:
                        continue
                    try:
                        content = self.download(metadata)
                    except (RuntimeError, requests.RequestException):
                        continue
                    digest = hashlib.sha256(content).hexdigest()
                    filename = digest + '.jpg'
                    (self.root / filename).write_bytes(content)
                    metadata = {**metadata, 'asset': filename, 'sha256': digest}
                    db.execute('INSERT INTO used VALUES(?,?,?)', (metadata['id'], key, datetime.now(timezone.utc).isoformat()))
                    atomic_write(assignment, json.dumps(metadata, indent=2))
                    return Photograph(content, metadata)
        raise PhotoUnavailable('No unused, relevant high-resolution photograph is available; the article remains pending')

    def download(self, metadata):
        from bot_image_guard import download_image, sanitize_image, ImageRejected
        urls = [metadata['download_url']]
        if 0 < metadata['size'] < 5 * 1024 * 1024 and metadata['width'] * metadata['height'] <= 20_000_000:
            urls.append(metadata['original_url'])
        for url in urls:
            try:
                data, mime = download_image(url)
                return sanitize_image(data, mime)
            except ImageRejected:
                continue
        raise PhotoUnavailable('The photograph could not pass download and image validation')

    def load(self, metadata):
        filename = metadata.get('asset', '')
        if not re.fullmatch(r'[a-f0-9]{64}\.jpg', filename):
            raise PhotoUnavailable('Invalid photograph asset')
        content = (self.root / filename).read_bytes()
        if hashlib.sha256(content).hexdigest() != metadata.get('sha256'):
            raise PhotoUnavailable('The photograph changed after selection')
        return Photograph(content, metadata)
