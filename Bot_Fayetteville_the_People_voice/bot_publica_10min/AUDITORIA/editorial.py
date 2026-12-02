"""Provenance ledger for newly created original drafts and owned graphics."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / 'bot_control_panel'))
DATABASE = ROOT / '.private/editorial.sqlite3'
SITE = 'https://fayettevillethepeoplevoice.com'


@contextmanager
def database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(DATABASE, timeout=30)
    DATABASE.chmod(0o600)
    db.row_factory = sqlite3.Row
    db.executescript('''
        CREATE TABLE IF NOT EXISTS images(url TEXT PRIMARY KEY, sha256 TEXT NOT NULL, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS image_provenance(url TEXT PRIMARY KEY, metadata TEXT NOT NULL, reviewed TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS blocked(id INTEGER PRIMARY KEY, reason TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS articles(
            id INTEGER PRIMARY KEY, author INTEGER NOT NULL, slug TEXT NOT NULL,
            title TEXT NOT NULL, category TEXT NOT NULL, content TEXT NOT NULL,
            photo_link TEXT NOT NULL, created TEXT NOT NULL, published INTEGER NOT NULL DEFAULT 0);
    ''')
    try:
        with db:
            yield db
    finally:
        db.close()


def graphic():
    image = Image.new('RGB', (1200, 630), '#122b40')
    draw = ImageDraw.Draw(image)
    font = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
    draw.rectangle((70, 80, 82, 550), fill='#63d1c5')
    draw.text((125, 160), 'EDITORIAL BRIEFING', font=ImageFont.truetype(font, 65), fill='white')
    draw.text((128, 288), "Fayetteville The People's Voice", font=ImageFont.truetype(font, 38), fill='#63d1c5')
    draw.text((128, 480), 'Original editorial illustration', font=ImageFont.truetype(font, 26), fill='#c3ced7')
    out = BytesIO()
    image.save(out, format='JPEG', quality=90)
    return out.getvalue()


def stamp():
    return datetime.now(timezone.utc).isoformat()


def register_image(url, content, provenance=None):
    with database() as db:
        db.execute('INSERT OR REPLACE INTO images VALUES(?,?,?)', (url, hashlib.sha256(content).hexdigest(), stamp()))
        if provenance:
            db.execute('INSERT OR REPLACE INTO image_provenance VALUES(?,?,?)', (url, json.dumps(provenance), stamp()))


def semantic_html(value):
    return ' '.join(BeautifulSoup(value or '', 'html.parser').get_text().split())


def record_draft(response, **kwargs):
    """A requests hook: record only successful, unchanged draft creations."""
    request = response.request
    if request.method != 'POST' or request.url != SITE + '/api/v1/posts' or response.status_code not in (200, 201):
        return response
    supplied = json.loads(request.body)
    post = response.json().get('data', {})
    if (type(post.get('id')) is not int or type(post.get('author', {}).get('id')) is not int
            or post.get('published') is not False or post.get('url') != supplied.get('url')
            or post.get('title') != (supplied.get('title') or '').strip()
            or semantic_html(post.get('content')) != semantic_html(supplied.get('content'))
            or post.get('photo_link') != supplied.get('photo_link')):
        raise RuntimeError('The new draft could not be verified for the publication queue')
    with database() as db:
        if not db.execute('SELECT 1 FROM images WHERE url=?', (post['photo_link'],)).fetchone():
            raise RuntimeError('The new draft does not use a reviewed editorial image')
        db.execute('INSERT OR IGNORE INTO articles VALUES(?,?,?,?,?,?,?,?,0)',
                   (post['id'], post['author']['id'], post['url'], post['title'], post.get('categories') or '',
                    post['content'], post['photo_link'], stamp()))
    return response


def approved(identifier):
    with database() as db:
        row = db.execute('SELECT * FROM articles WHERE id=? AND id NOT IN (SELECT id FROM blocked)', (int(identifier),)).fetchone()
        return dict(row) if row else None


def validate(post):
    from english_guard import validate_english_draft
    validate_english_draft(post)
    row = approved(post['id'])
    if not row or any((post.get(field) != row[key]) for field, key in
                      (('url', 'slug'), ('title', 'title'), ('categories', 'category'),
                       ('photo_link', 'photo_link'), ('content', 'content'))):
        raise RuntimeError('Article changed or has no original-content review record')
    if post.get('author', {}).get('id') != row['author']:
        raise RuntimeError('Article ownership changed')
    return row


def mark_published(identifier):
    with database() as db:
        db.execute('UPDATE articles SET published=1 WHERE id=?', (identifier,))


def block(identifier, reason):
    with database() as db:
        db.execute('INSERT OR REPLACE INTO blocked VALUES(?,?)', (identifier, reason))
