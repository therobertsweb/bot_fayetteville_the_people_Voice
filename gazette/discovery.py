"""Discover public Gazette headlines from Google News RSS, not article bodies."""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import html
import re
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

RSS = 'https://news.google.com/rss/search?q={query}&hl=en-US&gl=US&ceid=US:en'
QUERIES = (
    'site:nwaonline.com (sentenced OR prison OR "life sentence") (Fayetteville OR Bentonville OR Springdale OR Rogers OR "Northwest Arkansas") when:{days}d',
    'site:nwaonline.com (Fayetteville OR Bentonville OR Springdale OR Rogers OR "Northwest Arkansas" OR "Washington County" OR "Benton County") when:{days}d',
)
SENTENCE_WORDS = re.compile(r'\b(?:sentenced|sentence|gets|given|sends)\b.{0,90}\b(?:prison|life)\b|\b(?:prison|life)\b.{0,25}\b(?:sentence|sentenced)\b', re.I)
FALSE_POSITIVE = re.compile(r'\b(to be sentenced|awaits sentencing|released from prison|prison proposal|prison project|prison construction)\b', re.I)


def fetch(url):
    request = Request(url, headers={'User-Agent': 'NWA-Gazette-Link-Digest/1.0',
                                    'Accept': 'application/rss+xml, application/xml'})
    with urlopen(request, timeout=25) as response:
        if urlsplit(response.geturl()).hostname != 'news.google.com':
            raise ValueError('RSS redirected outside Google News')
        body = response.read(2_000_001)
    if len(body) > 2_000_000:
        raise ValueError('RSS feed exceeds size limit')
    return body


def clean_title(value, source):
    title = html.unescape(value or '').strip()
    suffix = ' - ' + source
    if title.endswith(suffix):
        title = title[:-len(suffix)]
    return ' '.join(title.split())


def parse_feed(body, config, now=None):
    now = now or datetime.now(timezone.utc)
    root = ET.fromstring(body)
    if root.tag != 'rss':
        raise ValueError('Invalid RSS feed')
    items = []
    for node in root.findall('./channel/item'):
        source = node.find('source')
        if source is None or urlsplit(source.get('url', '')).hostname != config['source_domain']:
            continue
        link = (node.findtext('link') or '').strip()
        if urlsplit(link).hostname != 'news.google.com' or not link.startswith('https://'):
            continue
        try:
            published = parsedate_to_datetime(node.findtext('pubDate')).astimezone(timezone.utc)
        except (ValueError, TypeError, AttributeError):
            continue
        age = now - published
        if not timedelta(0) <= age <= timedelta(days=config['lookback_days']):
            continue
        title = clean_title(node.findtext('title'), config['source'])
        if not title or not any(term in title.casefold() for term in config['region_terms']):
            continue
        sentencing = bool(SENTENCE_WORDS.search(title) and not FALSE_POSITIVE.search(title))
        items.append({'title': title, 'link': link, 'published_at': published.isoformat(),
                      'category': 'sentencing_report' if sentencing else 'other_nwa',
                      'source': config['source']})
    return items


def discover(config, now=None):
    found, errors = {}, []
    for query in QUERIES:
        try:
            items = parse_feed(fetch(RSS.format(query=quote(query.format(days=config['lookback_days'])))), config, now)
        except (OSError, ValueError, ET.ParseError) as exc:
            errors.append(type(exc).__name__)
            continue
        for item in items:
            found.setdefault(item['link'], item)
    items = sorted(found.values(), key=lambda x: (x['category'] != 'sentencing_report',
                                                   -datetime.fromisoformat(x['published_at']).timestamp()))
    return {'items': items, 'feed_errors': errors,
            'notice': 'Headlines and dates come from Google News RSS metadata; article bodies were not fetched.'}
