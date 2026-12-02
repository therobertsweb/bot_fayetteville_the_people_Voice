"""Read confirmed source records to avoid regenerating existing articles."""
from contextlib import closing
from pathlib import Path
import sqlite3

from bs4 import BeautifulSoup

DATABASE = Path(__file__).resolve().parent.parent / 'bot_publica_10min/AUDITORIA/.private/editorial.sqlite3'


def reviewed_source_id(source_url):
    if not source_url or not DATABASE.is_file():
        return None
    with closing(sqlite3.connect(DATABASE.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        columns = {row[1] for row in db.execute('PRAGMA table_info(articles)')}
        if 'slug' in columns:
            from news_drafts import source_slug
            row = db.execute('SELECT id FROM articles WHERE slug=? AND id NOT IN (SELECT id FROM blocked)',
                             (source_slug(source_url),)).fetchone()
            if row:
                return row[0]
        rows = db.execute('SELECT id, content FROM articles WHERE id NOT IN (SELECT id FROM blocked)')
        for identifier, content in rows:
            if any(a.get('href') == source_url for a in BeautifulSoup(content, 'html.parser').select('a[href]')):
                return identifier
    return None
