"""Read Experience Fayetteville's embedded Vibemap calendar."""
from datetime import datetime, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import requests

CALENDAR = 'https://www.experiencefayetteville.com/calendar'
API = 'https://api.vibemap.com/v0.3/search/events'
LOCAL = ZoneInfo('America/Chicago')


def event_datetime(value, zone=LOCAL):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return parsed.replace(tzinfo=zone) if parsed.tzinfo is None else parsed.astimezone(zone)


def normalize_event(feature, now, until):
    p = feature['properties']
    if p.get('is_approved') is not True or p.get('event_status') != 'SCHEDULED':
        return None
    if 'Fayetteville' not in p.get('tags', []):
        return None
    zone = ZoneInfo(p.get('timezone') or 'America/Chicago')
    try:
        start = event_datetime(p['start_date'], zone)
        end = event_datetime(p.get('end_date') or p['start_date'], zone)
    except (ValueError, TypeError, KeyError):
        return None
    if end < now or start > until or end < start:
        return None
    identifier = p.get('id') or feature.get('id')
    if not identifier or not p.get('name'):
        return None
    images = [image.get('original') or image.get('imagekit_url')
              for image in p.get('vibemap_images', []) if isinstance(image, dict)]
    return {
        'id': f'experience:{identifier}:{start.isoformat()}',
        'title': p['name'], 'description': p.get('description') or '',
        'event_start': start.isoformat(), 'event_end': end.isoformat(),
        'datestring': start.strftime('%A, %B %d, %Y'),
        'time_string': ('All day' if p.get('is_all_day') else
                        f'{start:%I:%M %p} – {end:%B %d, %Y %I:%M %p %Z}'),
        'location': ', '.join(dict.fromkeys(filter(None, [p.get('hotspots_place'), p.get('address')]))),
        'url': f'https://www.experiencefayetteville.com/event-detail/?event_id={identifier}&theme=fayetteville',
        'website_url': p.get('url') or '',
        'image_candidates': [url for url in images if url],
        'organizer': p.get('organizer'), 'price': p.get('price_display') or p.get('price'),
        'provider': 'Experience Fayetteville',
    }


def fetch_experience_events(days=90):
    if days < 1:
        raise ValueError('--event-days debe ser mayor que cero')
    now = datetime.now(LOCAL)
    until = now + timedelta(days=days)
    params = {'tags.raw__wildcard': '*Fayetteville*', 'is_approved': 'true',
              'end_date__gte': now.strftime('%Y-%m-%dT%H:%M:%S'),
              'start_date__lte': until.strftime('%Y-%m-%dT%H:%M:%S'),
              'page_size': 100, 'ordering': 'start_date'}
    url = API
    seen_pages, events = set(), {}
    while url:
        if url in seen_pages or len(seen_pages) >= 100:
            raise RuntimeError('Paginación inválida en el calendario de Experience Fayetteville')
        if urlparse(url).netloc != 'api.vibemap.com' or urlparse(url).scheme != 'https':
            raise RuntimeError('El calendario devolvió una URL de paginación inesperada')
        seen_pages.add(url)
        response = requests.get(url, params=params, timeout=60)
        response.raise_for_status()
        payload = response.json()
        features = payload.get('results', {}).get('features')
        if not isinstance(features, list):
            raise RuntimeError('Formato inesperado en el calendario de Experience Fayetteville')
        for feature in features:
            event = normalize_event(feature, now, until)
            if event:
                events[event['id']] = event
        url, params = payload.get('next'), None
    return sorted(events.values(), key=lambda event: event['event_start'])
