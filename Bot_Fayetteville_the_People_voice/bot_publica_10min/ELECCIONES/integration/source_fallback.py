"""Dated English RSS fallback when the configured trends service is unavailable."""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
import requests

FEEDS = {
    'business': 'https://feeds.npr.org/1006/rss.xml',
    'health': 'https://feeds.npr.org/1128/rss.xml',
    'entertainment': 'https://feeds.npr.org/1008/rss.xml',
    'lifestyle': 'https://feeds.npr.org/1008/rss.xml',
}


def recent_topics(category):
    url = FEEDS.get(category.lower())
    if not url:
        raise ValueError('No verified RSS fallback for this category')
    response = requests.get(url, timeout=(10, 30))
    response.raise_for_status()
    root = ET.fromstring(response.content)
    result = []
    now = datetime.now(timezone.utc)
    for item in root.findall('./channel/item'):
        title, link = item.findtext('title', ''), item.findtext('link', '')
        try:
            published = parsedate_to_datetime(item.findtext('pubDate', ''))
        except (ValueError, TypeError):
            continue
        if not title or not link.startswith('https://') or published.tzinfo is None or not now - timedelta(days=7) <= published <= now:
            continue
        summary = BeautifulSoup(item.findtext('description', ''), 'html.parser').get_text(' ', strip=True)
        result.append(dict(query=title, publisher='NPR', links={'article': link},
                           source_record=dict(url=link, title=title,
                                              text=f'Published: {published.isoformat()}. Feed description: {summary[:2000]}',
                                              image_url='https://fayettevillethepeoplevoice.com/static/assets/img/180x180.png')))
    if not result:
        raise RuntimeError('The fallback feed contains no recent dated stories')
    print('Trends source unavailable; using dated English NPR coverage.', flush=True)
    return result
